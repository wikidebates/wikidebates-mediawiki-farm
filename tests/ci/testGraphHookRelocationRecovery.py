"""Exact recovery helper policy fixtures; no production state."""
import runpy
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
M = runpy.run_path(str(ROOT / "maintenance/recoverGraphReleaseHookRelocation.py"))
T = runpy.run_path(str(ROOT / "maintenance/GraphReleaseTransition.py"))


class Recovery(unittest.TestCase):
	def test_amend_revoked_only(self):
		old = {"version": 2, "predecessor": "revocation-only", "from": M["FROM"], "to": M["TO"],
			"old": {"fr": "a" * 64, "en": "b" * 64}, "next": {"fr": "c" * 64, "en": "d" * 64}}
		new = old | {"next": {"fr": "e" * 64, "en": "f" * 64}}
		progress = {"version": 1, "phase": "revoked", "hold_id": "a" * 32, "approval": T["digest"](old)}
		result = M["amend_record"](T, old, new, progress)
		self.assertEqual(result, progress | {"approval": T["digest"](new)})
		for phase in ("prepared", "selected", "accepted"):
			with self.assertRaises(RuntimeError):
				M["amend_record"](T, old, new, progress | {"phase": phase})
		with self.assertRaises(RuntimeError):
			M["amend_record"](T, old, new | {"old": new["next"]}, progress)

	def test_hook_proof_requires_exact_aggregate_and_every_other_part(self):
		common = {"hook_fingerprint_profile": "wikidebates-graph-hook-descriptions-v2",
			"unavailable_hook_descriptions": 0}
		ir = common | {"runtime_sha256": "r", "maintenance_compatibility_sha256": "c",
			"runtime_parts": {"hook_descriptions_sha256": "actual", "settings": "same"}}
		sr = ir | {"runtime_parts": {"hook_descriptions_sha256": "staged", "settings": "same"}}
		ih = {"raw": "actual", "mapped": "actual", "paths_mapped": 0, "hooks": {"Hook": ["x", "x"]}}
		sh = {"raw": "staged", "mapped": "actual", "paths_mapped": 1, "hooks": {"Hook": ["y", "x"]}}
		self.assertEqual(M["hook_equivalence"]((ir, ih), (sr, sh), sr, ("r", "c", "actual")), ["Hook"])
		for bad in (sh | {"mapped": "different"}, sh | {"paths_mapped": 0},
			sh | {"hooks": {"Hook": ["y", "z"]}}, sh | {"raw": "incorrect"}):
			with self.assertRaises(RuntimeError):
				M["hook_equivalence"]((ir, ih), (sr, bad), sr, ("r", "c", "actual"))
		with self.assertRaises(RuntimeError):
			M["hook_equivalence"]((ir, ih), (sr | {"runtime_parts": {"hook_descriptions_sha256": "staged",
				"settings": "different"}}, sh), sr, ("r", "c", "actual"))


	def test_new_installed_review_does_not_claim_historical_equivalence(self):
		common = {"hook_fingerprint_profile": "wikidebates-graph-hook-descriptions-v2",
			"unavailable_hook_descriptions": 0}
		row = common | {"runtime_sha256": "r", "maintenance_compatibility_sha256": "c",
			"runtime_parts": {"hook_descriptions_sha256": "actual", "settings": "same"}}
		old = row | {"runtime_parts": {"hook_descriptions_sha256": "old", "settings": "same"}}
		h = {"raw": "actual", "mapped": "actual", "paths_mapped": 0,
			"hooks": {"Hook": ["x", "x"]}, "registered": {"Hook": ["Handler::handle"]}, "anonymous": []}
		check = M["installed_equivalence"]
		result = check((row, h), (row, h.copy()), old, ("r", "c", "actual"), "old")
		self.assertEqual(result["historical_cause"], "unresolved")
		self.assertTrue(result["current_hooks_equal"])
		for bad in (h | {"mapped": "changed"}, h | {"paths_mapped": 1},
			h | {"registered": {"Hook": ["Other::handle"]}}, h | {"anonymous": [{"source": "unknown"}]}):
			with self.assertRaises(RuntimeError):
				check((row, h), (row, bad), old, ("r", "c", "actual"), "old")
		for invalid in (row | {"runtime_sha256": "unknown"}, row | {"unavailable_hook_descriptions": 1},
			row | {"runtime_parts": {"hook_descriptions_sha256": "actual", "settings": "changed"}}):
			with self.assertRaises(RuntimeError):
				check((row, h), (invalid, h), old, ("r", "c", "actual"), "old")
		with self.assertRaises(RuntimeError):
			check((row, h), (row, h), old, ("r", "c", "actual"), "wrong-old")
		with self.assertRaises(RuntimeError):
			check((row, h), (row, h), row, ("r", "c", "actual"), "actual")


if __name__ == "__main__":
	unittest.main()
