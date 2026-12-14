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

	def test_observation_schema_requires_exact_three_new_blobs(self):
		fixtures = {
			"sql/mysql/argument-graph-dependency-observation-build-v1.sql": "CREATE TABLE /*_*/wd_lab_graph_dependency_build (\n\twdb_id INT UNSIGNED NOT NULL,\n\twdb_epoch BIGINT UNSIGNED NOT NULL,\n\twdb_phase VARBINARY(16) NOT NULL,\n\twdb_after INT UNSIGNED NOT NULL,\n\twdb_through INT UNSIGNED NOT NULL,\n\twdb_rows INT UNSIGNED NOT NULL,\n\twdb_checked INT UNSIGNED NOT NULL,\n\tPRIMARY KEY (wdb_id)\n) /*$wgDBTableOptions*/;\n",
			"sql/mysql/argument-graph-dependency-observation-generation-v1.sql": "CREATE TABLE /*_*/wd_lab_graph_dependency_generation (\n\twdg_id INT UNSIGNED NOT NULL,\n\twdg_epoch BIGINT UNSIGNED NOT NULL,\n\twdg_rows INT UNSIGNED NOT NULL,\n\tPRIMARY KEY (wdg_id)\n) /*$wgDBTableOptions*/;\n",
			"sql/mysql/argument-graph-dependency-observation-index-v1.sql": "CREATE TABLE /*_*/wd_lab_graph_dependency_index (\n\twdi_source INT UNSIGNED NOT NULL,\n\twdi_namespace INT NOT NULL,\n\twdi_title VARBINARY(255) NOT NULL,\n\twdi_page INT UNSIGNED NOT NULL,\n\twdi_reason VARBINARY(32) NOT NULL,\n\tPRIMARY KEY (wdi_source, wdi_namespace, wdi_title, wdi_page, wdi_reason),\n\tKEY /*i*/wdi_name (wdi_namespace, wdi_title, wdi_source),\n\tKEY /*i*/wdi_id (wdi_page, wdi_source)\n) /*$wgDBTableOptions*/;\n",
		}
		self.write("src/Example.php")
		old = self.commit()
		for path, content in fixtures.items():
			self.write(path, content)
		self.write("src/Example.php", "changed")
		target = self.commit()
		def raw(before, after, *, short=False):
			return self.git("diff", "--raw", "--abbrev=7" if short else "--no-abbrev",
				"-z", "--no-renames", before, after, "--")
		def blocked(witness):
			return M["incompatible_paths"](M["changes"](witness), raw=witness)
		witness = raw(old, target)
		entries = M["changes"](witness)
		self.assertEqual(blocked(witness), [])
		self.assertEqual(set(M["incompatible_paths"](entries)), set(fixtures))
		self.assertEqual(set(M["unreviewed"](entries, farm=False)), set(fixtures) | {"src/Example.php"})
		self.assertEqual(set(blocked(raw(old, target, short=True))), set(fixtures))
		with self.assertRaises(RuntimeError):
			M["incompatible_paths"]([], raw=witness)
		# Every byte, mode and action matters; partial sets are never admitted.
		path = sorted(fixtures)[0]
		self.write(path, fixtures[path] + "-- changed\n")
		changed = self.commit()
		self.assertEqual(set(blocked(raw(old, changed))), set(fixtures))
		self.assertEqual(blocked(raw(target, changed)), [path])
		self.git("reset", "--hard", target)
		(self.root / path).chmod(0o755)
		mode = self.commit()
		self.assertEqual(set(blocked(raw(old, mode))), set(fixtures))
		self.git("reset", "--hard", target)
		(self.root / path).unlink()
		partial = self.commit()
		self.assertEqual(set(blocked(raw(old, partial))), set(fixtures) - {path})
		self.assertEqual(blocked(raw(target, partial)), [path])
		self.git("reset", "--hard", target)
		(self.root / path).unlink()
		(self.root / path).symlink_to("unknown")
		linked = self.commit()
		self.assertEqual(set(blocked(raw(old, linked))), set(fixtures))
		self.git("reset", "--hard", target)
		self.write("sql/mysql/unrelated.sql", "DROP TABLE example;")
		extra = self.commit()
		self.assertEqual(set(blocked(raw(old, extra))), set(fixtures) | {"sql/mysql/unrelated.sql"})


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


	def test_dispatcher_neutral_exact_git_delta(self):
		# Exercise real Git objects, including the reviewed executable bytes.
		for path in sorted(M["DISPATCHER_STATIC_SCOPE"] - {M["DISPATCHER"]}):
			self.write(path)
		old = self.commit()
		for path in sorted(M["DISPATCHER_STATIC_SCOPE"] - {M["DISPATCHER"]}):
			self.write(path, "updated")
		dispatcher = SOURCE.parents[1] / M["DISPATCHER"]
		self.write(M["DISPATCHER"], dispatcher.read_text())
		target = self.commit()
		def raw(before, after):
			return self.git("diff", "--raw", "--no-abbrev", "-z", "--no-renames", before, after, "--")
		witness = raw(old, target)
		entries = M["changes"](witness)
		self.assertTrue(M["dispatcher_neutral_delta"](witness))
		self.assertEqual(M["unreviewed"](entries, farm=True, raw=witness), [])
		self.assertTrue(M["unreviewed"](entries, farm=True))
		self.assertTrue(M["unreviewed"](entries, farm=False, raw=witness))
		with self.assertRaises(RuntimeError):
			M["unreviewed"]([], farm=True, raw=witness)
		self.assertFalse(M["dispatcher_neutral_delta"](self.git(
			"diff", "--raw", "--abbrev=7", "-z", "--no-renames", old, target, "--")))
		self.write(M["DISPATCHER"], "changed executable")
		changed = self.commit()
		self.assertFalse(M["dispatcher_neutral_delta"](raw(old, changed)))
		self.assertFalse(M["dispatcher_neutral_delta"](raw(target, changed)))
		self.git("reset", "--hard", target)
		(self.root / M["DISPATCHER"]).unlink()
		deleted = self.commit()
		self.assertFalse(M["dispatcher_neutral_delta"](raw(target, deleted)))
		self.git("reset", "--hard", target)
		(self.root / M["DISPATCHER"]).chmod(0o755)
		mode = self.commit()
		self.assertFalse(M["dispatcher_neutral_delta"](raw(old, mode)))
		self.git("reset", "--hard", target)
		for forbidden in ("includes/Setup.php", "LocalSettingsHooks.php", "composer.lock",
			"maintenance/unknown.py", "maintenance/updateWikidebates.py",
			".github/workflows/unknown.yml", "tests/ci/unknown.py"):
			self.write(forbidden)
			mixed = self.commit()
			self.assertFalse(M["dispatcher_neutral_delta"](raw(old, mixed)))
			self.assertTrue(M["unreviewed"](M["changes"](raw(old, mixed)), farm=True,
				raw=raw(old, mixed)))
			self.git("reset", "--hard", target)

	def test_dispatcher_auxiliary_scope_modes(self):
		path = sorted(M["DISPATCHER_STATIC_AUX"])[0]
		self.write(path)
		old = self.commit()
		self.write(path, "next")
		new = self.commit()
		raw = self.git("diff", "--raw", "--no-abbrev", "-z", old, new, "--")
		self.assertTrue(M["dispatcher_neutral_delta"](raw))
		self.assertEqual(M["unreviewed"](M["changes"](raw), farm=True, raw=raw), [])
		(self.root / path).unlink()
		(self.root / path).symlink_to("unknown")
		symlink = self.commit()
		self.assertFalse(M["dispatcher_neutral_delta"](self.git(
			"diff", "--raw", "--no-abbrev", "-z", old, symlink, "--")))

	def test_neutral_runtime_requires_exact_review_and_complete_parts(self):
		review = {"database_sha256": "f" * 64, "maintenance_runtime_sha256": "a" * 64,
			"maintenance_compatibility_sha256": "b" * 64}
		event = {"database_sha256": "f" * 64, "configured_review_source_sha256": "e" * 64,
			"configured_review_descriptor_sha256": "d" * 64,
			"runtime_sha256": "a" * 64, "maintenance_compatibility_sha256": "b" * 64,
			"runtime_parts": {key: "c" * 64 for key in M["NEUTRAL_RUNTIME_PARTS"]},
			"hook_fingerprint_profile": "wikidebates-graph-hook-descriptions-v2",
			"unavailable_hook_descriptions": 0}
		witness = M["neutral_runtime_witness"]
		self.assertIsNotNone(witness(review, event))
		for bad in ({"runtime_sha256": "d" * 64}, {"maintenance_compatibility_sha256": "d" * 64},
			{"runtime_parts": {}}, {"runtime_parts": event["runtime_parts"] | {"unknown": "e" * 64}},
			{"runtime_parts": event["runtime_parts"] | {"settings_sha256": None}},
			{"hook_fingerprint_profile": "unknown"}, {"unavailable_hook_descriptions": False},
			{"unavailable_hook_descriptions": 1}):
			self.assertIsNone(witness(review, event | bad))
		self.assertIsNone(witness({"maintenance_runtime_sha256": "a" * 64}, event))
		reviews = {lang: review for lang in M["LANGUAGES"]}
		observations = {lang: event for lang in M["LANGUAGES"]}
		eligible = M["neutral_release_observations"]
		self.assertTrue(eligible(reviews, observations, observations))
		self.assertFalse(eligible(reviews, observations, {"fr": event}))
		self.assertFalse(eligible(reviews, observations, observations | {"en": event |
			{"configured_review_descriptor_sha256": "a" * 64}}))
		self.assertFalse(eligible(reviews, observations, observations | {"en": event |
			{"runtime_parts": event["runtime_parts"] | {"settings_sha256": "d" * 64}}}))

	def test_neutral_record_is_bound_to_release_reviews_and_config(self):
		digest = runpy.run_path(str(SOURCE.with_name("GraphReleaseTransition.py")))["digest"]
		review = {"database_sha256": "f" * 64, "maintenance_runtime_sha256": "a" * 64,
			"maintenance_compatibility_sha256": "b" * 64}
		event = {"database_sha256": "f" * 64, "configured_review_source_sha256": "e" * 64,
			"configured_review_descriptor_sha256": "d" * 64,
			"runtime_sha256": "a" * 64, "maintenance_compatibility_sha256": "b" * 64,
			"runtime_parts": {key: "c" * 64 for key in M["NEUTRAL_RUNTIME_PARTS"]},
			"hook_fingerprint_profile": "wikidebates-graph-hook-descriptions-v2",
			"unavailable_hook_descriptions": 0}
		reviews = {lang: review | {"language": lang} for lang in M["LANGUAGES"]}
		observations = {lang: event for lang in M["LANGUAGES"]}
		config = {name: "1" * 64 for name in M["NEUTRAL_CONFIGS"]}
		old, target = "a" * 40, "b" * 40
		record = {"version": 1, "from": old, "to": target, "before": observations,
			"target": observations, "configuration": config,
			"reviews": {lang: digest(reviews[lang]) for lang in M["LANGUAGES"]}}
		approval = digest(record)
		check = M["neutral_record_witnesses"]
		self.assertEqual(check(record, approval, old, target, reviews, config, digest), observations)
		for args in (
			(record | {"version": True}, approval, old, target, reviews, config),
			(record, "0" * 64, old, target, reviews, config),
			(record, approval, target, old, reviews, config),
			(record, approval, old, target, reviews | {"en": reviews["en"] | {"changed": True}}, config),
			(record, approval, old, target, reviews, config | {"LocalSettings.php": "2" * 64}),
			(record, approval, old, target, reviews, {}),
			(record, approval, old, target, {"fr": review}, config),
		):
			with self.assertRaises(RuntimeError):
				check(*args, digest)
		for changed in (record | {"before": None}, record | {"target": {"fr": event}},
			record | {"target": observations | {"en": event | {"runtime_sha256": "2" * 64}}},
			record | {"version": True}):
			with self.assertRaises(RuntimeError):
				check(changed, digest(changed), old, target, reviews, config, digest)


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
