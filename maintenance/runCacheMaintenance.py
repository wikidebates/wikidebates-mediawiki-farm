#!/usr/bin/env python3
"""Versioned cron entry point; all preparation policy lives in Core."""
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys

PYTHON = "/usr/bin/python3"
PHP = "/usr/bin/php"
LOCK_MARKERS = ("WD_FARM_DEPLOY_LOCK_FD", "WD_FARM_DEPLOY_LOCK_MODE")
LOCK_BUSY = b"Farm deployment/maintenance lock busy; no command executed."


def private_source(path):
	return path.is_file() and not path.is_symlink()


def queue_report(raw, wiki):
	"""Validate the existing queue-only contract and expose aggregate counts only."""
	try:
		data = json.loads(raw)
	except (ValueError, RecursionError):
		return None
	if not isinstance(data, dict):
		return None
	if (data.get("type") != "wikidebates-daily-cache-preparation"
			or data.get("wiki") != wiki + "wikidebates"
			or data.get("mode") != "execute"
			or data.get("stop_reason") not in
				("queue-only", "time-budget", "system-load", "graph-deferred")):
		return None
	required = ("limit", "queue_processed", "queue_acknowledged",
		"queue_discarded_deleted", "scan_processed", "scan_deferred",
		"scan_skipped_queue", "start_after", "last_page_id")
	counts = {key: data.get(key) for key in required}
	counts["queue_deferred"] = data.get("queue_deferred", 0)
	if any(type(value) is not int or value < 0 for value in counts.values()):
		return None
	if (counts["limit"] != 50 or counts["queue_processed"] > 50
			or counts["queue_acknowledged"] + counts["queue_discarded_deleted"]
				+ counts["queue_deferred"] > counts["queue_processed"]
			or counts["scan_processed"] or counts["scan_deferred"]
			or counts["scan_skipped_queue"]
			or counts["start_after"] != counts["last_page_id"]):
		return None
	report = {
		"reason": data["stop_reason"],
		"processed": counts["queue_processed"],
		"acknowledged": counts["queue_acknowledged"],
		"discarded": counts["queue_discarded_deleted"],
		"deferred": counts["queue_deferred"],
	}
	# Optional, separate scheduling counters: never count held work as
	# processed, acknowledged or newly failed. Accept old Core reports.
	if "queue_cooldown" in data or "queue_cooldown_skip_budget_reached" in data:
		held = data.get("queue_cooldown")
		budget = data.get("queue_cooldown_skip_budget_reached")
		if (type(held) is not int or not 0 <= held <= 30
				or type(budget) is not bool or budget != (held == 30)):
			return None
		report["cooldown"] = held
		report["cooldown_budget_reached"] = int(budget)
	return report


def dispatch(root, mode, wiki):
	if mode not in ("queue", "history") or wiki not in ("fr", "en"):
		print("Usage: runCacheMaintenance.py queue|history fr|en", file=sys.stderr)
		return 2
	if any(marker in os.environ for marker in LOCK_MARKERS):
		print("Cache dispatcher requires its own per-command deployment lock.", file=sys.stderr)
		return 2
	helper = root / "maintenance/withFarmDeploymentLock.py"
	if not private_source(helper):
		print("Cache dispatcher deployment helper unavailable.", file=sys.stderr)
		return 2
	try:
		if mode == "history":
			# Core owns checkpoint admission, history-window locking, pacing,
			# failure handling and future reconstruction opt-ins. In particular,
			# do not hold a deployment lock around the entire history window.
			script = root / "extensions/Wikidebates/maintenance/scanCacheWindow.sh"
			if not private_source(script):
				print("Core cache window unavailable.", file=sys.stderr)
				return 2
			env = os.environ | {
				"WD_CACHE_WINDOW_DEPLOYMENT_LOCK": "1",
				"WD_CACHE_WINDOW_PHP": PHP,
			}
			return os.execve("/bin/sh", ["/bin/sh", str(script), wiki], env)

		if not private_source(root / "maintenance/run.php"):
			print("Cache maintenance entry point unavailable.", file=sys.stderr)
			return 2
		# Direct edits deliberately do NOT depend on the historical gate.
		# Keep the observed production queue envelope; the Core command owns
		# the per-wiki worker lock, cursor and all cache/graph checks.
		command = [
			PYTHON, "-B", str(helper), "--shared", "--wait", "0", "--",
			PHP, "maintenance/run.php", "Wikidebates:prepareDailyCaches",
			"--wiki=" + wiki, "--execute", "--queue-only", "--limit=50",
			"--queue-limit=50", "--max-seconds=840", "--max-load=6",
			"--minerva-devices=android,iphone", "--minerva-delay-ms=1500",
			"--delay-ms=1000", "--json",
		]
		result = subprocess.run(command, cwd=root, stdout=subprocess.PIPE,
			stderr=subprocess.STDOUT, check=False)
	except OSError:
		print("Cache dispatcher could not launch the tracked entry point.", file=sys.stderr)
		return 2
	if result.returncode == 75 and result.stdout.strip() == LOCK_BUSY:
		print(f"CACHE_QUEUE_SKIP wiki={wiki} reason=deployment-lock-busy")
		return 0
	if result.returncode != 0:
		print(f"CACHE_QUEUE_ERROR wiki={wiki} reason=command-failed exit_code={result.returncode}",
			file=sys.stderr)
		return 1
	report = queue_report(result.stdout, wiki)
	if report is None:
		print(f"CACHE_QUEUE_ERROR wiki={wiki} reason=invalid-report", file=sys.stderr)
		return 1
	if "cooldown" in report:
		held = report.pop("cooldown")
		budget = report.pop("cooldown_budget_reached")
		print(f"CACHE_QUEUE_COOLDOWN wiki={wiki} held={held} budget_reached={budget}")
	# Keep the historical terminal marker byte-compatible.
	print(f"CACHE_QUEUE_END wiki={wiki} " +
		" ".join(f"{key}={value}" for key, value in report.items()))
	return 0


def main():
	os.umask(0o077)
	if len(sys.argv) != 3:
		print("Usage: runCacheMaintenance.py queue|history fr|en", file=sys.stderr)
		return 2
	if pwd.getpwuid(os.geteuid()).pw_name != "webmaster":
		print("Run as webmaster, never root.", file=sys.stderr)
		return 2
	return dispatch(Path(__file__).resolve().parents[1], sys.argv[1], sys.argv[2])


if __name__ == "__main__":
	sys.exit(main())
