"""Actual Git archive and passive maintenance receipt fixtures."""
import contextlib
import datetime
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

M = runpy.run_path(str(Path(__file__).resolve().parents[2] / "maintenance/inspectGraphRelease.py"))


class InspectionTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name)
		self.repo = self.root / "repo"
		self.repo.mkdir()
		self.git("init", "-q")
		self.git("config", "user.name", "Graph test")
		self.git("config", "user.email", "graph@example.invalid")

	def git(self, *args):
		return subprocess.check_output(["git", "-C", str(self.repo), *args])

	def commit(self):
		self.git("add", "-A")
		self.git("commit", "-qm", "test")

	def archive(self):
		path = self.root / "core.tar"
		path.write_bytes(self.git("archive", "--format=tar", "HEAD"))
		return path

	def test_hold_adoption_paths_are_cli_only(self):
		adoption = M["adoption_paths"]
		self.assertEqual(adoption([("extensions/Wikidebates", "160000", "160000")], [
			(M["LAUNCHER"], "100644", "100644"),
			("docs/native-argument-graph.md", "100644", "100644"),
			("tests/argumentGraphLauncher.py", "100644", "100644")]), [])
		self.assertEqual(adoption([("skins/Vector", "160000", "160000")], [
			("src/ArgumentGraph/GraphValidationContext.php", "100644", "100644"),
			(M["LAUNCHER"], "100644", "120000")]), [
			"Farm:skins/Vector", "Core:src/ArgumentGraph/GraphValidationContext.php",
			"Core:" + M["LAUNCHER"]])

	def test_hold_adoption_with_actual_gitlinks_and_split_resume(self):
		farm = self.repo
		upstream = self.root / "core-origin"
		upstream.mkdir()
		def git(root, *args):
			return subprocess.check_output(["git", "-C", str(root), *args])
		git(upstream, "init", "-q")
		git(upstream, "config", "user.name", "Graph test")
		git(upstream, "config", "user.email", "graph@example.invalid")
		launcher = upstream / M["LAUNCHER"]
		launcher.parent.mkdir()
		launcher.write_text("# old reviewed launcher\n")
		(upstream / "runtime.php").write_text("<?php return 1;\n")
		git(upstream, "add", "-A")
		git(upstream, "commit", "-qm", "old")
		old_core = git(upstream, "rev-parse", "HEAD").decode().strip()
		old_blob = git(upstream, "rev-parse", "HEAD:" + M["LAUNCHER"]).decode().strip()
		self.git("branch", "-M", "main")
		self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(upstream), "extensions/Wikidebates")
		inspector = farm / "maintenance/inspectFarmDeployment.sh"
		inspector.parent.mkdir()
		inspector.write_text("#!/bin/sh\nset -eu\ntest \"$(git rev-parse HEAD:extensions/Wikidebates)\" = "
			"\"$(git -C extensions/Wikidebates rev-parse HEAD)\"\n"
			"test -z \"$(git status --porcelain --untracked-files=no)\"\n")
		self.commit()
		old_farm = self.git("rev-parse", "HEAD").decode().strip()
		launcher.write_text("# hold-aware reviewed launcher\n")
		git(upstream, "add", "-A")
		git(upstream, "commit", "-qm", "hold")
		new_core = git(upstream, "rev-parse", "HEAD").decode().strip()
		new_blob = git(upstream, "rev-parse", "HEAD:" + M["LAUNCHER"]).decode().strip()
		core = farm / "extensions/Wikidebates"
		git(core, "-c", "protocol.file.allow=always", "fetch", "-q", "origin")
		git(core, "checkout", "-q", "--detach", new_core)
		self.commit()
		new_farm = self.git("rev-parse", "HEAD").decode().strip()
		self.git("update-ref", "refs/remotes/origin/main", new_farm)
		old = {"farm": old_farm, "core": old_core}
		new = {"farm": new_farm, "core": new_core}
		adopt = M["adopt_hold"]
		def restore_fixture():
			# Only disposable Git repositories; do not model a production reset.
			self.git("reset", "--hard", old_farm)
			git(core, "checkout", "-q", "--detach", old_core)
		with patch.dict(adopt.__globals__, {"HOLD_RELEASE": new_farm, "OLD_LAUNCHER": old_blob,
			"HOLD_LAUNCHER": new_blob}):
			restore_fixture()
			(core / "runtime.php").write_text("<?php return 2;\n")
			with self.assertRaises(RuntimeError):
				adopt(farm, core, old, git)
			(core / "runtime.php").write_text("<?php return 1;\n")
			self.assertEqual(adopt(farm, core, old, git), "INSTALLED")
			self.assertEqual(adopt(farm, core, new, git), "ALREADY_INSTALLED")
			restore_fixture()
			self.git("-c", "submodule.recurse=false", "merge", "--ff-only", new_farm)
			self.assertEqual(git(core, "rev-parse", "HEAD").decode().strip(), old_core)
			self.assertEqual(adopt(farm, core, {"farm": new_farm, "core": old_core}, git), "INSTALLED")
			self.assertEqual(git(core, "rev-parse", "HEAD").decode().strip(), new_core)
			self.assertEqual((core / "runtime.php").read_text(), "<?php return 1;\n")

	def test_exact_archive_and_source_unchanged(self):
		(self.repo / "a b.php").write_text("<?php return 1;\n")
		self.commit()
		expected = M["tree_files"](self.git("ls-tree", "-r", "-z", "HEAD"))
		(self.repo / "a b.php").write_text("<?php return 2;\n")
		stage = self.root / "stage"
		stage.mkdir()
		M["extract_candidate"](self.archive(), stage, expected)
		self.assertEqual((stage / "a b.php").read_text(), "<?php return 1;\n")
		self.assertEqual((self.repo / "a b.php").read_text(), "<?php return 2;\n")
		with self.assertRaises(RuntimeError):
			M["extract_candidate"](self.archive(), stage, {"a b.php": "0" * 40})

	def test_link_and_export_ignore_fail(self):
		(self.repo / "a").write_text("data")
		(self.repo / ".gitattributes").write_text("a export-ignore\n")
		self.commit()
		expected = M["tree_files"](self.git("ls-tree", "-r", "-z", "HEAD"))
		stage = self.root / "stage"
		stage.mkdir()
		with self.assertRaises(RuntimeError):
			M["extract_candidate"](self.archive(), stage, expected)
		(self.repo / "link").symlink_to("a")
		self.commit()
		with self.assertRaises(RuntimeError):
			M["tree_files"](self.git("ls-tree", "-r", "-z", "HEAD"))

	def test_stable_target_not_approval(self):
		row = {"runtime_sha256": "a" * 64, "maintenance_compatibility_sha256": "b" * 64,
			"runtime_parts": {"hook_descriptions_sha256": "c" * 64},
			"hook_fingerprint_profile": "wikidebates-graph-hook-descriptions-v2",
			"unavailable_hook_descriptions": 0}
		result = M["stable_pair"](row, row.copy())
		self.assertNotIn("review_sha256", result)
		for change in ({"runtime_sha256": "d" * 64}, {"unavailable_hook_descriptions": 1}):
			with self.assertRaises(RuntimeError):
				M["stable_pair"](row, row | change)
		with self.assertRaises(RuntimeError):
			M["stable_pair"](row | {"unavailable_hook_descriptions": 1},
				row | {"unavailable_hook_descriptions": 1})

	def test_periodic_fresh_distinct_leases(self):
		def row(start, expiry):
			return {"started": start, "expiry": {"fr": expiry, "en": expiry}}
		rows = [row(100, 400), row(160, 460), row(220, 520)]
		self.assertEqual(M["successive_samples"](rows, 300), rows)
		self.assertIsNone(M["successive_samples"](rows, 520))
		self.assertIsNone(M["successive_samples"]([rows[0], row(110, 410), rows[2]], 300))
		self.assertIsNone(M["successive_samples"]([rows[0], row(160, 400), rows[2]], 300))

	def test_real_private_renewal_report_structure(self):
		folder = self.root / "20261208T215101Z-f89c43"
		folder.mkdir(mode=0o700)
		stamp = datetime.datetime(2026, 12, 8, 21, 51, 1, tzinfo=datetime.timezone.utc).timestamp()
		reviews = {lang: {"database_sha256": lang} for lang in ("fr", "en")}
		paths = {lang: self.root / (lang + "-review.json") for lang in reviews}
		launcher = {
			"reviewed_runtime_matches": lambda review, row: row["runtime_match"],
			"shared_review_matches": lambda path, review, row: row["shared_match"],
		}
		def write(name, row):
			path = folder / name
			path.write_text(json.dumps(row) + "\n")
			path.chmod(0o600)
		summary = {"mode": "maintain-reviewed", "status": "complete",
			"wikis": {lang: {"reviewed_maintenance_checkpoint_status": "checkpoint-written"} for lang in reviews}}
		write("summary.json", summary)
		for lang in reviews:
			write(lang + "-preflight.jsonl", {"event": "preflight", "ready": True,
				"database_sha256": lang, "runtime_match": True, "shared_match": True})
			write(lang + "-maintain-reviewed.jsonl", {"event": "maintained", "status": "idle",
				"pending_count_after_observed": 0, "reviewed_maintenance_checkpoint": {
					"status": "checkpoint-written", "checkpoint_written": True,
					"potential_valid_until": int(stamp) + 300}})
		load = lambda path: json.loads(path.read_text())
		sample = M["renewal_sample"]
		self.assertEqual(sample(folder, load, reviews, paths, launcher, stamp - 1)["started"], stamp)
		self.assertIsNone(sample(folder, load, reviews, paths, launcher, stamp))
		write("summary.json", summary | {"handoff": "completed"})
		self.assertIsNone(sample(folder, load, reviews, paths, launcher, stamp - 1))
		write("summary.json", summary)
		write("fr-preflight.jsonl", {"event": "preflight", "ready": True,
			"database_sha256": "fr", "runtime_match": True, "shared_match": False})
		self.assertIsNone(sample(folder, load, reviews, paths, launcher, stamp - 1))
		(folder / "fr-preflight.jsonl").chmod(0o644)
		with self.assertRaises(RuntimeError):
			sample(folder, load, reviews, paths, launcher, stamp - 1)

	def test_cron_health_actual_private_receipts_and_runtime_refusal(self):
		runs = self.root / "maintenance-runs"
		runs.mkdir(mode=0o700)
		stamp = datetime.datetime(2026, 12, 8, 21, 51, 1, tzinfo=datetime.timezone.utc).timestamp()
		reviews = {lang: {"database_sha256": lang} for lang in ("fr", "en")}
		paths = {lang: self.root / (lang + "-review.json") for lang in reviews}
		launcher = {
			"reviewed_installation_matches": lambda review, row: row["installation_match"],
			"reviewed_runtime_matches": lambda review, row: row["runtime_match"],
			"shared_review_matches": lambda path, review, row: row["shared_match"],
		}
		def receipt(start, status, runtime=True, expiry=300):
			name = datetime.datetime.fromtimestamp(start, datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
			folder = runs / (name + "-aabbcc")
			folder.mkdir(mode=0o700)
			def write(name, row):
				path = folder / name
				path.write_text(json.dumps(row) + "\n")
				path.chmod(0o600)
			write("summary.json", {"mode": "maintain-reviewed", "status": status,
				"wikis": {lang: {"reviewed_maintenance_checkpoint_status": "checkpoint-written"}
					for lang in reviews} if status == "complete" else {}})
			for lang in reviews:
				write(lang + "-preflight.jsonl", {"event": "preflight", "ready": True,
					"database_sha256": lang, "installation_match": True,
					"runtime_match": runtime, "shared_match": True})
				if status == "complete":
					write(lang + "-maintain-reviewed.jsonl", {"event": "maintained", "status": "idle",
						"pending_count_after_observed": 0, "reviewed_maintenance_checkpoint": {
							"status": "checkpoint-written", "checkpoint_written": True,
							"potential_valid_until": int(start) + expiry}})
			return folder
		def observe(now):
			return M["cron_health"](runs, lambda path: json.loads(path.read_text()),
				reviews, paths, launcher, now)
		self.assertEqual(observe(stamp)["reason"], "no_recent_renewal_evidence")
		receipt(stamp, "complete")
		self.assertEqual(observe(stamp + 60)["status"], "healthy")
		receipt(stamp + 60, "stopped", runtime=False)
		# A recent failed attempt does not erase the still-fresh evidence.
		row = observe(stamp + 120)
		self.assertEqual(row["status"], "healthy")
		self.assertEqual(row["latest_preflight"]["fr"], {"ready": True, "database": True,
			"installation": True, "runtime": False, "shared_review": True})
		self.assertFalse(row["latest_preflight"]["en"]["runtime"])
		self.assertEqual(row["last_success_age_seconds"], 120)
		self.assertEqual(observe(stamp + 181)["reason"], "renewal_overdue")
		self.assertEqual(observe(stamp + 300)["reason"], "lease_expired")
		# A future-dated receipt must never prove current health.
		receipt(stamp + 600, "complete")
		self.assertEqual(observe(stamp + 301)["reason"], "lease_expired")
		fresh = receipt(stamp + 360, "complete")
		self.assertEqual(observe(stamp + 361)["reason"], "recent_bilingual_renewal")
		preflight = fresh / "fr-preflight.jsonl"
		original = preflight.read_text()
		preflight.write_text(json.dumps(json.loads(original) | {"installation_match": False}))
		self.assertEqual(observe(stamp + 361)["reason"], "lease_expired")
		preflight.write_text(original)
		malformed = receipt(stamp + 362, "complete")
		(malformed / "summary.json").write_text("[]")
		self.assertEqual(observe(stamp + 363)["reason"], "recent_bilingual_renewal")
		(fresh / "fr-maintain-reviewed.jsonl").chmod(0o644)
		self.assertEqual(observe(stamp + 361)["reason"], "lease_expired")
		before = sorted(str(p) for p in runs.rglob("*"))
		observe(stamp + 361)
		self.assertEqual(sorted(str(p) for p in runs.rglob("*")), before)

	def test_relation_receipt_needs_real_installation_shared_review_and_maintenance(self):
		runs = self.root / "maintenance-runs"
		runs.mkdir(mode=0o700)
		folder = runs / "20261208T215101Z-aabbcc"
		folder.mkdir(mode=0o700)
		stamp = datetime.datetime(2026, 12, 8, 21, 51, 1, tzinfo=datetime.timezone.utc).timestamp()
		reviews = {lang: {"database_sha256": lang} for lang in ("fr", "en")}
		paths = {lang: self.root / (lang + "-review.json") for lang in reviews}
		launcher = {"reviewed_installation_matches": lambda review, row: row["installation_match"],
			"reviewed_runtime_matches": lambda *args: False,
			"shared_review_matches": lambda path, review, row: row["shared_match"]}
		def write(name, *rows):
			path = folder / name
			path.write_text("".join(json.dumps(row) + "\n" for row in rows))
			path.chmod(0o600)
		summary = {"mode": "maintain-reviewed", "status": "complete",
			"wikis": {lang: {"reviewed_maintenance_checkpoint_status": "checkpoint-written"} for lang in reviews}}
		write("summary.json", summary)
		rows = {lang: {"event": "preflight", "ready": True, "database_sha256": lang,
			"installation_match": True, "shared_match": True, "relation_only_maintenance": True,
			"reviewed_installation": {"capture_sha256": "a" * 64, "schema_sha256": {"schema": "b" * 64}},
			"configured_review_source_sha256": "c" * 64, "configured_review_descriptor_sha256": "d" * 64}
			for lang in reviews}
		relation = {"event": "reconciliation-start", "relation_only_maintenance": True,
			"reviewed_maintenance": True, "previous_scan_complete": True, "metadata_sha256": "a" * 64}
		maintained = {"event": "maintained", "status": "idle", "pending_count_after_observed": 0,
			"reviewed_maintenance_checkpoint": {"status": "checkpoint-written", "checkpoint_written": True,
				"potential_valid_until": int(stamp) + 300}}
		for lang in reviews:
			write(lang + "-preflight.jsonl", rows[lang])
			write(lang + "-maintain-reviewed.jsonl", relation, maintained)
		def health():
			return M["cron_health"](runs, lambda path: json.loads(path.read_text()), reviews, paths, launcher, stamp + 1)
		self.assertEqual(health()["status"], "healthy")
		self.assertEqual(health()["latest_preflight"]["fr"], {"ready": True, "database": True,
			"installation": True, "shared_review": True, "relation": True})
		witness = M["relation_witness"](launcher, reviews["fr"], paths["fr"], rows["fr"])
		self.assertEqual(witness["capture_sha256"], "a" * 64)
		for bad in ({"ready": False}, {"database_sha256": "foreign"}, {"installation_match": False},
			{"shared_match": False}, {"relation_only_maintenance": False}):
			write("fr-preflight.jsonl", rows["fr"] | bad)
			self.assertEqual(health()["reason"], "no_recent_renewal_evidence")
			with self.assertRaises(RuntimeError):
				M["relation_witness"](launcher, reviews["fr"], paths["fr"], rows["fr"] | bad)
		write("fr-preflight.jsonl", rows["fr"])
		for bad in ({"metadata_sha256": "f" * 64}, {"previous_scan_complete": False},
			{"reviewed_maintenance": False}, {"relation_only_maintenance": False}):
			write("fr-maintain-reviewed.jsonl", relation | bad, maintained)
			self.assertEqual(health()["reason"], "no_recent_renewal_evidence")
		write("fr-maintain-reviewed.jsonl", maintained)
		self.assertEqual(health()["reason"], "no_recent_renewal_evidence")
		write("fr-maintain-reviewed.jsonl", relation, maintained | {"pending_count_after_observed": 1})
		self.assertEqual(health()["reason"], "no_recent_renewal_evidence")
		write("fr-maintain-reviewed.jsonl", relation, maintained)
		write("summary.json", summary | {"deployment_hold": True})
		self.assertEqual(health()["reason"], "no_recent_renewal_evidence")
		write("summary.json", summary)
		self.assertEqual(health()["status"], "healthy")


	def test_stable_binding_uses_state_not_historical_database(self):
		launcher = {"reviewed_installation_matches": lambda *args: False,
			"reviewed_database_matches": lambda review, row, state: row["stable"] == state["relation_binding"],
			"relation_binding_matches": lambda state, row: row["stable"] == state["relation_binding"],
			"shared_review_matches": lambda *args: True}
		review = {"database_sha256": "old"}
		event = {"database_sha256": "current", "ready": True, "stable": {"format": "relation-binding-v1"}}
		state = {"relation_binding": event["stable"]}
		M["check_installation"](launcher, review, None, event, state)
		with self.assertRaises(RuntimeError):
			M["check_installation"](launcher, review, None, event)
		with self.assertRaises(RuntimeError):
			M["check_installation"](launcher, review, None, event | {"stable": {}}, state)

	def test_health_command_sanitizes_unexpected_installation_error(self):
		with (patch.dict(M["D"], {"PRODUCTION": self.root}), patch.object(
			runpy, "run_path", side_effect=SyntaxError("private path")),
			contextlib.redirect_stdout(io.StringIO()) as output):
			self.assertEqual(M["health_command"](None), 1)
		self.assertEqual(json.loads(output.getvalue()),
			{"status": "unavailable", "reason": "health_observation_failed"})

	def test_health_never_creates_missing_private_dirs(self):
		missing = self.root / "missing"
		with self.assertRaises(FileNotFoundError):
			M["existing_private_dir"](missing)
		self.assertFalse(missing.exists())
		missing.mkdir(mode=0o755)
		with self.assertRaises(RuntimeError):
			M["existing_private_dir"](missing)

	def test_optional_wakeup_and_passive_proof_exclude_each_other(self):
		acquire = M["acquire_wakeup_exclusion"]
		self.assertEqual(M["WAKEUP_EXCLUSION_VERSION"], 1)
		fd = acquire(self.root)
		try:
			with self.assertRaises(BlockingIOError):
				acquire(self.root)
		finally:
			os.close(fd)
		fd = acquire(self.root)
		os.close(fd)
		path = self.root / "journal-wakeup-exclusion.lock"
		self.assertEqual(path.stat().st_mode & 0o777, 0o600)
		path.chmod(0o644)
		with self.assertRaises(RuntimeError):
			acquire(self.root)
		path.unlink()
		path.symlink_to(self.root / "unrelated")
		with self.assertRaises(OSError):
			acquire(self.root)
		self.assertFalse((self.root / "unrelated").exists())

	def test_cron_runner_private_and_exact(self):
		state = self.root
		path = state / "reviewed.sh"
		path.write_text("runArgumentGraphCampaign.py --mode maintain-reviewed\n")
		path.chmod(0o600)
		line = ("* * * * * /bin/sh " + str(path) + "\n").encode()
		self.assertEqual(M["cron_runner"](line, state)[0], path)
		with self.assertRaises(RuntimeError):
			M["cron_runner"](line + line, state)
		path.chmod(0o644)
		with self.assertRaises(RuntimeError):
			M["cron_runner"](line, state)


if __name__ == "__main__":
	unittest.main()
