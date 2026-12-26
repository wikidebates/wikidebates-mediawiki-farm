import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import deploymentCoordinator as dc

A, H, M, F = 'a'*40, 'b'*40, 'c'*40, 'd'*40
BASELINE = {'farm-baseline': 'main-required-baseline.yml'}


class OrdinaryAdmissionTests(unittest.TestCase):
	def setUp(self):
		self.c = dc.Coordinator(Mock(), 'wd-deploy[bot]', 'active', 42)
		self.now = datetime.now(timezone.utc)
		self.created = self.now - timedelta(minutes=90)
		self.pr = {'number': 885, 'state': 'open', 'draft': False, 'created_at': self.created.isoformat(),
			'head': {'sha': H, 'ref': 'security-update', 'repo': {'full_name': dc.FARM}},
			'base': {'sha': A, 'ref': 'main'}, 'merge_commit_sha': M,
			'html_url': 'https://github.com/'+dc.FARM+'/pull/885'}
		self.entry = SimpleNamespace(source=self.pr, reserved_since=None)

	def test_first_turn_requires_completed_ci_and_cannot_grant_success(self):
		c = self.c
		with patch.object(c, 'pr', return_value=self.pr), patch.object(c, 'main', return_value=A), \
				patch.object(c, 'ordinary_tree', return_value=M), patch.object(c, 'farm_tests', side_effect=dc.Blocked('Waiting for Farm')) as tests, \
				patch.object(c, 'gate') as gate, patch.object(c, 'write') as write:
			with self.assertRaises(dc.Blocked):
				c.ordinary_queue_eligible(self.entry, A, (), False)
			tests.assert_called_once_with(self.pr, M, BASELINE, ordinary=True)
			tests.reset_mock()
			c.reconcile_ordinary_slot(self.entry, A, ())
			tests.assert_called_once_with(self.pr, M, BASELINE, ordinary=True)
			self.assertEqual(gate.call_args.args[3], 'pending')
			write.assert_not_called()

	def test_conflicting_pr_cannot_reserve_even_with_a_previous_marker(self):
		pr = dict(self.pr, mergeable=False)
		with patch.object(self.c, 'pr', return_value=pr), patch.object(self.c, 'main', return_value=A), \
				patch.object(self.c, 'verify_ordinary_tree') as verify:
			for expired in (False, True):
				with self.assertRaisesRegex(dc.Blocked, 'not mergeable'):
					self.c.ordinary_queue_eligible(self.entry, A, (), expired)
			verify.assert_not_called()

	def test_no_unqueued_ordinary_admission(self):
		with self.assertRaises(TypeError):
			self.c.ordinary_farm(self.pr)
		self.c.api.request.assert_not_called()

	def test_expired_turn_requires_exact_baseline_and_fresh_head(self):
		c = self.c
		with patch.object(c, 'pr', return_value=self.pr), patch.object(c, 'main', return_value=A), \
				patch.object(c, 'ordinary_tree', return_value=M), patch.object(c, 'farm_tests', side_effect=dc.Blocked('Waiting for Farm')):
			with self.assertRaises(dc.Blocked):
				c.ordinary_queue_eligible(self.entry, A, (), True)
		for field in ('head', 'base', 'draft', 'merge_commit_sha'):
			live = copy.deepcopy(self.pr)
			if field in ('head', 'base'):
				live[field]['sha'] = F
			elif field == 'draft':
				live[field] = True
			else:
				live[field] = F
			with self.subTest(field=field), patch.object(c, 'pr', return_value=live), patch.object(c, 'main', return_value=A), \
					patch.object(c, 'ordinary_tree') as verify, patch.object(c, 'gate') as gate:
				with self.assertRaises(dc.Blocked):
					c.ordinary_queue_eligible(self.entry, A, (), False)
				verify.assert_not_called()
				gate.assert_not_called()

	def test_ready_ordinary_is_gated_not_automatically_merged(self):
		c = self.c
		with patch.object(c, 'pr', return_value=self.pr), patch.object(c, 'main', return_value=A), \
				patch.object(c, 'ordinary_tree', return_value=M), patch.object(c, 'farm_tests') as tests, \
				patch.object(c, 'gate') as gate, patch.object(c, 'write') as write:
			c.reconcile_ordinary_slot(self.entry, A, ())
			tests.assert_called_once_with(self.pr, M, BASELINE, ordinary=True)
			self.assertEqual(gate.call_args.args[3], 'success')
			self.assertEqual(gate.call_args.kwargs['merge'], M)
			write.assert_not_called()

	def test_reservation_write_never_grants_gate_and_lost_receipt_is_ambiguous(self):
		c = self.c
		payload = dc.scheduling.reservation_status(self.pr)
		valid = dict(payload, creator={'login': c.bot}, created_at=self.now.isoformat())
		with patch.object(c, 'ordinary_queue_eligible', return_value=self.pr) as eligible, patch.object(c, 'main', return_value=A), \
				patch.object(c, 'queue_reservation', return_value=None), patch.object(c, 'gate') as gate, \
				patch.object(c, 'write', return_value=valid) as write:
			c.reserve_ordinary(self.entry, A, ())
			eligible.assert_called_once_with(self.entry, A, (), False)
			write.assert_called_once_with(dc.FARM, '/statuses/'+H, payload)
			gate.assert_not_called()
			write.reset_mock()
			write.return_value = dict(valid, state='success')
			with self.assertRaises(dc.scheduling.AmbiguousWrite):
				c.reserve_ordinary(self.entry, A, ())
			write.assert_called_once()
			gate.assert_not_called()

	def test_reservation_refuses_unexpired_or_changed_marker(self):
		c = self.c
		mark = self.now - timedelta(minutes=1)
		self.entry.reserved_since = mark
		for observed in (None, mark, self.now):
			with self.subTest(observed=observed), patch.object(c, 'ordinary_queue_eligible', return_value=self.pr), \
					patch.object(c, 'main', return_value=A), patch.object(c, 'queue_reservation', return_value=observed), \
					patch.object(c, 'write') as write:
				with self.assertRaises(RuntimeError):
					c.reserve_ordinary(self.entry, A, ())
				write.assert_not_called()

	def test_defer_holds_current_draft_and_rejects_live_drift(self):
		c = self.c
		draft = dict(self.pr, draft=True)
		with patch.object(c, 'pr', return_value=draft), patch.object(c, 'gate') as gate:
			c.defer_ordinary(draft, A, 'waiting')
			gate.assert_called_once_with(dc.FARM, draft, dc.FARM_GATE, 'pending', 'Draft PR: not in the delivery queue', None)
			gate.reset_mock()
			c.defer_ordinary(draft, F, 'stale')
			gate.assert_not_called()
			changed = dict(draft, merge_commit_sha=F)
			with patch.object(c, 'pr', return_value=changed), self.assertRaises(RuntimeError):
				c.defer_ordinary(draft, A, 'changed')
			gate.assert_not_called()

	def test_defer_ordinary_reports_exact_block_or_actual_slot_wait(self):
		c = self.c
		for reason in ('Waiting for Farm: farm-baseline',
				'Farm check did not succeed: farm-baseline',
				'Waiting for the shared delivery slot'):
			with self.subTest(reason=reason), patch.object(c, 'pr', return_value=self.pr), patch.object(c, 'gate') as gate:
				c.defer_ordinary(self.pr, A, reason)
				gate.assert_called_once_with(dc.FARM, self.pr, dc.FARM_GATE, 'pending', reason, None)

	def test_wait_status_links_to_actual_owner(self):
		target = 'https://github.com/'+dc.FARM+'/pull/1072'
		reason = 'Waiting for the shared delivery slot: farm #1072'
		with patch.object(self.c, 'pr', return_value=self.pr), patch.object(self.c, 'gate') as gate:
			self.c.defer_ordinary(self.pr, A, reason, target)
			gate.assert_called_once_with(dc.FARM, self.pr, dc.FARM_GATE, 'pending', reason, target)

	def test_fork_baseline_requires_exact_head_repository_and_original_farm_workflow(self):
		c = self.c
		fork = copy.deepcopy(self.pr)
		fork['head']['repo']['full_name'] = 'contributor/farm'
		check = {'id': 5, 'name': 'farm-baseline', 'app': {'id': 15368}, 'head_sha': H,
			'status': 'completed', 'conclusion': 'success', 'completed_at': self.now.isoformat(),
			'details_url': f'https://github.com/{dc.FARM}/actions/runs/1/job/2'}
		run = {'event': 'pull_request', 'head_sha': H, 'head_branch': fork['head']['ref'],
			'head_repository': {'full_name': 'contributor/farm'}, 'repository': {'full_name': dc.FARM},
			'path': '.github/workflows/main-required-baseline.yml', 'status': 'completed', 'conclusion': 'success'}
		c.api.pages.side_effect = lambda repo, path, key: iter([check] if H in path else [])
		with patch.object(c, 'get', return_value=run):
			c.farm_tests(fork, M, BASELINE, ordinary=True)
			# Coordinated component CI must still reject this fork.
			with self.assertRaises(dc.Blocked):
				c.farm_tests(fork, M, BASELINE)
		for change in ({'repository': {'full_name': 'contributor/farm'}}, {'head_repository': {'full_name': dc.FARM}},
				{'event': 'workflow_dispatch'}, {'head_sha': F}, {'path': '.github/workflows/other.yml'}):
			with self.subTest(change=change), patch.object(c, 'get', return_value=dict(run, **change)), self.assertRaises(dc.Blocked):
				c.farm_tests(fork, M, BASELINE, ordinary=True)

	def test_active_pass_uses_one_shared_scheduler_including_pilot_peers(self):
		c = self.c
		active, pilot = Mock(), Mock()
		active.mode, active.component.slug = 'active', 'vector'
		pilot.mode, pilot.component.slug = 'pilot', 'minerva'
		ordinary = dict(self.pr, user={'login': 'contributor'})
		with patch.object(c, 'verify_rules') as verify, patch.object(c, 'get', return_value={}), \
				patch.object(dc, 'valid_rules', return_value=True), patch.object(c, 'open_prs', return_value=[ordinary]), \
				patch.object(c, 'main', return_value=A), patch.object(dc.scheduling, 'reconcile_active') as queue, \
				patch.object(c, 'reconcile_component') as component:
			self.assertEqual(c.run((active, pilot)), 0)
			verify.assert_called_once()
			active.verify_rules.assert_called_once_with()
			pilot.verify_rules.assert_called_once_with(require_gate=False)
			self.assertEqual(queue.call_args.args[0], (c, active, pilot))
			self.assertEqual(queue.call_args.args[1], {'core': {}, 'vector': {}, 'minerva': {}})
			self.assertEqual(queue.call_args.kwargs, {'ordinary': [ordinary], 'farm_coordinator': c, 'peers': (active, pilot)})
			component.assert_not_called()
			active.reconcile_component.assert_not_called()
			pilot.reconcile_component.assert_not_called()

	def test_standalone_pilot_does_not_admit_ordinary_prs(self):
		c = self.c
		c.mode = 'pilot'
		ordinary = dict(self.pr, user={'login': 'contributor'})
		with patch.object(c, 'open_prs', return_value=[ordinary]), \
				patch.object(c, 'reconcile_component', return_value=[]) as legacy, \
				patch.object(dc.scheduling, 'reconcile_active') as queue:
			self.assertEqual(c.run(), 0)
			legacy.assert_called_once_with({})
			queue.assert_not_called()


if __name__ == '__main__':
	unittest.main(verbosity=2)
