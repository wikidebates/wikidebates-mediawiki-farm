import copy
import json
import unittest
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

import prepareMediaWikiRelease as release


class ReleaseTests(unittest.TestCase):
	def test_shared_schedule_and_trusted_workflow_call(self):
		root = Path(__file__).resolve().parents[2]
		audit = json.loads((root / ".github/workflows/pinned-dependencies-audit.yml").read_text())
		release_workflow = json.loads((root / ".github/workflows/mediawiki-patch-release.yml").read_text())
		self.assertEqual(audit["on"]["schedule"], [{"cron": "17 4 * * *"}])
		self.assertNotIn("schedule", release_workflow["on"])
		self.assertNotIn("push", release_workflow["on"])
		self.assertIn("workflow_call", release_workflow["on"])
		job = audit["jobs"]["mediawiki-release"]
		self.assertEqual(job["uses"], "./.github/workflows/mediawiki-patch-release.yml")
		self.assertIn("refs/heads/main", job["if"])
		self.assertIn("github.event_name == 'schedule'", job["if"])
		self.assertEqual(job["secrets"], {
			"DEPLOYMENT_APP_PRIVATE_KEY": "${{ secrets.DEPLOYMENT_APP_PRIVATE_KEY }}",
		})
		self.assertTrue(release_workflow["on"]["workflow_call"]["secrets"]
			["DEPLOYMENT_APP_PRIVATE_KEY"]["required"])
		prepare = release_workflow["jobs"]["prepare"]
		self.assertIn("refs/heads/main", prepare["if"])
		self.assertNotIn("env", prepare)
		app = next(step for step in prepare["steps"] if step.get("id") == "app")
		self.assertEqual(app["with"]["private-key"], "${{ secrets.DEPLOYMENT_APP_PRIVATE_KEY }}")
		for step in release_workflow["jobs"]["rehearsal"]["steps"]:
			self.assertNotIn("DEPLOYMENT_APP_PRIVATE_KEY", json.dumps(step))
		for step in prepare["steps"]:
			if step.get("id") == "candidate":
				self.assertNotIn("DEPLOYMENT_APP_PRIVATE_KEY", json.dumps(step))
		self.assertEqual(audit["permissions"], {"contents": "read"})
		self.assertEqual(release_workflow["jobs"]["prepare"]["environment"], "deployment-coordinator")

	def test_composer_hash_copies_extensionless_archive(self):
		with tempfile.TemporaryDirectory() as directory:
			composer = Path(directory) / "composer"
			composer.write_bytes(b"test PHAR content")
			manifest = Path(directory) / "composer.json"
			manifest.write_text("{}")
			def fake_php(args, **kwargs):
				archive = Path(args[-2])
				self.assertEqual(archive.suffix, ".phar")
				self.assertEqual(archive.read_bytes(), composer.read_bytes())
				self.assertEqual(args[-1], str(manifest))
				return "a" * 32
			with patch.object(release.shutil, "which", return_value=str(composer)), \
					patch.object(release.subprocess, "check_output", side_effect=fake_php):
				self.assertEqual(release.composer_hash(manifest), "a" * 32)

	def test_stable_series_only_and_numeric_order(self):
		sha = "a" * 40
		refs = "\n".join(sha + "\trefs/tags/" + tag for tag in
			("1.43.9", "1.43.12", "1.43.13-rc.1", "1.44.0", "1.43.100", "1.43.01"))
		self.assertEqual(max(release.stable_tags(refs), key=release.patch_number), "1.43.100")
		with self.assertRaises(RuntimeError):
			release.version("define( 'MW_VERSION', '1.47.0' );")
		with self.assertRaises(RuntimeError):
			release.stable_tags(sha + "\trefs/tags/1.43.13-rc.1")

	def test_manifest_merges_only_independent_constraint_changes(self):
		old = {"require": {"guzzle": "7.15.2", "retired": "1"}, "scripts": {"test": "old"}}
		new = copy.deepcopy(old)
		new["require"]["guzzle"] = "7.16.5"
		farm = {"require": {"custom": "2", "guzzle": "7.15.2"}, "scripts": {"test": "farm"},
			"config": {"allow-plugins": {"farm": True}}}
		expected = copy.deepcopy(farm)
		expected["require"]["guzzle"] = "7.16.5"
		self.assertEqual(release.merge_manifest(farm, old, new), [("require", "guzzle", "7.16.5")])
		self.assertEqual(farm, expected)
		self.assertEqual(release.merge_manifest(farm, old, new), [])
		for local in ({}, {"guzzle": "8.0.0"}):
			with self.assertRaisesRegex(RuntimeError, "Independent Composer constraint"):
				release.merge_manifest({"require": local}, old, new)
		for key in ("scripts", "config", "repositories"):
			dangerous = copy.deepcopy(new)
			dangerous[key] = {"new": "value"}
			with self.assertRaisesRegex(RuntimeError, "Review upstream Composer section"):
				release.merge_manifest(farm, old, dangerous)
			self.assertEqual(farm, expected)
		for added in (True, False):
			changed = copy.deepcopy(new)
			if added:
				changed["require"]["extra"] = "1"
			else:
				del changed["require"]["retired"]
			with self.assertRaisesRegex(RuntimeError, "addition/removal"):
				release.merge_manifest(farm, old, changed)

	def test_independent_constraints_do_not_block_later_patch_releases(self):
		self.assertEqual(release.independent_version_decision("7.16.5", "7.17.4", "7.18.0"), "advance")
		self.assertEqual(release.independent_version_decision("7.16.5", "7.19.0", "7.18.0"), "keep")
		for values in (("7.16.5", "8.0.0", "7.18.0"),
				("7.16.5", "^7.17", "7.18.0"),
				("7.16.5", "7.17.4", "7.16.0"),
				("0.4.0", "0.5.0", "0.6.0"),
				("7.16.5", "7.17.4-dev", "7.18.0")):
			self.assertIsNone(release.independent_version_decision(*values))
		self.assertEqual(release.release_version("v5.5.2"), (5, 5, 2))
		self.assertIsNone(release.release_version("5.5.x"))

		old = {"require": {"guzzlehttp/guzzle": "7.16.5", "custom": "^2.0"}}
		new = {"require": {"guzzlehttp/guzzle": "7.18.0", "custom": "^2.0"}}
		farm = {"require": {"guzzlehttp/guzzle": "7.17.4", "custom": "^2.0"}}
		self.assertEqual(release.merge_manifest(farm, old, new),
			[("require", "guzzlehttp/guzzle", "7.18.0")])
		self.assertEqual(farm["require"]["guzzlehttp/guzzle"], "7.18.0")
		farm["require"]["guzzlehttp/guzzle"] = "7.19.0"
		self.assertEqual(release.merge_manifest(farm, old, new), [])
		self.assertEqual(farm["require"]["guzzlehttp/guzzle"], "7.19.0")
		farm["require"]["guzzlehttp/guzzle"] = "8.0.0"
		with self.assertRaisesRegex(RuntimeError, "Independent Composer constraint"):
			release.merge_manifest(farm, old, new)

	def test_official_vendor_reconciles_intermediate_pins_only_with_same_source(self):
		def record(ver, sha, url="https://github.com/guzzle/guzzle.git"):
			return {"name": "guzzlehttp/guzzle", "version": ver,
				"source": {"type": "git", "url": url, "reference": sha}}
		old = {"packages": [record("7.16.5", "a" * 40)]}
		new = {"packages": [record("7.18.0", "b" * 40)]}
		farm = {"packages": [record("7.17.4", "c" * 40)],
			"packages-dev": [{"name": "custom", "version": "2"}]}
		self.assertEqual(release.merge_lock(farm, old, new, "hash"), ["guzzlehttp/guzzle"])
		self.assertEqual(farm["packages"], new["packages"])
		self.assertEqual(farm["packages-dev"], [{"name": "custom", "version": "2"}])

		farm["packages"] = [record("7.19.0", "d" * 40)]
		self.assertEqual(release.merge_lock(farm, old, new, "next"), [])
		self.assertEqual(farm["packages"][0]["version"], "7.19.0")
		for bad in (record("7.17.4", "e" * 40, "https://example.invalid/custom.git"),
				record("8.0.0", "f" * 40),
				record("7.17.4", "not-a-commit")):
			farm["packages"] = [bad]
			with self.assertRaisesRegex(RuntimeError, "Independent Composer version"):
				release.merge_lock(farm, old, new, "no")

	def test_manifest_conflict_does_not_partially_update(self):
		old = {"require": {"a": "1", "z": "1"}}
		new = {"require": {"a": "2", "z": "2"}}
		farm = {"require": {"a": "1", "z": "3"}}
		saved = copy.deepcopy(farm)
		with self.assertRaises(RuntimeError):
			release.merge_manifest(farm, old, new)
		self.assertEqual(farm, saved)

	def test_dev_lock_refresh_preserves_production_and_unrelated_packages(self):
		with tempfile.TemporaryDirectory() as directory:
			path = Path(directory) / "composer.lock"
			original = {
				"content-hash": "retained",
				"packages": [{"name": "production", "version": "2"}],
				"packages-dev": [
					{"name": "phpunit/phpunit", "version": "9.6.34"},
					{"name": "seld/jsonlint", "version": "1.10.2"},
					{"name": "unrelated", "version": "3"},
				],
				"plugin-api-version": "2.6.0",
			}
			target = [("require", "wikimedia/less.php", "5.5.2"),
				("require-dev", "phpunit/phpunit", "9.6.39"),
				("require-dev", "seld/jsonlint", "1.12.1")]
			def updated():
				next_lock = copy.deepcopy(original)
				next_lock["packages-dev"][0]["version"] = "9.6.39"
				next_lock["packages-dev"][1]["version"] = "1.12.1"
				return next_lock

			def successful_update(args, **kwargs):
				for flag in ("--no-install", "--minimal-changes", "--no-plugins",
						"--no-scripts", "--no-interaction", "--no-audit"):
					self.assertIn(flag, args)
				self.assertIn("phpunit/phpunit", args)
				self.assertIn("seld/jsonlint", args)
				self.assertNotIn("wikimedia/less.php", args)
				self.assertTrue(kwargs["check"])
				path.write_text(json.dumps(updated()))
			path.write_text(json.dumps(original))
			with patch.object(release.subprocess, "run", side_effect=successful_update):
				self.assertEqual(release.refresh_dev_lock(path, target),
					["phpunit/phpunit", "seld/jsonlint"])
			self.assertEqual(json.loads(path.read_text()), updated())
			with patch.object(release.subprocess, "run") as process:
				self.assertEqual(release.refresh_dev_lock(path, []), [])
				process.assert_not_called()

			for section, tampered, expected_error in [
				("packages", {"name": "production", "version": "3"}, "protected production dependency"),
				("packages-dev", {"name": "unrelated", "version": "4"}, "unrelated dev dependency"),
			]:
				path.write_text(json.dumps(original))
				modified = updated()
				if section == "packages":
					modified["packages"][0] = tampered
				else:
					modified["packages-dev"][2] = tampered
				def tamper(args, **kwargs):
					path.write_text(json.dumps(modified))
				with patch.object(release.subprocess, "run", side_effect=tamper):
					with self.assertRaisesRegex(RuntimeError, expected_error):
						release.refresh_dev_lock(path, target)

			# Composer can remove a redundant package but cannot change a production record.
			obsolete = copy.deepcopy(original)
			obsolete["packages"].append({"name": "obsolete-ci-orphan", "version": "1"})
			path.write_text(json.dumps(obsolete))
			def remove_orphan(args, **kwargs):
				next_lock = updated()
				path.write_text(json.dumps(next_lock))
			with patch.object(release.subprocess, "run", side_effect=remove_orphan):
				self.assertEqual(release.refresh_dev_lock(path, target),
					["phpunit/phpunit", "seld/jsonlint"])
			# A package still needed by another locked package must never be dropped.
			dependent = copy.deepcopy(obsolete)
			dependent["packages"][0]["require"] = {"obsolete-ci-orphan": "^1"}
			path.write_text(json.dumps(dependent))
			def remove_required(args, **kwargs):
				next_lock = updated()
				next_lock["packages"][0]["require"] = {"obsolete-ci-orphan": "^1"}
				path.write_text(json.dumps(next_lock))
			with patch.object(release.subprocess, "run", side_effect=remove_required):
				with self.assertRaisesRegex(RuntimeError, "removed a required production dependency"):
					release.refresh_dev_lock(path, target)

			# Dependencies from composer.local.json must survive no-plugins resolution.
			local = copy.deepcopy(original)
			local["packages"].append({"name": "protected-ci-local", "version": "1"})
			path.write_text(json.dumps(local))
			with patch.object(release, "local_composer_requirements",
					return_value={"protected-ci-local"}), \\
					patch.object(release.subprocess, "run", side_effect=remove_orphan):
				self.assertEqual(release.refresh_dev_lock(path, target),
					["phpunit/phpunit", "seld/jsonlint"])
			restored = json.loads(path.read_text())
			self.assertIn({"name": "protected-ci-local", "version": "1"}, restored["packages"])
			self.assertEqual(restored["packages"][0], original["packages"][0])

			path.write_text(json.dumps(original))
			with self.assertRaisesRegex(RuntimeError, "missing from Farm lock"):
				release.refresh_dev_lock(path, [("require-dev", "uninstalled", "1.0")])

	def test_exact_lock_update_preserves_farm_packages_and_development(self):
		old = {"packages": [{"name": "a", "version": "1"}, {"name": "b", "version": "1"}]}
		new = {"packages": [{"name": "a", "version": "2"}, {"name": "b", "version": "2"}]}
		farm = {"packages": [copy.deepcopy(old["packages"][0]), copy.deepcopy(new["packages"][1]),
			{"name": "custom", "version": "7"}], "packages-dev": [{"name": "dev", "version": "3"}],
			"content-hash": "old"}
		self.assertEqual(release.merge_lock(farm, old, new, "new"), ["a"])
		self.assertEqual(farm["packages"], new["packages"] + [{"name": "custom", "version": "7"}])
		self.assertEqual(farm["packages-dev"], [{"name": "dev", "version": "3"}])
		self.assertEqual(farm["content-hash"], "new")
		farm["packages"][0] = {"name": "a", "version": "3"}
		with self.assertRaisesRegex(RuntimeError, "Independent Composer"):
			release.merge_lock(farm, old, new, "new")
		with self.assertRaisesRegex(RuntimeError, "addition/removal"):
			release.merge_lock(farm, old, {"packages": []}, "new")

	def test_custom_and_removed_dependencies_never_replaced(self):
		self.assertTrue(release.official_url("extensions/Cite",
			"https://github.com/wikimedia/mediawiki-extensions-Cite.git", "REL1_43"))
		self.assertFalse(release.official_url("skins/MinervaNeue",
			"https://github.com/wikidebates/MinervaNeue.git", "REL1_43"))
		self.assertFalse(release.official_url("extensions/Cite",
			"https://github.com/wikimedia/mediawiki-extensions-Cite.git", "REL1_44"))
		self.assertEqual(release.regular_paths([("extensions/Cite", "160000", "160000", "a", "b"),
			("includes/Defines.php", "100644", "100644", "a", "b")]), ["includes/Defines.php"])
		for path in (".github/workflows/evil.yml", "tests/ci/deploymentCoordinator.py", ".gitmodules",
				"extensions/Flow/extension.json"):
			with self.assertRaises(RuntimeError):
				release.regular_paths([(path, "100644", "100644", "a", "b")])

	def test_identity(self):
		base, tree = "a" * 40, "b" * 40
		self.assertEqual(release.identity(f"auto-mediawiki/1.43.99-{base}-{tree}"), ("1.43.99", base, tree))
		self.assertIsNone(release.identity(f"auto-mediawiki/1.44.0-{base}-{tree}"))
		self.assertIsNone(release.identity(f"auto-mediawiki/1.43.99-{base}-{tree[:-1]}"))

	def test_real_git_three_way_preserves_farm_changes_and_refuses_conflict(self):
		import os
		cwd = os.getcwd()
		with tempfile.TemporaryDirectory() as temp:
			try:
				os.chdir(temp)
				release.git("init", "-q")
				release.git("config", "user.name", "Test")
				release.git("config", "user.email", "test@example.invalid")
				p = Path("includes/Defines.php")
				p.parent.mkdir()
				original = "define( 'MW_VERSION', '1.43.12' );\n" + "\n".join(str(i) for i in range(20)) + "\n"
				p.write_text(original)
				manifest = Path("composer.json")
				manifest.write_text(json.dumps({"require": {"guzzle": "7.15.2", "retired": "1"}},
					indent=4) + "\n")
				release.git("add", ".")
				release.git("commit", "-qm", "old")
				old = release.string("rev-parse", "HEAD")
				p.write_text(original.replace("1.43.12", "1.43.13"))
				manifest.write_text(json.dumps({"require": {"guzzle": "7.16.5", "retired": "1"}},
					indent=4) + "\n")
				release.git("commit", "-qam", "new")
				new = release.string("rev-parse", "HEAD")
				release.git("checkout", "-q", "--detach", old)
				p.write_text(original + "farm customization\n")
				manifest.write_text(json.dumps({"require": {"guzzle": "7.15.2", "custom": "2"}},
					indent=4) + "\n")
				release.git("commit", "-qam", "farm")
				release.apply_core(old, new, list(release.changes(old, new)))
				self.assertIn("1.43.13", p.read_text())
				self.assertTrue(p.read_text().endswith("farm customization\n"))
				self.assertEqual(json.loads(manifest.read_text()),
					{"require": {"guzzle": "7.16.5", "custom": "2"}})
				self.assertIn("composer.json", release.string("diff", "--cached", "--name-only"))
				release.git("reset", "--hard", old)
				p.write_text(original.replace("1.43.12", "1.43.88"))
				release.git("commit", "-qam", "conflict")
				with self.assertRaises(subprocess.CalledProcessError):
					release.apply_core(old, new, list(release.changes(old, new)))
			finally:
				os.chdir(cwd)


if __name__ == "__main__":
	unittest.main()
