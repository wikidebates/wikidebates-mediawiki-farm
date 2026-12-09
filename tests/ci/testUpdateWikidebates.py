import contextlib
import io
import json
import os
from pathlib import Path
import runpy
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
	def test_static(self):
		self.assertTrue(M["static_release"]([("docs/example.md", "100644", "100644")], [], set()))
		self.assertFalse(M["static_release"]([], [], {"extensions/Foo"}))
		self.assertFalse(M["static_release"]([("includes/User.php", "100644", "100644")], [], set()))

	def test_schema(self):
		self.assertEqual(M["migration_paths"]([("sql/tables.sql", "100644", "100644"),
			("includes/config-schema.php", "100644", "100644"), ("docs/schema.md", "100644", "100644")]), ["sql/tables.sql"])
		self.assertEqual(M["migration_paths"]([(".gitmodules", "100644", "100644")]), [".gitmodules"])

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

	def test_invalid_tree(self):
		with self.assertRaises(RuntimeError):
			M["tree_entries"](b"100644 blob " + b"a"*40 + b"\t../escape\0")


if __name__ == "__main__":
	unittest.main()
