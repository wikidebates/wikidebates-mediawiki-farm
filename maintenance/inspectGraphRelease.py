#!/usr/bin/env python3
"""Observe an exact merged Core release and passive renewal evidence.

The candidate manifest is loaded only in private CLI processes. This tool
never creates a review, selects a descriptor, renews a seal or checks out a
release. Use the separately approved deployment command for those operations.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import shlex
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

D = runpy.run_path(str(Path(__file__).with_name("deployCompatibleGraphRelease.py")))
T = runpy.run_path(str(Path(__file__).with_name("GraphReleaseTransition.py")))
require = D["require"]
LANGUAGES = D["LANGUAGES"]
SHA = re.compile(r"[0-9a-f]{40}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
STAMP = re.compile(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}\Z")


def tree_files(raw):
	"""Bind every regular file to its exact Git object; reject links."""
	result = {}
	for row in raw.split(b"\0"):
		if not row:
			continue
		meta, path = row.split(b"\t", 1)
		mode, kind, oid = meta.decode("ascii").split()
		name = os.fsdecode(path)
		require(mode in ("100644", "100755") and kind == "blob" and SHA.fullmatch(oid),
			"Unsupported target tree entry: " + name)
		require(name and all(p not in ("", ".", "..", ".git") for p in name.split("/")) and name not in result,
			"Invalid target tree path")
		result[name] = oid
	return result


def blob_id(path):
	size = path.stat().st_size
	digest = hashlib.sha1(("blob " + str(size) + "\0").encode("ascii"))
	with path.open("rb") as source:
		for chunk in iter(lambda: source.read(1024 * 1024), b""):
			digest.update(chunk)
	return digest.hexdigest()


def extract_candidate(archive, destination, expected):
	"""Extract only regular reviewed files; detect export-ignore/substitution."""
	with tarfile.open(archive, "r:") as source:
		members = source.getmembers()
		names = set()
		for member in members:
			name = member.name.rstrip("/")
			require(name and all(p not in ("", ".", "..", ".git") for p in name.split("/")),
				"Invalid archive member")
			require(member.isdir() or member.isfile(), "Nonregular archive member")
			if member.isfile():
				require(name in expected and name not in names, "Unexpected archive member: " + name)
				names.add(name)
		require(names == set(expected), "Archive does not contain the exact Core tree")
		source.extractall(destination, members=members, filter="data")
	for name, oid in expected.items():
		path = destination / name
		require(path.is_file() and not path.is_symlink() and blob_id(path) == oid,
			"Staged file differs from target Git blob: " + name)


def stable_pair(first, second):
	keys = ("database_sha256", "runtime_sha256", "maintenance_compatibility_sha256",
		"runtime_parts", "hook_fingerprint_profile", "unavailable_hook_descriptions",
		"configured_review_source_sha256", "configured_review_descriptor_sha256")
	require(all(first.get(key) == second.get(key) for key in keys),
		"Independent target observations differ")
	require(isinstance(first.get("runtime_parts"), dict) and
		all(isinstance(first.get(k), str) and DIGEST.fullmatch(first[k])
			for k in ("runtime_sha256", "maintenance_compatibility_sha256")),
		"Target runtime evidence is incomplete")
	require(first.get("hook_fingerprint_profile") == "wikidebates-graph-hook-descriptions-v2" and
		first.get("unavailable_hook_descriptions") == 0, "Deterministic hook profile unavailable")
	return {key: first.get(key) for key in keys}


def read_event(path, kind):
	info = path.lstat()
	require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1 and
		stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= 4 * 1024 * 1024,
		"Invalid private event file")
	rows = D["structured_events"](path.read_bytes(), kind)
	require(len(rows) == 1, "Missing or ambiguous " + kind + " event")
	return rows[0]


def check_installation(launcher, review, path, event):
	require(event.get("ready") is True and event.get("database_sha256") == review["database_sha256"],
		"Selected database or readiness differs")
	require(launcher["reviewed_installation_matches"](review, event),
		"Schema/capture/checkpoint metadata differs")
	require(launcher["shared_review_matches"](path, review, event), "Shared descriptor differs")


def renewal_sample(folder, load, reviews, paths, launcher, since):
	"""Return a successful ordinary bilingual pass, not a handoff or revocation."""
	if not STAMP.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():
		return None
	stamp = datetime.datetime.strptime(folder.name[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
	if stamp <= since:
		return None
	summary_path = folder / "summary.json"
	if not summary_path.is_file():
		return None
	summary = T["private_read"](summary_path, load)
	if summary.get("mode") != "maintain-reviewed" or summary.get("status") != "complete" or any(
		key.startswith("handoff") for key in summary):
		return None
	wikis = summary.get("wikis", {})
	if set(wikis) != set(LANGUAGES):
		return None
	expiry = {}
	for lang in LANGUAGES:
		if wikis[lang].get("reviewed_maintenance_checkpoint_status") != "checkpoint-written":
			return None
		preflight = read_event(folder / (lang + "-preflight.jsonl"), "preflight")
		if preflight.get("ready") is not True or preflight.get("database_sha256") != reviews[lang]["database_sha256"] or \
			not launcher["reviewed_runtime_matches"](reviews[lang], preflight) or \
			not launcher["shared_review_matches"](paths[lang], reviews[lang], preflight):
			return None
		event = read_event(folder / (lang + "-maintain-reviewed.jsonl"), "maintained")
		seal = event.get("reviewed_maintenance_checkpoint", {})
		until = seal.get("potential_valid_until")
		if event.get("revocation_only") is True or event.get("status") not in ("idle", "processed") or \
			event.get("pending_count_after_observed") != 0 or seal.get("status") != "checkpoint-written" or \
			seal.get("checkpoint_written") is not True or type(until) is not int or until <= stamp:
			return None
		expiry[lang] = until
	return {"run": folder.name, "started": stamp, "expiry": expiry}


def successive_samples(samples, now):
	# A fresh lease plus two earlier distinct ordinary passes. Historical
	# successes and repeated receipts for one invocation do not qualify.
	samples = sorted(samples, key=lambda row: row["started"])
	for i in range(len(samples) - 2):
		group = samples[i:i + 3]
		if all(40 <= b["started"] - a["started"] <= 150 and
			all(b["expiry"][lang] > a["expiry"][lang] for lang in LANGUAGES)
			for a, b in zip(group, group[1:])) and \
			all(group[-1]["expiry"][lang] > now for lang in LANGUAGES):
			return group
	return None


def cron_runner(crontab, state):
	"""Match one installed minute entry in the private campaign directory."""
	matches = []
	for line in crontab.decode("utf-8").splitlines():
		# Do not print crontab or commands, which may contain private data.
		fields = line.strip().split(maxsplit=5)
		if len(fields) != 6 or fields[:5] != ["*"] * 5:
			continue
		command = fields[5]
		try:
			argv = shlex.split(command)
		except ValueError:
			continue
		if len(argv) == 2 and argv[0] == "/bin/sh":
			path = Path(argv[1])
			if path.parent == state and path.name.endswith(".sh"):
				info = path.lstat()
				require(path.resolve() == path and stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and
					info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= 32768,
					"Invalid private cron runner")
				content = path.read_bytes()
				if b"runArgumentGraphCampaign.py" in content and b"maintain-reviewed" in content:
					matches.append((path, hashlib.sha256(content).hexdigest()))
	require(len(matches) == 1, "Expected exactly one private reviewed minute runner")
	return matches[0]


def main():
	os.umask(0o077)
	parser = argparse.ArgumentParser(description=__doc__)
	mode = parser.add_mutually_exclusive_group(required=True)
	mode.add_argument("--target", help="Exact merged Farm commit already fetched locally")
	mode.add_argument("--verify-cron", action="store_true", help="Passively observe three new ordinary renewal reports")
	parser.add_argument("--wait", type=int, default=240, help="Cron evidence wait bound (120-300 seconds)")
	parser.add_argument("--directory", type=Path, default=Path.home() / "wd-graph-experiment-7e7eba0/state")
	parser.add_argument("--review-directory", type=Path, default=Path.home() / "files/wikidebates-graph-reviews")
	args = parser.parse_args()
	mw = D["PRODUCTION"].resolve(strict=True)
	core = mw / D["CORE"]
	launcher = runpy.run_path(str(core / "maintenance/runArgumentGraphCampaign.py"))
	private, load, save = launcher["private_dir"], launcher["load"], launcher["save"]
	state = private(args.directory)
	active = private(args.review_directory)
	paths = {lang: active / (lang + "-review.json") for lang in LANGUAGES}
	plan = load(state / "campaign.json")
	require(plan["binding"]["mediawiki"] == str(mw), "Original campaign checkout differs")
	reviews = {lang: T["private_read"](paths[lang], load, 16384) for lang in LANGUAGES}
	for lang in LANGUAGES:
		launcher["validate_review"](reviews[lang], lang, state, plan)

	def git(root, *arguments, fds=()):
		return subprocess.check_output(["git", "-C", str(root), *arguments], pass_fds=fds)

	def installed(fds=()):
		return {key: git(root, "rev-parse", "HEAD", fds=fds).decode().strip()
			for key, root in (("farm", mw), ("core", core))}

	def unchanged(pair, fds=()):
		require(installed(fds) == pair and all(load(paths[lang]) == reviews[lang] for lang in LANGUAGES),
			"Installed release or active reviews changed; repeat the observation")
		require(launcher["pending_handoff"](state) is None and not T["exists"](state / T["HOLD"]) and
			not T["exists"](state / T["PROGRESS"]), "An active deployment transition is pending")

	if args.verify_cron:
		require(120 <= args.wait <= 300, "Cron observation wait must be 120-300 seconds")
		require("WD_FARM_DEPLOY_LOCK_FD" not in os.environ and "WD_FARM_DEPLOY_LOCK_MODE" not in os.environ,
			"Do not hold the deployment lock while observing cron")
		pair = installed()
		unchanged(pair)
		subprocess.run(["bash", str(mw / "maintenance/inspectFarmDeployment.sh")], cwd=mw, check=True)
		runner = cron_runner(subprocess.check_output(["crontab", "-l"]), state)
		since = time.time()
		deadline = time.monotonic() + args.wait
		print("CRON_OBSERVATION=PASSIVE; do not invoke maintenance manually during this check", flush=True)
		while time.monotonic() < deadline:
			unchanged(pair)
			samples = []
			for folder in (state / "maintenance-runs").iterdir():
				try:
					sample = renewal_sample(folder, load, reviews, paths, launcher, since)
					if sample:
						samples.append(sample)
				except (OSError, RuntimeError, ValueError, KeyError):
					continue
			group = successive_samples(samples, time.time())
			if group is not None:
				require(cron_runner(subprocess.check_output(["crontab", "-l"]), state) == runner,
					"Reviewed cron runner changed during observation")
				subprocess.run(["bash", str(mw / "maintenance/inspectFarmDeployment.sh")], cwd=mw, check=True)
				unchanged(pair)
				print(json.dumps({"periodic_renewal_evidence": group, "requires_no_simultaneous_manual_invocations": True}))
				print("CRON=THREE_FRESH_ORDINARY_RENEWALS", flush=True)
				return 0
			time.sleep(min(5, max(0, deadline - time.monotonic())))
		print("CRON=INSUFFICIENT_FRESH_RENEWAL_EVIDENCE", flush=True)
		return 1

	require(isinstance(args.target, str) and SHA.fullmatch(args.target), "Use exact merged Farm SHA")
	wrapper = mw / "maintenance/withFarmDeploymentLock.py"
	lock = runpy.run_path(str(wrapper))
	if "WD_FARM_DEPLOY_LOCK_FD" not in os.environ and "WD_FARM_DEPLOY_LOCK_MODE" not in os.environ:
		os.execv(sys.executable, [sys.executable, str(wrapper), "--wait", "60", "--shared", "--",
			sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
	fd = lock["validate_inherited_lock"](lock["LOCK_DIR"], os.environ.get("WD_FARM_DEPLOY_LOCK_FD"),
		os.environ.get("WD_FARM_DEPLOY_LOCK_MODE"))
	fds = (fd,)
	pair = installed(fds)
	unchanged(pair, fds)
	subprocess.run(["bash", str(mw / "maintenance/inspectFarmDeployment.sh")], cwd=mw, check=True, pass_fds=fds)
	def locked_git(root, *arguments):
		return git(root, *arguments, fds=fds)
	require(D["gitlink"](locked_git, mw, pair["farm"]) == pair["core"], "Installed Core pin differs")
	target = {"farm": args.target, "core": D["gitlink"](locked_git, mw, args.target)}
	for root, old, new in ((mw, pair["farm"], target["farm"]), (core, pair["core"], target["core"])):
		locked_git(root, "merge-base", "--is-ancestor", old, new)
	locked_git(mw, "merge-base", "--is-ancestor", target["farm"], "refs/remotes/origin/main")
	farm_changes = D["changes"](locked_git(mw, "diff", "--raw", "-z", "--no-renames", pair["farm"], target["farm"]))
	core_changes = D["changes"](locked_git(core, "diff", "--raw", "-z", "--no-renames", pair["core"], target["core"]))
	blocked = ["Farm:" + path for path in D["unreviewed"](farm_changes, farm=True)] + \
		["Core:" + path for path in D["incompatible_paths"](core_changes)]
	require(not blocked, "Separate review/dependency procedure needed: " + ", ".join(blocked))
	php = shutil.which("php")
	require(php and subprocess.check_output([php, "-r", "echo PHP_MAJOR_VERSION.'.'.PHP_MINOR_VERSION;"],
		pass_fds=fds) == b"8.4", "PHP 8.4 required")
	logs = Path(tempfile.mkdtemp(prefix="observation-", dir=private(state / "release-observations")))
	print("PRIVATE_LOGS=" + str(logs), flush=True)
	observations = {}

	def observe(root, lang, label):
		settings = plan["binding"]["config"][lang]
		maintenance = root / "maintenance"
		env = os.environ | {"MW_INSTALL_PATH": str(mw), "WD_GRAPH_BASE_SETTINGS": settings["base"],
			"WD_GRAPH_SERVER": settings["server"] or ""}
		command = [php, "-d", "opcache.enable_cli=0", str(maintenance / "RunArgumentGraphCampaign.php"),
			"--conf", str(maintenance / "ArgumentGraphSettings.php"), "--language", lang,
			"--campaign-id", plan["tokens"][lang], "--mode", "preflight", "--observe-review-installation"]
		for option in ("wiki", "server"):
			if settings.get(option):
				command.extend(["--" + option, settings[option]])
		log = logs / (label + "-" + lang + ".log")
		with log.open("xb") as out:
			result = subprocess.run(command, cwd=mw, env=env, stdout=out, stderr=subprocess.STDOUT,
				pass_fds=fds, timeout=90)
		require(result.returncode == 0, label + "/" + lang + " preflight failed; private log retained")
		event = read_event(log, "preflight")
		check_installation(launcher, reviews[lang], paths[lang], event)
		return event

	# A legacy observation can fail solely due to the already confirmed
	# process-local closure IDs. Record the failure, do not approve it or
	# use it as a reason to skip either target installation check.
	before = {}
	for lang in LANGUAGES:
		try:
			before[lang] = observe(core, lang, "installed")
		except (OSError, RuntimeError, subprocess.SubprocessError):
			before[lang] = None
	# The candidate is never installed or loaded by an HTTP worker.
	with tempfile.TemporaryDirectory(prefix="core-", dir=logs) as temporary:
		stage = Path(temporary)
		tree = tree_files(locked_git(core, "ls-tree", "-r", "-z", target["core"]))
		archive = stage / "core.tar"
		with archive.open("xb") as out:
			subprocess.run(["git", "-C", str(core), "archive", "--format=tar", target["core"]],
				stdout=out, check=True, pass_fds=fds)
		root = stage / "checkout"
		root.mkdir(mode=0o700)
		extract_candidate(archive, root, tree)
		for lang in LANGUAGES:
			first = observe(root, lang, "target-first")
			second = observe(root, lang, "target-second")
			observations[lang] = stable_pair(first, second)
			previous = before[lang]
			observations[lang]["installed_review_matches"] = bool(previous and
				launcher["reviewed_runtime_matches"](reviews[lang], previous))
			observations[lang]["changed_parts"] = None if previous is None else [
				key for key, value in observations[lang]["runtime_parts"].items()
				if previous.get("runtime_parts", {}).get(key) != value]
			print("TARGET_" + lang.upper() + "=OBSERVED_STABLE_NOT_APPROVED", flush=True)
	unchanged(pair, fds)
	save(logs / "observations.json", {"version": 1, "from": pair, "to": target,
		"active_review_digests": {lang: T["digest"](reviews[lang]) for lang in LANGUAGES},
		"farm_changed_paths": [row[0] for row in farm_changes], "core_changed_paths": [row[0] for row in core_changes],
		"observations": observations, "contract_certified": False})
	print("RELEASE_OBSERVATION=COMPLETE_NOT_APPROVED", flush=True)
	return 0


if __name__ == "__main__":
	try:
		sys.exit(main())
	except (RuntimeError, ValueError, OSError, KeyError, subprocess.SubprocessError, tarfile.TarError) as error:
		print("STOP: " + (type(error).__name__ if isinstance(error, subprocess.SubprocessError) else str(error)),
			file=sys.stderr, flush=True)
		sys.exit(1)
