"""Retirement requires migration proof, not authorization of a reader lease."""
from pathlib import Path
import runpy
import unittest

M = runpy.run_path(str(Path(__file__).resolve().parents[2] / "maintenance/retireSmwTables.py"))


class MigrationEvidence(unittest.TestCase):
	def test_only_completed_installed_migration_metadata_is_relevant(self):
		review = {"database_sha256": "a", "schema_sha256": {"native": "b"}, "capture_sha256": "c"}
		event = {"ready": True, "database_sha256": "a", "reviewed_installation": {
			"schema_sha256": {"native": "b"}, "capture_sha256": "c"}}
		for state in ("published", "unsealed", "inconsistent"):
			event["reviewed_installation"]["checkpoint_state"] = state
			self.assertTrue(M["migration_evidence_matches"](review, event))
		for key, wrong in (("ready", False), ("database_sha256", "foreign"), ("reviewed_installation", None)):
			self.assertFalse(M["migration_evidence_matches"](review, event | {key: wrong}))
		for key in ("schema_sha256", "capture_sha256"):
			bad = event["reviewed_installation"] | {key: "changed"}
			self.assertFalse(M["migration_evidence_matches"](review, event | {"reviewed_installation": bad}))


if __name__ == "__main__":
	unittest.main()
