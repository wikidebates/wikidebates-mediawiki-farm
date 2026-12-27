import unittest
from datetime import timedelta
from unittest.mock import Mock

import deploymentScheduling as ds
from testDeploymentScheduling import A, B, C, NOW
import testDeploymentScheduling as fixtures

# Use distinct real-looking object IDs for the Farm status targets.
D, E, F = 'd'*40, 'e'*40, 'f'*40


class SharedQueueTests(unittest.TestCase):
	Blocked = fixtures.ReconcileQueueTests.Blocked
	Superseded = fixtures.ReconcileQueueTests.Superseded

	def setUp(self):
		self.fixtures = fixtures.ReconcileQueueTests()
		self.source = self.fixtures.source(456, 30)
		self.core = self.fixtures.coordinator('core', [self.source])
		self.core.ordinary_queue_allowed.side_effect = lambda pr, base: not pr.get('draft') and pr['base']['sha'] == base
		self.managed = {'core': {}}
		self.pr = self.ordinary(885, 90, D)

	def ordinary(self, number, minutes, head, *, draft=False, base=A, merge=None):
		return {'number': number, 'state': 'open', 'created_at': (NOW-timedelta(minutes=minutes)).isoformat(),
			'head': {'sha': head}, 'base': {'sha': base}, 'draft': draft, 'merge_commit_sha': merge}

	def run_queue(self, ordinary=None):
		return ds.reconcile_active((self.core,), self.managed, A, lambda row, slug: row['identity'], NOW,
			self.Blocked, self.Superseded, ordinary=[self.pr] if ordinary is None else ordinary,
			farm_coordinator=self.core, peers=())

	def test_old_ordinary_gets_first_turn_without_creating_a_managed_candidate(self):
		other = self.ordinary(886, 10, E)
		calls = []
		self.core.defer_ordinary.side_effect = lambda pr, *args: calls.append(('hold', pr['number']))
		self.core.reserve_ordinary.side_effect = lambda *args: calls.append(('reserve', args[0].source['number']))
		self.core.reconcile_ordinary_slot.side_effect = lambda *args: calls.append(('admit', args[0].source['number']))
		self.assertTrue(self.run_queue([other, self.pr]))
		self.assertEqual(calls, [('hold', 886), ('reserve', 885), ('admit', 885)])
		self.core.reconcile_core.assert_not_called()
		self.assertFalse(self.core.ordinary_queue_eligible.call_args.args[-1])

	def test_live_managed_slot_holds_ordinary_without_new_marker(self):
		candidate = self.fixtures.candidate(self.source, 881, 5)
		candidate.update(head={'sha': E})
		self.managed['core'][456] = [candidate]
		self.assertTrue(self.run_queue())
		self.core.defer_ordinary.assert_called_once()
		self.core.reconcile_core.assert_called_once()
		self.core.reserve_ordinary.assert_not_called()
		self.core.reconcile_ordinary_slot.assert_not_called()

	def test_live_ordinary_slot_holds_managed_and_is_not_renewed(self):
		self.core.queue_reservation.return_value = NOW-timedelta(minutes=5)
		candidate = self.fixtures.candidate(self.source, 881, 50, C)
		candidate.update(head={'sha': E})
		self.managed['core'][456] = [candidate]
		self.assertTrue(self.run_queue())
		self.core.defer_queue.assert_called_once()
		self.core.reconcile_core.assert_not_called()
		self.core.reserve_ordinary.assert_not_called()
		self.core.reconcile_ordinary_slot.assert_called_once()

	def test_expired_ordinary_requires_checks_and_yields_if_blocked(self):
		self.core.queue_reservation.return_value = NOW-timedelta(minutes=60)
		self.core.ordinary_queue_eligible.side_effect = self.Blocked('Waiting for exact Farm CI')
		self.core.queue_eligible.side_effect = self.Blocked('Waiting for managed CI')
		self.assertFalse(self.run_queue())
		self.assertTrue(self.core.ordinary_queue_eligible.call_args.args[-1])
		self.core.defer_ordinary.assert_called_once()
		self.core.reconcile_core.assert_not_called()
		self.core.reserve_ordinary.assert_not_called()
		self.core.reconcile_ordinary_slot.assert_not_called()

	def test_expired_ordinary_does_not_renew_when_alone_then_yields_to_new_ready_pr(self):
		self.core.open_prs.return_value = []
		old = self.ordinary(1072, 180, D)
		new = self.ordinary(1073, 1, E)
		new['html_url'] = 'https://github.com/wikidebates/wikidebates-mediawiki-farm/pull/1073'
		self.core.queue_reservation.side_effect = lambda pr: NOW-timedelta(minutes=60) if pr['number'] == 1072 else None
		for _ in range(3):
			self.assertTrue(self.run_queue([old]))
		self.core.reserve_ordinary.assert_not_called()
		self.assertEqual(self.core.reconcile_ordinary_slot.call_args.args[0].key(), ('farm', 1072))
		self.assertTrue(self.run_queue([old, new]))
		self.assertEqual(self.core.reserve_ordinary.call_args.args[0].key(), ('farm', 1073))
		self.assertEqual(self.core.reconcile_ordinary_slot.call_args.args[0].key(), ('farm', 1073))
		self.core.defer_ordinary.assert_called_once_with(old, A,
			'Waiting for the shared delivery slot: farm #1073', new['html_url'])

	def test_two_expired_ready_ordinary_prs_rotate(self):
		self.core.open_prs.return_value = []
		old = self.ordinary(1072, 180, D)
		new = self.ordinary(1073, 120, E)
		marks = {1072: NOW-timedelta(minutes=60), 1073: NOW-timedelta(minutes=30)}
		self.core.queue_reservation.side_effect = lambda pr: marks[pr['number']]
		self.assertTrue(self.run_queue([old, new]))
		self.assertEqual(self.core.reserve_ordinary.call_args.args[0].key(), ('farm', 1072))
		marks[1072] = NOW-timedelta(minutes=11)
		self.assertTrue(self.run_queue([old, new]))
		self.assertEqual(self.core.reserve_ordinary.call_args.args[0].key(), ('farm', 1073))

	def test_waiting_ordinary_ci_does_not_take_first_turn(self):
		self.core.open_prs.return_value = []
		other = self.ordinary(1073, 1, E)
		def eligible(entry, *args):
			if entry.source['number'] == self.pr['number']:
				raise self.Blocked('Waiting for Farm: farm-baseline')
		self.core.ordinary_queue_eligible.side_effect = eligible
		self.assertTrue(self.run_queue([self.pr, other]))
		self.core.defer_ordinary.assert_called_once_with(self.pr, A, 'Waiting for Farm: farm-baseline', None)
		self.assertEqual(self.core.reserve_ordinary.call_args.args[0].key(), ('farm', 1073))

	def test_draft_or_stale_ordinary_never_admitted(self):
		self.assertTrue(self.run_queue([self.ordinary(885, 90, D, draft=True), self.ordinary(886, 120, E, base=C)]))
		self.core.ordinary_queue_eligible.assert_not_called()
		self.core.reserve_ordinary.assert_not_called()
		self.core.reconcile_core.assert_called_once()

	def test_ambiguous_marker_or_failed_hold_stops_admission(self):
		other = self.ordinary(886, 5, E)
		self.core.defer_ordinary.side_effect = ds.AmbiguousWrite('lost hold')
		with self.assertRaises(ds.AmbiguousWrite):
			self.run_queue([self.pr, other])
		self.core.reserve_ordinary.assert_not_called()
		self.core.reconcile_ordinary_slot.assert_not_called()
		self.core.defer_ordinary.side_effect = None
		self.core.reserve_ordinary.side_effect = ds.AmbiguousWrite('lost marker')
		with self.assertRaises(ds.AmbiguousWrite):
			self.run_queue([self.pr, other])
		self.core.reconcile_ordinary_slot.assert_not_called()
		self.core.reconcile_core.assert_not_called()

	def test_commit_aliases_fail_before_any_admission_or_withdrawal(self):
		for other in (self.ordinary(886, 5, D), self.ordinary(886, 5, E, merge=D), self.ordinary(885, 5, E)):
			with self.subTest(other=other), self.assertRaises(ValueError):
				self.run_queue([self.pr, other])
		self.core.ordinary_queue_eligible.assert_not_called()
		self.core.defer_ordinary.assert_not_called()
		self.core.reconcile_core.assert_not_called()
		self.core.reserve_ordinary.assert_not_called()

	def test_marker_identity_and_bounded_rotation(self):
		initial = ds.ordinary_entry(self.core, self.pr, NOW, Mock(return_value=None))
		self.assertEqual(initial.order(NOW)[0], 1)
		mark = NOW-timedelta(minutes=5)
		live = ds.ordinary_entry(self.core, self.pr, NOW, Mock(return_value=mark))
		self.assertEqual(live.order(NOW)[0], 0)
		self.assertEqual(live.order(NOW+timedelta(minutes=5))[0], 2)
		self.assertEqual(live.waiting_since, mark)
		for invalid in (NOW+timedelta(seconds=1), NOW-timedelta(minutes=91), NOW.replace(tzinfo=None), 'wrong'):
			with self.subTest(invalid=invalid), self.assertRaises(ValueError):
				ds.ordinary_entry(self.core, self.pr, NOW, Mock(return_value=invalid))


if __name__ == '__main__':
	unittest.main(verbosity=2)
