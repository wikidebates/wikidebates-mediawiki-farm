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


def migration_evidence_matches(review, event):
	# A live reader certificate is intentionally not part of this test.
	# It authorizes short-lived reads, not ownership of retired tables.
	installed = event.get("reviewed_installation")
	return (event.get("ready") is True
		and event.get("database_sha256") == review["database_sha256"]
		and isinstance(installed, dict)
		and installed.get("schema_sha256") == review["schema_sha256"]
		and installed.get("capture_sha256") == review["capture_sha256"])


def main():
	os.umask(0o077)
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--apply", action="store_true", help="Back up and drop the validated FR/EN storage")
	parser.add_argument("--resume", type=Path, help="Reuse an existing private backup directory")
	parser.add_argument("--legacy-cache", action="store_true", help="Only the retired Wikidebates cache; separate receipts, no job deletion")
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
	backup_root = home / "files" / ("wikidebates-smw-cache-backups" if args.legacy_cache else "wikidebates-smw-backups")
	backup_root.mkdir(mode=0o700, exist_ok=True)
	private_directory(backup_root)
	if args.resume:
		folder = private_directory(args.resume.expanduser().absolute())
		require(folder.parent == backup_root, "Resume must use a private retirement backup")
	else:
		folder = Path(tempfile.mkdtemp(prefix="retirement-", dir=backup_root))
	logs = Path(tempfile.mkdtemp(prefix="run-", dir=folder))
	print("PRIVATE_BACKUP=" + str(folder), flush=True)

	def run(label, command, *, env=None, required=True):
		path = logs / (label + ".log")
		with path.open("xb") as out:
			result = subprocess.run(command, cwd=mw, env=env, stdout=out, stderr=subprocess.STDOUT, pass_fds=(fd,))
		if result.returncode != 0:
			message = label + " failed; inspect " + str(path)
			if required:
				raise RuntimeError(message)
			print(message, flush=True)
			return None
		return path.read_bytes()

	def phase(lang, mode, label=None):
		command = [php, str(mw / "maintenance/RetireSmwTables.php"), "--wiki", lang,
			"--language", lang, "--phase", mode]
		if args.legacy_cache:
			command.append("--legacy-cache")
		if mode != "inventory":
			confirm = {"retire-jobs": "archive-disabled-smw-update-jobs",
				"backup": "backup-disabled-smw-storage", "verify": "drop-backed-up-smw-storage",
				"drop": "drop-backed-up-smw-storage"}[mode]
			if args.legacy_cache:
				confirm += "-legacy-cache"
			command.extend(["--directory", str(folder), "--confirm", confirm])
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
		require(i["native_reader"] and i["native_tables"] and
			not (set(i["sql_jobs"]) - (set() if args.legacy_cache else {"smw.update"})) and not i["unknown"],
			"Review the reported prerequisites for " + lang)

	if args.legacy_cache:
		# Verify the installed tracked tree and retired runtime entry points,
		# not the checkout of a different CI candidate. Historical diagnostics,
		# tests and SQL definitions are not runtime readers.
		core = mw / "extensions/Wikidebates"
		run("installed-checkout", ["bash", str(mw / "maintenance/inspectFarmDeployment.sh")])
		check = subprocess.run(["bash", "tests/checkRetiredSemanticCache.sh"], cwd=core,
			stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=(fd,))
		require(check.returncode == 0, "Retired cache entry point guard failed")
		check = subprocess.run(["git", "grep", "-n", "-E",
			"wd_smw_|smw_entity_revisions|smw_purge_state", "--", "src", "debatephp/src", "extension.json"],
			cwd=core, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=(fd,))
		require(check.returncode == 1, "Runtime table reference found or source audit failed")

	# Reuse the installed official maintenance authority, not a new review.
	# There is no dependency on a fixed Farm/Core Git pair.
	launcher_path = mw / "extensions/Wikidebates/maintenance/runArgumentGraphCampaign.py"
	launcher = runpy.run_path(str(launcher_path))
	plan = launcher["load"](state / "campaign.json")
	require(plan["binding"]["mediawiki"] == str(mw), "Original campaign checkout differs")
	require(launcher["pending_handoff"](state) is None, "Finish the pending reviewed handoff first")
	hold = state / "deployment-review-hold.json"
	require(not hold.exists() and not hold.is_symlink(), "A reviewed deployment is on hold")
	state = private_directory(state)
	active = private_directory(active)
	reviews = {lang: launcher["load"](active / (lang + "-review.json")) for lang in TARGETS}
	for lang, review in reviews.items():
		launcher["validate_review"](review, lang, state, plan)
		require("web_deployment_sha256" in review, "Completed reader review required: " + lang)

	def migration_preflight(label):
		compatible = {}
		for lang in TARGETS:
			settings = plan["binding"]["config"][lang]
			env = os.environ | {"MW_INSTALL_PATH": str(mw), "WD_GRAPH_BASE_SETTINGS": settings["base"],
				"WD_GRAPH_SERVER": settings["server"] or ""}
			args = [php, str(launcher_path.with_name("RunArgumentGraphCampaign.php")),
				"--conf", str(launcher_path.with_name("ArgumentGraphSettings.php")),
				"--language", lang, "--campaign-id", plan["tokens"][lang], "--mode", "preflight",
				"--observe-review-installation"]
			for key in ("wiki", "server"):
				if settings.get(key):
					args.extend(["--" + key, settings[key]])
			rows = events(run(label + "-" + lang, args, env=env), "preflight")
			review = reviews[lang]
			require(len(rows) == 1 and migration_evidence_matches(review, rows[0])
				and launcher["shared_review_matches"](active / (lang + "-review.json"), review, rows[0])
				and launcher["load"](active / (lang + "-review.json")) == review,
				"Completed migration, database, schema, capture or active review differs: " + lang)
			compatible[lang] = launcher["reviewed_runtime_matches"](review, rows[0])
			print(json.dumps({"language": lang, "migration": "VERIFIED",
				"runtime_compatible": compatible[lang]}, ensure_ascii=True), flush=True)
		return all(compatible.values())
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
		raw = run(label, command, required=False)
		if raw is None:
			return False
		rows = events(raw, "maintained")
		return len(rows) == 2 and all(r.get("status") in ("idle", "processed") and
			r.get("reviewed_maintenance_checkpoint", {}).get("status") == "checkpoint-written" for r in rows)

	# Retirement is of inactive derived data. Require the original
	# completed migration, installed native schema/capture and configured
	# reviewed descriptor, not a transient reader seal. Never create a
	# fresh review just to delete obsolete data. Ordinary reader admission
	# and maintenance checks are unchanged.
	migration_preflight("migration-before")
	for lang in TARGETS:
		if not args.legacy_cache and inventories[lang]["sql_jobs"]:
			phase(lang, "retire-jobs")
	for lang in TARGETS:
		receipt = folder / (lang + "wikidebates.json")
		if not receipt.exists():
			phase(lang, "backup")
	# Both complete backups must verify before the first DROP TABLE.
	for lang in TARGETS:
		phase(lang, "verify")
	migration_preflight("migration-pre-drop")
	for lang in TARGETS:
		phase(lang, "drop")
	print("RETIREMENT=" + ("FR_EN_LEGACY_CACHE_REMOVED" if args.legacy_cache else "FR_EN_TABLES_REMOVED"), flush=True)
	compatible = migration_preflight("migration-after")
	renewed = renew("renew-after-drop") if compatible else False
	fences = {}
	for lang in TARGETS:
		result = phase(lang, "inventory", "after")
		require(not result["loaded"] and not result["tables"] and not result["unknown"] and
			not result["sql_jobs"] and result["native_tables"], "Unexpected final inventory: " + lang)
		fences[lang] = result["native_fence"]
	if renewed and all(fences.values()):
		print("NATIVE_READERS=RENEWED", flush=True)
	elif not compatible:
		print("NATIVE_READERS=REVIEW_REQUIRED", flush=True)
	else:
		print("NATIVE_READERS=CHECK_MAINTENANCE", flush=True)
	print("Keep the private SQL dumps and receipts. Other four wikis were inventoried only.", flush=True)
	return 0


if __name__ == "__main__":
	try:
		sys.exit(main())
	except (RuntimeError, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
		message = type(error).__name__ if isinstance(error, subprocess.SubprocessError) else str(error)
		print("STOP: " + message, file=sys.stderr, flush=True)
		sys.exit(1)
