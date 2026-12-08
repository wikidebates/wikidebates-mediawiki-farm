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


if __name__ == "__main__":
	unittest.main()
