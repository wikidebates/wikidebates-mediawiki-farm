import unittest
from unittest.mock import Mock, patch

import deploymentCoordinator as dc

A = "a" * 40
H = "b" * 40
F = "c" * 40
M = "d" * 40
T = "e" * 40


def commit(parents, tree=T):
	return {"parents": [{"sha": sha} for sha in parents], "tree": {"sha": tree}}


def pr(repo=dc.CORE, number=12, head=H, base=A, ref="feature", state="open", merged=False):
	return {"number": number, "state": state, "merged": merged, "draft": False,
		"user": {"login": "wd-deploy[bot]"}, "head": {"sha": head, "ref": ref, "repo": {"full_name": repo}},
		"base": {"sha": base, "ref": "main"}, "merge_commit_sha": M,
		"labels": [{"name": dc.PILOT_LABEL}], "html_url": "https://github.com/" + repo + "/pull/12"}


class PolicyTests(unittest.TestCase):
	def test_identity_binds_full_shas(self):
		branch = dc.candidate_branch(12, H, F)
		self.assertEqual(dc.candidate_identity(pr(ref=branch)), (12, H, F))
		self.assertIsNone(dc.candidate_identity(pr(ref=branch[:-1])))
		with self.assertRaises(ValueError):
			dc.candidate_branch(12, "invalid", F)

	def test_identical_merge_tree_and_parents_required(self):
		self.assertTrue(dc.same_merge_tree(A, H, commit([A]), commit([A, H])))
		self.assertFalse(dc.same_merge_tree(A, H, commit([A]), commit([A, H], F)))
		self.assertFalse(dc.same_merge_tree(A, H, commit([A]), commit([F, H])))
		self.assertFalse(dc.merged_tree_matches(commit([A]), commit([A], T), H))
		self.assertTrue(dc.merged_tree_matches(commit([A]), commit([A, H]), H))

	def test_active_rules_fail_closed(self):
		rules = {"enforcement": "active", "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
			"bypass_actors": [], "rules": [
				{"type": "pull_request", "parameters": {"allowed_merge_methods": ["merge"]}},
				{"type": "deletion"}, {"type": "non_fast_forward"},
				{"type": "required_status_checks", "parameters": {
					"strict_required_status_checks_policy": True, "required_status_checks": [
						{"context": dc.CORE_GATE, "integration_id": 42},
						{"context": "javascript", "integration_id": 15368}]}}]}
		self.assertTrue(dc.valid_rules(rules, dc.CORE_GATE, 42, {"javascript"}, True))
		self.assertFalse(dc.valid_rules(rules, dc.CORE_GATE, 43, {"javascript"}, True))
		self.assertFalse(dc.valid_rules(rules, dc.CORE_GATE, 42, {"browser"}, True))
		rules["rules"][-1]["parameters"]["strict_required_status_checks_policy"] = False
		self.assertFalse(dc.valid_rules(rules, dc.CORE_GATE, 42, {"javascript"}, True))

	def test_stale_base_rejected(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "pilot", 42)
		with self.assertRaises(dc.Blocked):
			c.exact_pr_merge(dc.CORE, pr(), F)

	def test_different_merge_tree_blocks(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "pilot", 42)
		with patch.object(c, "ancestor", return_value=True), patch.object(c, "commit", side_effect=[commit([A]), commit([A, H], F)]):
			with self.assertRaises(dc.Blocked):
				c.exact_pr_merge(dc.CORE, pr(), A)

	def test_pilot_never_merges_even_after_validation(self):
		self.exercise_release("pilot", True, False)

	def test_active_never_merges_before_core(self):
		self.exercise_release("active", False, False)

	def test_active_merges_exact_farm_head(self):
		self.exercise_release("active", True, True)

	def exercise_release(self, mode, merged, expect_merge):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", mode, 42)
		core = pr(state="closed" if merged else "open", merged=merged)
		farm = pr(dc.FARM, head=F, base=A, ref=dc.candidate_branch(12, H, A))
		farm["draft"] = False
		with patch.object(c, "pr", side_effect=lambda repo, number: core if repo == dc.CORE else farm), \
				patch.object(c, "main", return_value=A), patch.object(c, "exact_pr_merge", return_value=M), \
				patch.object(c, "merged_core"), patch.object(c, "pin", return_value=A), \
				patch.object(c, "ancestor", return_value=True), patch.object(c, "ensure_candidate", return_value=farm), \
				patch.object(c, "validate_candidate"), patch.object(c, "farm_tests"), \
				patch.object(c, "gate") as gate, patch.object(c, "write", return_value={"merged": True, "sha": T}) as write:
			c.reconcile_core(12, [])
			if expect_merge:
				write.assert_called_once_with(dc.FARM, "/pulls/12/merge", {"sha": F, "merge_method": "merge"}, "PUT")
			else:
				write.assert_not_called()
			if not merged:
				self.assertTrue(any(call.args[0] == dc.CORE and call.args[3] == "success" for call in gate.call_args_list))
				self.assertFalse(any(call.args[0] == dc.FARM and call.args[3] == "success" for call in gate.call_args_list))

	def test_failed_farm_check_never_releases(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		core = pr()
		farm = pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A))
		with patch.object(c, "pr", side_effect=lambda repo, number: core if repo == dc.CORE else farm), \
				patch.object(c, "main", return_value=A), patch.object(c, "exact_pr_merge", return_value=M), \
				patch.object(c, "pin", return_value=A), patch.object(c, "ancestor", return_value=True), \
				patch.object(c, "ensure_candidate", return_value=farm), patch.object(c, "validate_candidate"), \
				patch.object(c, "farm_tests", side_effect=dc.Blocked("test failed")), \
				patch.object(c, "gate") as gate, patch.object(c, "write") as write:
			c.reconcile_core(12, [])
			write.assert_not_called()
			self.assertTrue(gate.called)
			self.assertTrue(all(call.args[3] != "success" for call in gate.call_args_list))

	def test_abandoned_core_closes_only_its_drafts(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "pilot", 42)
		with patch.object(c, "pr", return_value=pr(state="closed")), patch.object(c, "close") as close:
			old = pr(dc.FARM, ref=dc.candidate_branch(12, H, A))
			c.reconcile_core(12, [old])
			close.assert_called_once_with(old)


if __name__ == "__main__":
	unittest.main()
