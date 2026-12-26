"""Exercise release resumption with private durable state and failed boundaries."""
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest

T = runpy.run_path(str(Path(__file__).resolve().parents[2] / "maintenance/GraphReleaseTransition.py"))
D = runpy.run_path(str(Path(__file__).resolve().parents[2] / "maintenance/deployCompatibleGraphRelease.py"))
LANGS = ("fr", "en")


def private(path):
	path.mkdir(mode=0o700, exist_ok=True)
	return path


def load(path):
	if path.is_symlink() or path.stat().st_mode & 0o777 != 0o600:
		raise RuntimeError("Not a private record")
	return json.loads(path.read_text())


def save(path, value):
	fd, name = tempfile.mkstemp(dir=path.parent)
	with os.fdopen(fd, "w") as out:
		json.dump(value, out)
		out.flush()
		os.fsync(out.fileno())
	os.replace(name, path)


class TransitionTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.state = Path(self.temp.name)
		self.old = {l: {"language": l, "review": "old"} for l in LANGS}
		self.new = {l: {"language": l, "review": "new"} for l in LANGS}
		self.manifest = T["validate_manifest"]({"version": 1,
			"from": {"farm": "1" * 40, "core": "2" * 40}, "to": {"farm": "3" * 40, "core": "4" * 40},
			"old": {l: T["digest"](self.old[l]) for l in LANGS},
			"next": {l: T["digest"](self.new[l]) for l in LANGS}})
		self.pair = self.manifest["from"].copy()
		self.active = self.old.copy()
		self.calls = []
		self.failed = None
		self.intent = False
		self.sealed = True
		self.paths = {l: self.state / (l + "-review.json") for l in LANGS}

	def progress(self):
		return T["load_progress"](self.state, self.manifest, load)

	def verify_hold(self, hold):
		self.assertEqual(load(self.state / T["HOLD"]), {"version": 1, "id": hold})

	def stage(self, hold):
		self.verify_hold(hold)
		self.calls.append("stage")
		self.assertEqual(self.pair, self.manifest["from"])
		self.assertEqual(self.active, self.old)
		self.intent = not T["revocation_only_predecessor"](self.manifest)
		if self.failed == "stage":
			raise RuntimeError("stage interrupted")

	def revoke(self, label):
		self.calls.append(label)
		self.sealed = False

	def checkout(self):
		self.assertFalse(self.sealed)
		self.calls.append("checkout")
		self.pair["farm"] = self.manifest["to"]["farm"]
		if self.failed == "checkout":
			raise RuntimeError("checkout interrupted after Farm fast-forward")
		self.pair = self.manifest["to"].copy()

	def select(self, hold):
		self.verify_hold(hold)
		self.calls.append("select")
		if T["revocation_only_predecessor"](self.manifest) and not self.intent:
			self.assertFalse(self.sealed)
			self.assertEqual(self.pair, self.manifest["to"])
			self.assertEqual(self.active, self.old)
			self.intent = True
		self.assertTrue(self.intent)
		self.active["en"] = self.new["en"]
		if self.failed == "select":
			raise RuntimeError("selection interrupted between descriptors")
		self.active = self.new.copy()
		self.sealed = True

	def accept(self, hold):
		self.verify_hold(hold)
		self.calls.append("accept")
		self.assertEqual(self.active, self.new)
		self.assertEqual(self.pair, self.manifest["to"])
		self.sealed = True
		if self.failed == "http":
			raise RuntimeError("HTTP unavailable")
		self.intent = False
		if self.failed == "after-complete":
			raise RuntimeError("interrupted after native completion")

	def verify(self):
		self.calls.append("verify")
		self.assertEqual(self.active, self.new)
		self.assertEqual(self.pair, self.manifest["to"])
		self.assertFalse(self.intent)
		if self.failed == "verify":
			raise RuntimeError("final check failed")

	def coordinate(self):
		record = self.progress()
		T["check_checkout"](self.manifest, record, self.pair)
		T["validate_active"](self.manifest, self.active, record)
		T["coordinate"](self.state, self.manifest, record, load, save, private,
			{"stage": self.stage, "revoke": self.revoke, "checkout": self.checkout,
				"select": self.select, "accept": self.accept, "verify_completed": self.verify,
				**({"verify_recertification": self.recertification_evidence}
					if hasattr(self, "recertification_evidence") else {})})

	def assert_complete(self):
		self.assertIsNone(self.progress())
		self.assertFalse((self.state / T["HOLD"]).exists())
		receipt = T["load_completed"](self.state, self.manifest, load)
		self.assertEqual(receipt["phase"], "accepted")
		self.assertTrue(self.sealed)
		self.assertEqual(self.active, self.new)

	def test_success_has_correct_order(self):
		self.coordinate()
		self.assertEqual(self.calls, ["stage", "revoke-predecessor", "checkout", "select", "accept", "verify"])
		self.assert_complete()

	def test_bootstrap_requires_explicit_manifest_and_resumes_after_checkout(self):
		self.manifest = T["validate_manifest"](self.manifest | {"version": 2, "predecessor": "revocation-only"})
		for bad in (self.manifest | {"predecessor": "auto"}, self.manifest | {"version": 1},
			{key: value for key, value in self.manifest.items() if key != "predecessor"}):
			with self.assertRaises(RuntimeError):
				T["validate_manifest"](bad)
		self.failed = "checkout"
		with self.assertRaises(RuntimeError):
			self.coordinate()
		record = self.progress()
		self.assertEqual(record["phase"], "revoked")
		self.assertFalse(self.intent)
		self.verify_hold(record["hold_id"])
		T["validate_native_progress"](self.manifest, record, self.active, None, self.paths, self.new)
		with self.assertRaises(RuntimeError):
			T["validate_native_progress"](self.manifest, record, self.new, None, self.paths, self.new)
		self.failed = "select"
		with self.assertRaises(RuntimeError):
			self.coordinate()
		self.assertTrue(self.intent)
		self.assertEqual(self.progress()["phase"], "revoked")
		self.failed = None
		self.coordinate()
		self.assert_complete()

	def test_revocation_only_still_checks_db_installation_and_shared_review(self):
		review = {"database_sha256": "expected"}
		event = {"ready": True, "database_sha256": "expected", "installation": True, "shared": True, "runtime": False}
		launcher = {
			"reviewed_installation_matches": lambda review, event: event["installation"],
			"shared_review_matches": lambda path, current, event: event["shared"],
			"reviewed_runtime_matches": lambda review, event: event["runtime"],
		}
		check = D["preflight_evidence"]
		with self.assertRaises(RuntimeError):
			check(launcher, review, review, self.paths["fr"], event)
		self.assertEqual(check(launcher, review, review, self.paths["fr"], event, revocation_only=True),
			"REVOCATION_ONLY_RUNTIME_MISMATCH")
		for change in ({"database_sha256": "foreign"}, {"ready": False}, {"installation": False}, {"shared": False}):
			with self.assertRaises(RuntimeError):
				check(launcher, review, review, self.paths["fr"], event | change, revocation_only=True)
		self.assertEqual(check(launcher, review, review, self.paths["fr"], event | {"runtime": True}), "OK")

	def recertification_manifest(self):
		return self.manifest | {"version": 3, "to": self.manifest["from"].copy(),
			"predecessor": "revocation-only", "nonce": "b" * 32,
			"configuration": {name: "c" * 64 for name in T["RECERTIFICATION_CONFIGS"]},
			"runtime": {lang: "d" * 64 for lang in LANGS}, "scope_policy": "disabled-only"}

	def test_same_pair_requires_separate_exact_manifest(self):
		manifest = self.recertification_manifest()
		self.assertEqual(T["validate_manifest"](manifest), manifest)
		self.assertTrue(T["revocation_only_predecessor"](manifest))
		for bad in (manifest | {"to": self.manifest["to"]}, manifest | {"nonce": "bad"},
				manifest | {"version": 2}, manifest | {"scope_policy": "restore"},
				manifest | {"configuration": {}}, manifest | {"runtime": {"fr": "d" * 64}},
				manifest | {"next": manifest["old"]}):
			with self.assertRaises(RuntimeError):
				T["validate_manifest"](bad)
		self.assertNotEqual(T["digest"](manifest), T["digest"](manifest | {"nonce": "a" * 32}))
		self.assertNotEqual(T["digest"](manifest), T["digest"](manifest | {"runtime": {"fr": "e" * 64, "en": "d" * 64}}))

	def test_same_pair_requires_authenticated_adapter_and_no_checkout(self):
		self.manifest = T["validate_manifest"](self.recertification_manifest())
		with self.assertRaisesRegex(RuntimeError, "Authenticated recertification adapter required"):
			self.coordinate()
		self.assertEqual(self.calls, [])
		self.assertIsNone(self.progress())
		self.recertification_evidence = lambda manifest, record, checkpoint: None
		with self.assertRaisesRegex(RuntimeError, "Exact recertification evidence refused"):
			self.coordinate()
		self.assertIsNone(self.progress())
		evidence = []
		def verify(manifest, record, checkpoint):
			self.assertEqual(manifest, self.manifest)
			self.assertEqual(self.pair, manifest["to"])
			evidence.append((checkpoint, record["phase"] if record else None))
			return True
		self.recertification_evidence = verify
		self.coordinate()
		self.assert_complete()
		self.assertNotIn("checkout", self.calls)
		self.assertEqual(evidence, [("entry", None), ("held", "prepared"), ("select", "revoked"), ("acceptance", "accepted")])
		# The same accepted operation cannot start again, even if a stale
		# caller presents the earlier descriptors as current.
		self.active = self.old.copy()
		with self.assertRaisesRegex(RuntimeError, "already accepted"):
			self.coordinate()
		self.assertIsNone(self.progress())
		self.assertFalse((self.state / T["HOLD"]).exists())

	def test_same_pair_unavailable_final_evidence_retains_hold(self):
		self.manifest = T["validate_manifest"](self.recertification_manifest())
		def verify(manifest, record, checkpoint):
			if checkpoint == "acceptance":
				raise RuntimeError("fresh FPM proof unavailable")
			return True
		self.recertification_evidence = verify
		with self.assertRaisesRegex(RuntimeError, "fresh FPM proof unavailable"):
			self.coordinate()
		self.verify_hold(self.progress()["hold_id"])
		self.assertIsNone(T["load_completed"](self.state, self.manifest, load))
		self.assertFalse(self.sealed)
		self.recertification_evidence = lambda manifest, record, checkpoint: True
		self.coordinate()
		self.assert_complete()

	def test_interrupted_checkout_reuses_hold_and_does_not_repeat_stage(self):
		self.failed = "checkout"
		with self.assertRaises(RuntimeError):
			self.coordinate()
		record = self.progress()
		self.assertEqual(record["phase"], "revoked")
		self.assertEqual(self.pair, {"farm": self.manifest["to"]["farm"], "core": self.manifest["from"]["core"]})
		self.verify_hold(record["hold_id"])
		self.assertFalse(self.sealed)
		self.failed = None
		self.calls.clear()
		self.coordinate()
		self.assertEqual(self.calls, ["checkout", "select", "accept", "verify"])
		self.assert_complete()
		self.assertEqual(T["load_completed"](self.state, self.manifest, load)["hold_id"], record["hold_id"])

	def test_interrupted_selection_with_mixed_reviews(self):
		self.failed = "select"
		with self.assertRaises(RuntimeError):
			self.coordinate()
		self.assertEqual(self.progress()["phase"], "revoked")
		self.assertEqual(self.active, {"fr": self.old["fr"], "en": self.new["en"]})
		self.failed = None
		self.calls.clear()
		self.coordinate()
		self.assertEqual(self.calls, ["checkout", "select", "accept", "verify"])
		self.assert_complete()

	def test_failed_http_or_native_completion_keeps_hold(self):
		for failure in ("http", "after-complete", "verify"):
			with self.subTest(failure=failure):
				# Use an independent fixture for every acceptance failure.
				self.setUp()
				self.failed = failure
				with self.assertRaises(RuntimeError):
					self.coordinate()
				record = self.progress()
				self.assertEqual(record["phase"], "selected")
				self.verify_hold(record["hold_id"])
				self.assertFalse(self.sealed)
				self.assertIsNone(T["load_completed"](self.state, self.manifest, load))
				self.failed = None
				self.calls.clear()
				self.coordinate()
				self.assertEqual(self.calls, ["accept", "verify"])
				self.assert_complete()

	def test_prepared_crash_before_hold_can_resume(self):
		record = {"version": 1, "approval": T["digest"](self.manifest), "phase": "prepared", "hold_id": "a" * 32}
		save(self.state / T["PROGRESS"], record)
		self.coordinate()
		self.assert_complete()

	def test_missing_or_unrelated_hold_not_adopted(self):
		save(self.state / T["HOLD"], {"version": 1, "id": "a" * 32})
		with self.assertRaises(RuntimeError):
			self.coordinate()
		self.assertIsNone(self.progress())
		self.assertEqual(self.calls, [])
		(self.state / T["HOLD"]).unlink()
		record = {"version": 1, "approval": T["digest"](self.manifest), "phase": "revoked", "hold_id": "b" * 32}
		save(self.state / T["PROGRESS"], record)
		with self.assertRaises(RuntimeError):
			self.coordinate()
		self.assertEqual(self.calls, [])

	def test_recover_after_receipt_before_cleanup(self):
		self.pair = self.manifest["to"].copy()
		self.active = self.new.copy()
		record = {"version": 1, "approval": T["digest"](self.manifest), "phase": "accepted", "hold_id": "a" * 32}
		save(self.state / T["PROGRESS"], record)
		save(self.state / T["HOLD"], {"version": 1, "id": record["hold_id"]})
		self.sealed = False
		self.coordinate()
		self.assertEqual(self.calls, ["verify", "accept", "verify"])
		self.assert_complete()
		# Simulate a crash after the hold was removed but before progress cleanup.
		save(self.state / T["PROGRESS"], record)
		self.calls.clear()
		self.coordinate()
		self.assertEqual(self.calls, ["verify"])
		self.assert_complete()

	def test_refuses_unrelated_checkout_active_review_and_plan(self):
		self.pair["core"] = "0" * 40
		with self.assertRaises(RuntimeError):
			self.coordinate()
		self.pair = self.manifest["from"].copy()
		self.active["fr"] = self.new["fr"]
		with self.assertRaises(RuntimeError):
			self.coordinate()
		self.active = self.old.copy()
		bad = self.manifest | {"version": True}
		with self.assertRaises(RuntimeError):
			T["validate_manifest"](bad)
		self.assertEqual(self.calls, [])
		self.assertFalse((self.state / T["HOLD"]).exists())

	def test_native_intent_must_bind_both_exact_reviews(self):
		intent = {"version": 1, "wikis": {l: {"active_path": str(self.paths[l]),
			"old": self.old[l], "new": self.new[l]} for l in LANGS}}
		T["expected_intent"](self.manifest, intent, self.paths, self.new)
		with self.assertRaises(RuntimeError):
			T["expected_intent"](self.manifest, intent | {"selection": "reverse"}, self.paths, self.new)
		intent["wikis"]["fr"]["new"] = self.old["fr"]
		with self.assertRaises(RuntimeError):
			T["expected_intent"](self.manifest, intent, self.paths, self.new)

	def test_separate_dependency_or_schema_migration(self):
		entries = [(name, "100644", "100644") for name in
			("src/WikipediaPreview.php", "extension.json", "sql/mysql/graph.sql", "composer.lock", "vendor/a.php")]
		self.assertEqual(D["incompatible_paths"](entries), ["sql/mysql/graph.sql", "composer.lock", "vendor/a.php"])

	def test_revocation_receipts(self):
		row = {"event": "maintained", "revocation_only": True, "checkpoint_written": False,
			"reviewed_maintenance_checkpoint": {"status": "revoked"}}
		raw = b"\n".join(json.dumps(r).encode() for r in (row, row))
		self.assertTrue(D["revoked"](raw))
		self.assertFalse(D["revoked"](json.dumps(row).encode()))
		self.assertFalse(D["revoked"](raw.replace(b'"revoked"', b'"checkpoint-written"')))


if __name__ == "__main__":
	unittest.main()
