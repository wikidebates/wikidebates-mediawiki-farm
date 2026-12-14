from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import copy
import unittest
from unittest.mock import Mock

import deploymentBatchGrants as grants
import deploymentBatchRecovery as recovery
import deploymentBatchSlot as slotmod

A, B, C, D, E, F = (ch * 40 for ch in "abcdef")
BRANCH = "deploy-coordinated/batch-v1-" + A + "-" + "d" * 64
NOW = datetime(2026, 12, 14, 18, tzinfo=timezone.utc)
BOT = "deployment[bot]"
URL = slotmod.URL + "/pull/19"


class SlotTests(unittest.TestCase):
	def setUp(self):
		self.farm = Mock(bot=BOT)
		self.rows = []
		self.farm.api.pages.side_effect = lambda *a: copy.deepcopy(self.rows)
		self.farm.write.side_effect = self.write
		self.journal = slotmod.BatchSlotJournal(self.farm)
		self.verify = Mock(return_value=True)
		self.plan = SimpleNamespace(branch=lambda: BRANCH, farm_base=A)
		self.batch = recovery.HistoricalBatch(self.plan, 19, B, BRANCH, NOW, False, True)

	def write(self, repo, path, payload):
		self.rows.insert(0, {**payload, "creator": {"login": BOT}})
		return self.rows[0]

	def reserve(self):
		idle = self.journal.initialize(self.verify)
		return self.journal.reserve(idle, self.plan, NOW, self.verify)

	def test_missing_slot_is_not_idle_and_initialization_requires_verification(self):
		self.assertIsNone(self.journal.read())
		with self.assertRaises(ValueError):
			self.journal.reserve(None, self.plan, NOW, self.verify)
		self.verify.return_value = False
		with self.assertRaises(ValueError):
			self.journal.initialize(self.verify)
		self.farm.write.assert_not_called()
		self.verify.return_value = True
		self.journal.initialize(self.verify)
		with self.assertRaises(ValueError):
			self.journal.initialize(self.verify)
		self.farm.write.assert_called_once()

	def test_round_trip_reservation_attachment_and_farm_intent(self):
		prepared = self.reserve()
		self.assertEqual(self.journal.read(), prepared)
		attached = self.journal.attach(prepared, self.batch, self.verify)
		obs = SimpleNamespace(phase="all_sources_merged", farm=SimpleNamespace(number=19, head=B, merge=C))
		publishing = self.journal.publishing(attached, obs, NOW, self.verify)
		self.assertEqual(self.journal.read(), publishing)
		self.assertEqual(publishing.merge, C)
		self.assertEqual(publishing.started, prepared.started)
		self.assertTrue(publishing.expired(NOW + recovery.TURN))
		with self.assertRaises(ValueError):
			self.journal.release(publishing, lambda: False)
		self.assertEqual(self.journal.read(), publishing)
		idle = self.journal.release(publishing, self.verify)
		self.assertEqual(idle, slotmod.Slot(5, "idle"))
		self.assertTrue(all(call.args[2]["state"] == "pending" for call in self.farm.write.call_args_list))

	def test_expired_or_partial_batch_cannot_record_farm_intent(self):
		attached = self.journal.attach(self.reserve(), self.batch, self.verify)
		for phase, now in (("partially_merged", NOW), ("all_sources_merged", NOW + recovery.TURN)):
			obs = SimpleNamespace(phase=phase, farm=SimpleNamespace(number=19, head=B, merge=C))
			with self.assertRaises(ValueError):
				self.journal.publishing(attached, obs, now, self.verify)
		self.assertEqual(self.journal.read(), attached)

	def test_recovery_attachment_does_not_extend_turn_and_wrong_candidate_refused(self):
		prepared = self.reserve()
		for batch in (replace(self.batch, branch=BRANCH + "x"), replace(self.batch, created_at=NOW-timedelta(seconds=1))):
			with self.assertRaises(ValueError):
				self.journal.attach(prepared, batch, self.verify)
		closed = self.journal.attach(prepared, replace(self.batch, closed=True), self.verify)
		self.assertEqual(closed.started, prepared.started)

	def test_foreign_marker_and_malformed_bot_marker(self):
		idle = self.journal.initialize(self.verify)
		self.rows.insert(0, {**idle.payload(), "state": "success", "creator": {"login": "other"}})
		self.assertEqual(self.journal.read(), idle)
		self.rows.insert(0, {**idle.payload(), "state": "success", "creator": {"login": BOT}})
		with self.assertRaises(ValueError):
			self.journal.read()

	def test_ambiguous_reservation_is_recovered_by_read_not_replay(self):
		idle = self.journal.initialize(self.verify)
		def lost(*args):
			self.write(*args)
			raise ConnectionError("lost response")
		self.farm.write.side_effect = lost
		with self.assertRaises(ConnectionError):
			self.journal.reserve(idle, self.plan, NOW, self.verify)
		self.assertEqual(self.journal.read().phase, "preparing")
		with self.assertRaises(ValueError):
			self.journal.reserve(idle, self.plan, NOW, self.verify)
		self.assertEqual(self.farm.write.call_count, 2)

	def test_capacity_leaves_cleanup_margin(self):
		idle = slotmod.Slot(slotmod.MAX_SEQUENCE - 3, "idle")
		self.rows.append({**idle.payload(), "creator": {"login": BOT}})
		with self.assertRaisesRegex(ValueError, "rotation"):
			self.journal.reserve(idle, self.plan, NOW, self.verify)
		self.farm.write.assert_not_called()


class RetirementTests(unittest.TestCase):
	def setUp(self):
		self.plan = SimpleNamespace(branch=lambda: BRANCH, farm_base=A, members=(
			SimpleNamespace(slug="core", repo="wikidebates/core", number=1, head=D),
			SimpleNamespace(slug="vector", repo="wikidebates/vector", number=2, head=E)))
		self.batch = recovery.HistoricalBatch(self.plan, 19, B, BRANCH, NOW, False, True)
		self.farm = Mock(bot=BOT)
		self.farm.main.return_value = A
		self.rows, self.events = {}, []
		self.prs = [{"number": 19}]
		self.pr = {"number": 19, "state": "open", "head": {"sha": B}, "merge_commit_sha": C}
		self.farm.pr.side_effect = lambda *a: copy.deepcopy(self.pr)
		self.farm.api.pages.side_effect = self.pages
		self.farm.write.side_effect = self.write
		self.farm.status.side_effect = self.status
		self.history = Mock()
		self.history.observe.side_effect = lambda *a: self.batch
		self.history.reobserve.side_effect = lambda *a: self.batch
		self.history.store.read_ref.return_value = None
		self.coordinators = {}
		for m in self.plan.members:
			c = Mock(bot=BOT, repo=m.repo)
			c.api.pages.side_effect = self.pages
			c.status.side_effect = self.status
			self.coordinators[m.slug] = c
		self.verify = Mock(return_value=True)
		self.journal = slotmod.BatchSlotJournal(self.farm)
		self.recovery = slotmod.BatchRetirement(self.journal, self.history, self.coordinators, self.verify, lambda: NOW)
		self.prepared = self.journal.reserve(self.journal.initialize(self.verify), self.plan, NOW, self.verify)

	def pages(self, repo, path):
		if path.startswith("/pulls?"):
			return copy.deepcopy(self.prs)
		return copy.deepcopy(self.rows.get((repo, path.split("/")[2]), []))

	def insert(self, repo, sha, payload):
		self.rows.setdefault((repo, sha), []).insert(0, {**payload, "creator": {"login": BOT}})

	def write(self, repo, path, payload, method="POST"):
		self.events.append(("write", path, payload))
		if path.startswith("/statuses/"):
			self.insert(repo, path.split("/")[2], payload)
		elif path == "/pulls/19" and payload == {"state": "closed"} and method == "PATCH":
			self.batch = replace(self.batch, closed=True)
			self.pr["state"] = "closed"
		else:
			raise AssertionError("Unexpected mutation")
		return {}

	def status(self, repo, sha, context, state, description, target):
		self.assertEqual(state, "pending")
		self.events.append(("status", repo, sha))
		self.insert(repo, sha, {"context": context, "state": state, "description": description, "target_url": target})

	def grant(self, repo, sha, context, target=URL):
		self.insert(repo, sha, {"context": context, "state": "success", "target_url": target})

	def setup_grants(self):
		attached = self.recovery.recover_preparing(self.prepared)
		source = SimpleNamespace(slug="core", number=1, head=D, merge=F, merged=False)
		grants.BatchGrantJournal(self.farm, lambda *a: True).record(self.plan, B, source)
		for sha in (D, F):
			self.grant("wikidebates/core", sha, grants.SOURCE_GATE)
		obs = SimpleNamespace(phase="all_sources_merged", farm=SimpleNamespace(number=19, head=B, merge=C))
		publishing = self.journal.publishing(attached, obs, NOW, self.verify)
		for sha in (B, C):
			self.grant(slotmod.FARM, sha, slotmod.FARM_GATE)
		self.events.clear()
		return publishing

	def test_preparing_without_pr_holds_until_expiry_and_verified_orphan_is_reusable(self):
		self.prs = []
		self.assertEqual(self.recovery.recover_preparing(self.prepared), self.prepared)
		self.recovery.now = lambda: NOW + recovery.TURN
		self.history.store.read_ref.return_value = B
		self.assertEqual(self.recovery.recover_preparing(self.prepared).phase, "idle")
		self.history.store.read_child.assert_called_once_with(B, BRANCH, A)

	def test_duplicate_preparation_inventory_fails_closed(self):
		self.prs.append({"number": 20})
		with self.assertRaisesRegex(ValueError, "Ambiguous prepared"):
			self.recovery.recover_preparing(self.prepared)
		self.assertEqual(self.journal.read(), self.prepared)

	def test_withdraw_historical_farm_merge_then_sources_before_close_and_release(self):
		publishing = self.setup_grants()
		# Main moved and GitHub no longer reports the originally tested merge.
		self.pr["merge_commit_sha"] = A
		self.batch = replace(self.batch, current_base=False)
		idle = self.recovery.retire(publishing)
		self.assertEqual(idle.phase, "idle")
		self.assertTrue(self.batch.closed)
		self.assertEqual(self.events[:4], [("status", slotmod.FARM, B), ("status", slotmod.FARM, C),
			("status", "wikidebates/core", D), ("status", "wikidebates/core", F)])
		self.assertEqual(self.events[4][:2], ("write", "/pulls/19"))
		self.assertEqual(self.events[5][1], "/statuses/" + slotmod.ANCHOR)

	def test_lost_farm_withdrawal_resumes_without_duplicate_or_slot_release(self):
		publishing = self.setup_grants()
		def lost(*args):
			self.status(*args)
			raise ConnectionError("lost response")
		self.farm.status.side_effect = lost
		with self.assertRaises(ConnectionError):
			self.recovery.retire(publishing)
		self.assertEqual(self.journal.read(), publishing)
		self.assertFalse(self.batch.closed)
		self.farm.status.side_effect = self.status
		self.assertEqual(self.recovery.retire(publishing).phase, "idle")
		self.assertEqual(self.events.count(("status", slotmod.FARM, B)), 1)

	def test_lost_close_recovers_closed_candidate_before_release(self):
		publishing = self.setup_grants()
		def lost(*args):
			self.write(*args)
			if args[1] == "/pulls/19":
				raise ConnectionError("lost close")
			return {}
		self.farm.write.side_effect = lost
		with self.assertRaises(ConnectionError):
			self.recovery.retire(publishing)
		self.assertTrue(self.batch.closed)
		self.assertEqual(self.journal.read(), publishing)
		self.farm.write.side_effect = self.write
		self.assertEqual(self.recovery.retire(publishing).phase, "idle")
		self.assertEqual(sum(event[:2] == ("write", "/pulls/19") for event in self.events), 1)

	def test_unjournaled_farm_or_source_grant_blocks_release(self):
		attached = self.recovery.recover_preparing(self.prepared)
		self.grant(slotmod.FARM, B, slotmod.FARM_GATE)
		with self.assertRaisesRegex(ValueError, "Unjournaled Farm grant"):
			self.recovery.retire(attached)
		self.rows[(slotmod.FARM, B)] = []
		self.grant("wikidebates/vector", E, grants.SOURCE_GATE)
		with self.assertRaisesRegex(ValueError, "Unjournaled source grant"):
			self.recovery.retire(attached)
		self.assertEqual(self.journal.read(), attached)
		self.assertFalse(self.batch.closed)

	def test_foreign_delivery_grant_and_policy_drift_fail_closed(self):
		publishing = self.setup_grants()
		self.grant(slotmod.FARM, C, slotmod.FARM_GATE, URL + "0")
		with self.assertRaisesRegex(ValueError, "another delivery"):
			self.recovery.retire(publishing)
		self.assertEqual(self.events, [])
		self.verify.return_value = False
		with self.assertRaisesRegex(ValueError, "owner changed"):
			self.recovery.retire(publishing)
		self.assertEqual(self.events, [])
