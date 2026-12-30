#!/usr/bin/env python3
"""One non-interactive, resumable update command for the reviewed Wikidebates farm.

Fetch and freeze main, prepare exact Git/Composer trees privately, observe both
readers before any revocation, then use the existing native handoff. No schema
migration, force checkout, implicit graph recertification or modification of LocalSettings.
"""
import argparse
import atexit
from contextlib import contextmanager
from functools import cache
import fcntl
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

HERE = Path(__file__).resolve().parent
D = runpy.run_path(str(HERE / "deployCompatibleGraphRelease.py"))
T = runpy.run_path(str(HERE / "GraphReleaseTransition.py"))
I = runpy.run_path(str(HERE / "inspectGraphRelease.py"))
require = D["require"]
LANGS = ("fr", "en")
ALL_LANGS = ("fr", "en", "de", "es", "it", "pt")
CORE = D["CORE"]
SHA = re.compile(r"[0-9a-f]{40}\Z")
CONFIGS = ("LocalSettings.php", "LocalSettingsHooks.php") + tuple(
	"LocalSettings_" + lang + ".php" for lang in ALL_LANGS)
RUNNER_FILES = ("updateWikidebates.py", "ObserveFarmRelease.php",
	"deployCompatibleGraphRelease.py", "GraphReleaseTransition.py", "inspectGraphRelease.py")
LOCK_FILES = ("composer.json", "composer.lock", "composer.local.json")


def sha(data):
	return hashlib.sha256(data).hexdigest()


def regular(path):
	info = path.lstat()
	require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1,
		"Expected owned regular file: " + path.name)
	return path.read_bytes()


def file_hashes(root, names):
	return {name: sha(regular(root / name)) for name in names}


def package_identity(packages):
	records = {p["name"]: (p["version"], (p.get("source") or {}).get("reference"),
		(p.get("dist") or {}).get("reference")) for p in packages}
	require(len(records) == len(packages), "Duplicate Composer package")
	return records


def verify_vendor(path, lock, dev=None):
	require(path.is_dir() and not path.is_symlink() and path.stat().st_uid == os.getuid(),
		"Expected ordinary vendor directory")
	data = json.loads(regular(path / "composer/installed.json"))
	require(type(data.get("dev")) is bool and (dev is None or dev == data["dev"]),
		"Composer development mode differs")
	expected = lock["packages"] + (lock["packages-dev"] if data["dev"] else [])
	require(package_identity(data["packages"]) == package_identity(expected),
		"Installed packages differ from lock")
	return data["dev"]


def vendor_state(path, old, target, dev):
	if not os.path.lexists(path):
		return "ABSENT"
	require(path.is_dir() and not path.is_symlink() and path.stat().st_uid == os.getuid(),
		"Unexpected vendor location")
	for name, lock in (("TARGET", target), ("OLD", old)):
		try:
			verify_vendor(path, lock, dev)
			return name
		except (RuntimeError, ValueError, OSError, KeyError, TypeError):
			pass
	return "OTHER"


def vendor_digest(path):
	h = hashlib.sha256()
	for base, dirs, files in os.walk(path, followlinks=False):
		for name in sorted(dirs + files):
			p = Path(base) / name
			info = p.lstat()
			if stat.S_ISDIR(info.st_mode):
				continue
			key = os.fsencode(str(p.relative_to(path)))
			if stat.S_ISLNK(info.st_mode):
				value = sha(os.fsencode(os.readlink(p)))
			else:
				require(stat.S_ISREG(info.st_mode), "Unsupported vendor file")
				with p.open("rb") as stream:
					value = hashlib.file_digest(stream, "sha256").hexdigest()
			h.update(key + b"\0" + str(stat.S_IFMT(info.st_mode)).encode() + b"\0" + value.encode() + b"\n")
		dirs.sort()
	return h.hexdigest()


def same_packages(old, target, dev):
	def effective(lock):
		return package_identity(lock["packages"] + (lock["packages-dev"] if dev else []))
	return effective(old) == effective(target)


def replace_vendor(live, backup, candidate, old, target, dev, retained, build, expected=None):
	"""Idempotent recovery. Preserve intermediate trees; never relabel a target
	as a predecessor backup. Build only from one of the recorded Git locks."""
	states = [vendor_state(p, old, target, dev) for p in (live, backup, candidate)]
	print(json.dumps({"vendor": dict(zip(("live", "backup", "candidate"), states))}), flush=True)
	live_state, backup_state, candidate_state = states
	# A Composer constraint or autoload change can keep identical package
	# metadata. In that case the approved prepared tree, not metadata alone,
	# distinguishes the live target from the predecessor.
	if same_packages(old, target, dev):
		require(expected is not None, "Missing prepared vendor digest")
		if backup_state == "TARGET":
			backup_state = "OLD"
		if live_state == "TARGET" and vendor_digest(live) != expected:
			live_state = "OLD"
	if live_state == "TARGET" and backup_state == "OLD":
		return
	# All downloads finish before touching the live directory.
	source = None if live_state == "TARGET" else (candidate if candidate_state == "TARGET" else build("target"))
	recovery = build("old") if backup_state != "OLD" and live_state != "OLD" else None
	if source is not None:
		verify_vendor(source, target, dev)
		if expected is not None and (source == candidate or same_packages(old, target, dev)):
			require(vendor_digest(source) == expected, "Prepared vendor bytes differ; preserve existing installation")
	if recovery is not None:
		verify_vendor(recovery, old, dev)
	for p in (backup.parent, retained, source, recovery):
		if p is not None:
			require(p.stat().st_dev == live.parent.stat().st_dev, "Vendor must stay on the same filesystem")
	def move(a, b):
		os.rename(a, b)
		T["sync_directory"](a.parent)
		T["sync_directory"](b.parent)
	if backup_state not in ("ABSENT", "OLD"):
		move(backup, retained / "previous-backup")
	if recovery is not None:
		(receipt := retained / "reconstructed-old.txt").write_text("Rebuilt from the predecessor lock, not the original bytes.\n")
		with receipt.open("rb") as file:
			os.fsync(file.fileno())
		T["sync_directory"](retained)
		move(recovery, backup)
	if source is not None:
		previous = None
		if os.path.lexists(live):
			previous = backup if live_state == "OLD" and not backup.exists() else retained / "previous-live"
			move(live, previous)
		try:
			move(source, live)
		except BaseException:
			if previous is not None and not os.path.lexists(live):
				move(previous, live)
			raise
	verify_vendor(live, target, dev)
	verify_vendor(backup, old, dev)


def export_index(repo, ref, dest, logdir, git):
	"""Use a disposable Git index; do not export ignored local files or
	alter the actual index, even when the working tree is different."""
	dest.mkdir(parents=True, exist_ok=True)
	with tempfile.TemporaryDirectory(prefix="git-index-", dir=logdir) as temporary:
		env = os.environ | {"GIT_INDEX_FILE": str(Path(temporary) / "index")}
		git(repo, "-c", "core.hooksPath=/dev/null", "read-tree", ref, env=env)
		git(repo, "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false", "checkout-index",
			"-a", "--prefix=" + str(dest) + "/", env=env)


def cleanup_stage(stage):
	# A completed stage is disposable, not the predecessor backup, evidence
	# or frozen runner. rmtree does not follow the private config symlinks.
	try:
		if stage.is_dir() and not stage.is_symlink():
			shutil.rmtree(stage)
	except OSError:
		print("STAGE_CLEANUP=RETAINED", flush=True)


def tree_entries(raw):
	entries = {}
	for row in raw.split(b"\0"):
		if not row:
			continue
		meta, path = row.split(b"\t", 1)
		mode, kind, oid = meta.decode("ascii").split()
		name = os.fsdecode(path)
		require(mode in ("100644", "100755", "120000", "160000") and SHA.fullmatch(oid) and
			name not in entries and all(p not in ("", ".", "..", ".git") for p in name.split("/")),
			"Invalid Git tree entry")
		require(kind == ("commit" if mode == "160000" else "blob"), "Unexpected Git object type")
		entries[name] = (mode, oid)
	return entries


def pins(entries):
	return {p: oid for p, (mode, oid) in entries.items() if mode == "160000"}



def launcher_transition_allowed(old_core, new_core, old_blob, new_blob, *, exact_review, only_core):
	"""Keep the ordinary launcher guard; admit only the reviewed #557 migration."""
	if old_blob is not None and old_blob == new_blob:
		return True
	# Core #557 changes only ordinary maintenance selection; deployment
	# handoff/hold commands retain the previous protocol. Bind the sole
	# migration to the reviewed complete Core endpoints and both blobs.
	return exact_review and only_core and (
		old_core, new_core, old_blob, new_blob
	) == (
		"c0134f7f0b1bdae992b7d4f49a28131a2ca32a0a",
		"10775cc2d8df3306e1e4b682dc69f19efd9a8b23",
		("100644", "17156511824cf5f019f3b148161650b5f50c97f7"),
		("100644", "9f3c3e09a9020ba3604889339585b9ac84625998"),
	)


def reviewed_launcher_delta(farm_delta, core_delta, old_blob, new_blob, *, exact_review):
	"""Separate, exact CLI-only native launcher release; no mixed application delivery.

	The staged target must additionally implement the retained protocol.
	Neither an unknown mode nor an unrelated PHP change qualifies.
	"""
	return (exact_review and farm_delta == [(CORE, "160000", "160000")] and
		old_blob is not None and new_blob is not None and old_blob != new_blob and
		old_blob[0] == new_blob[0] == "100644" and
		("maintenance/runArgumentGraphCampaign.py", "100644", "100644") in core_delta and
		all(old == new == "100644" and (path == "maintenance/runArgumentGraphCampaign.py" or
			path.startswith("tests/") or path.startswith("docs/")) for path, old, new in core_delta))


def relation_binding_protocol(launcher):
	return (retained_protocol(launcher) and callable(launcher.get("legacy_migration_matches")) and
		callable(launcher.get("relation_binding_matches")))


def migration_witness(launcher, review, path, event, saved=None):
	"""Return evidence, not authority. The old exact review is reproduced
	by the staged Core; a resumed migration must match the persisted binding.
	"""
	require(event.get("ready") is True and launcher["shared_review_matches"](path, review, event),
		"Reviewed migration configuration differs")
	if saved is not None and "relation_binding" in saved:
		require(launcher["relation_binding_matches"](saved, event), "Migrated relation binding differs")
		return saved["relation_binding"]
	require(launcher["legacy_migration_matches"](review, event), "Exact legacy relation proof differs")
	binding = {"format": "relation-binding-v1", "owner_sha256": event["relation_owner_sha256"],
		"schema_sha256": event["relation_schema_sha256"], "capture_sha256": event["capture"]["relation_metadata_sha256"],
		"continuity_sha256": event["relation_continuity_sha256"], "epoch_floor": event["relation_epoch"]}
	require(launcher["relation_binding_matches"]({"relation_binding": binding}, event),
		"Incomplete candidate relation binding")
	return binding


def migrate_reviewed_bindings(bindings, states, witness, migrate):
	"""Within the existing deployment locks, verify both witnesses before
	any cursor write. Resume with the same record; native migration is idempotent.
	"""
	for lang in LANGS:
		require(witness(lang) == bindings[lang], "Migration evidence changed: " + lang)
	for lang in LANGS:
		rows = migrate(lang)
		require(len(rows) == 1 and rows[0].get("status") in ("migrated", "already-current") and
			rows[0].get("checkpoint_written") is False and rows[0].get("relation_binding") == bindings[lang] and
			states()[lang].get("relation_binding") == bindings[lang], "Relation migration not proved: " + lang)


def migration_release_scope(farm_delta, core_delta, changed_pins):
	"""A migration is only a reviewed Core graph change plus this delivery
	adaptation. No config, dependency, schema, unrelated runtime or pin change.
	"""
	return (changed_pins == {CORE} and
		all(old == new == ("160000" if path == CORE else "100644") and
			(path in (CORE, "maintenance/updateWikidebates.py", "maintenance/inspectGraphRelease.py") or
			path.startswith("tests/")) for path, old, new in farm_delta) and
		all(old == new == "100644" and (path.startswith(("src/ArgumentGraph/", "tests/")) or path in (
			"src/Reading/ReviewedCacheCoverage.php", "maintenance/ArgumentGraphReviewedMaintenance.php",
			"maintenance/ArgumentGraphDependencySeal.php",
			"maintenance/RunArgumentGraphCampaign.php", "maintenance/runArgumentGraphCampaign.py",
			"maintenance/runArgumentGraphDependencyObservation.py")) for path, old, new in core_delta))


def retained_protocol(launcher):
	return (launcher.get("RETAINED_REVIEW_PROTOCOL") == 1 and
		callable(launcher.get("reviewed_relation_matches")) and
		callable(launcher.get("relation_maintenance_matches")))


def retained_deployment_command(base, hold, *, suspend=False):
	"""Reuse the indexed companion only during an exact retained deployment."""
	command = [base[0], str(Path(base[1]).with_name("runArgumentGraphDependencyObservation.py")), *base[2:],
		"--deployment-hold-id", hold, "--reviewed-checkpoint-seconds", "0" if suspend else "300"]
	if suspend:
		return command + ["--confirm", "suspend-reviewed-graph"]
	return command + ["--confirm", "maintain-reviewed-graph-observation", "--maintain-dependency-observation",
		*D["MAINTENANCE_OPTIONS"]]


def version(raw):
	m = re.search(rb"define\(\s*'MW_VERSION',\s*'(1\.43\.[0-9]+)'\s*\);", raw)
	require(m is not None, "Only stable MediaWiki 1.43.x is supported")
	return m[1].decode()


def migration_paths(changes, *, component=None, raw=None):
	# Immutable definition additions only: checkout does not execute DDL.
	observation = D["observation_schema_additions"](changes, raw) if component == CORE else set()
	if component == "extensions/Interlanguage" and raw is not None:
		path = "sql/mysql/tables-generated-native-witness.sql"
		sha = "45e97bc0bc8fe26554d7692bf2679aa20905d88c"
		if D["changes"](raw) != changes:
			raise RuntimeError("Interlanguage definition admission requires the exact raw delta")
		expected = (":000000 100644 " + "0" * 40 + " " + sha + " A\0" + path + "\0").encode()
		entries = raw.split(b"\0")
		if ([entry for entry in changes if entry[0].lower().startswith("sql/")] ==
			[(path, "000000", "100644")] and
			any(entries[i] + b"\0" + entries[i + 1] + b"\0" == expected
				for i in range(0, len(entries) - 1, 2))):
			observation.add(path)
	bad = []
	for path, old, new in changes:
		if path in observation:
			continue
		parts = path.lower().split("/")
		if parts[0] in ("tests", "docs", ".github"):
			continue
		if (path == ".gitmodules" or "vendor" in parts or
			any(p in ("sql", "schema", "schemas", "patches") for p in parts) or
			parts[-1].endswith(".sql") or parts[-1].startswith(("databaseupdater", "mysqlupdater", "tables.")) or
			"120000" in (old, new) or
			((old == "160000" or new == "160000") and old != new)):
			bad.append(path)
	return bad


def static_release(farm_delta, core_delta, changed_pins, *, farm_raw=None):
	if D["unreviewed"](farm_delta, farm=True, raw=farm_raw):
		return False
	if not changed_pins:
		return not core_delta
	return changed_pins == {CORE} and core_delta is not None and not D["unreviewed"](core_delta, farm=False)


def config_links(stage, live, expected):
	# A symlink to the unchanged real hook file preserves PHP reflection's
	# absolute source identity. The private config is never copied into Git.
	for name in CONFIGS:
		source, dest = live / name, stage / name
		require(sha(regular(source)) == expected[name], "Configuration changed: " + name)
		if name == "LocalSettingsHooks.php":
			require(dest.is_file() and not dest.is_symlink(), "Missing tracked hooks")
			if dest.read_bytes() != source.read_bytes():
				# A changed closure will be detected before approval.
				continue
			dest.unlink()
		else:
			require(not os.path.lexists(dest), "Target tracks a private configuration file")
		dest.symlink_to(source)


def staged_paths_ok(row, observation):
	require(observation.get("runtime_sha256") == row.get("runtime_sha256") and
		observation.get("staged_closure_paths") == 0 and observation.get("staged_setting_paths") == 0,
		"Stage-dependent closure or setting identity; no approval")


def stable_config(old, new):
	# A reviewed code change may add a new default setting or change the
	# fingerprint allowlist. The private config bytes are checked separately.
	# A change in the native graph semantics still needs its own migration.
	require(old["runtime_parts"]["native_config_sha256"] == new["runtime_parts"]["native_config_sha256"],
		"Native graph semantics differ; separate review required")


def approve_release(target, compatible, *, interactive=False, exact_review=False):
	"""An ordinary invocation approves only a compatible, merged release."""
	require(SHA.fullmatch(target), "Approval requires the exact target")
	if interactive:
		confirm(target, "Approve the independently reviewed exact release?")
		mode = "interactive"
	elif compatible:
		mode = "ordinary-command"
	else:
		require(exact_review,
			"Graph compatibility changed; review the exact diff and CI, then use --yes (optional --target " + target + ")")
		mode = "explicit-exact-command"
	print("APPROVAL=" + mode + " TARGET=" + target, flush=True)
	return mode + ":" + target


def release_class(launcher, reviews, observations):
	# A stable candidate alone does not establish compatibility. Both
	# databases and active shared descriptors were checked by observe().
	return ("COMPATIBLE_APPLICATION" if all(
		launcher["reviewed_runtime_matches"](reviews[lang], observations[lang])
		for lang in LANGS) else "GRAPH_RECERTIFICATION")


def retained_manifest(transition, endpoints, old, record):
	reviews = {lang: transition["digest"](old[lang]) for lang in LANGS}
	return transition["validate_manifest"]({"version": 4, **endpoints,
		"old": reviews, "next": reviews, "evidence": transition["digest"](record)})


def validate_retained_evidence(transition, launcher, manifest, old, record, states=None):
	states = states or {}
	fields = {"configuration", "dev", "prepared_vendor", "before", "target", "reviews", "operator"}
	require(set(record) in (fields, fields | {"relation"}, fields | {"relation", "bindings"},
		fields | {"relation", "bindings", "migration"}) and
		record["reviews"] == {} and transition["digest"](record) == manifest["evidence"],
		"Recorded retained review evidence changed")
	migrating = "migration" in record
	operators = ("explicit-exact-command:", "interactive:") if migrating else ("ordinary-command:", "interactive:")
	require(record["operator"] in tuple(prefix + manifest["to"]["farm"] for prefix in operators), "Retained release approval differs")
	if migrating:
		require(isinstance(record["migration"], str) and 1 <= len(record["migration"]) <= 255 and
			"mariadb" in record["migration"].lower(), "Exact historical MariaDB version required")
	for lang in LANGS:
		require(transition["digest"](old[lang]) == manifest["old"][lang] == manifest["next"][lang],
			"Recorded retained review changed: " + lang)
		if "relation" in record:
			relation = record["relation"]
			require(set(relation) == {"before", "target"} and set(relation["before"]) == set(LANGS) and
				set(relation["target"]) == set(LANGS) and relation["before"][lang] == relation["target"][lang],
				"Retained relation evidence differs: " + lang)
			witness = relation["target"][lang]
			require(witness["relation_only_maintenance"] is True and
				("bindings" in record or (witness["database_sha256"] == old[lang]["database_sha256"] and
				witness["schema_sha256"] == old[lang]["schema_sha256"])) and
				witness["configured_review_descriptor_sha256"] == manifest["old"][lang],
				"Retained relation contract differs: " + lang)
			if "bindings" in record:
				require(set(record["bindings"]) == set(LANGS), "Both relation bindings required")
				binding = record["bindings"][lang]
				require(isinstance(binding, dict) and set(binding) == {"format", "owner_sha256", "schema_sha256",
					"capture_sha256", "continuity_sha256", "epoch_floor"} and binding.get("format") == "relation-binding-v1" and
					all(isinstance(binding[key], str) and re.fullmatch(r"[0-9a-f]{64}", binding[key])
						for key in ("owner_sha256", "capture_sha256", "continuity_sha256")) and
					isinstance(binding["schema_sha256"], dict) and set(binding["schema_sha256"]) ==
					{"wk_argument_graph_change", "wk_argument_graph_edge", "wk_argument_graph_page"} and
					all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
						for value in binding["schema_sha256"].values()) and
					type(binding["epoch_floor"]) is int and binding["epoch_floor"] >= 0, "Invalid relation migration binding")
				saved = states.get(lang, {})
				if "relation_binding" in saved:
					require(saved["relation_binding"] == binding, "Persisted relation binding changed")
				else:
					require(migrating, "Unmigrated relation proof cannot approve ordinary release")
		else:
			for key in ("before", "target"):
				require(launcher["reviewed_runtime_matches"](old[lang], record[key][lang]),
					"Retained runtime compatibility differs: " + lang)
		stable_config(record["before"][lang], record["target"][lang])


def recent_renewals(state, load, reviews, paths, launcher, now):
	"""Diagnostic only; never use historical receipts to accept a deployment.
	The files do not establish whether cron or a manual invocation ran them.
	"""
	samples = []
	states = {lang: T["private_read"](state / (lang + ".json"), load) for lang in LANGS}
	cutoff = now - 450
	earliest = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(cutoff))
	latest = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now))
	for folder in (state / "maintenance-runs").iterdir():
		if not I["STAMP"].fullmatch(folder.name) or not earliest <= folder.name[:16] <= latest:
			continue
		try:
			sample = I["renewal_sample"](folder, load, reviews, paths, launcher, cutoff, states)
			if not sample or sample["started"] > now:
				continue
			for lang in LANGS:
				I["check_installation"](launcher, reviews[lang], paths[lang],
					I["read_event"](folder / (lang + "-preflight.jsonl"), "preflight"), states[lang])
			samples.append(sample)
		except (OSError, RuntimeError, ValueError, KeyError, TypeError):
			continue
	return I["successive_samples"](samples, now)


class Timings:
	def __init__(self, path):
		self.path = path
		self.started = time.monotonic()
		self.rows = {}

	@contextmanager
	def measure(self, name):
		start = time.monotonic()
		try:
			yield
		finally:
			row = self.rows.setdefault(name, {"calls": 0, "seconds": 0.0})
			row["calls"] += 1
			row["seconds"] += time.monotonic() - start

	def report(self):
		record = {"total_seconds": round(time.monotonic() - self.started, 3),
			"phases": {name: {"calls": row["calls"], "seconds": round(row["seconds"], 3)}
				for name, row in self.rows.items()}, "nested_phases_overlap": True}
		try:
			self.path.write_text(json.dumps(record) + "\n")
		except OSError:
			print("TIMINGS=PRIVATE_LOG_UNAVAILABLE", file=sys.stderr, flush=True)
		print("TIMINGS=" + json.dumps(record, separators=(",", ":")), flush=True)


def checkout_identity(git, repo):
	root, revision = git(repo, "rev-parse", "--show-toplevel", "HEAD").splitlines()
	require(os.fsdecode(root) == str(repo) and SHA.fullmatch(revision.decode()),
		"Unexpected checkout root or revision: " + str(repo))
	return revision.decode()


def reconciled_hook_status(git, mw, old_ref, target, installed, mixed=False):
	"""Only adopt an existing tracked hook whose bytes already match the merged target."""
	name = "LocalSettingsHooks.php"
	entries = []
	for ref in (old_ref, target):
		entry = git(mw, "ls-tree", ref, "--", name)
		match = re.fullmatch(rb"100644 blob ([0-9a-f]{40})\tLocalSettingsHooks\.php\n", entry)
		require(match is not None, "Hook must remain a regular tracked file")
		entries.append(match[1])
	old_blob, target_blob = entries
	require(old_blob != target_blob, "Expected changed hook")
	path = mw / name
	require(regular(path) == git(mw, "show", target + ":" + name)
		and not path.stat().st_mode & 0o111, "Local hook differs from merged target")
	require(git(mw, "ls-files", "-v", "--", name) == b"H LocalSettingsHooks.php\n",
		"Unexpected hook index flags")
	index = git(mw, "ls-files", "--stage", "--", name)
	def entry(blob):
		return b"100644 " + blob + b" 0\tLocalSettingsHooks.php\n"
	if installed == target:
		require(index == entry(target_blob), "Unexpected installed hook index")
		return b""
	if index == entry(old_blob):
		return b" M LocalSettingsHooks.php\n"
	# Only a recorded revoked transition may resume after staging the exact blob.
	require(mixed and index == entry(target_blob), "Unexpected hook index")
	return b"M  LocalSettingsHooks.php\n"


def verify_checkout(git, mw, old_ref, target, old_pins, new_pins, mixed=False, reconcile_hook=False):
	installed = checkout_identity(git, mw)
	require(installed in (old_ref, target), "Unexpected Farm checkout")
	expected = reconciled_hook_status(git, mw, old_ref, target, installed, mixed) if reconcile_hook else b""
	require(git(mw, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=all") == expected,
		"Tracked Farm changes")
	for path, pin in old_pins.items():
		sub = mw / path
		if path == "extensions/CrawlerProtection/build" and not (sub / ".git").exists() and pin == new_pins[path]:
			continue
		wanted = {pin, new_pins[path]} if mixed and installed == target else {pin if installed == old_ref else new_pins[path]}
		require(checkout_identity(git, sub) in wanted, "Unexpected submodule checkout: " + path)
		require(not git(sub, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=untracked"),
			"Tracked submodule changes: " + path)
	# Preserve the independent inspector's required-file checks without
	# rerunning its root/pin/status queries on the same locked checkout.
	if not mixed:
		for name in ("extensions/Flow/extension.json", "extensions/Interlanguage/extension.json",
			"extensions/PageFormsWikidebates/extension.json", "extensions/Wikidebates/src/AutoParentLink.php"):
			require((mw / name).is_file(), "Missing required file: " + name)
	print("GIT_CHECK=OK", flush=True)


def main():
	os.umask(0o077)
	parser = argparse.ArgumentParser(description=__doc__)
	modes = parser.add_mutually_exclusive_group()
	modes.add_argument("--check", action="store_true", help="Fetch and list the exact delta; no live changes")
	modes.add_argument("--rehearse", action="store_true", help="Stage and observe without approval or live changes")
	modes.add_argument("--prepare", action="store_true", help=argparse.SUPPRESS)
	modes.add_argument("--verify-cron", action="store_true", help="Explicitly observe three new passive cron renewals; no deployment")
	# An alias may include --yes; a later --interactive explicitly overrides it.
	parser.add_argument("--yes", dest="approval", action="store_const", const="yes",
		help="Approve the exact merged snapshot selected by this invocation, including recertification")
	parser.add_argument("--interactive", dest="approval", action="store_const", const="interactive",
		help="Require exact interactive approval instead")
	parser.add_argument("--target", help="Optional exact merged Farm SHA; default origin/main")
	parser.add_argument("--migrate-relation-binding-from", help="One-time exact historical MariaDB version; requires an exact reviewed target")
	parser.add_argument("--no-cron-check", action="store_true", help="Skip the non-blocking recent maintenance diagnostic (legacy option)")
	args = parser.parse_args()
	require(args.target is None or SHA.fullmatch(args.target), "Use an exact 40-character target SHA")
	if args.migrate_relation_binding_from is not None:
		require(args.target is not None and (args.rehearse or args.approval in ("yes", "interactive")) and
			1 <= len(args.migrate_relation_binding_from) <= 255 and "mariadb" in args.migrate_relation_binding_from.lower(),
			"Binding migration requires explicit exact target, historical version and review")
	mw = D["PRODUCTION"].resolve(strict=True)
	core = mw / CORE
	wrapper = mw / "maintenance/withFarmDeploymentLock.py"
	if args.verify_cron:
		require(args.target is None and not args.no_cron_check and not args.migrate_relation_binding_from,
			"--verify-cron is a separate read-only action")
		require("WD_FARM_DEPLOY_LOCK_FD" not in os.environ, "Do not observe cron under the deployment lock")
		return subprocess.call([sys.executable, str(mw / "maintenance/inspectGraphRelease.py"), "--verify-cron"])
	if "WD_FARM_DEPLOY_LOCK_FD" not in os.environ:
		require(not args.prepare, "Internal preparation flag")
		pending_path = Path.home() / "files/wikidebates-updates/pending.json"
		def locked(shared, extra=()):
			return subprocess.call([sys.executable, str(wrapper), "--wait", "60" if shared else "1800",
				*(["--shared"] if shared else []), "--", sys.executable, str(Path(__file__).resolve()),
				*sys.argv[1:], *extra])
		started = time.monotonic()
		try:
			if args.check or args.rehearse:
				return locked(True)
			if not os.path.lexists(pending_path):
				result = locked(True, ["--prepare"])
				if result or not os.path.lexists(pending_path):
					return result
			return locked(False)
		finally:
			print("UPDATE_TOTAL_SECONDS=%.3f" % (time.monotonic() - started), flush=True)
	lock_mode = "shared" if args.check or args.rehearse or args.prepare else "exclusive"
	require(os.environ.get("WD_FARM_DEPLOY_LOCK_MODE") == lock_mode, "Unexpected Farm lock mode")
	H = runpy.run_path(str(wrapper))
	fd = H["validate_inherited_lock"](H["LOCK_DIR"], os.environ["WD_FARM_DEPLOY_LOCK_FD"], lock_mode)
	L = runpy.run_path(str(core / "maintenance/runArgumentGraphCampaign.py"))
	private, load, save = L["private_dir"], L["load"], L["save"]
	state = private(Path.home() / "wd-graph-experiment-7e7eba0/state")
	active = private(Path.home() / "files/wikidebates-graph-reviews")
	root = private(Path.home() / "files/wikidebates-updates")
	pending = root / "pending.json"
	# Multiple shared preparations must not race each other. Ordinary cron
	# uses only the existing Farm/campaign locks and continues to renew.
	operation_lock = (root / "updater.lock").open("a")
	fcntl.flock(operation_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
	paths = {lang: active / (lang + "-review.json") for lang in LANGS}
	logs = Path(tempfile.mkdtemp(prefix="run-", dir=root))
	print("PRIVATE_LOGS=" + str(logs), flush=True)
	counter = 0
	timings = Timings(logs / "timings.json")
	atexit.register(timings.report)

	def run(label, command, *, cwd=mw, env=None, timeout=None):
		nonlocal counter
		counter += 1
		log = logs / ("%04d-" % counter + label + ".log")
		with timings.measure(label), log.open("xb") as out:
			result = subprocess.run(command, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT,
				pass_fds=(fd,), timeout=timeout)
		require(result.returncode == 0, label + " failed; inspect private log")
		return log.read_bytes()

	def git(repo, *cmd, env=None):
		with timings.measure("git"):
			return subprocess.check_output(["git", "-C", str(repo), *cmd], env=env, pass_fds=(fd,))

	def head(repo=mw):
		return git(repo, "rev-parse", "HEAD").decode().strip()

	@cache
	def tree(repo, ref):
		require(SHA.fullmatch(ref), "Tree cache requires an immutable SHA")
		return tree_entries(git(repo, "ls-tree", "-r", "-z", "--full-tree", ref))

	@cache
	def raw_delta(repo, old, new):
		require(SHA.fullmatch(old) and SHA.fullmatch(new), "Delta cache requires immutable SHAs")
		return git(repo, "diff", "--raw", "--no-abbrev", "-z", "--no-renames", old, new, "--")

	@cache
	def delta(repo, old, new):
		return D["changes"](raw_delta(repo, old, new))

	def states():
		return {lang: T["private_read"](state / (lang + ".json"), load) for lang in LANGS}

	def current():
		return {lang: T["private_read"](paths[lang], load, 16384) for lang in LANGS}

	def pair():
		return {"farm": head(), "core": head(core)}

	def cron_diagnostic():
		if args.no_cron_check:
			return
		print("CRON_OBSERVATION=DEFERRED", flush=True)
		try:
			with timings.measure("recent-maintenance"):
				evidence = recent_renewals(state, load, current(), paths, runpy.run_path(str(core / "maintenance/runArgumentGraphCampaign.py")), time.time())
			print("RECENT_COMPATIBLE_MAINTENANCE=" + ("THREE_RENEWALS" if evidence else "NOT_YET_AVAILABLE"), flush=True)
		except (OSError, RuntimeError, ValueError, KeyError, TypeError):
			print("RECENT_COMPATIBLE_MAINTENANCE=UNAVAILABLE", flush=True)
		print("Cron origin not established by receipts; use --verify-cron for fresh passive observation.", flush=True)

	require(git(mw, "symbolic-ref", "--short", "HEAD").strip() == b"main", "Farm must be on main")
	resume = T["exists"](pending)
	if resume:
		require(not args.rehearse, "Finish the pending release before rehearsal")
		pointer = T["private_read"](pending, load)
		static_fields = {"kind", "folder", "runner", "from", "target"}
		require(isinstance(pointer, dict) and pointer.get("kind") in ("static", "reviewed") and
			(set(pointer) == {"kind", "folder", "runner", "approval"} if pointer["kind"] == "reviewed" else
				set(pointer) in (static_fields, static_fields | {"neutral"})) and
			isinstance(pointer.get("folder"), str) and
			re.fullmatch(r"[0-9a-f]{40}-[0-9a-f]{40}", pointer["folder"]), "Invalid update journal")
		require("neutral" not in pointer or D["neutral_digest"](pointer["neutral"]),
			"Invalid neutral evidence digest")
		folder = private(root / pointer["folder"])
		runner = private(folder / "runner")
		require(file_hashes(runner, RUNNER_FILES) == pointer["runner"], "Frozen updater differs")
		if HERE != runner:
			# The child takes the private updater lock itself; the inherited
			# Farm lock remains held throughout the delegation.
			operation_lock.close()
			return subprocess.call([sys.executable, str(runner / "updateWikidebates.py"), *sys.argv[1:]], pass_fds=(fd,))
		if pointer["kind"] == "static":
			require(not args.migrate_relation_binding_from, "Finish recorded static release before migration")
			old_ref, target = pointer["from"], pointer["target"]
			require(SHA.fullmatch(old_ref) and SHA.fullmatch(target) and folder.name == old_ref + "-" + target,
				"Invalid static journal")
		else:
			manifest = T["validate_manifest"](T["private_read"](folder / "release.json", load))
			require(T["digest"](manifest) == pointer["approval"] and manifest["version"] in (1, 4),
				"Pending approval differs")
			old_ref, target = manifest["from"]["farm"], manifest["to"]["farm"]
			saved_record = T["private_read"](folder / "evidence.json", load, 1024 * 1024)
			require(T["digest"](saved_record) == manifest.get("evidence") if T["retains_review"](manifest) else
				not args.migrate_relation_binding_from, "Pending relation migration evidence differs")
			if "migration" in saved_record:
				require(args.migrate_relation_binding_from in (None, saved_record["migration"]), "Resume exact binding migration")
				args.migrate_relation_binding_from = saved_record["migration"]
		require(args.target is None or args.target == target, "Finish recorded target first")
	else:
		require(not T["exists"](state / T["PROGRESS"]) and not T["exists"](state / T["HOLD"]) and
			L["pending_handoff"](state) is None, "Another reviewed deployment is pending")
		run("fetch-main", ["git", "fetch", "--no-recurse-submodules", "origin", "main"])
		old_ref = head()
		target = args.target or (old_ref if args.rehearse else git(mw, "rev-parse", "refs/remotes/origin/main").decode().strip())
		folder = None
		require(args.prepare or args.check or args.rehearse, "Prepare under shared lock first")
	git(mw, "merge-base", "--is-ancestor", old_ref, target)
	git(mw, "merge-base", "--is-ancestor", target, "refs/remotes/origin/main")
	old_tree, new_tree = tree(mw, old_ref), tree(mw, target)
	old_pins, new_pins = pins(old_tree), pins(new_tree)
	require(set(old_pins) == set(new_pins) and CORE in old_pins, "Submodule additions/removals require separate review")
	old_core, new_core = old_pins[CORE], new_pins[CORE]
	changed_pins = {p for p in old_pins if old_pins[p] != new_pins[p]}
	farm_raw = raw_delta(mw, old_ref, target)
	farm_delta = delta(mw, old_ref, target)
	strict_neutral = not changed_pins and D["dispatcher_neutral_delta"](farm_raw)
	old_version, new_version = (version(git(mw, "show", ref + ":includes/Defines.php")) for ref in (old_ref, target))
	require(int(new_version.split(".")[-1]) >= int(old_version.split(".")[-1]), "MediaWiki downgrade refused")
	print("FARM=" + old_ref + " -> " + target, flush=True)
	print("MEDIAWIKI=" + old_version + " -> " + new_version, flush=True)
	print("CHANGED_GITLINKS=" + json.dumps(sorted(changed_pins)), flush=True)
	print("CHANGED_FARM_FILES=" + json.dumps([p for p, _, _ in farm_delta]), flush=True)
	if args.check:
		print("UPDATE=" + ("PENDING" if resume else "UP_TO_DATE" if old_ref == target else "AVAILABLE"))
		return 0

	config_changes = [p for p, _, _ in farm_delta if p in CONFIGS]
	reconcile_hook = config_changes == ["LocalSettingsHooks.php"]
	require(not config_changes or reconcile_hook, "Local hook/config changes require separate review")

	def clean(mixed=False):
		with timings.measure("checkout-verification"):
			verify_checkout(git, mw, old_ref, target, old_pins, new_pins, mixed, reconcile_hook)

	def new_folder():
		path = root / (old_ref + "-" + target)
		if os.path.lexists(path):
			require(path.is_dir() and not path.is_symlink() and path.stat().st_uid == os.getuid(), "Unexpected old preparation")
			retained = Path(tempfile.mkdtemp(prefix="previous-preparation-", dir=root))
			os.rename(path, retained / "release")
		return private(path)

	def freeze(folder):
		runner = private(folder / "runner")
		for name in RUNNER_FILES:
			shutil.copyfile(HERE / name, runner / name)
			with (runner / name).open("rb") as file:
				os.fsync(file.fileno())
		T["sync_directory"](runner)
		return file_hashes(runner, RUNNER_FILES)

	@cache
	def admit_component(path):
		sub = mw / path
		if not resume:
			# The merged Farm tree is the exact pin authority. A local
			# commit object needs no download; ancestry is checked below.
			try:
				local = git(sub, "cat-file", "-t", new_pins[path]).strip() == b"commit"
			except subprocess.CalledProcessError:
				local = False
			if not local:
				run("fetch-" + path.replace("/", "-"), ["git", "-C", str(sub), "fetch", "--no-recurse-submodules", "origin", new_pins[path]])
		git(sub, "merge-base", "--is-ancestor", old_pins[path], new_pins[path])
		raw = raw_delta(sub, old_pins[path], new_pins[path])
		changes = D["changes"](raw)
		require(not migration_paths(changes, component=path, raw=raw),
			"Schema or unsupported component changes: " + path)
		require(pins(tree(sub, old_pins[path])) == pins(tree(sub, new_pins[path])), "Nested pin changes require separate release: " + path)
		print("CHANGED_COMPONENT=" + path + " " + json.dumps([p for p, _, _ in changes]), flush=True)
		return changes

	# Detect the narrow reviewed capture repair only after verifying the
	# changed component and exact immutable delta. Other deployments retain
	# their original admission, handoff and approval rules.
	relation_protocol = retained_protocol(L)
	capture_repair = False
	migrating = args.migrate_relation_binding_from is not None
	if not relation_protocol and not migrating and changed_pins == {CORE}:
		admit_component(CORE)
		capture_repair = D["capture_repair_release"](farm_raw, raw_delta(core, old_core, new_core))
	if capture_repair:
		require(resume or (args.target == target and (args.rehearse or args.approval in ("yes", "interactive"))),
			"Capture repair requires an explicit exact reviewed target")
		strict_neutral = True
		L["reviewed_installation_matches"] = D["capture_repair_validator"](git, core, new_core)

	def is_static():
		if capture_repair:
			return True
		if reconcile_hook:
			return False
		if changed_pins == {CORE} and not D["unreviewed"](farm_delta, farm=True, raw=farm_raw):
			return static_release(farm_delta, admit_component(CORE), changed_pins, farm_raw=farm_raw)
		return static_release(farm_delta, None, changed_pins, farm_raw=farm_raw)

	if resume and pointer["kind"] == "static":
		require(not args.prepare and lock_mode == "exclusive", "Unexpected static release state")
		clean(mixed=head() == target and head(core) != new_core)
		require(is_static(), "Recorded release is no longer statically admissible")
		require(("neutral" in pointer) == strict_neutral, "Recorded neutral release scope differs")
		with timings.measure("static-deployment"):
			result = subprocess.call([sys.executable, str(HERE / "deployCompatibleGraphRelease.py"),
				"--target", target, "--static-from", old_ref, "--apply-reviewed-compatible-release"], cwd=mw, pass_fds=(fd,))
		if result == 0:
			pending.unlink()
			T["sync_directory"](root)
			cron_diagnostic()
		return result
	if resume:
		require(not args.prepare and lock_mode == "exclusive", "Apply the recorded approval under exclusive lock")
	else:
		clean()
		if old_ref == target and not args.rehearse:
			print("UPDATE=UP_TO_DATE", flush=True)
			return 0
		# Reuse the existing narrow Core/Farm static allowlist. Persist the
		# exact endpoints before release of the shared lock, including the
		# possible interrupted Farm-first gitlink checkout.
		if not migrating and not args.rehearse and not relation_protocol and not strict_neutral and is_static():
			print("PLAN=COMPATIBLE_STATIC_RELEASE", flush=True)
			approve_release(target, True, interactive=args.approval == "interactive")
			folder = new_folder()
			save(pending, {"kind": "static", "folder": folder.name, "runner": freeze(folder),
				"from": old_ref, "target": target})
			print("PREPARATION=COMPLETE", flush=True)
			return 0

	if migrating:
		require(migration_release_scope(farm_delta, admit_component(CORE), changed_pins),
			"Binding migration requires a separately reviewed graph-only delta")
		for name in RUNNER_FILES:
			path = "maintenance/" + name
			require(new_tree.get(path) == ("100644", I["blob_id"](HERE / name)),
				"Migration requires the exact merged runner: " + name)
	for name in ("maintenance/withFarmDeploymentLock.py", "maintenance/GraphReleaseTransition.py",
		"maintenance/inspectGraphRelease.py"):
		if migrating and name == "maintenance/inspectGraphRelease.py":
			continue  # exact reviewed adaptive runner checked above
		require(old_tree.get(name) == new_tree.get(name), "Deploy coordinator changes separately: " + name)
	require(not migration_paths(farm_delta), "Schema, vendor tree, symlink or gitmodule change requires separate release")
	for path in sorted(changed_pins):
		admit_component(path)
	launcher_path = "maintenance/runArgumentGraphCampaign.py"
	old_launcher = tree(core, old_core).get(launcher_path)
	new_launcher = tree(core, new_core).get(launcher_path)
	exact_review = resume or (args.target == target and (args.rehearse or args.approval in ("yes", "interactive")))
	native_transition = changed_pins == {CORE} and reviewed_launcher_delta(farm_delta, admit_component(CORE),
		old_launcher, new_launcher, exact_review=exact_review)
	require(migrating or native_transition or capture_repair or launcher_transition_allowed(old_core, new_core, old_launcher, new_launcher,
		exact_review=exact_review, only_core=changed_pins == {CORE}), "Deploy native launcher changes separately")
	if old_launcher != new_launcher:
		print("NATIVE_LAUNCHER_TRANSITION=" + ("REVIEWED_RELATION_BINDING" if migrating else
			"REVIEWED_RETAINED_PROTOCOL" if native_transition else
			"REVIEWED_TOUCH_CAPTURE" if capture_repair else "REVIEWED_CORE_557"), flush=True)

	def collisions():
		if head() == old_ref:
			D["require_no_collisions"](mw, farm_delta)
		for path in changed_pins:
			if head(mw / path) == old_pins[path]:
				D["require_no_collisions"](mw / path, delta(mw / path, old_pins[path], new_pins[path]))

	php, composer, curl = map(shutil.which, ("php", "composer", "curl"))
	require(php and composer and curl and subprocess.check_output([php, "-r", "echo PHP_MAJOR_VERSION.'.'.PHP_MINOR_VERSION;"], pass_fds=(fd,)) == b"8.4",
		"PHP 8.4, Composer and curl required")
	old_lock, new_lock = (json.loads(git(mw, "show", ref + ":composer.lock")) for ref in (old_ref, target))
	composer_changed = any(old_tree.get(name) != new_tree.get(name) for name in LOCK_FILES)
	print("COMPOSER_PLAN=" + ("INSTALL_EXACT_LOCK" if composer_changed else "REUSE_INSTALLED_PACKAGES"), flush=True)
	campaign = load(state / "campaign.json")
	require(campaign["binding"]["mediawiki"] == str(mw), "Unexpected campaign checkout")
	selectors = {}
	base = [sys.executable, str(core / "maintenance/runArgumentGraphCampaign.py"), "--mediawiki", str(mw),
		"--directory", str(state), "--php", php, "--mode", "maintain-reviewed"]
	for lang in LANGS:
		settings = campaign["binding"]["config"][lang]
		require(Path(settings["base"]) == mw / "LocalSettings.php", "Unexpected private config selector")
		base.extend(["--" + lang + "-config", settings["base"], "--" + lang + "-review", str(paths[lang])])
		selectors[lang] = []
		for key in ("wiki", "server"):
			if settings.get(key):
				base.extend(["--" + lang + "-" + key, settings[key]])
				selectors[lang].extend(["--" + key, settings[key]])

	def selected_launcher(install):
		return runpy.run_path(str(install / CORE / launcher_path))

	def observe(lang, label, install=mw, candidate=False, relation=False):
		settings = campaign["binding"]["config"][lang]
		maint = install / CORE / "maintenance"
		env = os.environ | {"MW_INSTALL_PATH": str(install), "WD_GRAPH_BASE_SETTINGS": settings["base"],
			"WD_GRAPH_SERVER": settings.get("server") or ""}
		cmd = [php, "-d", "opcache.enable_cli=0"]
		if candidate and not relation:
			cmd += [str(install / "maintenance/run.php"), str(HERE / "ObserveFarmRelease.php")]
			env["WD_RELEASE_STAGE"] = str(install)
		else:
			cmd += [str(maint / "RunArgumentGraphCampaign.php")]
		cmd += ["--conf", str(maint / "ArgumentGraphSettings.php"), "--language", lang,
			"--campaign-id", campaign["tokens"][lang], "--mode", "preflight", "--observe-review-installation", *selectors[lang]]
		if relation:
			cmd.append("--relation-only-maintenance")
		is_target = candidate or head(core) == new_core
		if migrating and is_target:
			cmd.extend(["--observe-legacy-sql-version", args.migrate_relation_binding_from])
		raw = run(label + "-" + lang, cmd, cwd=install, env=env, timeout=180)
		rows = D["structured_events"](raw, "preflight")
		require(len(rows) == 1, "Missing preflight: " + lang)
		row = rows[0]
		review = current()[lang]
		saved = states()[lang]
		if migrating and not is_target:
			# Source observation is not approval; the staged target must
			# reproduce every historic binding and the same raw observation.
			capture = row.get("capture", {})
			require(row.get("ready") is True and row.get("foreign_tables") == [] and
				capture.get("status") == "metadata-match" and capture.get("matched_triggers") == 21 and
				row.get("reviewed_installation", {}).get("schema_sha256") == review["schema_sha256"] and
				L["shared_review_matches"](paths[lang], review, row), "Migration predecessor observation differs")
		elif migrating:
			migration_witness(selected_launcher(install), review, paths[lang], row, saved)
		else:
			I["check_installation"](L, review, paths[lang], row, saved)
		if candidate and not relation:
			probe = D["structured_events"](raw, "release-paths")
			require(len(probe) == 1, "Missing staged hook path evidence")
			staged_paths_ok(row, probe[0])
		return row

	def twice(lang, label, install=mw, candidate=False):
		return I["stable_pair"](observe(lang, label + "-1", install, candidate),
			observe(lang, label + "-2", install, candidate))

	def relation_observations(label, install=mw, candidate=False):
		reviews = current()
		return {lang: I["actual_relation_witness"](observe(lang, label, install, candidate, relation=True))
			for lang in LANGS}

	def verify_target_protocol(install):
		require((relation_binding_protocol if migrating else retained_protocol)(selected_launcher(install)),
			"Exact target does not implement retained relation maintenance")

	def composer_install(dest, ref, lock, dev):
		for name in LOCK_FILES:
			require((dest / name).read_bytes() == git(mw, "show", ref + ":" + name), "Composer input differs: " + name)
		env = {k: v for k, v in os.environ.items() if k not in ("COMPOSER", "COMPOSER_VENDOR_DIR", "COMPOSER_NO_DEV")}
		env["COMPOSER_VENDOR_DIR"] = "vendor"
		os.umask(0o022)
		try:
			run("composer-install", [composer, "install", "--prefer-dist", "--no-interaction", "--no-progress"] +
				([] if dev else ["--no-dev"]), cwd=dest, env=env, timeout=1200)
		finally:
			os.umask(0o077)
		verify_composer(dest, lock, dev)
		for name in LOCK_FILES:
			require((dest / name).read_bytes() == git(mw, "show", ref + ":" + name), "Composer changed reviewed input: " + name)
		for file in (dest / "vendor/composer").glob("*.php"):
			require(os.fsencode(dest) not in file.read_bytes(), "Composer autoload contains staging path")

	def verify_composer(dest, lock, dev):
		verify_vendor(dest / "vendor", lock, dev)
		env = {k: v for k, v in os.environ.items() if k not in ("COMPOSER", "COMPOSER_VENDOR_DIR", "COMPOSER_NO_DEV")}
		env["COMPOSER_VENDOR_DIR"] = "vendor"
		run("composer-platform", [composer, "check-platform-reqs"] + ([] if dev else ["--no-dev"]), cwd=dest, env=env, timeout=120)
		# Check the actual autoloader's package map, not only installed.json.
		packages = lock["packages"] + (lock["packages-dev"] if dev else [])
		code = "require 'vendor/autoload.php'; $p=json_decode($argv[1],true,512,JSON_THROW_ON_ERROR); foreach($p as $n=>$v){if(!\\Composer\\InstalledVersions::isInstalled($n)||\\Composer\\InstalledVersions::getPrettyVersion($n)!==$v){exit(1);}}"
		run("composer-autoload", [php, "-d", "opcache.enable_cli=0", "-r", code,
			json.dumps({p["name"]: p["version"] for p in packages})], cwd=dest, timeout=120)

	def materialize(repo, ref, dest, omit_optional=False):
		# A temporary index avoids changing the live index or using export-ignore.
		entries = tree(repo, ref)
		export_index(repo, ref, dest, logs, git)
		for path, (mode, oid) in entries.items():
			file = dest / path
			if mode == "160000":
				sub = repo / path
				if omit_optional and path == "extensions/CrawlerProtection/build" and not (sub / ".git").exists():
					continue
				require((sub / ".git").exists() and git(sub, "rev-parse", "--show-toplevel").decode().strip() == str(sub),
					"Missing staged submodule: " + path)
				require(not git(sub, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=untracked"),
					"Dirty staged submodule: " + path)
				materialize(sub, oid, file)
			elif mode == "120000":
				require(file.is_symlink() and not os.path.isabs(os.readlink(file)) and file.resolve().is_relative_to(dest),
					"Unsafe staged symlink: " + path)
				raw = os.fsencode(os.readlink(file))
				require(hashlib.sha1(("blob %d\0" % len(raw)).encode() + raw).hexdigest() == oid, "Staged symlink differs")
			else:
				require(file.is_file() and not file.is_symlink() and I["blob_id"](file) == oid,
					"Staged file differs: " + path)

	def verify_staged(repo, ref, dest, omit_optional=False):
		for path, (mode, oid) in tree(repo, ref).items():
			file = dest / path
			if mode == "160000":
				sub = repo / path
				if omit_optional and path == "extensions/CrawlerProtection/build" and not (sub / ".git").exists():
					continue
				verify_staged(sub, oid, file)
			elif mode == "120000":
				require(file.is_symlink() and not os.path.isabs(os.readlink(file)) and file.resolve().is_relative_to(dest),
					"Staged symlink changed: " + path)
				raw = os.fsencode(os.readlink(file))
				require(hashlib.sha1(("blob %d\0" % len(raw)).encode() + raw).hexdigest() == oid, "Staged symlink changed")
			else:
				alias = omit_optional and path == "LocalSettingsHooks.php" and file.is_symlink() and file.resolve() == mw / path
				require(file.is_file() and (alias or not file.is_symlink()) and I["blob_id"](file) == oid,
					"Staged tracked file changed: " + path)

	def verify_candidate(stage):
		with timings.measure("stage-verification"):
			verify_staged(mw, target, stage, omit_optional=True)

	if not resume:
		clean()
		collisions()
		configuration = file_hashes(mw, CONFIGS)
		dev = verify_vendor(mw / "vendor", old_lock)
		old = current()
		relation = relation_protocol or native_transition or migrating
		before = {}
		for lang in LANGS:
			L["validate_review"](old[lang], lang, state, campaign)
			before[lang] = twice(lang, "before")
			if not relation:
				require(L["reviewed_runtime_matches"](old[lang], before[lang]), "Predecessor review differs: " + lang)
		relations_before = relation_observations("relation-before") if relation else None
		folder = new_folder()
		stage = private(folder / "candidate")
		print("PREPARING_EXACT_RELEASE=" + str(stage), flush=True)
		with timings.measure("materialize"):
			materialize(mw, target, stage, omit_optional=True)
		config_links(stage, mw, configuration)
		if composer_changed:
			composer_install(stage, target, new_lock, dev)
		else:
			with timings.measure("vendor-copy"):
				shutil.copytree(mw / "vendor", stage / "vendor", symlinks=True)
			verify_composer(stage, new_lock, dev)
		require((stage / "vendor").stat().st_dev == (mw / "vendor").stat().st_dev == folder.stat().st_dev,
			"Staged vendor and backup must be on the production filesystem")
		verify_candidate(stage)
		if relation:
			verify_target_protocol(stage)
		targets = {}
		for lang in LANGS:
			targets[lang] = twice(lang, "candidate", stage, True)
			stable_config(before[lang], targets[lang])
			print(json.dumps({"language": lang, "changed_runtime_parts": [k for k in before[lang]["runtime_parts"]
				if before[lang]["runtime_parts"][k] != targets[lang]["runtime_parts"][k]],
				"candidate_compatibility": targets[lang]["maintenance_compatibility_sha256"]}), flush=True)
		relations_target = relation_observations("relation-candidate", stage, True) if relation else None
		bindings = None
		if migrating:
			bindings = {lang: migration_witness(selected_launcher(stage), old[lang], paths[lang],
				observe(lang, "migration-candidate", stage, True, relation=True), states()[lang]) for lang in LANGS}
		elif relation and all("relation_binding" in saved for saved in states().values()):
			bindings = {lang: saved["relation_binding"] for lang, saved in states().items()}
		if relation:
			require(relations_before == relations_target, "Candidate relation installation or reader contract differs")
			require(relations_before["fr"]["database_sha256"] != relations_before["en"]["database_sha256"],
				"FR and EN must select distinct databases")
			print("PLAN=RETAINED_RELATIONS", flush=True)
		verify_candidate(stage)
		if capture_repair:
			require(D["neutral_release_observations"](old, before, targets),
				"Capture repair must preserve both exact reviewed runtimes; no handoff or checkout")
		if args.rehearse:
			if old_ref == target:
				require(all(before[lang] == targets[lang] for lang in LANGS), "Staged predecessor does not reproduce live runtime")
			require(current() == old and file_hashes(mw, CONFIGS) == configuration, "Predecessor changed during rehearsal")
			rehearsal = {"from": old_ref, "to": target, "before": before, "target": targets}
			if relation:
				rehearsal["relation"] = {"before": relations_before, "target": relations_target}
			if bindings is not None:
				rehearsal["bindings"] = bindings
			save(folder / "rehearsal.json", rehearsal)
			cleanup_stage(stage)
			print("REHEARSAL=COMPLETE; no deployment or approval", flush=True)
			return 0
		# The additional dispatcher scope is only a candidate until both
		# live/staged observation pairs and the exact approved runtime agree.
		# Otherwise use the existing reviewed transition, with no exception.
		if not relation_protocol and not native_transition and strict_neutral and is_static() and D["neutral_release_observations"](old, before, targets):
			print("PLAN=COMPATIBLE_STATIC_RELEASE", flush=True)
			approve_release(target, True, interactive=args.approval == "interactive")
			clean()
			collisions()
			require(current() == old and file_hashes(mw, CONFIGS) == configuration,
				"Predecessor changed during neutral release review")
			verify_candidate(stage)
			record = {"version": 1, "from": old_ref, "to": target,
				"before": before, "target": targets, "configuration": configuration,
				"reviews": {lang: T["digest"](old[lang]) for lang in LANGS}}
			approval = T["digest"](record)
			D["neutral_record_witnesses"](record, approval, old_ref, target, old,
				configuration, T["digest"])
			save(folder / "neutral-evidence.json", record)
			save(pending, {"kind": "static", "folder": folder.name, "runner": freeze(folder),
				"from": old_ref, "target": target, "neutral": approval})
			cleanup_stage(stage)
			print("PREPARATION=COMPLETE", flush=True)
			return 0
		classification = "RETAINED_RELATIONS" if relation else release_class(L, old, targets)
		if not relation:
			print("PLAN=" + classification, flush=True)
		# Ordinary command approval is limited to the already compatible
		# maintenance contract. A changed contract needs explicit review.
		print("Review exact code and CI: https://github.com/wikidebates/wikidebates-mediawiki-farm/compare/" +
			old_ref + "..." + target, flush=True)
		print("No schema migration will be run. Confirm only after reviewing the diff, component pins and tests.", flush=True)
		operator = approve_release(target, not migrating and classification in ("COMPATIBLE_APPLICATION", "RETAINED_RELATIONS"),
			interactive=args.approval == "interactive", exact_review=args.approval == "yes")
		clean()
		collisions()
		require(current() == old and file_hashes(mw, CONFIGS) == configuration, "Predecessor changed during review")
		# Save the verified prior vendor before Git can run a local post-merge
		# hook. An interrupted or already-updated tree is handled below.
		if composer_changed:
			shutil.copytree(mw / "vendor", folder / "vendor-before", symlinks=True)
			verify_vendor(folder / "vendor-before", old_lock, dev)
		prepared_vendor = vendor_digest(stage / "vendor") if composer_changed else None
		record = {"configuration": configuration, "dev": dev, "prepared_vendor": prepared_vendor,
			"before": before, "target": targets, "reviews": {}}
		if classification in ("COMPATIBLE_APPLICATION", "RETAINED_RELATIONS"):
			record["operator"] = operator
			if relation:
				record["relation"] = {"before": relations_before, "target": relations_target}
			if bindings is not None:
				record["bindings"] = bindings
			if migrating:
				record["migration"] = args.migrate_relation_binding_from
			manifest = retained_manifest(T, {"from": {"farm": old_ref, "core": old_core},
				"to": {"farm": target, "core": new_core}}, old, record)
			validate_retained_evidence(T, L, manifest, old, record, states())
			for lang in LANGS:
				save(folder / (lang + "-previous.json"), old[lang])
			print("REVIEWS=RETAIN_FR_EN", flush=True)
		else:
			new, evidence = {}, {}
			for lang in LANGS:
				ev = {"language": lang, "from": {"farm": old_ref, "core": old_core},
					"to": {"farm": target, "core": new_core}, "old": T["digest"](old[lang]),
					"configuration": configuration, "pins": new_pins, "candidate": targets[lang], "prepared_vendor": prepared_vendor,
					"operator": operator, "scope": "exact merged release with explicit command or interactive approval"}
				web = ev | {"kind": "web"}
				reader = ev | {"kind": "reader", "web_deployment_sha256": T["digest"](web)}
				new[lang] = old[lang] | {"maintenance_runtime_sha256": targets[lang]["runtime_sha256"],
					"maintenance_compatibility_sha256": targets[lang]["maintenance_compatibility_sha256"],
					"review_sha256": T["digest"](ev), "web_deployment_sha256": T["digest"](web),
					"reader_review_sha256": T["digest"](reader)}
				L["validate_review"](new[lang], lang, state, campaign)
				L["validate_handoff_pair"](old[lang], new[lang], lang)
				save(folder / (lang + "-previous.json"), old[lang])
				save(folder / (lang + "-review.json"), new[lang])
				evidence[lang] = {"maintenance": ev, "web": web, "reader": reader}
			manifest = T["validate_manifest"]({"version": 1, "from": {"farm": old_ref, "core": old_core},
				"to": {"farm": target, "core": new_core}, "old": {lang: T["digest"](old[lang]) for lang in LANGS},
				"next": {lang: T["digest"](new[lang]) for lang in LANGS}})
			record["reviews"] = evidence
		save(folder / "evidence.json", record)
		save(folder / "release.json", manifest)
		save(pending, {"kind": "reviewed", "folder": folder.name, "runner": freeze(folder), "approval": T["digest"](manifest)})
		print("PREPARATION=COMPLETE", flush=True)
		return 0
	else:
		stage = folder / "candidate"
		record = T["private_read"](folder / "evidence.json", load, 1024 * 1024)
		configuration, dev, prepared_vendor, before, targets, evidence = (record[k] for k in ("configuration", "dev", "prepared_vendor", "before", "target", "reviews"))
		old = {lang: T["private_read"](folder / (lang + "-previous.json"), load) for lang in LANGS}
		new = old if T["retains_review"](manifest) else {
			lang: T["private_read"](folder / (lang + "-review.json"), load) for lang in LANGS}

	require(manifest["from"] == {"farm": old_ref, "core": old_core} and manifest["to"] == {"farm": target, "core": new_core},
		"Recorded Git endpoints differ")
	retain = T["retains_review"](manifest)
	relation = retain and "relation" in record
	indexed_retained = relation and not migrating and all(L["stable_binding_present"](value) for value in states().values())
	require(migrating == ("migration" in record), "Migration approval scope differs")
	if retain:
		validate_retained_evidence(T, L, manifest, old, record, states())
	for lang in LANGS:
		L["validate_review"](old[lang], lang, state, campaign)
		if retain:
			continue
		L["validate_review"](new[lang], lang, state, campaign)
		L["validate_handoff_pair"](old[lang], new[lang], lang)
		require(T["digest"](old[lang]) == manifest["old"][lang] and T["digest"](new[lang]) == manifest["next"][lang],
			"Recorded review changed")
		for kind, key in (("maintenance", "review_sha256"), ("web", "web_deployment_sha256"), ("reader", "reader_review_sha256")):
			require(T["digest"](evidence[lang][kind]) == new[lang][key] and
				evidence[lang][kind]["candidate"] == targets[lang] and evidence[lang][kind]["configuration"] == configuration and
				evidence[lang][kind]["prepared_vendor"] == prepared_vendor,
				"Recorded independent evidence changed")
		require(L["reviewed_runtime_matches"](new[lang], targets[lang]), "Target digest differs")
		stable_config(before[lang], targets[lang])
	require(file_hashes(mw, CONFIGS) == configuration, "Configuration changed since approval")
	progress = T["load_progress"](state, manifest, load)
	completed = progress is None and head() == target
	if completed:
		progress = T["load_completed"](state, manifest, load)
		require(progress is not None and not T["exists"](state / T["HOLD"]), "Installed target without accepted receipt")
	T["check_checkout"](manifest, progress, pair())
	T["validate_active"](manifest, current(), progress)
	target_paths = {lang: folder / (lang + "-review.json") for lang in LANGS}
	T["validate_native_progress"](manifest, progress, current(), L["pending_handoff"](state), paths, new)
	clean(mixed=progress is not None and progress["phase"] == "revoked")
	if progress is None:
		collisions()
		for lang in LANGS:
			if retain:
				require(twice(lang, "revalidate-before-hold") == before[lang], "Retained predecessor evidence changed: " + lang)
			else:
				require(L["reviewed_runtime_matches"](old[lang], observe(lang, "revalidate-before-hold")), "Predecessor runtime changed before hold")
		verify_candidate(stage)
		if relation:
			verify_target_protocol(stage)
			require(relation_observations("relation-revalidate-before") == record["relation"]["before"] and
				relation_observations("relation-revalidate-candidate", stage, True) == record["relation"]["target"],
				"Retained relation proof changed before hold")
			if migrating:
				for lang in LANGS:
					row = observe(lang, "migration-before-hold", stage, True, relation=True)
					require(migration_witness(selected_launcher(stage), old[lang], paths[lang], row, states()[lang]) ==
						record["bindings"][lang], "Migration evidence changed before hold: " + lang)
		verify_vendor(mw / "vendor", old_lock, dev)
		if composer_changed:
			verify_vendor(folder / "vendor-before", old_lock, dev)
			verify_vendor(stage / "vendor", new_lock, dev)
			require(vendor_digest(stage / "vendor") == prepared_vendor, "Prepared vendor changed before revocation")

	def intent(required=False):
		value = L["pending_handoff"](state)
		if value is not None:
			T["expected_intent"](manifest, value, paths, new)
		elif required:
			raise RuntimeError("Missing native handoff")
		return value

	def positive(label, approval="maintain-reviewed-graph", extra=(), hold=None, seal=True):
		if indexed_retained and hold is not None and approval == "maintain-reviewed-graph" and not extra and seal:
			command = retained_deployment_command(base, hold)
		else:
			command = base + ["--reviewed-checkpoint-seconds", "300", "--confirm", approval, *D["MAINTENANCE_OPTIONS"], *extra]
			if hold is not None:
				command += ["--deployment-hold-id", hold]
				if relation and seal:
					command += ["--retain-review"]
		raw = run(label, command)
		if seal:
			require(D["published"](raw, int(time.time())), "Both certificates must be published")
			if relation:
				rows = D["structured_events"](raw, "reconciliation-start")
				require(len(rows) == 2 and all(row.get("relation_only_maintenance") is True and
					row.get("reviewed_maintenance") is True and row.get("previous_scan_complete") is True
					for row in rows), "Both retained relation renewals must be attested")

	def staged_command(lang, label, mode, confirm, extra=()):
		# Called only under the existing exclusive Farm lock, durable
		# deployment hold and native launcher lock. The candidate tree is
		# independently verified, and PHP acquires the native database lock.
		require(migrating and lock_mode == "exclusive" and T["exists"](state / T["HOLD"]),
			"Binding migration requires the approved deployment hold")
		settings = campaign["binding"]["config"][lang]
		maint = stage / CORE / "maintenance"
		env = os.environ | {"MW_INSTALL_PATH": str(stage), "WD_GRAPH_BASE_SETTINGS": settings["base"],
			"WD_GRAPH_SERVER": settings.get("server") or ""}
		command = [php, "-d", "opcache.enable_cli=0", str(maint / "RunArgumentGraphCampaign.php"),
			"--conf", str(maint / "ArgumentGraphSettings.php"), "--language", lang,
			"--campaign-id", campaign["tokens"][lang], "--mode", mode, "--confirm", confirm,
			"--expected-database", record["relation"]["target"][lang]["database_sha256"],
			"--state", str(state / (lang + ".json")), "--reviewed-maintenance-file", str(paths[lang]),
			*selectors[lang], *extra]
		return run(label + "-" + lang, command, cwd=stage, env=env, timeout=180)

	def migrate_bindings(hold):
		require(T["private_read"](state / T["HOLD"], load, 1024) == {"version": 1, "id": hold},
			"Exact migration hold differs")
		verify_candidate(stage)
		verify_target_protocol(stage)
		with T["campaign_lock"](state):
			migrate_reviewed_bindings(record["bindings"], states,
				lambda lang: migration_witness(selected_launcher(stage), old[lang], paths[lang],
					observe(lang, "migration-revalidate", stage, True, relation=True), states()[lang]),
				lambda lang: D["structured_events"](staged_command(lang, "migrate-binding", "migrate-relation-binding",
					"migrate-reviewed-relation-binding", ["--observe-legacy-sql-version", record["migration"]]),
					"relation-binding-migrated"))
		print("RELATION_BINDING=FR_EN_MIGRATED", flush=True)

	def revoke(label):
		if migrating and head(core) != new_core:
			verify_candidate(stage)
			with T["campaign_lock"](state):
				require(all(states()[lang].get("relation_binding") == record["bindings"][lang] for lang in LANGS),
					"Both migrated bindings required before revocation")
				raw = b"\n".join(staged_command(lang, label, "maintain-reviewed", "revoke-reviewed-graph",
					["--reviewed-checkpoint-seconds", "0"]) for lang in LANGS)
		elif indexed_retained and label == "revoke-predecessor":
			hold = T["private_read"](state / T["HOLD"], load, 1024)["id"]
			raw = run(label, retained_deployment_command(base, hold, suspend=True))
		else:
			raw = run(label, base + ["--reviewed-checkpoint-seconds", "0", "--confirm", "revoke-reviewed-graph"])
		require(D["revoked"](raw), "Exact revocation failed")
		print("CHECKPOINTS=REVOKED", flush=True)

	def stage_native(hold):
		require(pair() == manifest["from"] and current() == old, "Predecessor differs")
		if retain:
			require(intent() is None, "Retained release cannot have a native handoff")
			for lang in LANGS:
				require(twice(lang, "stage-before") == before[lang], "Retained predecessor evidence changed: " + lang)
			if relation:
				require(relation_observations("relation-stage-before") == record["relation"]["before"],
					"Retained predecessor relation changed")
			if migrating:
				migrate_bindings(hold)
			return
		if intent() is None:
			for lang in LANGS:
				require(L["reviewed_runtime_matches"](old[lang], observe(lang, "stage-before")), "Predecessor drift")
			positive("stage-native", "stage-reviewed-graph-handoff", ["--stage-review-handoff",
				"--fr-next-review", str(target_paths["fr"]), "--en-next-review", str(target_paths["en"])], hold, False)
		intent(True)

	def checkout():
		clean(mixed=True)
		collisions()
		if head() == old_ref:
			if reconcile_hook:
				# Git refuses an unstaged edit even when it equals the incoming
				# blob. Stage only the exact reviewed object, never rewrite PHP.
				reconciled_hook_status(git, mw, old_ref, target, old_ref, mixed=True)
				mode, oid = new_tree["LocalSettingsHooks.php"]
				git(mw, "update-index", "--cacheinfo", mode + "," + oid + ",LocalSettingsHooks.php")
				clean(mixed=True)
			run("checkout-farm", ["git", "-c", "core.hooksPath=/dev/null", "-c", "submodule.recurse=false", "merge", "--ff-only", "--no-overwrite-ignore", target])
		for path in sorted(changed_pins):
			if head(mw / path) == old_pins[path]:
				run("checkout-" + path.replace("/", "-"), ["git", "-c", "core.hooksPath=/dev/null", "submodule", "update", "--checkout", "--no-fetch", "--", path])
			require(head(mw / path) == new_pins[path], "Submodule differs: " + path)
		require(file_hashes(mw, CONFIGS) == configuration, "Configuration changed during checkout")
		if composer_changed:
			retained = Path(tempfile.mkdtemp(prefix="vendor-recovery-", dir=folder))
			def build(which):
				ref, lock = (old_ref, old_lock) if which == "old" else (target, new_lock)
				dest = private(retained / which)
				# Composer's own hooks only need its exact source and lock.
				for name in LOCK_FILES:
					(dest / name).write_bytes(git(mw, "show", ref + ":" + name))
				for name, (mode, oid) in tree(mw, ref).items():
					if name.startswith("includes/composer/"):
						require(mode in ("100644", "100755"), "Unexpected Composer helper type")
						path = dest / name
						path.parent.mkdir(parents=True, exist_ok=True)
						path.write_bytes(git(mw, "show", ref + ":" + name))
				composer_install(dest, ref, lock, dev)
				return dest / "vendor"
			replace_vendor(mw / "vendor", folder / "vendor-before", stage / "vendor", old_lock, new_lock,
				dev, retained, build, prepared_vendor)
		verify_composer(mw, new_lock, dev)
		clean()
		require(pair() == manifest["to"], "Target checkout differs")
		print("COMPOSER=LOCKED_VERIFIED", flush=True)

	def select(hold):
		intent(not retain)
		for lang in LANGS:
			actual = twice(lang, "installed")
			expected = targets[lang]
			keys = ("runtime_sha256", "maintenance_compatibility_sha256", "runtime_parts")
			require(actual == expected if retain else all(actual[k] == expected[k] for k in keys),
				"Installed runtime differs from independently reviewed candidate: " + lang)
			print("TARGET_" + lang.upper() + "=OK", flush=True)
		if relation:
			verify_target_protocol(mw)
			require(relation_observations("relation-installed") == record["relation"]["target"],
				"Installed relation evidence differs from reviewed candidate")
		if not retain and current() != new:
			positive("select-native", "select-reviewed-graph-handoff", ["--select-review-handoff", "forward"], hold)
		require(current() == new, "Selected review differs")
		intent(not retain)

	def api(lang, label, params):
		cmd = [curl, "-fsS", "--max-time", "25", "--proto", "=https", "--header", "Cache-Control: no-cache",
			"https://" + lang + ".wikidebates.org/w/api.php"]
		for k, v in {"format": "json", "formatversion": "2", **params}.items():
			cmd += ["--data-urlencode", k + "=" + str(v)]
		return json.loads(run(label + "-" + lang, cmd, timeout=30))

	def canaries():
		pages = {"fr": "L'espéranto doit-il devenir la langue universelle ?"}
		members = api("en", "sample", {"action": "query", "list": "categorymembers", "cmtitle": "Category:Debates",
			"cmnamespace": "0", "cmtype": "page", "cmlimit": 10})
		pages["en"] = next((p["title"] for p in members.get("query", {}).get("categorymembers", [])
			if p.get("ns") == 0 and not re.search(r"[|{}<>\r\n]", p["title"])), "")
		require(pages["en"], "No English public debate sample")
		bad = []
		for lang in LANGS:
			checks = [("recent", "{{#recentdebatechanges:page=" + pages[lang] + "|limit=100}}", {"onglet-externe", "aucun-contenu"})]
			checks += [(m, "{{#recentdebates:" + m + "|limit=5|publish=no}}", {"wk-recent-debates-list", "aucun-contenu"})
				for m in ("modified", "active")]
			for label, text, markers in checks:
				try:
					ok = D["panel_available"](api(lang, label, {"action": "parse", "contentmodel": "wikitext", "text": text,
						"prop": "text", "usearticle": 1, "redirects": 1, "useskin": "vector", "uselang": lang}), markers)
				except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
					ok = False
				print("HTTP_" + lang.upper() + "_" + label.upper() + ("=OK" if ok else "=FAILED"), flush=True)
				if not ok:
					bad.append(lang + "/" + label)
		for lang in ALL_LANGS:
			try:
				ok = api(lang, "version", {"action": "query", "meta": "siteinfo", "siprop": "general"})["query"]["general"]["generator"] == "MediaWiki " + new_version
			except (RuntimeError, ValueError, KeyError, OSError, subprocess.SubprocessError):
				ok = False
			print("HTTP_" + lang.upper() + "_VERSION=" + (new_version if ok else "FAILED"), flush=True)
			if not ok:
				bad.append(lang + "/version")
		return bad

	def accept(hold=None):
		if retain:
			verify_completed()
			# Also revalidate a resumed selected phase before publishing.
			for lang in LANGS:
				require(twice(lang, "verify-retained") == targets[lang], "Retained target evidence changed: " + lang)
			if relation:
				verify_target_protocol(mw)
				require(relation_observations("relation-renew-target") == record["relation"]["target"],
					"Retained target relation changed")
		positive("renew-target", hold=hold)
		bad = canaries()
		if bad:
			positive("renew-retry", hold=hold)
			bad = canaries()
		require(not bad, "HTTP acceptance failed: " + ", ".join(bad))
		if intent() is not None:
			positive("complete-native", "complete-reviewed-graph-handoff", ["--complete-review-handoff"], hold)

	def verify_completed():
		clean()
		require(pair() == manifest["to"] and current() == new and intent() is None, "Target handoff incomplete")
		require(file_hashes(mw, CONFIGS) == configuration, "Configuration differs")
		verify_vendor(mw / "vendor", new_lock, dev)

	if completed:
		verify_completed()
		accept()
	else:
		T["coordinate"](state, manifest, progress, load, save, private, {"stage": stage_native, "revoke": revoke,
			"checkout": checkout, "select": select, "accept": accept, "verify_completed": verify_completed})
	verify_completed()
	require(T["load_completed"](state, manifest, load) is not None, "Missing durable acceptance")
	with timings.measure("cleanup-stage"):
		cleanup_stage(stage)
	pending.unlink()
	T["sync_directory"](root)
	cron_diagnostic()
	print("MEDIAWIKI=" + new_version, flush=True)
	print("DEPLOYMENT=COMPLETE", flush=True)
	return 0


def confirm(target, message):
	print(message, flush=True)
	phrase = "DEPLOYER " + target[:12]
	with open("/dev/tty", "w", encoding="utf-8") as tty:
		tty.write("Saisir " + phrase + " pour approuver : ")
	with open("/dev/tty", "r", encoding="utf-8") as tty:
		require(tty.readline().strip() == phrase, "Approval declined; no live checkout changed")


if __name__ == "__main__":
	try:
		sys.exit(main())
	except (RuntimeError, ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
		print("STOP: " + (type(error).__name__ if isinstance(error, subprocess.SubprocessError) else str(error)),
			file=sys.stderr, flush=True)
		sys.exit(1)
