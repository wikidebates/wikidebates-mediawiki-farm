from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import copy
import unittest
from unittest.mock import Mock

import deploymentBatchRecovery as recovery

A, B, C = (ch * 40 for ch in "abc")
BRANCH = "deploy-coordinated/batch-v1-" + A + "-" + "d" * 64
NOW = datetime(2026, 12, 14, 18, tzinfo=timezone.utc)


class HistoricalBatchTests(unittest.TestCase):
	def setUp(self):
		self.farm = Mock(bot="deployment[bot]")
		self.farm.main.return_value = A
		self.plan = SimpleNamespace(farm_base=A, branch=lambda: BRANCH)
		self.store = Mock(coordinator=self.farm)
		self.store.read_child.return_value = self.plan
		self.store.read_ref.return_value = B
		self.pr = {"number": 19, "state": "open", "user": {"login": self.farm.bot},
			"html_url": f"https://github.com/{recovery.FARM}/pull/19",
			"head": {"sha": B, "ref": BRANCH, "repo": {"full_name": recovery.FARM}},
			"base": {"sha": A, "ref": "main", "repo": {"full_name": recovery.FARM}},
			"created_at": (NOW - timedelta(minutes=10)).isoformat()}
		self.farm.pr.side_effect = lambda *a: copy.deepcopy(self.pr)
		self.history = recovery.HistoricalBatchStore(self.store)
		self.addCleanup(self.farm.write.assert_not_called)
		self.addCleanup(self.farm.gate.assert_not_called)

	def observe(self, now=NOW):
		return self.history.observe(19, now)

	def test_active_turn_and_exact_expiry(self):
		batch = self.observe()
		self.assertEqual(batch.phase(NOW), "active")
		self.assertEqual(batch.expires_at, NOW + timedelta(minutes=35))
		self.assertEqual(batch.phase(batch.expires_at), "expired")
		self.store.read_child.assert_called_once_with(B, BRANCH, A)

	def test_stale_base_uses_original_parent_not_live_main(self):
		self.farm.main.return_value = C
		self.pr["base"]["sha"] = C
		batch = self.observe()
		self.assertEqual(batch.phase(NOW), "stale")
		self.assertEqual(batch.plan.farm_base, A)
		self.store.read_child.assert_called_once_with(B, BRANCH, A)

	def test_closed_deleted_ref_retains_historical_identity(self):
		before = self.observe()
		self.pr["state"] = "closed"
		self.store.read_ref.return_value = None
		self.farm.main.return_value = C
		live = self.history.reobserve(before, NOW)
		self.assertEqual(live.phase(NOW), "closed")
		self.assertEqual(live.identity(), before.identity())
		self.assertEqual(live.expires_at, before.expires_at)

	def test_open_missing_or_closed_replaced_branch_refused(self):
		self.store.read_ref.return_value = None
		with self.assertRaisesRegex(ValueError, "branch was replaced"):
			self.observe()
		self.pr["state"] = "closed"
		self.store.read_ref.return_value = C
		with self.assertRaisesRegex(ValueError, "branch was replaced"):
			self.observe()

	def test_forged_pr_and_manifest_rejected(self):
		original = copy.deepcopy(self.pr)
		for key, value in (("number", 20), ("state", "unknown"), ("html_url", "https://example.invalid"),
				("user", {"login": "other"}), ("head", {**original["head"], "repo": {"full_name": "other/farm"}})):
			self.pr = {**original, key: value}
			with self.subTest(key=key), self.assertRaises(ValueError):
				self.observe()
		self.pr = original
		self.store.read_child.return_value = SimpleNamespace(farm_base=C, branch=lambda: BRANCH)
		with self.assertRaisesRegex(ValueError, "manifest does not match"):
			self.observe()

	def test_no_renewal_from_changed_timestamp_or_head(self):
		before = self.observe()
		self.pr["created_at"] = NOW.isoformat()
		with self.assertRaisesRegex(ValueError, "identity changed"):
			self.history.reobserve(before, NOW)
		self.pr["created_at"] = before.created_at.isoformat()
		self.pr["head"]["sha"] = C
		self.store.read_ref.return_value = C
		with self.assertRaisesRegex(ValueError, "identity changed"):
			self.history.reobserve(before, NOW)

	def test_future_or_naive_timestamp_refused(self):
		with self.assertRaises(ValueError):
			self.observe(NOW.replace(tzinfo=None))
		self.pr["created_at"] = (NOW + timedelta(seconds=1)).isoformat()
		with self.assertRaisesRegex(ValueError, "Future batch"):
			self.observe()

	def test_unresolved_closed_stale_or_expired_batch_still_blocks_new_slot(self):
		batch = self.observe()
		for unresolved in (replace(batch, closed=True), replace(batch, current_base=False), batch):
			self.assertIs(recovery.require_unique_slot([unresolved], batch.expires_at), unresolved)
			with self.assertRaisesRegex(ValueError, "Ambiguous unresolved"):
				recovery.require_unique_slot([unresolved, batch], batch.expires_at)
		self.assertIsNone(recovery.require_unique_slot([], NOW))

	def test_unavailable_historical_manifest_propagates_error(self):
		self.store.read_child.side_effect = RuntimeError("policy changed")
		with self.assertRaisesRegex(RuntimeError, "policy changed"):
			self.observe()
