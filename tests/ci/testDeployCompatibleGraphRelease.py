"""Static deployment policy and receipt checks, including actual Git diffs."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[2] / "maintenance/deployCompatibleGraphRelease.py"
M = runpy.run_path(str(SOURCE))


class CompatibilityTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name)
		self.git("init", "-q")
		self.git("config", "user.name", "Graph test")
		self.git("config", "user.email", "graph@example.invalid")

	def git(self, *args):
		return subprocess.check_output(["git", "-C", str(self.root), *args], stderr=subprocess.STDOUT)

	def write(self, name, content="x"):
		path = self.root / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(content)
		return path

	def commit(self):
		self.git("add", "-A")
		self.git("commit", "-qm", "test")
		return self.git("rev-parse", "HEAD").decode().strip()

	def diff(self, old, new):
		return M["changes"](self.git("diff", "--raw", "-z", "--no-renames", old, new, "--"))

	def test_actual_static_diff_and_php_refusal(self):
		self.write("modules/reading/core.js")
		self.write("src/WikipediaPreview.php")
		old = self.commit()
		self.write("modules/reading/core.js", "changed")
		self.write("modules/reading/new.css")
		self.write("tests/js/sample.test.cjs")
		self.write("docs/graph.md")
		static = self.commit()
		self.assertEqual(M["unreviewed"](self.diff(old, static), farm=False), [])
		self.write("src/WikipediaPreview.php", "changed")
		php = self.commit()
		self.assertEqual(M["unreviewed"](self.diff(old, php), farm=False), ["src/WikipediaPreview.php"])

	def test_recorded_static_split_states(self):
		before = {"farm": "a" * 40, "core": "b" * 40}
		target = {"farm": "c" * 40, "core": "d" * 40}
		split = {"farm": target["farm"], "core": before["core"]}
		check = M["static_checkout_endpoints"]
		self.assertFalse(check(before, before, target))
		self.assertFalse(check(target, before, target))
		self.assertTrue(check(split, before, target))
		for invalid in ({"farm": before["farm"], "core": target["core"]},
			{"farm": "e" * 40, "core": before["core"]},
			{"farm": target["farm"], "core": "e" * 40}):
			with self.assertRaises(RuntimeError):
				check(invalid, before, target)

	def test_manifest_and_other_runtime_paths_refused(self):
		paths = ["extension.json", "i18n/fr.json", "modules/dynamic.php", "debatephp/src/Argument.php",
			"maintenance/runArgumentGraphCampaign.py", "vendor/composer/autoload.php"]
		entries = [(p, "100644", "100644") for p in paths]
		self.assertEqual(M["unreviewed"](entries, farm=False), paths)
		self.assertEqual(M["unreviewed"]([("includes/Setup.php", "100644", "100644")], farm=True),
			["includes/Setup.php"])

	def test_gitlinks_and_unusual_modes(self):
		entries = [("extensions/Wikidebates", "160000", "160000"),
			("skins/Vector", "160000", "160000"), ("docs/link.md", "000000", "120000"),
			(".gitmodules", "100644", "100644")]
		self.assertEqual(M["unreviewed"](entries, farm=True),
			["skins/Vector", "docs/link.md", ".gitmodules"])
		self.assertEqual(M["unreviewed"]([("modules/test.js", "100644", "100755")], farm=False),
			["modules/test.js"])

	def test_ignored_collision_and_symlink_ancestor(self):
		self.write("modules/local.js", "private local content")
		with self.assertRaises(RuntimeError):
			M["require_no_collisions"](self.root, [("modules/local.js", "000000", "100644")])
		(self.root / "other").symlink_to(self.root / "modules", target_is_directory=True)
		with self.assertRaises(RuntimeError):
			M["require_no_collisions"](self.root, [("other/new.css", "000000", "100644")])
		M["require_no_collisions"](self.root, [("modules/new.css", "000000", "100644")])

	def test_deleted_static_file_and_space_in_path(self):
		self.write("modules/a b.js")
		old = self.commit()
		(self.root / "modules/a b.js").unlink()
		new = self.commit()
		self.assertEqual(self.diff(old, new), [("modules/a b.js", "100644", "000000")])
		self.assertEqual(M["unreviewed"](self.diff(old, new), farm=False), [])

	def test_malformed_git_diff(self):
		for raw in (b"bad", b"bad\0path\0", b":100644 100644 a b M\0../escape\0"):
			with self.assertRaises(RuntimeError):
				M["changes"](raw)

	def test_farm_wrapper_and_docs_are_eligible(self):
		entries = [(p, "100644", "100644") for p in
			(M["SCRIPT"], M["TEST"], ".github/workflows/main-required-baseline.yml", "docs/guide.md")]
		self.assertEqual(M["unreviewed"](entries, farm=True), [])


class ReceiptTests(unittest.TestCase):
	def test_http_error_is_not_an_empty_success(self):
		markers = {"onglet-externe", "aucun-contenu"}
		for html in ('<div class="mw-parser-output"><ul class="onglet-externe"></ul></div>',
			'<div class="aucun-contenu">No contributions</div>'):
			self.assertTrue(M["panel_available"]({"parse": {"text": html}}, markers))
		for html in ('<div class="error">Unavailable</div>', '<div>onglet-externe</div>',
			'<div class="error aucun-contenu">Unavailable</div>'):
			self.assertFalse(M["panel_available"]({"parse": {"text": html}}, markers))
		self.assertFalse(M["panel_available"]({"error": {"code": "unavailable"}}, markers))

	def test_requires_two_fresh_successful_seals(self):
		def row():
			return {"event": "maintained", "status": "idle", "pending_count_after_observed": 0,
				"reviewed_maintenance_checkpoint": {"status": "checkpoint-written",
					"checkpoint_written": True, "potential_valid_until": 400}}
		def encode(rows):
			return b"\n".join(json.dumps(r).encode() for r in rows)
		self.assertTrue(M["published"](encode([row(), row()]), 100))
		self.assertFalse(M["published"](encode([row()]), 100))
		self.assertFalse(M["published"](encode([row(), row()]), 400))
		bad = row()
		bad["pending_count_after_observed"] = 1
		self.assertFalse(M["published"](encode([row(), bad]), 100))
		bad = row()
		bad["reviewed_maintenance_checkpoint"]["status"] = "blocked"
		self.assertFalse(M["published"](encode([row(), bad]), 100))


if __name__ == "__main__":
	unittest.main()
