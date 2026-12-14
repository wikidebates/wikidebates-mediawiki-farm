import copy
from dataclasses import dataclass
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import deploymentBatchReview as review

A, B, C, D, E, F = (ch * 40 for ch in "abcdef")


@dataclass(frozen=True)
class Member:
	slug: str
	repo: str
	number: int
	head: str
	pin: str


class BatchReviewTests(unittest.TestCase):
	def setUp(self):
		self.members = tuple(Member(slug, "wikidebates/" + slug, n, head, "extensions/" + slug)
			for slug, n, head in (("core", 1, B), ("vector", 2, C)))
		self.plan = SimpleNamespace(farm_base=A, members=self.members,
			checks=(("baseline", "baseline.yml"), ("http", "http.yml")))
		self.farm = Mock()
		self.farm.main.return_value = A
		self.farm.exact_pr_merge.return_value = F
		self.farm_pr = {"number": 19, "draft": True, "head": {"sha": E}}
		self.farm.pr.side_effect = lambda repo, number: copy.deepcopy(self.farm_pr)
		self.store = Mock(coordinator=self.farm, registry={}, active={"core", "vector"})
		self.store.restore_pr.return_value = self.plan
		self.coordinators, self.sources = {}, {}
		for m in self.members:
			component = SimpleNamespace(slug=m.slug, repo=m.repo, pin=m.pin)
			c = Mock(mode="active", repo=m.repo, pin_path=m.pin, component=component)
			c.source_allowed.return_value = True
			c.main.return_value = A
			c.pin.return_value = D
			c.ancestor.return_value = True
			c.exact_pr_merge.return_value = E
			self.sources[m.slug] = {"number": m.number, "draft": False, "state": "open", "merged": False,
				"head": {"sha": m.head, "repo": {"full_name": m.repo}},
				"base": {"ref": "main", "repo": {"full_name": m.repo}}, "merge_commit_sha": F}
			c.pr.side_effect = lambda repo, number, slug=m.slug: copy.deepcopy(self.sources[slug])
			self.coordinators[m.slug] = c
			self.store.registry[m.slug] = component
		self.slot = Mock(return_value=True)
		self.reviewer = review.BatchReviewer(self.store, self.coordinators, self.slot)
		self.addCleanup(self.assert_no_writes)

	def assert_no_writes(self):
		for c in [self.farm, *self.coordinators.values()]:
			c.write.assert_not_called()
			c.gate.assert_not_called()
			c.status.assert_not_called()

	def merge(self, slug):
		self.sources[slug].update(state="closed", merged=True)

	def run_review(self):
		return self.reviewer.review(self.plan, 19)

	def test_open_partial_then_all_merged(self):
		first = self.run_review()
		self.assertEqual(first.phase, "awaiting_sources")
		self.assertEqual(first.pending_sources, ("core", "vector"))
		self.merge("core")
		self.assertEqual(self.run_review().phase, "partially_merged")
		self.assertEqual(self.run_review().pending_sources, ("vector",))
		self.merge("vector")
		self.assertEqual(self.run_review().phase, "all_sources_merged")
		for c in self.coordinators.values():
			self.assertGreaterEqual(c.verify_rules.call_count, 2)
			self.assertGreaterEqual(c.merged_core.call_count, 2)

	def test_union_ci_and_stricter_provenance(self):
		self.run_review()
		self.farm.farm_tests.assert_called_once_with(self.farm_pr, F, dict(self.plan.checks), ordinary=True)
		self.assertEqual(self.store.restore_pr.call_count, 2)
		self.assertEqual(self.slot.call_count, 2)

	def test_missing_combined_ci_never_yields_observation(self):
		self.merge("core")
		self.merge("vector")
		self.farm.farm_tests.side_effect = RuntimeError("Missing combined CI")
		with self.assertRaisesRegex(RuntimeError, "Missing combined CI"):
			self.run_review()

	def test_source_changed_during_ci_requires_new_review(self):
		self.farm.farm_tests.side_effect = lambda *a, **k: self.merge("core")
		with self.assertRaisesRegex(ValueError, "changed during review"):
			self.run_review()
		self.farm.farm_tests.side_effect = None
		self.assertEqual(self.run_review().phase, "partially_merged")

	def test_partial_merge_then_other_source_changes_or_closes(self):
		self.merge("core")
		self.sources["vector"]["head"]["sha"] = D
		with self.assertRaisesRegex(ValueError, "source identity"):
			self.run_review()
		self.sources["vector"]["head"]["sha"] = C
		self.sources["vector"].update(state="closed", merged=False)
		with self.assertRaisesRegex(ValueError, "not open or exactly merged"):
			self.run_review()
		self.farm.farm_tests.assert_not_called()

	def test_superseded_merged_source_rejected(self):
		self.merge("core")
		self.coordinators["core"].merged_core.side_effect = RuntimeError("superseded")
		with self.assertRaisesRegex(RuntimeError, "superseded"):
			self.run_review()
		self.farm.farm_tests.assert_not_called()

	def test_inactive_or_weakened_protection_rejected(self):
		c = self.coordinators["vector"]
		c.mode = "pilot"
		with self.assertRaisesRegex(ValueError, "policy changed"):
			self.run_review()
		c.mode = "active"
		c.verify_rules.side_effect = RuntimeError("rules")
		with self.assertRaisesRegex(RuntimeError, "rules"):
			self.run_review()

	def test_farm_slot_expiry_or_base_drift(self):
		self.slot.side_effect = [True, False]
		with self.assertRaisesRegex(ValueError, "slot changed"):
			self.run_review()
		self.slot.side_effect = None
		self.farm.main.return_value = B
		with self.assertRaisesRegex(ValueError, "slot changed"):
			self.run_review()

	def test_farm_merge_ref_or_draft_drift(self):
		self.farm.farm_tests.side_effect = lambda *a, **k: self.farm_pr.update(draft=False)
		with self.assertRaisesRegex(ValueError, "changed during review"):
			self.run_review()
		self.farm.farm_tests.side_effect = None
		self.farm.exact_pr_merge.side_effect = [F, E]
		with self.assertRaisesRegex(ValueError, "changed during review"):
			self.run_review()

	def test_foreign_source_or_pin_ancestry_fails_closed(self):
		self.sources["core"]["base"]["repo"]["full_name"] = "foreign/core"
		with self.assertRaisesRegex(ValueError, "source identity"):
			self.run_review()
		self.sources["core"]["base"]["repo"]["full_name"] = self.members[0].repo
		self.coordinators["core"].ancestor.return_value = False
		with self.assertRaisesRegex(ValueError, "discard or duplicate"):
			self.run_review()

	def test_read_failure_not_swallowed(self):
		self.farm.pr.side_effect = ConnectionError("read failed")
		with self.assertRaisesRegex(ConnectionError, "read failed"):
			self.run_review()
