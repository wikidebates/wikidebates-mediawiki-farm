import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

M = runpy.run_path(str(Path(__file__).resolve().parents[2] / "maintenance/updateWikidebates.py"))
OLD = {"packages": [{"name": "a/b", "version": "1.0", "source": {"reference": "old"}}], "packages-dev": []}
NEW = {"packages": [{"name": "a/b", "version": "1.1", "source": {"reference": "new"}}], "packages-dev": []}


def put(path, state):
	if state == "ABSENT":
		return
	path.mkdir()
	(path / "composer").mkdir()
	packages = (OLD if state == "OLD" else NEW)["packages"]
	if state == "OTHER":
		packages = [{"name": "other", "version": "9"}]
	(path / "composer/installed.json").write_text(json.dumps({"packages": packages, "dev": False}))
	(path / "marker").write_text(path.name)


class RetainedDeployment(unittest.TestCase):
	def test_retained_companion_commands_reuse_exact_hold_and_selectors(self):
		base = ["python3", "/installed/maintenance/runArgumentGraphCampaign.py", "--mode", "maintain-reviewed",
			"--fr-review", "/private/fr-review.json", "--en-review", "/private/en-review.json"]
		hold = "1" * 32
		command = M["retained_deployment_command"](base, hold, suspend=True)
		self.assertEqual(command, [base[0], "/installed/maintenance/runArgumentGraphDependencyObservation.py",
			*base[2:], "--deployment-hold-id", hold, "--reviewed-checkpoint-seconds", "0", "--confirm", "suspend-reviewed-graph"])
		command = M["retained_deployment_command"](base, hold)
		self.assertEqual(command, [base[0], "/installed/maintenance/runArgumentGraphDependencyObservation.py",
			*base[2:], "--deployment-hold-id", hold, "--reviewed-checkpoint-seconds", "300",
			"--confirm", "maintain-reviewed-graph-observation", "--maintain-dependency-observation", *M["D"]["MAINTENANCE_OPTIONS"]])


class VendorRecovery(unittest.TestCase):
	def exercise(self, states, interrupt=False):
		with tempfile.TemporaryDirectory() as temp:
			root = Path(temp)
			live, backup, stage = [root / n for n in ("vendor", "backup", "candidate")]
			retained = root / "retained"
			retained.mkdir()
			for path, state in zip((live, backup, stage), states):
				put(path, state)
			def build(which):
				result = retained / ("build-" + which)
				put(result, "OLD" if which == "old" else "TARGET")
				return result
			def call():
				with contextlib.redirect_stdout(io.StringIO()):
					M["replace_vendor"](live, backup, stage, OLD, NEW, False, retained, build)
			if interrupt:
				rename = os.rename
				def fail(source, dest):
					if source == stage and dest == live:
						raise OSError("interrupted")
					return rename(source, dest)
				with patch("os.rename", side_effect=fail), self.assertRaises(OSError):
					call()
				self.assertEqual(M["vendor_state"](live, OLD, NEW, False), "OLD")
				return
			call()
			self.assertEqual(M["vendor_state"](live, OLD, NEW, False), "TARGET")
			self.assertEqual(M["vendor_state"](backup, OLD, NEW, False), "OLD")
			for path, state in zip((live, backup, stage), states):
				if state != "ABSENT":
					self.assertIn(path.name, [p.read_text() for p in root.rglob("marker")])

	def test_initial(self):
		self.exercise(("OLD", "ABSENT", "TARGET"))

	def test_hook_already_installed_target(self):
		self.exercise(("TARGET", "ABSENT", "TARGET"))

	def test_interrupted_swap(self):
		self.exercise(("ABSENT", "OLD", "TARGET"))

	def test_completed_swap(self):
		self.exercise(("TARGET", "OLD", "ABSENT"))

	def test_incomplete_candidate(self):
		self.exercise(("OTHER", "ABSENT", "OTHER"))

	def test_missing_trees(self):
		self.exercise(("ABSENT", "ABSENT", "ABSENT"))

	def test_same_packages_autoload_changes(self):
		with tempfile.TemporaryDirectory() as temp:
			root = Path(temp)
			live, backup, stage, retained = (root / n for n in ("live", "backup", "stage", "retained"))
			put(live, "OLD")
			put(backup, "OLD")
			put(stage, "OLD")
			retained.mkdir()
			expected = M["vendor_digest"](stage)
			def unexpected(which):
				self.fail("Should not rebuild")
			with contextlib.redirect_stdout(io.StringIO()):
				M["replace_vendor"](live, backup, stage, OLD, OLD, False, retained, unexpected, expected)
				self.assertEqual(M["vendor_digest"](live), expected)
				self.assertEqual((backup / "marker").read_text(), "backup")
				M["replace_vendor"](live, backup, stage, OLD, OLD, False, retained, unexpected, expected)
			self.assertTrue((retained / "previous-live" / "marker").exists())

	def test_rename_restoration(self):
		self.exercise(("OLD", "ABSENT", "TARGET"), True)


class Admission(unittest.TestCase):
	def test_reviewed_launcher_transition_is_exact_and_one_time(self):
		f = M["launcher_transition_allowed"]
		old = "c0134f7f0b1bdae992b7d4f49a28131a2ca32a0a"
		new = "10775cc2d8df3306e1e4b682dc69f19efd9a8b23"
		a = ("100644", "17156511824cf5f019f3b148161650b5f50c97f7")
		b = ("100644", "9f3c3e09a9020ba3604889339585b9ac84625998")
		self.assertTrue(f(old, new, a, b, exact_review=True, only_core=True))
		self.assertTrue(f(new, new, b, b, exact_review=False, only_core=False))
		for pair in ((old, new, a, b, False, True), (old, new, a, b, True, False),
			(new, old, b, a, True, True), (old, "0"*40, a, b, True, True),
			(old, new, a, ("100755", b[1]), True, True),
			(old, new, None, b, True, True), (old, new, a, ("100644", "0"*40), True, True),
			(old, new, None, None, True, True)):
			with self.subTest(pair=pair):
				self.assertFalse(f(*pair[:4], exact_review=pair[4], only_core=pair[5]))

	def test_capture_repair_scope_is_exact_and_refuses_mixed_changes(self):
		d = M["D"]
		def change(path, old, new, mode="100644"):
			return (":" + mode + " " + mode + " " + old + " " + new + " M\0" + path + "\0").encode()
		core = change(d["CAPTURE_LAUNCHER"], d["CAPTURE_LAUNCHER_OLD"], d["CAPTURE_LAUNCHER_NEW"])
		farm = change(M["CORE"], "a" * 40, "b" * 40, "160000")
		form = change(d["FORM_WARNING"], d["FORM_WARNING_OLD"], d["FORM_WARNING_NEW"])
		f = d["capture_repair_release"]
		self.assertTrue(f(farm + form, core))
		self.assertTrue(f(farm, core))
		self.assertFalse(f(farm, core.replace(d["CAPTURE_LAUNCHER_NEW"].encode(), b"c" * 40)))
		self.assertFalse(f(farm + form.replace(d["FORM_WARNING_NEW"].encode(), b"c" * 40), core))
		self.assertFalse(f(farm + change("LocalSettings.php", "a" * 40, "b" * 40), core))
		self.assertFalse(f(farm + change("extensions/Other", "a" * 40, "b" * 40, "160000"), core))
		self.assertFalse(f(farm, core + change("src/ArgumentGraph/GraphStore.php", "a" * 40, "b" * 40)))
		self.assertFalse(f(b"", core))

	def test_static(self):
		self.assertTrue(M["static_release"]([("docs/example.md", "100644", "100644")], [], set()))
		self.assertFalse(M["static_release"]([], [], {"extensions/Foo"}))
		self.assertFalse(M["static_release"]([("includes/User.php", "100644", "100644")], [], set()))
		core = M["CORE"]
		link = [(core, "160000", "160000")]
		self.assertTrue(M["static_release"](link, [("modules/main.js", "100644", "100644")], {core}))
		self.assertTrue(M["static_release"](link, [], {core}))
		self.assertFalse(M["static_release"](link, None, {core}))
		self.assertFalse(M["static_release"](link, [("src/Graph.php", "100644", "100644")], {core}))
		self.assertFalse(M["static_release"](link, [("extension.json", "100644", "100644")], {core}))

	def test_neutral_dispatcher_scope_requires_raw_and_unchanged_pins(self):
		d = M["D"]
		path = sorted(d["DISPATCHER_STATIC_AUX"])[0]
		raw = (":100644 100644 " + "a" * 40 + " " + "b" * 40 + " M\0" + path + "\0").encode()
		entries = d["changes"](raw)
		self.assertFalse(M["static_release"](entries, [], set()))
		self.assertTrue(M["static_release"](entries, [], set(), farm_raw=raw))
		self.assertFalse(M["static_release"](entries, [], {"skins/Vector"}, farm_raw=raw))
		# Even an otherwise eligible Core frontend change is not part of
		# the additional neutral dispatcher scope.
		mixed = raw + (":160000 160000 " + "a" * 40 + " " + "b" * 40 +
			" M\0" + M["CORE"] + "\0").encode()
		self.assertFalse(M["static_release"](d["changes"](mixed),
			[("modules/main.js", "100644", "100644")], {M["CORE"]}, farm_raw=mixed))

	def test_schema(self):
		self.assertEqual(M["migration_paths"]([("sql/tables.sql", "100644", "100644"),
			("includes/config-schema.php", "100644", "100644"), ("docs/schema.md", "100644", "100644")]), ["sql/tables.sql"])
		self.assertEqual(M["migration_paths"]([(".gitmodules", "100644", "100644")]), [".gitmodules"])

	def test_observation_schema_admission_only_for_exact_core_delta(self):
		d = M["D"]
		core = M["CORE"]
		blobs = d["OBSERVATION_SCHEMA_BLOBS"]
		def addition(path, sha, mode="100644"):
			return (":000000 " + mode + " " + "0" * 40 + " " + sha + " A\0" + path + "\0").encode()
		raw = b"".join(addition(path, sha) for path, sha in blobs.items())
		entries = d["changes"](raw)
		check = M["migration_paths"]
		self.assertEqual(check(entries, component=core, raw=raw), [])
		self.assertEqual(set(check(entries)), set(blobs))
		self.assertEqual(set(check(entries, component=core)), set(blobs))
		self.assertEqual(set(check(entries, raw=raw)), set(blobs))
		self.assertEqual(set(check(entries, component="extensions/Other", raw=raw)), set(blobs))
		self.assertFalse(M["static_release"]([(core, "160000", "160000")], entries, {core}))
		with self.assertRaises(RuntimeError):
			check([], component=core, raw=raw)
		path, sha = next(iter(blobs.items()))
		for invalid in (raw.replace(sha.encode(), b"f" * 40),
			raw.replace(sha.encode(), sha[:7].encode()),
			raw.replace(addition(path, sha), addition(path, sha, "100755")),
			raw.replace(addition(path, sha), addition(path, sha, "120000")),
			raw.replace(addition(path, sha), b""),
			raw + addition("sql/mysql/unrelated.sql", "1" * 40)):
			self.assertTrue(check(d["changes"](invalid), component=core, raw=invalid))
		# An admitted definition set does not authorize other migration paths.
		vendor = raw + addition("vendor/other.php", "2" * 40)
		self.assertEqual(check(d["changes"](vendor), component=core, raw=vendor), ["vendor/other.php"])
		edit = (":100644 100644 " + sha + " " + "3" * 40 + " M\0" + path + "\0").encode()
		self.assertEqual(check(d["changes"](edit), component=core, raw=edit), [path])

	def test_native_witness_definition_only_for_exact_interlanguage_addition(self):
		d = M["D"]
		component = "extensions/Interlanguage"
		path = "sql/mysql/tables-generated-native-witness.sql"
		sha = "45e97bc0bc8fe26554d7692bf2679aa20905d88c"
		def addition(name, blob, mode="100644"):
			return (":000000 " + mode + " " + "0" * 40 + " " + blob + " A\0" + name + "\0").encode()
		raw = addition(path, sha)
		entries = d["changes"](raw)
		check = M["migration_paths"]
		self.assertEqual(check(entries, component=component, raw=raw), [])
		self.assertEqual(check(entries, component=component), [path])
		self.assertEqual(check(entries, raw=raw), [path])
		self.assertEqual(check(entries, component=M["CORE"], raw=raw), [path])
		self.assertEqual(check(entries, component="extensions/Other", raw=raw), [path])
		self.assertFalse(M["static_release"]([(component, "160000", "160000")], entries, {component}))
		with self.assertRaises(RuntimeError):
			check([], component=component, raw=raw)
		for invalid in (addition(path, "f" * 40), addition(path, sha[:7]),
			addition(path, sha, "100755"), addition(path, sha, "120000"),
			raw + addition("sql/mysql/unrelated.sql", "1" * 40),
			(":100644 100644 " + sha + " " + "3" * 40 + " M\0" + path + "\0").encode(),
			(":100644 000000 " + sha + " " + "0" * 40 + " D\0" + path + "\0").encode()):
			self.assertIn(path, check(d["changes"](invalid), component=component, raw=invalid))
		mixed = raw + addition("vendor/other.php", "2" * 40)
		self.assertEqual(check(d["changes"](mixed), component=component, raw=mixed), ["vendor/other.php"])

	def test_version(self):
		self.assertEqual(M["version"](b"define( 'MW_VERSION', '1.43.14' );"), "1.43.14")
		with self.assertRaises(RuntimeError):
			M["version"](b"define( 'MW_VERSION', '1.44.0' );")

	def test_staged_paths(self):
		M["staged_paths_ok"]({"runtime_sha256": "a"}, {"runtime_sha256": "a", "staged_closure_paths": 0, "staged_setting_paths": 0})
		with self.assertRaises(RuntimeError):
			M["staged_paths_ok"]({"runtime_sha256": "a"}, {"runtime_sha256": "a", "staged_closure_paths": 1, "staged_setting_paths": 0})
		with self.assertRaises(RuntimeError):
			M["staged_paths_ok"]({"runtime_sha256": "a"}, {"runtime_sha256": "b", "staged_closure_paths": 0, "staged_setting_paths": 0})

	def test_setting_path_and_config_change(self):
		with self.assertRaises(RuntimeError):
			M["staged_paths_ok"]({"runtime_sha256": "a"}, {"runtime_sha256": "a",
				"staged_closure_paths": 0, "staged_setting_paths": 1})
		one = {"runtime_parts": {"settings_sha256": "old", "native_config_sha256": "same"}}
		two = {"runtime_parts": {"settings_sha256": "new", "native_config_sha256": "same"}}
		M["stable_config"](one, two)
		two["runtime_parts"]["native_config_sha256"] = "different"
		with self.assertRaises(RuntimeError):
			M["stable_config"](one, two)

	def test_config_links(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			live, stage = root / "live", root / "stage"
			live.mkdir()
			stage.mkdir()
			for name in M["CONFIGS"]:
				(live / name).write_text(name)
			(stage / "LocalSettingsHooks.php").write_text("LocalSettingsHooks.php")
			M["config_links"](stage, live, M["file_hashes"](live, M["CONFIGS"]))
			for name in M["CONFIGS"]:
				self.assertEqual((stage / name).resolve(), live / name)

	def test_real_git_export_excludes_private_files_and_preserves_index(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			repo = root / "repo"
			repo.mkdir()
			def git(where, *cmd, env=None):
				return subprocess.check_output(["git", "-C", str(where), *cmd], env=env, stderr=subprocess.DEVNULL)
			git(repo, "init", "-q")
			git(repo, "config", "user.name", "Test")
			git(repo, "config", "user.email", "test@example.invalid")
			(repo / ".gitattributes").write_text("public.php export-ignore\n")
			(repo / ".gitignore").write_text("LocalSettings.php\n")
			(repo / "public.php").write_text("<?php echo 1;\n")
			git(repo, "add", ".")
			git(repo, "commit", "-qm", "initial")
			(repo / "LocalSettings.php").write_text("private")
			(repo / "public.php").write_text("<?php echo 2;\n")
			before = git(repo, "status", "--porcelain")
			index = (repo / ".git/index").read_bytes()
			dest = root / "stage"
			M["export_index"](repo, "HEAD", dest, root, git)
			self.assertEqual((dest / "public.php").read_text(), "<?php echo 1;\n")
			self.assertFalse((dest / "LocalSettings.php").exists())
			self.assertEqual((repo / ".git/index").read_bytes(), index)
			self.assertEqual(git(repo, "status", "--porcelain"), before)

	def test_php_reflection_uses_canonical_hook_source(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			live, stage = root / "live", root / "stage"
			live.mkdir()
			stage.mkdir()
			(live / "hooks.php").write_text("<?php function hookFixture() { return function() {}; }\n")
			(stage / "hooks.php").symlink_to(live / "hooks.php")
			result = subprocess.check_output(["php", "-r",
				"require $argv[1]; echo (new ReflectionFunction(hookFixture()))->getFileName();", str(stage / "hooks.php")])
			self.assertEqual(result.decode(), str(live / "hooks.php"))

	def test_invalid_tree(self):
		with self.assertRaises(RuntimeError):
			M["tree_entries"](b"100644 blob " + b"a"*40 + b"\t../escape\0")



class HookReconciliation(unittest.TestCase):
	def test_exact_hook_adoption_and_resume(self):
		with tempfile.TemporaryDirectory() as temp:
			root = Path(temp).resolve()
			name = "LocalSettingsHooks.php"
			path = root / name
			def git(where, *cmd):
				return subprocess.check_output(["git", "-C", str(where), *cmd], stderr=subprocess.DEVNULL)
			git(root, "init", "-q")
			git(root, "config", "user.name", "Test")
			git(root, "config", "user.email", "test@example.invalid")
			path.write_bytes(b"old")
			git(root, "add", name)
			git(root, "commit", "-qm", "old")
			old = git(root, "rev-parse", "HEAD").decode().strip()
			path.write_bytes(b"new")
			git(root, "commit", "-qam", "new")
			target = git(root, "rev-parse", "HEAD").decode().strip()
			git(root, "checkout", "-q", old)
			check = M["reconciled_hook_status"]
			with self.assertRaises(RuntimeError):
				check(git, root, old, target, old)
			path.write_bytes(b"new")
			self.assertEqual(check(git, root, old, target, old), b" M LocalSettingsHooks.php\n")
			path.chmod(0o755)
			with self.assertRaises(RuntimeError):
				check(git, root, old, target, old)
			path.chmod(0o644)
			path.write_bytes(b"unreviewed")
			with self.assertRaises(RuntimeError):
				check(git, root, old, target, old)
			git(root, "add", name)
			path.write_bytes(b"new")
			with self.assertRaises(RuntimeError):
				check(git, root, old, target, old, True)
			git(root, "reset", "-q", "HEAD", "--", name)
			blob = git(root, "rev-parse", target + ":" + name).decode().strip()
			git(root, "update-index", "--cacheinfo", "100644," + blob + "," + name)
			with self.assertRaises(RuntimeError):
				check(git, root, old, target, old)
			self.assertEqual(check(git, root, old, target, old, True), b"M  LocalSettingsHooks.php\n")
			git(root, "merge", "--ff-only", target)
			self.assertEqual(check(git, root, old, target, target), b"")
			self.assertEqual(path.read_bytes(), b"new")
			self.assertEqual(git(root, "status", "--porcelain"), b"")


class CommandPolicy(unittest.TestCase):
	def test_ordinary_approval_never_opens_tty(self):
		target = "a" * 40
		with patch("builtins.open", side_effect=AssertionError("unexpected tty")), contextlib.redirect_stdout(io.StringIO()):
			self.assertEqual(M["approve_release"](target, True), "ordinary-command:" + target)
			with self.assertRaisesRegex(RuntimeError, "Graph compatibility changed"):
				M["approve_release"](target, False)
			self.assertEqual(M["approve_release"](target, False, exact_review=True), "explicit-exact-command:" + target)

	def test_combined_checkout_identity_with_real_git(self):
		with tempfile.TemporaryDirectory() as temp:
			root = Path(temp).resolve()
			def git(where, *cmd):
				return subprocess.check_output(["git", "-C", str(where), *cmd], stderr=subprocess.DEVNULL)
			git(root, "init", "-q")
			git(root, "config", "user.name", "Test")
			git(root, "config", "user.email", "test@example.invalid")
			git(root, "commit", "--allow-empty", "-qm", "test")
			self.assertEqual(M["checkout_identity"](git, root), git(root, "rev-parse", "HEAD").decode().strip())
			child = root / "not-a-repository"
			child.mkdir()
			with self.assertRaises(RuntimeError):
				M["checkout_identity"](git, child)

	def test_graph_classification_requires_both_wikis(self):
		match = lambda review, observation: review["compat"] == observation["compat"]
		launcher = {"reviewed_runtime_matches": match}
		reviews = {lang: {"compat": lang} for lang in M["LANGS"]}
		self.assertEqual(M["release_class"](launcher, reviews, reviews), "COMPATIBLE_APPLICATION")
		self.assertEqual(M["release_class"](launcher, reviews, reviews | {"en": {"compat": "other"}}),
			"GRAPH_RECERTIFICATION")

	def test_retained_evidence_is_bound_and_requires_bilingual_compatibility(self):
		transition = runpy.run_path(str(Path(__file__).resolve().parents[2] / "maintenance/GraphReleaseTransition.py"))
		launcher = {"reviewed_runtime_matches": lambda review, observation: review["compat"] == observation["compat"]}
		old = {lang: {"compat": lang} for lang in M["LANGS"]}
		before = {lang: {"compat": lang, "runtime_parts": {"native_config_sha256": "same"},
			"runtime_sha256": "old"} for lang in M["LANGS"]}
		targets = {lang: before[lang] | {"runtime_sha256": "new"} for lang in M["LANGS"]}
		endpoints = {"from": {"farm": "a" * 40, "core": "b" * 40},
			"to": {"farm": "c" * 40, "core": "d" * 40}}
		record = {"configuration": {}, "dev": False, "prepared_vendor": None, "before": before,
			"target": targets, "reviews": {}, "operator": "ordinary-command:" + endpoints["to"]["farm"]}
		manifest = M["retained_manifest"](transition, endpoints, old, record)
		check = M["validate_retained_evidence"]
		check(transition, launcher, manifest, old, record)
		self.assertEqual(manifest["old"], manifest["next"])
		for changed in (record | {"dev": True}, record | {"prepared_vendor": "foreign"},
			record | {"operator": "interactive:" + "e" * 40},
			record | {"target": targets | {"en": targets["en"] | {"compat": "different"}}},
			record | {"target": targets | {"fr": targets["fr"] | {"runtime_parts": {"native_config_sha256": "different"}}}}):
			with self.assertRaises(RuntimeError):
				check(transition, launcher, manifest, old, changed)
		# Even a newly hashed record cannot authorize drift, foreign approval, or native semantics.
		for changed in (record | {"operator": "ordinary-command:" + "e" * 40},
			record | {"target": targets | {"en": targets["en"] | {"compat": "different"}}},
			record | {"target": targets | {"fr": targets["fr"] | {"runtime_parts": {"native_config_sha256": "different"}}}}):
			with self.assertRaises(RuntimeError):
				check(transition, launcher, M["retained_manifest"](transition, endpoints, old, changed), old, changed)


	def test_retained_relations_require_both_same_proven_installations_not_runtime(self):
		transition = runpy.run_path(str(Path(__file__).resolve().parents[2] / "maintenance/GraphReleaseTransition.py"))
		launcher = {"reviewed_runtime_matches": lambda *args: False}
		old = {lang: {"database_sha256": lang, "schema_sha256": {"schema": "same"}} for lang in M["LANGS"]}
		before = {lang: {"runtime_parts": {"native_config_sha256": "same"}, "runtime_sha256": "old"}
			for lang in M["LANGS"]}
		target = {lang: before[lang] | {"runtime_sha256": "different"} for lang in M["LANGS"]}
		relation = {lang: old[lang] | {"relation_only_maintenance": True,
			"configured_review_descriptor_sha256": transition["digest"](old[lang]),
			"configured_review_source_sha256": "a" * 64, "capture_sha256": "b" * 64} for lang in M["LANGS"]}
		endpoints = {"from": {"farm": "a" * 40, "core": "b" * 40},
			"to": {"farm": "c" * 40, "core": "d" * 40}}
		record = {"configuration": {}, "dev": False, "prepared_vendor": None, "before": before,
			"target": target, "reviews": {}, "operator": "ordinary-command:" + endpoints["to"]["farm"],
			"relation": {"before": relation, "target": relation}}
		validate = M["validate_retained_evidence"]
		def check(value):
			validate(transition, launcher, M["retained_manifest"](transition, endpoints, old, value), old, value)
		check(record)
		for bad in ({"relation_only_maintenance": False}, {"database_sha256": "foreign"},
			{"schema_sha256": {}}, {"configured_review_descriptor_sha256": "f" * 64}):
			mixed = relation | {"en": relation["en"] | bad}
			with self.assertRaises(RuntimeError):
				check(record | {"relation": {"before": mixed, "target": mixed}})
		with self.assertRaises(RuntimeError):
			check(record | {"relation": {"before": relation,
				"target": relation | {"fr": relation["fr"] | {"capture_sha256": "f" * 64}}}})
		with self.assertRaises(RuntimeError):
			check(record | {"target": target | {"fr": target["fr"] | {"runtime_parts": {"native_config_sha256": "different"}}}})

	def test_relation_migration_requires_exact_scope_and_independent_evidence(self):
		core = M["CORE"]
		farm = [(core, "160000", "160000"), ("maintenance/updateWikidebates.py", "100644", "100644"),
			("maintenance/inspectGraphRelease.py", "100644", "100644")]
		delta = [("maintenance/runArgumentGraphCampaign.py", "100644", "100644"),
			("src/ArgumentGraph/GraphInstallation.php", "100644", "100644")]
		gate = M["migration_release_scope"]
		self.assertTrue(gate(farm, delta, {core}))
		self.assertFalse(gate(farm, delta, {core, "extensions/Other"}))
		self.assertFalse(gate(farm + [("LocalSettings.php", "100644", "100644")], delta, {core}))
		self.assertFalse(gate(farm, delta + [("sql/mysql/tables.sql", "100644", "100644")], {core}))
		self.assertFalse(gate(farm, delta + [("src/Other.php", "100644", "100644")], {core}))
		launcher = {"shared_review_matches": lambda *args: True,
			"legacy_migration_matches": lambda review, row: row["legacy"],
			"relation_binding_matches": lambda state, row: state["relation_binding"]["capture_sha256"] ==
				row["capture"]["relation_metadata_sha256"] and row["stable"]}
		row = {"ready": True, "legacy": True, "stable": True, "relation_owner_sha256": "1" * 64,
			"relation_schema_sha256": {name: "2" * 64 for name in ("wk_argument_graph_change",
				"wk_argument_graph_edge", "wk_argument_graph_page")},
			"capture": {"relation_metadata_sha256": "3" * 64}, "relation_continuity_sha256": "4" * 64,
			"relation_epoch": 10}
		check = M["migration_witness"]
		binding = check(launcher, {}, None, row)
		self.assertEqual(binding["epoch_floor"], 10)
		with self.assertRaises(RuntimeError):
			check(launcher, {}, None, row | {"legacy": False})
		with self.assertRaises(RuntimeError):
			check(launcher, {}, None, row | {"stable": False}, {"relation_binding": binding})
		self.assertEqual(check(launcher, {}, None, row | {"legacy": False}, {"relation_binding": binding}), binding)

	def test_interrupted_binding_migration_resumes_only_exact_proofs(self):
		bindings = {"fr": {"epoch_floor": 10}, "en": {"epoch_floor": 20}}
		state = {"fr": {}, "en": {}}
		calls = []
		interrupt = True
		bad = True
		def witness(lang):
			return {"epoch_floor": 21} if bad and lang == "en" else bindings[lang]
		def migrate(lang):
			calls.append(lang)
			if interrupt and lang == "en":
				raise OSError("interrupted before EN cursor write")
			already = "relation_binding" in state[lang]
			state[lang]["relation_binding"] = bindings[lang]
			return [{"status": "already-current" if already else "migrated", "checkpoint_written": False,
				"relation_binding": bindings[lang]}]
		def run():
			M["migrate_reviewed_bindings"](bindings, lambda: state, witness, migrate)
		with self.assertRaises(RuntimeError):
			run()
		self.assertEqual(calls, [])
		bad = False
		with self.assertRaises(OSError):
			run()
		self.assertEqual(state, {"fr": {"relation_binding": bindings["fr"]}, "en": {}})
		interrupt = False
		run()
		self.assertEqual(calls, ["fr", "en", "fr", "en"])
		self.assertEqual(state, {lang: {"relation_binding": binding} for lang, binding in bindings.items()})
		with self.assertRaises(RuntimeError):
			M["migrate_reviewed_bindings"](bindings, lambda: state, witness,
				lambda lang: [{"status": "migrated", "checkpoint_written": True, "relation_binding": bindings[lang]}])

	def test_binding_migration_approval_is_exact_and_bilingual(self):
		transition = M["T"]
		old = {lang: {"database_sha256": lang, "schema_sha256": {"schema": "same"}} for lang in M["LANGS"]}
		runtime = {lang: {"runtime_parts": {"native_config_sha256": "same"}} for lang in M["LANGS"]}
		relation = {lang: {"database_sha256": "current-" + lang, "schema_sha256": old[lang]["schema_sha256"],
			"relation_only_maintenance": True, "configured_review_descriptor_sha256": transition["digest"](old[lang])}
			for lang in M["LANGS"]}
		bindings = {lang: {"format": "relation-binding-v1", "owner_sha256": "1" * 64,
			"schema_sha256": {name: "2" * 64 for name in ("wk_argument_graph_change",
				"wk_argument_graph_edge", "wk_argument_graph_page")}, "capture_sha256": "3" * 64,
			"continuity_sha256": "4" * 64, "epoch_floor": 10} for lang in M["LANGS"]}
		endpoints = {"from": {"farm": "a" * 40, "core": "b" * 40}, "to": {"farm": "c" * 40, "core": "d" * 40}}
		record = {"configuration": {}, "dev": False, "prepared_vendor": None, "before": runtime,
			"target": runtime, "reviews": {}, "operator": "explicit-exact-command:" + endpoints["to"]["farm"],
			"relation": {"before": relation, "target": relation}, "bindings": bindings, "migration": "11.8.9-MariaDB"}
		def check(value, states=None):
			M["validate_retained_evidence"](transition, {}, M["retained_manifest"](transition, endpoints, old, value),
				old, value, states)
		check(record)
		check(record, {"fr": {"relation_binding": bindings["fr"]}})
		with self.assertRaises(RuntimeError):
			check(record, {"fr": {"relation_binding": bindings["fr"] | {"epoch_floor": 11}}})
		with self.assertRaises(RuntimeError):
			check(record | {"operator": "ordinary-command:" + endpoints["to"]["farm"]})
		with self.assertRaises(RuntimeError):
			check(record | {"bindings": {"en": bindings["en"]}})
		with self.assertRaises(RuntimeError):
			check(record | {"relation": {"before": relation, "target": relation | {"fr": relation["fr"] |
				{"database_sha256": "other"}}}})

	def test_native_launcher_delta_requires_separate_exact_cli_release(self):
		farm = [(M["CORE"], "160000", "160000")]
		core = [("maintenance/runArgumentGraphCampaign.py", "100644", "100644"),
			("tests/argumentGraphLauncher.py", "100644", "100644")]
		old, new = ("100644", "a" * 40), ("100644", "b" * 40)
		gate = M["reviewed_launcher_delta"]
		self.assertTrue(gate(farm, core, old, new, exact_review=True))
		self.assertFalse(gate(farm, core, old, new, exact_review=False))
		self.assertFalse(gate(farm, core, old, old, exact_review=True))
		self.assertFalse(gate(farm + [("LocalSettingsHooks.php", "100644", "100644")], core, old, new, exact_review=True))
		self.assertFalse(gate(farm, core + [("src/X.php", "100644", "100644")], old, new, exact_review=True))
		self.assertFalse(gate(farm, core, old, ("120000", "b" * 40), exact_review=True))
		self.assertFalse(M["retained_protocol"]({"RETAINED_REVIEW_PROTOCOL": 1}))
		self.assertTrue(M["retained_protocol"]({"RETAINED_REVIEW_PROTOCOL": 1,
			"reviewed_relation_matches": lambda *args: False, "relation_maintenance_matches": lambda *args: False}))


	def test_checkout_verification_keeps_required_files_and_dirty_checks(self):
		with tempfile.TemporaryDirectory() as temp:
			root = Path(temp)
			sha = "a" * 40
			def git(where, *cmd):
				if cmd[0] == "rev-parse":
					return (str(where) + "\n" + sha + "\n").encode()
				return b" M file\n" if where == root / "extensions/Wikidebates" and dirty else b""
			pins = {"extensions/Wikidebates": sha}
			dirty = False
			verify = M["verify_checkout"]
			with self.assertRaisesRegex(RuntimeError, "Missing required file"):
				verify(git, root, sha, sha, pins, pins)
			for name in ("extensions/Flow/extension.json", "extensions/Interlanguage/extension.json",
				"extensions/PageFormsWikidebates/extension.json", "extensions/Wikidebates/src/AutoParentLink.php"):
				path = root / name
				path.parent.mkdir(parents=True, exist_ok=True)
				path.touch()
			with contextlib.redirect_stdout(io.StringIO()):
				verify(git, root, sha, sha, pins, pins)
			dirty = True
			with self.assertRaisesRegex(RuntimeError, "Tracked submodule changes"):
				verify(git, root, sha, sha, pins, pins)

	def test_recent_receipts_are_informational_and_require_installation_match(self):
		import datetime
		with tempfile.TemporaryDirectory() as temp:
			state = Path(temp)
			runs = state / "maintenance-runs"
			runs.mkdir()
			now = 1796820000
			for stamp in (now - 1000, now - 180, now - 120, now - 60, now + 60):
				name = datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-abcdef"
				(runs / name).mkdir()
			reviews = {lang: {"database_sha256": lang} for lang in M["LANGS"]}
			paths = {lang: state / lang for lang in M["LANGS"]}
			def sample(folder, load, reviews, paths, launcher, since, states):
				stamp = datetime.datetime.strptime(folder.name[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
				return {"started": stamp, "expiry": {lang: stamp + 300 for lang in M["LANGS"]}}
			with patch.dict(M["T"], {"private_read": lambda *args: {}}), patch.dict(M["I"], {"renewal_sample": sample, "read_event": lambda *args: {},
				"check_installation": lambda *args: None}):
				self.assertEqual(len(M["recent_renewals"](state, None, reviews, paths, {}, now)), 3)
				with patch.dict(M["I"], {"check_installation": lambda *args: (_ for _ in ()).throw(RuntimeError("schema"))}):
					self.assertIsNone(M["recent_renewals"](state, None, reviews, paths, {}, now))

	def test_timings_record_success_and_failure(self):
		with tempfile.TemporaryDirectory() as temp:
			path = Path(temp) / "timings.json"
			timings = M["Timings"](path)
			with timings.measure("git"):
				pass
			with self.assertRaises(ValueError):
				with timings.measure("git"):
					raise ValueError("fixture")
			with contextlib.redirect_stdout(io.StringIO()):
				timings.report()
			result = json.loads(path.read_text())
			self.assertEqual(result["phases"]["git"]["calls"], 2)
			self.assertGreaterEqual(result["phases"]["git"]["seconds"], 0)


if __name__ == "__main__":
	unittest.main()
