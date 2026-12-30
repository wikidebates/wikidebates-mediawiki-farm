#!/usr/bin/env python3
"""Deploy a compatible static release or an independently approved Core transition.

The native launcher remains the sole SQL maintenance authority. This command
does not synthesize reviews, approve runtime observations, or edit configuration.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser

PRODUCTION = Path("/home/users/webmaster/www/farm.wikidebates.org/w")
CORE = "extensions/Wikidebates"
LANGUAGES = ("fr", "en")
SCRIPT = "maintenance/deployCompatibleGraphRelease.py"
TEST = "tests/ci/testDeployCompatibleGraphRelease.py"
TRANSITION = "maintenance/GraphReleaseTransition.py"
TRANSITION_TEST = "tests/ci/testGraphReleaseTransition.py"
MAINTENANCE_OPTIONS = ["--repair-rounds", "12", "--renew-limit", "50", "--renew-before", "604800"]


def require(condition, message):
	if not condition:
		raise RuntimeError(message)


def changes(raw):
	"""Parse NUL-delimited raw Git changes, including their modes."""
	if not raw:
		return []
	fields = raw.split(b"\0")
	require(fields.pop() == b"" and len(fields) % 2 == 0, "Invalid Git diff")
	result = []
	for meta, path in zip(fields[::2], fields[1::2]):
		parts = meta.decode("ascii").split()
		require(len(parts) == 5 and parts[0].startswith(":") and parts[4] in ("A", "D", "M", "T"),
			"Unsupported Git change")
		name = os.fsdecode(path)
		require(name and not name.startswith("/") and all(part not in ("", ".", "..") for part in name.split("/")),
			"Invalid Git path")
		result.append((name, parts[0][1:], parts[1]))
	return result


# Exact neutral scope reviewed for the dispatcher-only release in #710.
# CI/test paths are not server entry points. The executable dispatcher itself
# is admitted ONLY as the already-reviewed regular-file addition, not as an
# arbitrary future modification (or deletion) of that entry point.
DISPATCHER = "maintenance/runCacheMaintenance.py"
DISPATCHER_BLOB = "b8b4e128e318c70d56dd9d3f8a1b1e7aee93b9d9"
DISPATCHER_STATIC_AUX = frozenset((
	".github/workflows/farm-cross-extension-checks.yml",
	".github/workflows/pinned-dependencies-audit.yml",
	".github/workflows/reviewed-graph-html-http.yml",
	"tests/ci/testRunCacheMaintenance.py",
	"tests/ci/testCacheDispatcherIntegration.py",
))
DISPATCHER_STATIC_SCOPE = DISPATCHER_STATIC_AUX | {
	".github/workflows/main-required-baseline.yml",
	"docs/cache-maintenance-dispatcher.md",
	DISPATCHER,
}
NEUTRAL_RUNTIME_PARTS = frozenset((
	"settings_sha256", "components_sha256", "hook_descriptions_sha256",
	"wikidebates_source_sha256", "versions_sha256", "native_config_sha256",
))


def dispatcher_neutral_delta(raw):
	"""Path/blob eligibility only, never permission to apply a release.

	Require a full immutable Git diff. No mixed PHP, gitlink, coordinator,
	manifest, vendor or other changes are admitted by this additional scope.
	An abbreviated hash or unexpected mode/status cannot establish it.
	"""
	if not raw:
		return False
	entries = changes(raw)
	names = {name for name, _, _ in entries}
	if len(names) != len(entries) or not names <= DISPATCHER_STATIC_SCOPE or not (
			names & (DISPATCHER_STATIC_AUX | {DISPATCHER})):
		return False
	for meta, path in zip(raw.split(b"\0")[::2], raw.split(b"\0")[1::2]):
		old_mode, new_mode, old_blob, new_blob, status = meta.decode("ascii").split()
		old_mode = old_mode[1:]
		name = os.fsdecode(path)
		if not all(re.fullmatch(r"[0-9a-f]{40}", oid) for oid in (old_blob, new_blob)):
			return False
		if new_mode != "100644" or new_blob == "0" * 40:
			return False
		if status == "A":
			if old_mode != "000000" or old_blob != "0" * 40:
				return False
		elif status == "M":
			if old_mode != "100644" or old_blob in ("0" * 40, new_blob):
				return False
		else:
			return False
		if name == DISPATCHER and (status != "A" or new_blob != DISPATCHER_BLOB):
			return False
	return True


NEUTRAL_CONFIGS = ("LocalSettings.php", "LocalSettingsHooks.php") + tuple(
	"LocalSettings_" + lang + ".php" for lang in ("fr", "en", "de", "es", "it", "pt"))
NEUTRAL_OBSERVATION_KEYS = (
	"database_sha256", "runtime_sha256", "maintenance_compatibility_sha256",
	"runtime_parts", "hook_fingerprint_profile", "unavailable_hook_descriptions",
	"configured_review_source_sha256", "configured_review_descriptor_sha256",
)


def neutral_digest(value):
	return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def neutral_runtime_witness(review, observation):
	"""Require the exact approved runtime and configured review identity."""
	if not isinstance(review, dict) or not isinstance(observation, dict):
		return None
	parts = observation.get("runtime_parts")
	runtime = observation.get("runtime_sha256")
	compatibility = observation.get("maintenance_compatibility_sha256")
	if (not isinstance(parts, dict) or set(parts) != NEUTRAL_RUNTIME_PARTS or
			not all(neutral_digest(observation.get(key)) for key in
				("database_sha256", "runtime_sha256", "maintenance_compatibility_sha256",
					"configured_review_source_sha256", "configured_review_descriptor_sha256")) or
			not all(neutral_digest(value) for value in parts.values()) or
			observation.get("database_sha256") != review.get("database_sha256") or
			runtime != review.get("maintenance_runtime_sha256") or
			compatibility != review.get("maintenance_compatibility_sha256") or
			observation.get("hook_fingerprint_profile") != "wikidebates-graph-hook-descriptions-v2" or
			type(observation.get("unavailable_hook_descriptions")) is not int or
			observation["unavailable_hook_descriptions"] != 0):
		return None
	return {key: observation[key] for key in NEUTRAL_OBSERVATION_KEYS}


def neutral_release_observations(reviews, before, after):
	"""Both independent staged observation pairs must exactly agree."""
	return (all(isinstance(item, dict) for item in (reviews, before, after)) and
		set(reviews) == set(before) == set(after) == set(LANGUAGES) and
		all(before[lang] == after[lang] and
			neutral_runtime_witness(reviews[lang], before[lang]) is not None
			for lang in LANGUAGES))


def neutral_config_hashes(root):
	"""Recheck the same owned regular private configuration files as the updater."""
	result = {}
	for name in NEUTRAL_CONFIGS:
		path = root / name
		info = path.lstat()
		require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1,
			"Unexpected neutral release configuration file: " + name)
		result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
	return result


def neutral_record_witnesses(record, approval, old_ref, target, reviews, configuration, digest):
	"""Validate durable evidence before use, including a resumed checkout."""
	require(isinstance(record, dict) and set(record) ==
		{"version", "from", "to", "before", "target", "configuration", "reviews"} and
		type(record["version"]) is int and record["version"] == 1 and
		neutral_digest(approval) and digest(record) == approval,
		"Invalid neutral release evidence")
	require(record["from"] == old_ref and record["to"] == target,
		"Neutral release endpoints differ")
	require(isinstance(configuration, dict) and set(configuration) == set(NEUTRAL_CONFIGS) and
		all(neutral_digest(value) for value in configuration.values()) and
		record["configuration"] == configuration, "Neutral release configuration differs")
	require(isinstance(reviews, dict) and set(reviews) == set(LANGUAGES) and
		record["reviews"] == {lang: digest(reviews[lang]) for lang in LANGUAGES},
		"Neutral release reviews differ")
	require(neutral_release_observations(reviews, record["before"], record["target"]),
		"Neutral release runtime evidence differs")
	return {lang: neutral_runtime_witness(reviews[lang], record["before"][lang]) for lang in LANGUAGES}



# Narrow repair of the already deployed touch-capture upgrade. Keep the
# normal static release protocol, including the exact staged live/runtime
# comparison, private pending record, checkout and HTTP/certificate gates.
# This is not a general launcher or PHP admission.
CAPTURE_LAUNCHER = "maintenance/runArgumentGraphCampaign.py"
CAPTURE_LAUNCHER_OLD = "9f3c3e09a9020ba3604889339585b9ac84625998"
CAPTURE_LAUNCHER_NEW = "21ae9da94634afd3aea322786ebc801029144e34"
CAPTURE_TESTS = frozenset(("tests/argumentGraphLauncher.py", "tests/argumentGraphQuarantineCli.php",
	"tests/argumentGraphQuarantineCliSettings.php", "tests/argumentGraphQuarantineLauncher.py"))
CAPTURE_FARM_AUX = frozenset(("maintenance/updateWikidebates.py", SCRIPT, "tests/ci/testUpdateWikidebates.py",
	TEST))
# #1098 was independently merged after #1100. Its optional anonymous
# warning hook is the sole already-merged application change in this range.
FORM_WARNING = "extensions/PageFormsWikidebates/includes/PF_FormPrinter.php"
FORM_WARNING_OLD = "7b60c47bc34110059a0cfe4ef3c752c0db588923"
FORM_WARNING_NEW = "ef33b30bde88476fd07d03426deb5fd39f4cd896"


def exact_modified_blob(raw, path, old, new):
	expected = (":100644 100644 " + old + " " + new + " M\0" + path + "\0").encode()
	fields = raw.split(b"\0")
	return any(fields[i] + b"\0" + fields[i + 1] + b"\0" == expected
		for i in range(0, len(fields) - 1, 2))


def capture_repair_release(farm_raw, core_raw):
	"""Only the exact shared guard repair, its tests and delivery adapter."""
	farm, core = changes(farm_raw), changes(core_raw)
	if not exact_modified_blob(core_raw, CAPTURE_LAUNCHER, CAPTURE_LAUNCHER_OLD, CAPTURE_LAUNCHER_NEW):
		return False
	if any(path != CAPTURE_LAUNCHER and (path not in CAPTURE_TESTS or old != new or new != "100644")
		for path, old, new in core):
		return False
	if not (CORE, "160000", "160000") in farm:
		return False
	for path, old, new in farm:
		if path == CORE and old == new == "160000":
			continue
		if path == FORM_WARNING and exact_modified_blob(farm_raw, path, FORM_WARNING_OLD, FORM_WARNING_NEW):
			continue
		if path not in CAPTURE_FARM_AUX or old != new or new != "100644":
			return False
	return True


def capture_repair_validator(git, core, target):
	"""Read the exact reviewed candidate guard, never run its CLI off-checkout."""
	raw = git(core, "show", target + ":" + CAPTURE_LAUNCHER)
	require(hashlib.sha1(("blob %d\0" % len(raw)).encode() + raw).hexdigest() == CAPTURE_LAUNCHER_NEW,
		"Capture repair validator differs from the reviewed Git blob")
	with tempfile.TemporaryDirectory(prefix="wd-capture-proof-") as directory:
		path = Path(directory) / "runArgumentGraphCampaign.py"
		path.write_bytes(raw)
		# run_path imports definitions only: __name__ is not __main__.
		return runpy.run_path(str(path))["reviewed_installation_matches"]


def unreviewed(entries, *, farm, raw=None):
	"""Only ordinary tracked files in a narrow non-server scope are eligible.

	Do not infer compatibility from a commit message, extension name, or CI.
	All PHP, manifests, vendor, other gitlinks and unknown modes remain bound.
	"""
	if farm and raw is not None:
		require(changes(raw) == entries, "Raw Farm diff differs from classified entries")
		if dispatcher_neutral_delta(raw):
			return []
	rejected = []
	for path, old_mode, new_mode in entries:
		if farm and path == CORE and old_mode == new_mode == "160000":
			continue
		if not {old_mode, new_mode} <= {"000000", "100644", "100755"}:
			rejected.append(path)
			continue
		allowed = path.startswith("docs/") and path.endswith(".md")
		if farm:
			allowed |= path in (SCRIPT, TEST, TRANSITION, TRANSITION_TEST,
				"maintenance/inspectGraphRelease.py", "maintenance/InspectRetiredSmwResidues.php",
				"tests/ci/testInspectGraphRelease.py",
				"maintenance/updateWikidebates.py", "maintenance/ObserveFarmRelease.php",
				"tests/ci/testUpdateWikidebates.py",
				# Explicitly reviewed CLI-only retired-cache storage scope.
				"maintenance/WikidebatesSmwStorage.php", "maintenance/RetireSmwTables.php",
				"maintenance/retireSmwTables.py", "tests/ci/testSmwStorageRetirement.php",
				".github/workflows/main-required-baseline.yml",
				# CLI-only Minerva prewarm uses Core's existing reviewed admission;
				# never exempt the extension's registered HTTP classes or manifest.
				"extensions/MinervaFileCache/maintenance/prewarm.php",
				"extensions/MinervaFileCache/tests/prewarm-command-unit.php",
				"extensions/MinervaFileCache/README.md")
		else:
			allowed |= path.startswith("tests/")
			allowed |= path.startswith("modules/") and path.endswith((".js", ".css", ".less")) and \
				{old_mode, new_mode} <= {"000000", "100644"}
		if not allowed:
			rejected.append(path)
	return rejected


# Core #453: only the three immutable, new observation-only table definitions.
# This is checkout eligibility, not permission to run DDL or approve a review.
OBSERVATION_SCHEMA_BLOBS = {
	"sql/mysql/argument-graph-dependency-observation-build-v1.sql": "021ade4ac1632374b5796d462821ec192afd2b7e",
	"sql/mysql/argument-graph-dependency-observation-generation-v1.sql": "ec1863d62e1714a6ebb48ac857aeb47c5323a30d",
	"sql/mysql/argument-graph-dependency-observation-index-v1.sql": "2e0297c16c20cbd733eb817f555bd62f1d16e3c9",
}


def observation_schema_additions(entries, raw):
	if raw is None:
		return set()
	require(changes(raw) == entries, "Raw Core diff differs from classified entries")
	allowed = set(OBSERVATION_SCHEMA_BLOBS)
	paths = [path for path, _, _ in entries if path.startswith("sql/")]
	if len(paths) != len(allowed) or set(paths) != allowed:
		return set()
	for meta, name in zip(raw.split(b"\0")[::2], raw.split(b"\0")[1::2]):
		path = os.fsdecode(name)
		if path in allowed:
			expected = (":000000 100644 " + "0" * 40 + " " +
				OBSERVATION_SCHEMA_BLOBS[path] + " A").encode("ascii")
			if meta != expected:
				return set()
	return allowed


def incompatible_paths(entries, *, raw=None):
	# A reviewed Core release can change ordinary code and manifests, but
	# not other dependency pins, symlinks, gitmodules or checkout machinery.
	allowed = observation_schema_additions(entries, raw)
	return [path for path, old_mode, new_mode in entries
		if not {old_mode, new_mode} <= {"000000", "100644", "100755"}
		or path in (".gitmodules", "composer.json", "composer.lock")
		or path.startswith("vendor/") or (path.startswith("sql/") and path not in allowed)]


def require_no_collisions(root, entries):
	# A Git checkout can overwrite ignored files. Refuse even ignored files
	# at newly tracked paths, and symlink ancestors of any changed path.
	for name, old_mode, new_mode in entries:
		path = root / name
		if old_mode == "000000" and new_mode != "000000":
			require(not os.path.lexists(path), "Local file collision: " + name)
		for parent in path.parents:
			if parent == root:
				break
			require(not parent.is_symlink(), "Symlink ancestor of changed path: " + name)


def gitlink(git, root, ref):
	line = git(root, "ls-tree", ref, "--", CORE).decode("ascii").strip()
	match = re.fullmatch(r"160000 commit ([0-9a-f]{40})\textensions/Wikidebates", line)
	require(match is not None, "Missing exact Core gitlink")
	return match[1]


def structured_events(raw, kind):
	result = []
	for line in raw.splitlines():
		try:
			value = json.loads(line)
		except (ValueError, UnicodeError):
			continue
		if isinstance(value, dict) and value.get("event") == kind:
			result.append(value)
	return result


class Panel(HTMLParser):
	def __init__(self):
		super().__init__(convert_charrefs=True)
		self.classes = set()

	def handle_starttag(self, tag, attrs):
		for key, value in attrs:
			if key == "class" and value:
				self.classes.update(value.split())


def panel_available(value, markers):
	if not isinstance(value, dict) or "error" in value or not isinstance(value.get("parse"), dict):
		return False
	html = value["parse"].get("text")
	if not isinstance(html, str):
		return False
	panel = Panel()
	panel.feed(html)
	return "error" not in panel.classes and bool(panel.classes.intersection(markers))


def published(raw, now):
	rows = structured_events(raw, "maintained")
	return len(rows) == 2 and all(
		row.get("status") in ("idle", "processed") and row.get("pending_count_after_observed") == 0 and
		isinstance(row.get("reviewed_maintenance_checkpoint"), dict) and
		row["reviewed_maintenance_checkpoint"].get("status") == "checkpoint-written" and
		row["reviewed_maintenance_checkpoint"].get("checkpoint_written") is True and
		type(row["reviewed_maintenance_checkpoint"].get("potential_valid_until")) is int and
		row["reviewed_maintenance_checkpoint"]["potential_valid_until"] > now
		for row in rows)


def revoked(raw):
	rows = structured_events(raw, "maintained")
	return len(rows) == 2 and all(row.get("revocation_only") is True
		and row.get("checkpoint_written") is False
		and isinstance(row.get("reviewed_maintenance_checkpoint"), dict)
		and row["reviewed_maintenance_checkpoint"].get("status") in ("absent", "revoked") for row in rows)


def preflight_evidence(launcher, review, current, path, event, *, revocation_only=False):
	require(event.get("ready") is True and event.get("database_sha256") == review["database_sha256"],
		"Database or readiness differs")
	require(launcher["reviewed_installation_matches"](review, event) and
		launcher["shared_review_matches"](path, current, event), "Installation or shared review differs")
	matches = launcher["reviewed_runtime_matches"](review, event)
	require(matches or revocation_only, "Independently reviewed runtime differs")
	return "OK" if matches else "REVOCATION_ONLY_RUNTIME_MISMATCH"


def static_checkout_endpoints(actual, before, target):
	"""Only the recorded predecessor, exact target, or Farm-first split."""
	split = {"farm": target["farm"], "core": before["core"]}
	require(actual in (before, target, split), "Checkout differs from recorded static release")
	return actual == split and split != before and split != target


def main():
	os.umask(0o077)
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--target", required=True, help="Exact reviewed Farm SHA or local origin/main ref (no fetch)")
	parser.add_argument("--directory", type=Path, default=Path.home() / "wd-graph-experiment-7e7eba0/state")
	parser.add_argument("--review-directory", type=Path, default=Path.home() / "files/wikidebates-graph-reviews")
	parser.add_argument("--static-from", help="Exact recorded predecessor for a resumable static release")
	parser.add_argument("--review-plan", type=Path,
		help="Private independently approved release manifest, with fr-review.json and en-review.json beside it")
	parser.add_argument("--apply-reviewed-compatible-release", action="store_true",
		help="Apply a static release with unchanged review, or the explicit --review-plan")
	args = parser.parse_args()
	require(not args.apply_reviewed_compatible_release or re.fullmatch(r"[0-9a-f]{40}", args.target),
		"Apply requires the exact reviewed Farm SHA, not a moving ref")
	require(args.static_from is None or (re.fullmatch(r"[0-9a-f]{40}", args.static_from) and
		args.apply_reviewed_compatible_release and not args.review_plan), "Invalid static predecessor option")
	transition = runpy.run_path(str(Path(__file__).resolve().with_name("GraphReleaseTransition.py")))
	mw = PRODUCTION.resolve(strict=True)
	core = mw / CORE
	wrapper = mw / "maintenance/withFarmDeploymentLock.py"
	helper = runpy.run_path(str(wrapper))
	if "WD_FARM_DEPLOY_LOCK_FD" not in os.environ and "WD_FARM_DEPLOY_LOCK_MODE" not in os.environ:
		os.execv(sys.executable, [sys.executable, str(wrapper), "--wait", "60", "--",
			sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
	require(os.environ.get("WD_FARM_DEPLOY_LOCK_MODE") == "exclusive", "Exclusive Farm lock required")
	fd = helper["validate_inherited_lock"](helper["LOCK_DIR"], os.environ.get("WD_FARM_DEPLOY_LOCK_FD"), "exclusive")
	os.environ["GIT_OPTIONAL_LOCKS"] = "0"

	def git(root, *arguments):
		return subprocess.check_output(["git", "-C", str(root), *arguments], pass_fds=(fd,))

	def installed():
		return {"farm": git(mw, "rev-parse", "HEAD").decode().strip(),
			"core": git(core, "rev-parse", "HEAD").decode().strip()}

	def clean(allow_split=False):
		for root in (mw, core):
			require(git(root, "rev-parse", "--show-toplevel").decode().strip() == str(root),
				"Unexpected checkout root")
			dirty = git(root, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=untracked")
			require(not dirty or (root == mw and allow_split and dirty == b" M extensions/Wikidebates\n"),
				"Tracked checkout changes: " + str(root))
		# The ordinary inspector checks every pin. In the one recorded split
		# checkout, only the Core pin may differ; all others are checked here.
		if not allow_split:
			subprocess.run(["bash", str(mw / "maintenance/inspectFarmDeployment.sh")], cwd=mw, check=True, pass_fds=(fd,))
		else:
			for entry in git(mw, "ls-files", "--stage", "-z").split(b"\0"):
				if not entry or not entry.startswith(b"160000 "):
					continue
				meta, name = entry.split(b"\t", 1)
				_, pin, stage = meta.split()
				require(stage == b"0", "Unmerged gitlink")
				name = os.fsdecode(name)
				if name == CORE:
					continue
				directory = mw / name
				if name == "extensions/CrawlerProtection/build" and not (directory / ".git").exists():
					continue
				require(git(directory, "rev-parse", "--show-toplevel").decode().strip() == str(directory)
					and git(directory, "rev-parse", "HEAD").strip() == pin, "Other component differs: " + name)

	require(git(mw, "symbolic-ref", "--short", "HEAD").strip() == b"main", "Farm must be on main")
	actual = installed()
	require(args.target == "origin/main" or re.fullmatch(r"[0-9a-f]{40}", args.target),
		"Use an exact reviewed SHA or local origin/main")
	target = git(mw, "rev-parse", "--verify", args.target + "^{commit}").decode().strip()
	core_target = gitlink(git, mw, target)
	maintenance = core / "maintenance"
	launcher_path = maintenance / "runArgumentGraphCampaign.py"
	launcher = runpy.run_path(str(launcher_path))
	private, load, save = launcher["private_dir"], launcher["load"], launcher["save"]
	state = private(args.directory)
	active = private(args.review_directory)
	manifest = progress = None
	finished = bootstrap = False
	if args.review_plan:
		approval_path = args.review_plan.expanduser().absolute()
		manifest = transition["validate_manifest"](transition["private_read"](approval_path, load))
		require(not transition["retains_review"](manifest), "Retained review requires the staged updater")
		bootstrap = transition["revocation_only_predecessor"](manifest)
		progress = transition["load_progress"](state, manifest, load)
		if progress is None and actual == manifest["to"]:
			progress = transition["load_completed"](state, manifest, load)
			require(progress is not None and not transition["exists"](state / transition["HOLD"]),
				"Target installed without an accepted release receipt")
			finished = True
		transition["check_checkout"](manifest, progress, actual)
		require(args.target == manifest["to"]["farm"], "Target differs from independent approval")
		farm_before, core_before = manifest["from"]["farm"], manifest["from"]["core"]
		require(launcher.get("DEPLOYMENT_HOLD_FILE") == transition["HOLD"] and
			callable(launcher.get("deployment_hold_allows")), "Install the reviewed Core deployment hold protocol first")
	else:
		require(not transition["exists"](state / transition["PROGRESS"]) and
			not transition["exists"](state / transition["HOLD"]), "Resume the pending reviewed release instead")
		farm_before = args.static_from or actual["farm"]
		core_before = gitlink(git, mw, farm_before) if args.static_from else actual["core"]
		if args.static_from:
			static_checkout_endpoints(actual, {"farm": farm_before, "core": core_before},
				{"farm": target, "core": core_target})
	clean(allow_split=actual["farm"] != farm_before and actual["core"] != gitlink(git, mw, actual["farm"]))
	require(gitlink(git, mw, farm_before) == core_before, "Predecessor Core gitlink differs")
	print("FARM=" + farm_before + " -> " + target, flush=True)
	print("CORE=" + core_before + " -> " + core_target, flush=True)
	if manifest:
		require(manifest["to"] == {"farm": target, "core": core_target}, "Approved target gitlink differs")
		# An interruption must remain resumable by the same hold-aware native
		# launcher on either side. A launcher upgrade is a separate release.
		p = "maintenance/runArgumentGraphCampaign.py"
		require(git(core, "rev-parse", core_before + ":" + p) == git(core, "rev-parse", core_target + ":" + p),
			"Deploy changes to the native launcher separately")
	for root, old, new in ((mw, farm_before, target), (core, core_before, core_target)):
		git(root, "merge-base", "--is-ancestor", old, new)
	git(mw, "merge-base", "--is-ancestor", target, "refs/remotes/origin/main")
	farm_raw = git(mw, "diff", "--raw", "--no-abbrev", "-z", "--no-renames", farm_before, target, "--")
	farm_changes = changes(farm_raw)
	core_raw = git(core, "diff", "--raw", "--no-abbrev", "-z", "--no-renames", core_before, core_target, "--")
	core_changes = changes(core_raw)
	capture_repair = manifest is None and capture_repair_release(farm_raw, core_raw)
	strict_neutral = manifest is None and (dispatcher_neutral_delta(farm_raw) or capture_repair)
	if strict_neutral:
		require(capture_repair or core_before == core_target, "Neutral dispatcher scope requires unchanged Core")
		require(args.apply_reviewed_compatible_release and args.static_from is not None,
			"Neutral dispatcher scope must use the staged updater route")
	blocked = ["Farm:" + path for path in unreviewed(farm_changes, farm=True, raw=farm_raw)] + \
		["Core:" + path for path in (incompatible_paths(core_changes, raw=core_raw) if manifest else unreviewed(core_changes, farm=False))]
	if capture_repair:
		# The exact immutable diff was admitted above. Only the existing
		# frozen, staged route may apply it. The SQL writer still runs the
		# installed launcher after checkout.
		launcher["reviewed_installation_matches"] = capture_repair_validator(git, core, core_target)
	if blocked and not capture_repair:
		print(json.dumps({"new_review_required": blocked}, ensure_ascii=True), flush=True)
		raise RuntimeError("Independent graph review required before checkout; no files or seals changed")
	if actual["farm"] != target:
		require_no_collisions(mw, farm_changes)
	if actual["core"] != core_target:
		require_no_collisions(core, core_changes)
	if not manifest:
		require(launcher["pending_handoff"](state) is None, "Finish the existing reviewed handoff first")
	plan = load(state / "campaign.json")
	require(plan["binding"]["mediawiki"] == str(mw), "Original campaign checkout differs")
	paths = {language: active / (language + "-review.json") for language in LANGUAGES}
	reviews = {language: transition["private_read"](paths[language], load, 16384) for language in LANGUAGES}
	targets, target_paths = {}, {}
	if manifest:
		transition["validate_active"](manifest, reviews, progress)
		for lang in LANGUAGES:
			target_paths[lang] = approval_path.parent / (lang + "-review.json")
			require(target_paths[lang] != paths[lang], "Target review must be separately staged")
			targets[lang] = transition["private_read"](target_paths[lang], load, 16384)
			launcher["validate_review"](targets[lang], lang, state, plan)
			require("web_deployment_sha256" in targets[lang] and
				transition["digest"](targets[lang]) == manifest["next"][lang], "Target approval differs: " + lang)
			if reviews[lang] != targets[lang]:
				launcher["validate_handoff_pair"](reviews[lang], targets[lang], lang)
		intent = launcher["pending_handoff"](state)
		require(not finished or intent is None, "Unrelated pending handoff")
		transition["validate_native_progress"](manifest, progress, reviews, intent, paths, targets)
	php, curl = shutil.which("php"), shutil.which("curl")
	require(php and curl, "PHP and curl are required")
	require(subprocess.check_output([php, "-r", "echo PHP_MAJOR_VERSION.'.'.PHP_MINOR_VERSION;"],
		pass_fds=(fd,)) == b"8.4", "PHP 8.4 required")
	logs = Path(tempfile.mkdtemp(prefix="compatible-deploy-", dir=private(state / "deployment-runs")))
	print("PRIVATE_LOGS=" + str(logs), flush=True)
	base = [sys.executable, str(launcher_path), "--mediawiki", str(mw), "--directory", str(state),
		"--php", php, "--mode", "maintain-reviewed"]
	selectors = {}
	for language in LANGUAGES:
		review = reviews[language]
		launcher["validate_review"](review, language, state, plan)
		require("web_deployment_sha256" in review, "Existing reader review required")
		settings = plan["binding"]["config"][language]
		base.extend(["--" + language + "-config", settings["base"], "--" + language + "-review", str(paths[language])])
		selectors[language] = []
		for option in ("wiki", "server"):
			if settings.get(option):
				base.extend(["--" + language + "-" + option, settings[option]])
				selectors[language].extend(["--" + option, settings[option]])

	def run(label, command, env=None, timeout=None):
		with (logs / (label + ".log")).open("xb") as out:
			result = subprocess.run(command, cwd=mw, env=env, stdout=out,
				stderr=subprocess.STDOUT, pass_fds=(fd,), timeout=timeout)
		require(result.returncode == 0, label + " failed; inspect private log")
		return (logs / (label + ".log")).read_bytes()

	def active_reviews():
		return {language: load(paths[language]) for language in LANGUAGES}

	neutral_expected = None
	neutral_configuration = None

	def observe(phase, expected_runtime, *, allow_old=False, revocation_only=False):
		# The exception is usable solely for the exact predecessor of an
		# explicitly approved v2 bootstrap. Never relax target admission.
		if revocation_only:
			require(bootstrap and installed() == manifest["from"] and not allow_old and
				{lang: transition["digest"](expected_runtime[lang]) for lang in LANGUAGES} == manifest["old"],
				"Revocation-only observation outside approved predecessor")
		current = active_reviews()
		if manifest:
			for lang in LANGUAGES:
				require(transition["digest"](current[lang]) in (manifest["old"][lang], manifest["next"][lang]),
					"Unrelated active review: " + lang)
		else:
			require(launcher["pending_handoff"](state) is None, "Unexpected pending review handoff")
		witnesses = {}
		for language in LANGUAGES:
			review = expected_runtime[language]
			if not allow_old:
				require(current[language] == review, "Active review changed: " + language)
			settings = plan["binding"]["config"][language]
			env = os.environ | {"MW_INSTALL_PATH": str(mw), "WD_GRAPH_BASE_SETTINGS": settings["base"],
				"WD_GRAPH_SERVER": settings["server"] or ""}
			php_command = [php, "-d", "opcache.enable_cli=0"] if strict_neutral else [php]
			raw = run(phase + "-" + language, php_command + [str(maintenance / "RunArgumentGraphCampaign.php"),
				"--conf", str(maintenance / "ArgumentGraphSettings.php"), "--language", language,
				"--campaign-id", plan["tokens"][language], "--mode", "preflight",
				"--observe-review-installation", *selectors[language]], env, 180)
			rows = structured_events(raw, "preflight")
			require(len(rows) == 1, "Missing initialized preflight: " + language)
			event = rows[0]
			try:
				status = preflight_evidence(launcher, review, current[language], paths[language], event,
					revocation_only=revocation_only)
			except RuntimeError as error:
				raise RuntimeError(str(error) + ": " + language) from error
			if strict_neutral:
				witness = neutral_runtime_witness(review, event)
				require(neutral_expected is not None and witness is not None and
					witness == neutral_expected[language], "Exact neutral runtime differs: " + language)
				witnesses[language] = witness
			print(phase.upper() + "_" + language.upper() + "=" + status, flush=True)
		return witnesses

	def api(language, label, params):
		command = [curl, "-fsS", "--max-time", "25", "--proto", "=https", "--header", "Cache-Control: no-cache",
			"https://" + language + ".wikidebates.org/w/api.php"]
		for key, value in {"format": "json", "formatversion": "2", **params}.items():
			command.extend(["--data-urlencode", key + "=" + str(value)])
		return json.loads(run(label + "-" + language, command, timeout=30))

	def canaries(prefix):
		pages = {"fr": "L'espéranto doit-il devenir la langue universelle ?"}
		members = api("en", prefix + "-sample", {"action": "query", "list": "categorymembers",
			"cmtitle": "Category:Debates", "cmnamespace": "0", "cmtype": "page", "cmlimit": 10})
		pages["en"] = next((p["title"] for p in members.get("query", {}).get("categorymembers", [])
			if p.get("ns") == 0 and isinstance(p.get("title"), str) and not re.search(r"[|{}<>\r\n]", p["title"])), "")
		require(pages["en"], "No English public debate sample")
		failures = []
		for language, page in pages.items():
			checks = [("recent", "{{#recentdebatechanges:page=" + page + "|limit=100}}", {"onglet-externe", "aucun-contenu"})]
			checks += [(mode, "{{#recentdebates:" + mode + "|limit=5|publish=no}}",
				{"wk-recent-debates-list", "aucun-contenu"}) for mode in ("modified", "active")]
			for label, text, markers in checks:
				try:
					value = api(language, prefix + "-" + label, {"action": "parse", "contentmodel": "wikitext", "text": text,
						"prop": "text", "usearticle": 1, "redirects": 1, "useskin": "vector", "uselang": language})
					ok = panel_available(value, markers)
				except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
					ok = False
				print("HTTP_" + language.upper() + "_" + label.upper() + ("=OK" if ok else "=FAILED"), flush=True)
				if not ok:
					failures.append(language + "/" + label)
		return failures

	def checkout():
		pair = installed()
		if pair["farm"] != target:
			require(pair["farm"] == farm_before, "Unexpected Farm checkout")
			run("checkout-farm", ["git", "-c", "core.hooksPath=/dev/null", "-c", "submodule.recurse=false", "merge", "--ff-only",
				"--no-overwrite-ignore", target])
		if pair["core"] != core_target:
			require(pair["core"] == core_before, "Unexpected Core checkout")
			run("checkout-core", ["git", "-c", "core.hooksPath=/dev/null", "-c", "submodule.recurse=false",
				"submodule", "update", "--checkout", "--no-fetch", "--", CORE])
		clean()
		require(installed() == {"farm": target, "core": core_target}, "Installed tree differs from plan")

	def positive(label, confirm="maintain-reviewed-graph", extra=(), hold=None, *, expect_seal=True):
		args = base + ["--reviewed-checkpoint-seconds", "300", "--confirm", confirm, *MAINTENANCE_OPTIONS, *extra]
		if hold is not None:
			args.extend(["--deployment-hold-id", hold])
		raw = run(label, args)
		if expect_seal:
			require(published(raw, int(time.time())), "Both certificates must be renewed")

	def revoke(label):
		# No hold override is required for exact-owned revocation.
		raw = run(label, base + ["--reviewed-checkpoint-seconds", "0", "--confirm", "revoke-reviewed-graph"])
		require(revoked(raw), "Both exact-owned certificates must be revoked")
		print("CHECKPOINTS=REVOKED", flush=True)

	def accept(hold=None):
		# A concurrent legitimate save may invalidate a short-lived canary.
		# Retry the same reviewed pass once, never change the approval.
		failures = canaries("open")
		if failures:
			positive("renew-before-http-retry", hold=hold)
			failures = canaries("retry")
		require(not failures, "HTTP acceptance failed: " + ", ".join(failures))

	if manifest:
		if actual == manifest["from"]:
			observe("before", reviews, revocation_only=bootstrap)
		elif actual == manifest["to"]:
			observe("before", targets, allow_old=True)
		print("PLAN=" + ("ALREADY_REVIEWED_RELEASE" if finished else
			("RESUME_REVIEWED_RELEASE" if progress else
				("INDEPENDENTLY_REVIEWED_BOOTSTRAP" if bootstrap else "INDEPENDENTLY_REVIEWED_RELEASE"))), flush=True)
		if not args.apply_reviewed_compatible_release:
			return 0

		def current_intent(required=False):
			intent = launcher["pending_handoff"](state)
			if intent is not None:
				transition["expected_intent"](manifest, intent, paths, targets)
			elif required:
				raise RuntimeError("Missing independently approved native handoff")
			return intent

		def stage(hold):
			require(installed() == manifest["from"], "Cannot stage from changed checkout")
			transition["validate_active"](manifest, active_reviews(), None)
			intent = current_intent()
			if bootstrap:
				# Only revocation is allowed against the obsolete predecessor.
				# The manifest and hold are durable before this stage. Native
				# intent is created by the existing unsealed bootstrap protocol
				# after target checkout and independent runtime verification.
				require(intent is None, "Unexpected native intent before bootstrap checkout")
				return
			positive("stage", "stage-reviewed-graph-handoff", ["--stage-review-handoff",
				"--fr-next-review", str(target_paths["fr"]), "--en-next-review", str(target_paths["en"])],
				hold, expect_seal=False)
			current_intent(required=True)

		def select(hold):
			intent = current_intent(required=not bootstrap)
			observe("target", targets, allow_old=True)
			if bootstrap and intent is None:
				transition["validate_active"](manifest, active_reviews(), None)
				# Core independently requires unsealed installation on both
				# databases before persisting the exact bootstrap intent.
				positive("bootstrap", "bootstrap-reviewed-graph-handoff", ["--bootstrap-review-handoff",
					"--fr-next-review", str(target_paths["fr"]), "--en-next-review", str(target_paths["en"])], hold)
			else:
				positive("select", "select-reviewed-graph-handoff", ["--select-review-handoff", "forward"], hold)
			current_intent(required=True)
			require(active_reviews() == targets, "Selected descriptors differ")

		def accept_target(hold):
			require(installed() == manifest["to"] and active_reviews() == targets, "Selected release differs")
			current_intent()
			positive("renew-target", hold=hold)
			accept(hold)
			if current_intent() is not None:
				positive("complete", "complete-reviewed-graph-handoff", ["--complete-review-handoff"], hold)

		def verify_completed():
			require(installed() == manifest["to"] and active_reviews() == targets and
				current_intent() is None, "Native handoff not completed")
			clean()

		if finished:
			verify_completed()
			accept_target(None)
		else:
			transition["coordinate"](state, manifest, progress, load, save, private,
				{"stage": stage, "revoke": revoke, "checkout": checkout, "select": select,
					"accept": accept_target, "verify_completed": verify_completed})
	else:
		# The stricter dispatcher scope also verifies the exact approved
		# digest after an interrupted checkout, not just compatibility.
		attempted = strict_neutral and actual != {"farm": farm_before, "core": core_before}
		try:
			if strict_neutral:
				# Only the normal frozen updater with its exact private journal
				# can apply this additional scope. A direct static command
				# cannot substitute a path list for staged evidence.
				update_root = Path.home() / "files/wikidebates-updates"
				pointer = transition["private_read"](update_root / "pending.json", load)
				folder_name = farm_before + "-" + target
				require(isinstance(pointer, dict) and set(pointer) ==
					{"kind", "folder", "runner", "from", "target", "neutral"} and
					pointer["kind"] == "static" and pointer["folder"] == folder_name and
					pointer["from"] == farm_before and pointer["target"] == target and
					neutral_digest(pointer["neutral"]), "Invalid neutral release journal")
				folder = update_root / folder_name
				runner = folder / "runner"
				require(Path(__file__).resolve().parent == runner and
					isinstance(pointer["runner"], dict) and
					pointer["runner"].get(Path(__file__).name) ==
						hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
					"Neutral release must use its recorded frozen runner")
				record = transition["private_read"](folder / "neutral-evidence.json", load, 1024 * 1024)
				neutral_configuration = neutral_config_hashes(mw)
				neutral_expected = neutral_record_witnesses(record, pointer["neutral"],
					farm_before, target, reviews, neutral_configuration, transition["digest"])
			before = observe("before", reviews)
			print("PLAN=COMPATIBLE_STATIC_RELEASE", flush=True)
			if not args.apply_reviewed_compatible_release:
				return 0
			attempted = True
			checkout()
			after = observe("after", reviews)
			require(not strict_neutral or (before == after and
				neutral_config_hashes(mw) == neutral_configuration),
				"Exact neutral runtime or configuration changed during checkout")
		except BaseException:
			if attempted:
				try:
					revoke("revoke-after-drift")
				except Exception:
					print("CHECKPOINT_REVOCATION=CHECK_PRIVATE_LOG", file=sys.stderr, flush=True)
			raise
		positive("renew")
		accept()

	print("DEPLOYMENT=COMPLETE", flush=True)
	return 0


if __name__ == "__main__":
	try:
		sys.exit(main())
	except (RuntimeError, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
		message = type(error).__name__ if isinstance(error, subprocess.SubprocessError) else str(error)
		print("STOP: " + message, file=sys.stderr, flush=True)
		sys.exit(1)
