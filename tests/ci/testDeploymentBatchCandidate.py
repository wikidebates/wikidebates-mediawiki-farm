import copy
import unittest
from unittest.mock import Mock

import deploymentBatchCandidate as bc
import testDeploymentBatching as fixtures

A, B, C = fixtures.A, fixtures.B, fixtures.C


class FakeCoordinator:
	bot = "deployment[bot]"

	def __init__(self, fixture, plan):
		self.fixture = fixture
		self.plan = plan
		self.base = A
		self.commits = {A: {"sha": A, "tree": {"sha": fixture.base}}}
		self.refs = {}
		self.prs = {}
		self.writes = []
		self.ambiguous = None
		self.api = Mock()
		self.api.pages.side_effect = lambda repo, path: [copy.deepcopy(p) for p in self.prs.values()]

	def main(self, repo):
		return self.base

	def commit(self, repo, sha):
		return copy.deepcopy(self.commits[sha])

	def get(self, repo, path, missing=False):
		if path.startswith("/git/trees/"):
			return self.fixture.tree(path.split("/")[-1])
		return copy.deepcopy(self.refs.get(path.removeprefix("/git/ref/heads/")))

	def pr(self, repo, number):
		return copy.deepcopy(self.prs[number])

	def write(self, repo, path, data):
		self.writes.append(path)
		if path == "/git/trees":
			result = {"sha": self.plan.tree}
		elif path == "/git/commits":
			result = {"sha": B, "tree": {"sha": data["tree"]},
				"parents": [{"sha": sha} for sha in data["parents"]], "message": data["message"]}
			self.commits[B] = result
		elif path == "/git/refs":
			result = {"ref": data["ref"], "object": {"type": "commit", "sha": data["sha"]}}
			self.refs[data["ref"].removeprefix("refs/heads/")] = result
		elif path == "/pulls":
			result = {"number": 19, "state": "open", "draft": data["draft"], "user": {"login": self.bot},
				"head": {"ref": data["head"], "sha": B, "repo": {"full_name": bc.FARM}},
				"base": {"ref": data["base"], "sha": self.base, "repo": {"full_name": bc.FARM}}}
			self.prs[19] = result
		else:
			raise AssertionError("Unexpected mutation")
		if self.ambiguous == path:
			raise ConnectionError("Uncertain write")
		return copy.deepcopy(result)


class BatchCandidateStoreTests(unittest.TestCase):
	def setUp(self):
		self.fixture = fixtures.BatchPlanTests()
		self.fixture.setUp()
		self.addCleanup(self.fixture.doCleanups)
		self.plan = self.fixture.plan()
		self.c = FakeCoordinator(self.fixture, self.plan)
		self.authorize = Mock(return_value=True)
		self.store = bc.BatchCandidateStore(self.c, self.fixture.registry, set(self.fixture.registry), self.authorize)

	def test_create_draft_and_recover_exact_identity_without_writes(self):
		pr = self.store.ensure(self.plan)
		self.assertEqual(self.c.writes, ["/git/trees", "/git/commits", "/git/refs", "/pulls"])
		self.assertTrue(pr["draft"])
		self.assertEqual(self.store.restore_pr(pr, A), self.plan)
		self.c.prs[19]["body"] = "Untrusted edited PR body"
		self.c.writes.clear()
		self.assertEqual(self.store.ensure(self.plan)["number"], 19)
		self.assertEqual(self.c.writes, [])
		self.c.api.note_candidate.assert_called_with(created=False)

	def test_recover_orphan_ref_after_uncertain_creation(self):
		self.c.ambiguous = "/git/refs"
		with self.assertRaises(ConnectionError):
			self.store.ensure(self.plan)
		self.assertEqual(self.c.writes, ["/git/trees", "/git/commits", "/git/refs"])
		self.c.ambiguous = None
		self.c.writes.clear()
		self.assertEqual(self.store.ensure(self.plan)["number"], 19)
		self.assertEqual(self.c.writes, ["/pulls"])

	def test_recover_pr_after_uncertain_response(self):
		self.c.ambiguous = "/pulls"
		with self.assertRaises(ConnectionError):
			self.store.ensure(self.plan)
		self.c.ambiguous = None
		self.c.writes.clear()
		self.assertEqual(self.store.ensure(self.plan)["number"], 19)
		self.assertEqual(self.c.writes, [])

	def test_reject_stale_base_or_denied_preparation(self):
		self.c.base = C
		with self.assertRaises(ValueError):
			self.store.ensure(self.plan)
		self.c.base = A
		self.authorize.return_value = False
		with self.assertRaises(ValueError):
			self.store.ensure(self.plan)
		self.assertEqual(self.c.writes, [])

	def test_recheck_before_creating_ref_and_pr(self):
		self.authorize.side_effect = [True, False]
		with self.assertRaises(ValueError):
			self.store.ensure(self.plan)
		self.assertEqual(self.c.writes, ["/git/trees", "/git/commits"])
		self.c.writes.clear()
		self.authorize.side_effect = [True, True, False]
		with self.assertRaises(ValueError):
			self.store.ensure(self.plan)
		self.assertEqual(self.c.writes, ["/git/trees", "/git/commits", "/git/refs"])

	def test_reject_altered_commit_and_ref(self):
		self.store.ensure(self.plan)
		self.c.writes.clear()
		original = copy.deepcopy(self.c.commits[B])
		for changes in ({"tree": {"sha": C}}, {"parents": [{"sha": C}]},
				{"message": bc.MESSAGE_PREFIX + "{}"}, {"sha": C}):
			self.c.commits[B] = {**original, **changes}
			with self.subTest(changes=changes), self.assertRaises(ValueError):
				self.store.ensure(self.plan)
		self.c.commits[B] = original
		self.c.refs[self.plan.branch()]["object"]["sha"] = C
		with self.assertRaises(ValueError):
			self.store.ensure(self.plan)
		self.assertEqual(self.c.writes, [])

	def test_reject_closed_ready_foreign_or_duplicate_pr(self):
		self.store.ensure(self.plan)
		self.c.writes.clear()
		original = copy.deepcopy(self.c.prs[19])
		for changes in ({"state": "closed"}, {"draft": False}, {"user": {"login": "other"}},
				{"head": {**original["head"], "repo": {"full_name": "other/farm"}}}):
			self.c.prs[19] = {**original, **changes}
			with self.subTest(changes=changes), self.assertRaises(ValueError):
				self.store.ensure(self.plan)
		self.c.prs[19] = original
		self.c.prs[20] = {**original, "number": 20}
		with self.assertRaises(ValueError):
			self.store.ensure(self.plan)
		self.assertEqual(self.c.writes, [])

	def test_reject_changed_active_policy_before_writing(self):
		self.store.active.remove(self.plan.members[0].slug)
		with self.assertRaises(ValueError):
			self.store.ensure(self.plan)
		self.assertEqual(self.c.writes, [])
