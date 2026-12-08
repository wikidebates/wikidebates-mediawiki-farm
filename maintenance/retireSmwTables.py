#!/usr/bin/env python3
"""Back up and remove only the retired FR/EN SMW tables, under the Farm lock."""
import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile

WIKIS = ("fr", "en", "de", "es", "it", "pt")
TARGETS = ("fr", "en")


def require(ok, message):
	if not ok:
		raise RuntimeError(message)


def private_directory(path):
	require(path.is_absolute() and path.resolve(strict=True) == path and path.is_dir()
		and path.stat().st_uid == os.geteuid() and stat.S_IMODE(path.stat().st_mode) == 0o700,
		"Canonical owned 0700 private directory required")
	return path


def events(raw, kind):
	result = []
	for line in raw.splitlines():
		try:
			row = json.loads(line)
		except (ValueError, UnicodeError):
			continue
		if isinstance(row, dict) and row.get("event") == kind:
			result.append(row)
	return result


def main():
	os.umask(0o077)
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--apply", action="store_true", help="Back up and drop the validated FR/EN storage")
	parser.add_argument("--resume", type=Path, help="Reuse an existing private backup directory")
	args = parser.parse_args()
	require(not args.resume or args.apply, "--resume requires --apply")
	mw = Path("/home/users/webmaster/www/farm.wikidebates.org/w").resolve(strict=True)
	wrapper = mw / "maintenance/withFarmDeploymentLock.py"
	helper = runpy.run_path(str(wrapper))
	if "WD_FARM_DEPLOY_LOCK_FD" not in os.environ and "WD_FARM_DEPLOY_LOCK_MODE" not in os.environ:
		os.execv(sys.executable, [sys.executable, str(wrapper), "--wait", "60", "--",
			sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
	require(os.environ.get("WD_FARM_DEPLOY_LOCK_MODE") == "exclusive", "Exclusive Farm lock required")
	fd = helper["validate_inherited_lock"](helper["LOCK_DIR"], os.environ.get("WD_FARM_DEPLOY_LOCK_FD"), "exclusive")
	php = shutil.which("php")
	require(php is not None, "PHP not available")
	home = Path.home().resolve(strict=True)
	state = home / "wd-graph-experiment-7e7eba0/state"
	active = home / "files/wikidebates-graph-reviews"
	backup_root = home / "files/wikidebates-smw-backups"
	backup_root.mkdir(mode=0o700, exist_ok=True)
	private_directory(backup_root)
	if args.resume:
		folder = private_directory(args.resume.expanduser().absolute())
		require(folder.parent == backup_root, "Resume must use a private retirement backup")
	else:
		folder = Path(tempfile.mkdtemp(prefix="retirement-", dir=backup_root))
	logs = Path(tempfile.mkdtemp(prefix="run-", dir=folder))
	print("PRIVATE_BACKUP=" + str(folder), flush=True)

	def run(label, command):
		path = logs / (label + ".log")
		with path.open("xb") as out:
			result = subprocess.run(command, cwd=mw, stdout=out, stderr=subprocess.STDOUT, pass_fds=(fd,))
		require(result.returncode == 0, label + " failed; inspect " + str(path))
		return path.read_bytes()

	def phase(lang, mode, label=None):
		command = [php, str(mw / "maintenance/RetireSmwTables.php"), "--wiki", lang,
			"--language", lang, "--phase", mode]
		if mode != "inventory":
			command.extend(["--directory", str(folder), "--confirm",
				"backup-disabled-smw-storage" if mode == "backup" else "drop-backed-up-smw-storage"])
		rows = events(run((label or mode) + "-" + lang, command), "smw-" + mode)
		require(len(rows) == 1 and rows[0].get("language") == lang, "Missing expected " + mode + " result")
		print(json.dumps(rows[0], ensure_ascii=False), flush=True)
		return rows[0]

	inventories = {lang: phase(lang, "inventory") for lang in WIKIS}
	require(not any(i["loaded"] for i in inventories.values()), "A retired extension is still loaded on a wiki")
	if not args.apply:
		print("RETIREMENT=INVENTORY_ONLY", flush=True)
		return 0
	for lang in TARGETS:
		i = inventories[lang]
		require(i["native_reader"] and i["native_tables"] and not i["sql_jobs"] and not i["unknown"],
			"Review the reported prerequisites for " + lang)

	# Reuse the installed official maintenance authority, not a new review.
	# There is no dependency on a fixed Farm/Core Git pair.
	launcher_path = mw / "extensions/Wikidebates/maintenance/runArgumentGraphCampaign.py"
	launcher = runpy.run_path(str(launcher_path))
	plan = launcher["load"](state / "campaign.json")
	require(plan["binding"]["mediawiki"] == str(mw), "Original campaign checkout differs")
	require(launcher["pending_handoff"](state) is None, "Finish the pending reviewed handoff first")
	require(not (state / "deployment-review-hold.json").exists(), "A reviewed deployment is on hold")
	command = [sys.executable, str(launcher_path), "--mediawiki", str(mw), "--directory", str(state),
		"--php", php, "--mode", "maintain-reviewed", "--reviewed-checkpoint-seconds", "300",
		"--confirm", "maintain-reviewed-graph", "--repair-rounds", "12", "--renew-limit", "50",
		"--renew-before", "604800"]
	for lang in TARGETS:
		config = plan["binding"]["config"][lang]
		command.extend(["--" + lang + "-config", config["base"], "--" + lang + "-review",
			str(active / (lang + "-review.json"))])
		for key in ("wiki", "server"):
			if config.get(key):
				command.extend(["--" + lang + "-" + key, config[key]])

	def renew(label):
		rows = events(run(label, command), "maintained")
		require(len(rows) == 2 and all(r.get("status") in ("idle", "processed") and
			r.get("reviewed_maintenance_checkpoint", {}).get("status") == "checkpoint-written" for r in rows),
			"Both official graph certificates must be renewed")

	def verify_fences(label):
		for lang in TARGETS:
			result = phase(lang, "inventory", label)
			require(result["native_fence"] and not result["loaded"], "Native reader fence unavailable: " + lang)

	renew("renew-before-backup")
	verify_fences("before")
	for lang in TARGETS:
		receipt = folder / (lang + "wikidebates.json")
		if not receipt.exists():
			phase(lang, "backup")
	# Both complete backups must verify before the first DROP TABLE.
	for lang in TARGETS:
		phase(lang, "verify")
	renew("renew-before-drop")
	verify_fences("pre-drop")
	for lang in TARGETS:
		phase(lang, "drop")
	renew("renew-after-drop")
	verify_fences("after")
	print("RETIREMENT=FR_EN_TABLES_REMOVED", flush=True)
	print("Keep the private SQL dumps and receipts. Other four wikis were inventoried only.", flush=True)
	return 0


if __name__ == "__main__":
	try:
		sys.exit(main())
	except (RuntimeError, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
		print("STOP: " + str(error), file=sys.stderr, flush=True)
		sys.exit(1)
