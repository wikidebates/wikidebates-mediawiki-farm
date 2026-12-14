from types import SimpleNamespace
import copy
import unittest
from unittest.mock import Mock

import deploymentBatchGrants as grants

A, B, C, D, E, F = (ch * 40 for ch in "abcdef")
BOT = "deployment[bot]"
URL = f"https://github.com/{grants.FARM}/pull/19"


class JournalTests(unittest.TestCase):
	def setUp(self):
		self.plan = SimpleNamespace(members=(
			SimpleNamespace(slug="core", repo="wikidebates/core", number=1, head=A),
			SimpleNamespace(slug="vector", repo="wikidebates/vector", number=2, head=B)))
		self.source = SimpleNamespace(slug="core", number=1, head=A, merge=C, merged=False)
		self.rows = []
		self.farm = Mock(bot=BOT)
		self.farm.api.pages.side_effect = lambda *a: copy.deepcopy(self.rows)
		self.farm.write.side_effect = self.write
		self.owner = Mock(return_value=True)
		self.journal = grants.BatchGrantJournal(self.farm, self.owner)
		self.c = Mock(bot=BOT, repo="wikidebates/core")
		self.gates = {A: [], C: []}
		self.c.api.pages.side_effect = lambda repo, path: copy.deepcopy(self.gates[path.split("/")[2]])
		self.c.status.side_effect = self.status

	def write(self, repo, path, payload):
		self.rows.insert(0, {**payload, "creator": {"login": BOT}})
		return self.rows[0]

	def status(self, repo, sha, context, state, description, target):
		self.gates[sha].insert(0, {"context": context, "state": state,
			"creator": {"login": BOT}, "description": description, "target_url": target})

	def success(self, sha, target=URL, creator=BOT):
		self.gates[sha].insert(0, {"context": grants.SOURCE_GATE, "state": "success",
			"creator": {"login": creator}, "target_url": target})

	def record(self):
		return self.journal.record(self.plan, D, self.source)

	def withdraw(self):
		return self.journal.withdraw(self.plan, D, 19, {"core": self.c})

	def test_record_is_pending_and_idempotent(self):
		intent = self.record()
		self.assertEqual(intent.targets(), (A, C))
		self.assertEqual(intent.payload()["state"], "pending")
		self.assertEqual(self.record(), intent)
		self.farm.write.assert_called_once()
		self.c.status.assert_not_called()

	def test_lost_intent_receipt_is_not_replayed(self):
		def lost(*args):
			self.write(*args)
			raise ConnectionError("lost response")
		self.farm.write.side_effect = lost
		with self.assertRaises(ConnectionError):
			self.record()
		self.farm.write.assert_called_once()
		self.assertEqual(self.record().merge, C)
		self.farm.write.assert_called_once()

	def test_missing_receipt_observation_stops(self):
		self.farm.write.side_effect = None
		with self.assertRaisesRegex(ValueError, "Unverified grant intent"):
			self.record()
		self.c.status.assert_not_called()

	def test_reject_changed_merge_or_inactive_owner(self):
		self.record()
		self.source.merge = E
		with self.assertRaisesRegex(ValueError, "merge identity changed"):
			self.record()
		self.owner.return_value = False
		with self.assertRaises(ValueError):
			self.withdraw()
		self.farm.write.assert_called_once()
		self.c.status.assert_not_called()

	def test_foreign_marker_ignored_but_conflicting_bot_history_fails(self):
		intent = self.record()
		self.rows.insert(0, {**intent.payload(), "state": "success", "creator": {"login": "other"}})
		self.assertEqual(self.journal.read(self.plan, D), (intent,))
		self.rows.insert(0, {**intent.payload(), "target_url": f"https://github.com/{intent.repo}/commit/{E}",
			"creator": {"login": BOT}})
		with self.assertRaisesRegex(ValueError, "Conflicting historical"):
			self.withdraw()
		self.c.status.assert_not_called()

	def test_withdraw_both_exact_commits_and_preserve_foreign_actor(self):
		self.record()
		self.success(A)
		self.success(C)
		self.success(A, "foreign", "other")
		self.assertEqual(self.withdraw(), 2)
		self.assertEqual(self.c.status.call_count, 2)
		self.assertEqual(self.withdraw(), 2)
		self.assertEqual(self.c.status.call_count, 2)
		self.assertTrue(all(call.args[3] == "pending" for call in self.c.status.call_args_list))

	def test_other_delivery_halts_before_any_revocation(self):
		self.record()
		self.success(A)
		self.success(C, URL + "0")
		with self.assertRaisesRegex(ValueError, "different delivery"):
			self.withdraw()
		self.c.status.assert_not_called()

	def test_uncertain_revocation_recovers_without_replaying(self):
		self.record()
		self.success(A)
		self.success(C)
		def lost(*args):
			self.status(*args)
			raise ConnectionError("lost response")
		self.c.status.side_effect = lost
		with self.assertRaises(ConnectionError):
			self.withdraw()
		self.c.status.assert_called_once()
		self.c.status.side_effect = self.status
		self.assertEqual(self.withdraw(), 2)
		self.assertEqual([call.args[1] for call in self.c.status.call_args_list], [A, C])

	def test_withdrawal_must_be_observed(self):
		self.record()
		self.success(A)
		self.c.status.side_effect = None
		with self.assertRaisesRegex(ValueError, "withdrawal not observed"):
			self.withdraw()
		self.c.status.assert_called_once()
