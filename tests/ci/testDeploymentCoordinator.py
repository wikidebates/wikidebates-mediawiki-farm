import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
import urllib.error
from unittest.mock import Mock, patch
from datetime import datetime, timezone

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
	def test_patch_release_requires_both_retirement_checks(self):
		for lang in ("fr", "en"):
			self.assertEqual(dc.PATCH_RELEASE_CHECKS[f"native-only-retirement ({lang})"],
				"smw-retirement-rehearsal.yml")

	def test_automatic_patch_release_requires_bot_base_tree_and_all_checks(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		farm = pr(dc.FARM, ref=f"auto-mediawiki/1.43.99-{A}-{T}")
		with patch.object(c, "commit", return_value=commit([A])), patch.object(c, "farm_tests") as checks:
			c.verify_patch_release(farm, A, M)
			checks.assert_called_once_with(farm, M, dc.PATCH_RELEASE_CHECKS)
			for invalid in ({**farm, "user": {"login": "someone"}},
					{**farm, "draft": True},
					{**farm, "head": {**farm["head"], "ref": f"auto-mediawiki/1.44.0-{A}-{T}"}},
					{**farm, "head": {**farm["head"], "ref": f"auto-mediawiki/1.43.99-{A}-{F}"}}):
				with self.assertRaises(dc.Blocked):
					c.verify_patch_release(invalid, A, M)
			with self.assertRaises(dc.Blocked):
				c.verify_patch_release(farm, F, M)
		with patch.object(c, "commit", return_value=commit([A, F])), patch.object(c, "farm_tests") as checks:
			with self.assertRaises(dc.Blocked):
				c.verify_patch_release(farm, A, M)
			checks.assert_not_called()

	def test_automatic_patch_release_uses_normal_protected_merge(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		farm = pr(dc.FARM, ref=f"auto-mediawiki/1.43.99-{A}-{T}")
		with patch.object(c, "main", return_value=A), patch.object(c, "exact_pr_merge", return_value=M), \
				patch.object(c, "pin", return_value=H), patch.object(c, "pr", return_value=farm), \
				patch.object(c, "verify_patch_release") as verify, patch.object(c, "gate") as gate, \
				patch.object(c, "write", return_value={"merged": True, "sha": M}) as write:
			c.ordinary_farm(farm, queued_base=A)
			verify.assert_called_once_with(farm, A, M)
			write.assert_called_once_with(dc.FARM, "/pulls/12/merge", {"sha": H, "merge_method": "merge"}, "PUT")
			self.assertEqual(gate.call_args.args[3], "success")
			verify.side_effect = dc.Blocked("Waiting for release checks")
			write.reset_mock()
			c.ordinary_farm(farm, queued_base=A)
			write.assert_not_called()
			self.assertEqual(gate.call_args.args[3], "pending")

	def test_api_caches_only_immutable_successful_git_objects(self):
		api = dc.Api("core-secret", "farm-secret")
		response = Mock()
		response.__enter__ = Mock(return_value=response)
		response.__exit__ = Mock(return_value=False)
		response.read.side_effect = [b'{"sha":"one"}', b'{"sha":"two"}', b'{"sha":"three"}', b'{"sha":"four"}']
		with patch("urllib.request.urlopen", return_value=response) as urlopen:
			path = "/git/commits/" + A
			self.assertEqual(api.request(dc.FARM, path), {"sha": "one"})
			self.assertEqual(api.request(dc.FARM, path), {"sha": "one"})
			self.assertEqual(api.request(dc.CORE, path), {"sha": "two"})
			self.assertEqual(api.request(dc.FARM, "/branches/main"), {"sha": "three"})
			self.assertEqual(api.request(dc.FARM, "/branches/main"), {"sha": "four"})
			self.assertEqual(urlopen.call_count, 4)
		self.assertEqual((api.requests, api.cache_hits), (4, 1))

	def test_api_missing_object_is_not_cached(self):
		api = dc.Api("core-secret", "farm-secret")
		error = urllib.error.HTTPError("https://api.github.com", 404, "missing", {}, io.BytesIO(b""))
		with patch("urllib.request.urlopen", side_effect=error) as urlopen:
			for _ in range(2):
				self.assertIsNone(api.request(dc.FARM, "/git/commits/" + A, missing=True))
			self.assertEqual(urlopen.call_count, 2)

	def test_rate_limit_aborts_and_does_not_log_api_body(self):
		api = dc.Api("core-secret", "farm-secret")
		for code, headers, body, expected in (
			(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1300"}, b"private body", 301),
			(429, {"retry-after": "120"}, b"private body", 120),
			(403, {}, b"secondary rate limit private body", 60),
			(403, {}, b"permission denied private body", 0),
		):
			error = urllib.error.HTTPError("https://api.github.com", code, "error", headers, io.BytesIO(body))
			with patch("urllib.request.urlopen", side_effect=error) as urlopen, patch("time.time", return_value=1000):
				with self.assertRaises(dc.ApiHalt) as halted:
					api.request(dc.FARM, "/pulls/12")
				self.assertEqual(halted.exception.delay, expected)
				self.assertNotIn("private body", str(halted.exception))
				urlopen.assert_called_once()

	def test_ordinary_queue_excludes_stale_draft_and_reserved_prs(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		fresh = pr(dc.FARM, number=1, base=A)
		stale = pr(dc.FARM, number=2, base=F)
		draft = {**pr(dc.FARM, number=3, base=A), "draft": True}
		reserved = pr(dc.FARM, ref=dc.candidate_branch(12, H, A))
		self.assertTrue(c.ordinary_queue_allowed(fresh, A))
		for candidate in (stale, draft, reserved):
			self.assertFalse(c.ordinary_queue_allowed(candidate, A))
		c.api.request.assert_not_called()

	def test_api_halt_is_not_swallowed_during_ordinary_admission(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		fresh = pr(dc.FARM, number=1, base=A)
		entry = SimpleNamespace(source=fresh)
		error = urllib.error.HTTPError("https://api.github.com", 403, "rate", {"retry-after": "60"}, io.BytesIO(b""))
		halt = dc.ApiHalt(dc.FARM, "/pulls/1", error)
		with patch.object(c, "pr", side_effect=halt) as fetch, patch.object(c, "gate") as gate:
			with self.assertRaises(dc.ApiHalt):
				c.reconcile_ordinary_slot(entry, A, ())
			fetch.assert_called_once_with(dc.FARM, 1)
			gate.assert_not_called()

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

	def test_minerva_ruleset_discovery_fails_closed(self):
		component = dc.COMPONENTS["minerva"]
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42, component)
		metadata = {"id": 1320325664, "full_name": component.repo, "private": False, "default_branch": "main"}
		identity = {"id": 7, "name": "protect-default", "target": "branch", "source_type": "Repository",
			"source": component.repo, "enforcement": "active"}
		checks = [{"context": name, "integration_id": 15368} for name in sorted(component.required)]
		rules = {**identity, "bypass_actors": [], "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
			"rules": [{"type": "pull_request", "parameters": {"allowed_merge_methods": ["merge"]}},
				{"type": "deletion"}, {"type": "non_fast_forward"}, {"type": "required_status_checks",
				"parameters": {"strict_required_status_checks_policy": True, "required_status_checks": checks}}]}
		with patch.object(c, "get", side_effect=[metadata, [identity], rules]):
			c.verify_rules(require_gate=False)
		with patch.object(c, "get", side_effect=[metadata, [identity], rules]):
			with self.assertRaises(RuntimeError):
				c.verify_rules()
		checks.append({"context": dc.CORE_GATE, "integration_id": 42})
		with patch.object(c, "get", side_effect=[metadata, [identity], rules]):
			c.verify_rules()
		for inventory in ([], [identity, {**identity, "id": 8}], [{**identity, "source_type": "Organization"}],
				[{**identity, "enforcement": "disabled"}], [identity] * 100):
			with patch.object(c, "get", side_effect=[metadata, inventory]):
				with self.assertRaises(RuntimeError):
					c.verify_rules(require_gate=False)
		for wrong in ({**rules, "bypass_actors": [{"actor_id": 1}]}, {**rules, "source": "other/repo"},
				{**rules, "id": 8}):
			with patch.object(c, "get", side_effect=[metadata, [identity], wrong]):
				with self.assertRaises(RuntimeError):
					c.verify_rules(require_gate=False)
		with patch.object(c, "get", return_value={**metadata, "private": True}):
			with self.assertRaises(RuntimeError):
				c.verify_rules(require_gate=False)

	def test_unchanged_own_status_does_not_consume_status_quota(self):
		api = Mock()
		api.pages.return_value = iter([
			{"context": "other", "state": "success"},
			{"context": dc.CORE_GATE, "state": "success", "description": "verified",
				"target_url": "https://github.com/" + dc.FARM + "/pull/12",
				"creator": {"login": "wd-deploy[bot]"}},
		])
		c = dc.Coordinator(api, "wd-deploy[bot]", "active", 42)
		with patch.object(c, "write") as write:
			c.status(dc.CORE, H, dc.CORE_GATE, "success", "verified", "https://github.com/" + dc.FARM + "/pull/12")
			write.assert_not_called()
		api.pages.assert_called_once_with(dc.CORE, f"/commits/{H}/statuses")

	def test_status_from_other_author_must_be_replaced(self):
		api = Mock()
		api.pages.return_value = iter([
			{"context": dc.CORE_GATE, "state": "success", "description": "verified",
				"creator": {"login": "unrelated-user"}},
			{"context": dc.CORE_GATE, "state": "success", "description": "verified",
				"creator": {"login": "wd-deploy[bot]"}},
		])
		c = dc.Coordinator(api, "wd-deploy[bot]", "active", 42)
		with patch.object(c, "write") as write:
			c.status(dc.CORE, H, dc.CORE_GATE, "success", "verified")
			write.assert_called_once_with(dc.CORE, f"/statuses/{H}",
				{"context": dc.CORE_GATE, "state": "success", "description": "verified"})

	def test_gate_does_not_repeat_status_for_same_commit(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		farm = pr(dc.FARM)
		farm["merge_commit_sha"] = H
		with patch.object(c, "status") as status:
			for state in ("pending", "success"):
				for merge in (None, H):
					with self.subTest(state=state, merge=merge):
						status.reset_mock()
						c.gate(dc.FARM, farm, dc.FARM_GATE, state, "fixture", merge=merge)
						status.assert_called_once_with(dc.FARM, H, dc.FARM_GATE, state, "fixture", None)

	def test_gate_holds_distinct_merge_but_never_grants_unverified_merge(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		farm = pr(dc.FARM)
		with patch.object(c, "status") as status:
			c.gate(dc.FARM, farm, dc.FARM_GATE, "pending", "fixture")
			self.assertEqual([x.args[1] for x in status.call_args_list], [H, M])
			status.reset_mock()
			c.gate(dc.FARM, farm, dc.FARM_GATE, "success", "fixture")
			self.assertEqual([x.args[1] for x in status.call_args_list], [H])
			status.reset_mock()
			c.gate(dc.FARM, farm, dc.FARM_GATE, "success", "fixture", merge=M)
			self.assertEqual([x.args[1] for x in status.call_args_list], [H, M])
			status.reset_mock()
			c.gate(dc.FARM, farm, dc.FARM_GATE, "pending", "fixture", merge=H)
			self.assertEqual([x.args[1] for x in status.call_args_list], [H, M])
			status.reset_mock()
			c.gate(dc.FARM, dict(farm, state="closed"), dc.FARM_GATE, "pending", "fixture")
			self.assertEqual([x.args[1] for x in status.call_args_list], [H])

	def test_pilot_rejects_source_aliases_before_any_gate(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "pilot", 42)
		first = pr(dc.CORE, number=12)
		second = pr(dc.CORE, number=13)
		with patch.object(c, "open_prs", return_value=[first, second]) as inventory, \
				patch.object(c, "reconcile_core") as admit, patch.object(c, "gate") as gate:
			with self.assertRaisesRegex(ValueError, "share a status commit"):
				c.reconcile_component({})
			inventory.assert_called_once_with(dc.CORE)
			admit.assert_not_called()
			gate.assert_not_called()

	def test_component_registry_and_modes_are_allowlisted(self):
		self.assertEqual(len(dc.COMPONENTS), 9)
		self.assertEqual(dc.component_modes(""), {})
		self.assertEqual(dc.additional_repositories('{"minerva":"pilot"}'), "MinervaNeue")
		self.assertEqual(dc.COMPONENTS["minerva"].pin, "skins/MinervaNeue")
		self.assertEqual(dc.additional_repositories('{"wikiseo":"pilot","vector":"active"}'),
			"wikidebates-mediawiki-vector,WikiSEO")
		for raw in ('[]', '{"core":"pilot"}', '{"MinervaNeue":"pilot"}', '{"vector":"disabled"}'):
			with self.assertRaises(ValueError):
				dc.component_modes(raw)

	def test_retired_editor_cannot_be_coordinated(self):
		self.assertNotIn("veforall", dc.COMPONENTS)
		for raw in ('{"veforall":"active"}', '{"veforall":"pilot","vector":"active"}', '{"veforall":"invalid"}'):
			with self.assertRaises(ValueError):
				dc.component_modes(raw)

	def test_component_candidate_namespaces_do_not_collide(self):
		branch = dc.candidate_branch(12, H, F, "wikiseo")
		self.assertEqual(dc.candidate_identity(pr(ref=branch), "wikiseo"), (12, H, F))
		self.assertIsNone(dc.candidate_identity(pr(ref=branch)))
		self.assertIsNone(dc.candidate_identity(pr(ref=branch), "vector"))
		self.assertEqual(dc.candidate_branch(12, H, F), f"deploy-coordinated/core-12-{H}-{F}")

	def test_skin_pin_is_resolved_without_extensions_directory(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "pilot", 42, dc.COMPONENTS["vector"])
		with patch.object(c, "commit", return_value=commit([A])), patch.object(c, "get", side_effect=[
			{"tree": [{"path": "skins", "type": "tree", "sha": F}]},
			{"tree": [{"path": "Vector", "type": "commit", "mode": "160000", "sha": H}]},
		]) as get:
			self.assertEqual(c.pin(A), H)
			get.assert_any_call(dc.FARM, "/git/trees/" + F)

	def test_component_farm_checks_include_specific_workflows(self):
		self.assertEqual(dc.COMPONENTS["core"].checks, dc.CHECKS)
		self.assertIn("seo-release", dc.COMPONENTS["wikiseo"].checks)
		self.assertIn("interlanguage", dc.COMPONENTS["vector"].checks)
		self.assertIn("php", dc.COMPONENTS["vector"].checks)
		for slug, component in dc.COMPONENTS.items():
			if slug != "core":
				self.assertTrue(set(dc.PUBLIC_CHECKS) <= set(component.checks))

	def test_coordinator_wakeup_policy_preserves_periodic_reconciliation(self):
		root = Path(__file__).resolve().parents[2]
		workflow = json.loads((root / ".github" / "workflows" / "deployment-coordinator.yml").read_text(encoding="utf-8"))
		events = workflow["on"]
		self.assertEqual(events["workflow_run"], {
			"workflows": ["Farm baseline (always on)",
				"Reviewed graph HTML HTTP (FR EN / exact Vector and Minerva / MariaDB)",
				"Flow regression checks", "Combined farm extensions (pinned commits)",
				"PageForms editing integration", "PageForms JavaScript checks"],
			"types": ["completed"],
			"branches-ignore": ["main"],
		})
		self.assertEqual(events["schedule"], [{"cron": "7,17,27,37,47,57 * * * *"}])
		self.assertEqual(events["push"]["branches"], ["main"])
		self.assertEqual(events["workflow_dispatch"], {})
		self.assertEqual(set(events["repository_dispatch"]["types"]), {
			"wikidebates-core-changed", "wikidebates-component-changed",
		})
		job = workflow["jobs"]["reconcile"]
		self.assertIn("github.event.workflow_run.event == 'pull_request'", job["if"])
		self.assertIn("github.event.workflow_run.name == 'Farm baseline (always on)' ||", job["if"])
		self.assertIn("github.event.workflow_run.name == 'Reviewed graph HTML HTTP (FR EN / exact Vector and Minerva / MariaDB)' && "
			"github.event.workflow_run.head_repository.full_name == github.repository && "
			"startsWith(github.event.workflow_run.head_branch, 'deploy-coordinated/')", job["if"])
		self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository && "
			"startsWith(github.event.workflow_run.head_branch, 'dependabot/npm_and_yarn/')", job["if"])
		for name in ("Flow regression checks", "Combined farm extensions (pinned commits)",
				"PageForms editing integration", "PageForms JavaScript checks"):
			self.assertIn("github.event.workflow_run.name == '" + name + "'", job["if"])
		steps = {step.get("id"): step["with"] for step in job["steps"] if "with" in step}
		for token in ("core", "additional", "farm"):
			self.assertEqual(steps[token]["permission-statuses"], "write")
		for token in ("core", "additional"):
			self.assertEqual(steps[token]["permission-contents"], "read")
			self.assertEqual(steps[token]["permission-pull-requests"], "read")
		self.assertEqual(steps["farm"]["permission-contents"], "write")
		self.assertEqual(steps["farm"]["permission-pull-requests"], "write")
		self.assertEqual(steps["farm"]["permission-checks"], "read")
		self.assertEqual(steps["farm"]["permission-actions"], "read")
		self.assertEqual(job["steps"][-1]["run"], "python3 tests/ci/deploymentCoordinator.py")
		self.assertEqual(job["concurrency"], {
			"group": "wikidebates-deployment-coordinator",
			"cancel-in-progress": False,
		})

	def test_reviewed_http_inventory_matches_real_workflows(self):
		root = Path(__file__).resolve().parents[2]
		workflows = root / ".github" / "workflows"
		path = "reviewed-graph-html-http.yml"
		workflow = json.loads((workflows / path).read_text(encoding="utf-8"))
		coordinator = json.loads((workflows / "deployment-coordinator.yml").read_text(encoding="utf-8"))
		job = workflow["jobs"]["http"]
		names = {job["name"].replace("${{ matrix.language }}", lang): path
			for lang in job["strategy"]["matrix"]["language"]}
		self.assertEqual(names, {
			"reviewed-graph-html-http (fr)": path,
			"reviewed-graph-html-http (en)": path,
		})
		self.assertEqual(dc.REVIEWED_HTTP_CHECKS, names)
		self.assertEqual(len(dc.CHECKS), 7)
		for slug in ("core", "vector", "minerva"):
			component = dc.COMPONENTS[slug]
			self.assertIn(component.pin, workflow["on"]["pull_request"]["paths"])
			self.assertEqual({name: component.checks[name] for name in names}, names)
		self.assertIn(workflow["name"], coordinator["on"]["workflow_run"]["workflows"])
		checkout = next(step["run"] for step in job["steps"]
			if step.get("name") == "Check out exact tracked public dependencies and Core gitlink")
		for skin, repo in (("Vector", "wikidebates-mediawiki-vector"), ("MinervaNeue", "MinervaNeue")):
			self.assertIn(f"skins/{skin}", workflow["on"]["pull_request"]["paths"])
			self.assertIn(f"checkout_exact skins/{skin} https://github.com/wikidebates/{repo}.git", checkout)
			self.assertIn(f"git ls-tree HEAD skins/{skin}", checkout)
		self.assertNotIn("wikimedia/mediawiki-skins-MinervaNeue", checkout)
		# The physical-retirement rehearsal invokes the same exact-skin HTTP script.
		retirement = json.loads((workflows / "smw-retirement-rehearsal.yml").read_text(encoding="utf-8"))
		retirement_checkout = next(step["run"] for step in retirement["jobs"]["http"]["steps"]
			if step.get("name") == "Check out exact tracked public dependencies and Core gitlink")
		self.assertEqual(retirement_checkout, checkout)
		smoke = json.loads((workflows / "public-component-smoke.yml").read_text(encoding="utf-8"))
		for event in ("pull_request", "push"):
			self.assertIn("skins/MinervaNeue", smoke["on"][event]["paths"])
		self.assertIn("skins/MinervaNeue", smoke["jobs"]["component-smoke"]["steps"][2]["run"])
		self.assertFalse((root / "tests" / "ci" / "reviewed-graph-html-core.txt").exists())

	def test_reviewed_http_missing_or_failed_language_blocks_core_and_vector(self):
		for slug in ("core", "vector", "minerva"):
			component = dc.COMPONENTS[slug]
			c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42, component)
			farm = pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A, slug))
			now = datetime.now(timezone.utc).isoformat()
			checks = []
			runs = {}
			for i, (name, filename) in enumerate(component.checks.items(), 1):
				checks.append({"id": i, "name": name, "app": {"id": 15368}, "head_sha": F,
					"status": "completed", "conclusion": "success", "completed_at": now,
					"details_url": f"https://github.com/{dc.FARM}/actions/runs/{i}/job/{i}"})
				runs["/actions/runs/" + str(i)] = {"event": "pull_request", "head_sha": F,
					"head_branch": farm["head"]["ref"], "head_repository": {"full_name": dc.FARM},
					"path": ".github/workflows/" + filename, "status": "completed", "conclusion": "success"}
			c.api.pages.side_effect = lambda repo, path, key: iter(checks if F in path else [])
			with patch.object(c, "get", side_effect=lambda repo, path, **kwargs: runs[path]):
				c.farm_tests(farm, M)
				for name in dc.REVIEWED_HTTP_CHECKS:
					check = next(item for item in checks if item["name"] == name)
					checks.remove(check)
					with self.assertRaisesRegex(dc.Blocked, "Waiting for Farm"):
						c.farm_tests(farm, M)
					checks.append(check)
					check["conclusion"] = "failure"
					with self.assertRaisesRegex(dc.Blocked, "did not succeed"):
						c.farm_tests(farm, M)
					check["conclusion"] = "success"
				c.farm_tests(farm, M)

	def test_ordinary_farm_rejects_reserved_branch(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		farm = pr(dc.FARM, ref=dc.candidate_branch(12, H, A, "vector"))
		with patch.object(c, "main", return_value=A), patch.object(c, "exact_pr_merge", return_value=M), \
				patch.object(c, "gate") as gate, patch.object(c, "pin") as pin:
			c.ordinary_farm(farm, queued_base=A)
			pin.assert_not_called()
			self.assertEqual(gate.call_args.args[3], "pending")

	def test_ordinary_farm_rejects_unmerged_enabled_component(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		v = dc.Coordinator(c.api, c.bot, "pilot", 42, dc.COMPONENTS["wikiseo"])
		farm = pr(dc.FARM)
		with patch.object(c, "main", return_value=A), patch.object(c, "exact_pr_merge", return_value=M), \
				patch.object(c, "gate") as gate, patch.object(c, "pin", return_value=A), \
				patch.object(v, "pin", side_effect=[H, F]), patch.object(v, "main", return_value=A), \
				patch.object(v, "ancestor", return_value=False):
			c.ordinary_farm(farm, (v,), queued_base=A)
			self.assertEqual(gate.call_args.args[3], "pending")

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

	def test_managed_final_snapshot_rejects_ref_repo_base_or_author_drift(self):
		core = pr()
		farm = pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A))
		for live_core, live_farm in (
				(dict(core, head=dict(core["head"], ref="renamed")), farm),
				(dict(core, head=dict(core["head"], repo={"full_name": "fork/source"})), farm),
				(dict(core, base=dict(core["base"], ref="another")), farm),
				(dict(core, base=dict(core["base"], sha=F)), farm),
				(core, dict(farm, head=dict(farm["head"], ref="renamed"))),
				(core, dict(farm, base=dict(farm["base"], sha=H))),
				(core, dict(farm, user={"login": "another"})),
				(core, dict(farm, draft=True))):
			with self.subTest(core=live_core, farm=live_farm):
				c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
				with patch.object(c, "pr", side_effect=[core, farm, live_core, live_farm]), \
						patch.object(c, "main", return_value=A), patch.object(c, "exact_pr_merge", return_value=M), \
						patch.object(c, "pin", return_value=A), patch.object(c, "ancestor", return_value=True), \
						patch.object(c, "ensure_candidate", return_value=farm), patch.object(c, "validate_candidate"), \
						patch.object(c, "farm_tests"), patch.object(c, "gate") as gate, patch.object(c, "write") as write:
					c.reconcile_core(12, [])
					write.assert_not_called()
					self.assertTrue(gate.called)
					self.assertTrue(all(call.args[3] == "pending" for call in gate.call_args_list))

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

	def test_farm_check_provenance(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		farm = pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A))
		now = datetime.now(timezone.utc).isoformat()
		checks = []
		runs = {}
		for i, (name, filename) in enumerate(dc.CHECKS.items(), 1):
			checks.append({"id": i, "name": name, "app": {"id": 15368}, "head_sha": F,
				"status": "completed", "conclusion": "success", "started_at": now, "completed_at": now,
				"details_url": f"https://github.com/{dc.FARM}/actions/runs/{i}/job/{i}"})
			runs["/actions/runs/" + str(i)] = {"event": "pull_request", "head_sha": F,
				"head_branch": farm["head"]["ref"], "head_repository": {"full_name": dc.FARM},
				"path": ".github/workflows/" + filename, "status": "completed", "conclusion": "success"}
		c.api.pages.side_effect = lambda repo, path, key: iter(checks if F in path else [])
		with patch.object(c, "get", side_effect=lambda repo, path, **kwargs: runs[path]):
			c.farm_tests(farm, M)
			runs["/actions/runs/1"]["event"] = "workflow_dispatch"
			with self.assertRaisesRegex(dc.Blocked, "provenance"):
				c.farm_tests(farm, M)
			runs["/actions/runs/1"]["event"] = "pull_request"
			checks[0]["conclusion"] = "skipped"
			with self.assertRaisesRegex(dc.Blocked, "did not succeed"):
				c.farm_tests(farm, M)
			checks[0]["conclusion"] = "success"
			checks.append({**checks[0], "id": 99, "status": "queued", "conclusion": None, "started_at": None})
			with self.assertRaisesRegex(dc.Blocked, "Waiting for Farm"):
				c.farm_tests(farm, M)
			checks.pop()
			checks.pop()
			with self.assertRaisesRegex(dc.Blocked, "Waiting for Farm"):
				c.farm_tests(farm, M)

	def test_superseded_release_closes_old_candidate(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		old = pr(dc.FARM, ref=dc.candidate_branch(12, H, A))
		with patch.object(c, "pr", return_value=pr(state="closed", merged=True)), \
				patch.object(c, "main", return_value=A), \
				patch.object(c, "merged_core", side_effect=dc.Superseded("new tree")), \
				patch.object(c, "close") as close:
			c.reconcile_core(12, [old])
			close.assert_called_once_with(old)

	def test_abandoned_core_closes_only_its_drafts(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "pilot", 42)
		with patch.object(c, "pr", return_value=pr(state="closed")), patch.object(c, "close") as close:
			old = pr(dc.FARM, ref=dc.candidate_branch(12, H, A))
			c.reconcile_core(12, [old])
			close.assert_called_once_with(old)


	def test_queue_guard_refuses_to_rebuild_after_farm_base_drift(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		with patch.object(c, "pr", return_value=pr()), patch.object(c, "main", return_value=F), \
				patch.object(c, "ensure_candidate") as ensure, patch.object(c, "invalidate_release") as invalidate:
			c.reconcile_core(12, [], expected_head=H, expected_farm_base=A)
			ensure.assert_not_called()
			invalidate.assert_called_once_with(12, [])

	def test_queue_guard_refuses_to_rebuild_after_source_drift(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		with patch.object(c, "pr", return_value=pr(head=F)), patch.object(c, "main", return_value=A), \
				patch.object(c, "ensure_candidate") as ensure, patch.object(c, "invalidate_release") as invalidate:
			c.reconcile_core(12, [], expected_head=H, expected_farm_base=A)
			ensure.assert_not_called()
			invalidate.assert_called_once_with(12, [])

	def test_direct_parent_merge_avoids_compare_but_still_checks_exact_tree(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		with patch.object(c, "commit", side_effect=[commit([A]), commit([A, H])]), \
				patch.object(c, "ancestor") as ancestor:
			self.assertEqual(c.exact_pr_merge(dc.CORE, pr(), A), M)
			ancestor.assert_not_called()

	def test_candidate_tree_proof_rejects_other_changes_and_wrong_parent(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		with patch.object(c, "expected_candidate_tree", return_value=T), patch.object(c, "commit", return_value=commit([A])):
			c.check_pinned_child(F, H, A)
		for bad in (commit([A], H), commit([H], T), commit([A, H], T)):
			with patch.object(c, "expected_candidate_tree", return_value=T), patch.object(c, "commit", return_value=bad):
				with self.assertRaises(dc.Blocked):
					c.check_pinned_child(F, H, A)

	def test_deferred_candidate_is_held_without_new_branch_or_close(self):
		from types import SimpleNamespace
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		core = pr()
		farm = pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A))
		entry = SimpleNamespace(source=core, candidates=(farm,))
		with patch.object(c, "pr", side_effect=lambda repo, number: core if repo == dc.CORE else farm), \
				patch.object(c, "gate") as gate, patch.object(c, "ensure_candidate") as ensure, patch.object(c, "close") as close:
			c.defer_queue(entry, A, "Waiting for the coordinated delivery slot")
			self.assertEqual([call.args[0] for call in gate.call_args_list], [dc.CORE, dc.FARM])
			self.assertTrue(all(call.args[3] == "pending" for call in gate.call_args_list))
			ensure.assert_not_called()
			close.assert_not_called()

	def test_queued_error_invalidates_but_ambiguous_write_does_not_replay(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		with patch.object(c, "reconcile_release", side_effect=RuntimeError("read failed")), \
				patch.object(c, "invalidate_release") as invalidate:
			with self.assertRaises(RuntimeError):
				c.reconcile_core(12, [], expected_head=H, expected_farm_base=A)
			invalidate.assert_called_once_with(12, [])
		with patch.object(c, "reconcile_release", side_effect=dc.scheduling.AmbiguousWrite("lost response")), \
				patch.object(c, "invalidate_release") as invalidate:
			with self.assertRaises(dc.scheduling.AmbiguousWrite):
				c.reconcile_core(12, [], expected_head=H, expected_farm_base=A)
			invalidate.assert_not_called()

	def test_expired_candidate_requires_exact_farm_checks_before_admission(self):
		from types import SimpleNamespace
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		core = pr()
		farm = pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A))
		entry = SimpleNamespace(source=core, current=farm)
		with patch.object(c, "pr", side_effect=lambda repo, number: core if repo == dc.CORE else farm), \
				patch.object(c, "main", return_value=A), patch.object(c, "pin", return_value=A), \
				patch.object(c, "ancestor", return_value=True), patch.object(c, "exact_pr_merge", return_value=M), \
				patch.object(c, "validate_candidate"), patch.object(c, "farm_tests", side_effect=dc.Blocked("Waiting for Farm")) as checks:
			c.queue_eligible(entry, A, False)
			checks.assert_not_called()
			with self.assertRaises(dc.Blocked):
				c.queue_eligible(entry, A, True)
			checks.assert_called_once_with(farm, M)

	def test_admission_repeats_source_history_proof_after_planning(self):
		from types import SimpleNamespace
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		core = pr()
		entry = SimpleNamespace(source=core, current=None)
		with patch.object(c, "pr", return_value=core), patch.object(c, "main", return_value=A), \
				patch.object(c, "pin", return_value=A) as pin, \
				patch.object(c, "ancestor", side_effect=[True, False]) as ancestor, \
				patch.object(c, "exact_pr_merge", return_value=M) as merge, \
				patch.object(c, "find_candidate", return_value=None), patch.object(c, "candidate_ref"), \
				patch.object(c, "ensure_candidate") as ensure, patch.object(c, "gate") as gate:
			c.queue_eligible(entry, A, False)
			c.reconcile_core(12, [], expected_head=H, expected_farm_base=A)
			self.assertEqual(merge.call_count, 2)
			self.assertEqual(pin.call_count, 2)
			self.assertEqual(ancestor.call_count, 2)
			ensure.assert_not_called()
			self.assertEqual(gate.call_args.args[3], "pending")
			self.assertIn("discard", gate.call_args.args[4])

	def test_closed_deterministic_candidate_cannot_reserve_queue(self):
		from types import SimpleNamespace
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		core = pr()
		entry = SimpleNamespace(source=core, current=None)
		with patch.object(c, "pr", return_value=core), patch.object(c, "main", return_value=A), \
				patch.object(c, "pin", return_value=A), patch.object(c, "ancestor", return_value=True), \
				patch.object(c, "exact_pr_merge", return_value=M), \
				patch.object(c, "find_candidate", side_effect=dc.Blocked("Matching deployment PR was closed")), \
				patch.object(c, "ensure_candidate") as ensure:
			with self.assertRaises(dc.Blocked):
				c.queue_eligible(entry, A, False)
			ensure.assert_not_called()


	def test_queue_reservation_reads_only_the_exact_candidate_status_history(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		farm = pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A))
		now = datetime.now(timezone.utc)
		c.api.pages.return_value = iter([dict(dc.scheduling.reservation_status(farm),
			creator={"login": c.bot}, created_at=now.isoformat())])
		self.assertEqual(c.queue_reservation(farm), now)
		c.api.pages.assert_called_once_with(dc.FARM, "/commits/" + F + "/statuses")
		c.api.request.assert_not_called()

	def test_pilot_reconcile_invalidates_once_and_preserves_ambiguous_halt(self):
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "pilot", 42)
		with patch.object(c, "open_prs", return_value=[]), \
				patch.object(c, "reconcile_release", side_effect=RuntimeError("read failed")), \
				patch.object(c, "invalidate_release") as invalidate:
			self.assertEqual(c.reconcile_component({12: []}), [f"{c.repo} #12: read failed"])
			invalidate.assert_called_once_with(12, [])
		with patch.object(c, "open_prs", return_value=[]), \
				patch.object(c, "reconcile_release", side_effect=dc.scheduling.AmbiguousWrite("lost response")), \
				patch.object(c, "invalidate_release") as invalidate:
			with self.assertRaises(dc.scheduling.AmbiguousWrite):
				c.reconcile_component({12: []})
			invalidate.assert_not_called()

	def test_renew_queue_appends_a_non_authorizing_marker_only_after_expiry(self):
		from datetime import timedelta
		from types import SimpleNamespace
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		now = datetime.now(timezone.utc)
		created = now - timedelta(minutes=60)
		core = pr()
		farm = dict(pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A)), created_at=created.isoformat())
		entry = SimpleNamespace(source=core, current=farm, reserved_since=created)
		payload = dc.scheduling.reservation_status(farm)
		self.assertEqual(payload["state"], "pending")
		with patch.object(c, "pr", side_effect=lambda repo, number: core if repo == dc.CORE else farm), \
				patch.object(c, "main", return_value=A), patch.object(c, "validate_candidate") as validate, \
				patch.object(c, "queue_reservation", return_value=None), patch.object(c, "gate") as gate, \
				patch.object(c, "write", return_value=dict(payload, creator={"login": c.bot}, created_at=now.isoformat())) as write:
			c.renew_queue(entry, A)
			validate.assert_called_once_with(farm, 12, H, A)
			write.assert_called_once_with(dc.FARM, "/statuses/" + F, payload)
			gate.assert_not_called()

	def test_renew_queue_rejects_live_drift_and_invalid_or_unexpired_reservations(self):
		from datetime import timedelta
		from types import SimpleNamespace
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		now = datetime.now(timezone.utc)
		created = now - timedelta(minutes=60)
		core = pr()
		farm = dict(pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A)), created_at=created.isoformat())
		entry = SimpleNamespace(source=core, current=farm, reserved_since=created)
		for live_core, live_farm, base, mark, since in (
				(pr(head=T), farm, A, None, created), (core, dict(farm, state="closed"), A, None, created),
				(core, dict(farm, head=dict(farm["head"], sha=T)), A, None, created),
				(core, farm, T, None, created), (core, farm, A, now, created), (core, farm, A, now, now)):
			with self.subTest(base=base, head=live_core["head"]["sha"], mark=mark, since=since), \
					patch.object(c, "pr", side_effect=lambda repo, number: live_core if repo == dc.CORE else live_farm), \
					patch.object(c, "main", return_value=base), patch.object(c, "validate_candidate"), \
					patch.object(c, "queue_reservation", return_value=mark), patch.object(c, "write") as write:
				entry.reserved_since = since
				with self.assertRaises(RuntimeError):
					c.renew_queue(entry, A)
				write.assert_not_called()
		entry.reserved_since = created
		with patch.object(c, "pr", side_effect=lambda repo, number: core if repo == dc.CORE else farm), \
				patch.object(c, "main", return_value=A), patch.object(c, "validate_candidate", side_effect=dc.Blocked("wrong tree")), \
				patch.object(c, "write") as write:
			with self.assertRaises(RuntimeError):
				c.renew_queue(entry, A)
			write.assert_not_called()

	def test_renew_queue_ambiguous_marker_receipt_stops_without_a_gate_or_replay(self):
		from datetime import timedelta
		from types import SimpleNamespace
		c = dc.Coordinator(Mock(), "wd-deploy[bot]", "active", 42)
		now = datetime.now(timezone.utc)
		created = now - timedelta(minutes=60)
		core = pr()
		farm = dict(pr(dc.FARM, head=F, ref=dc.candidate_branch(12, H, A)), created_at=created.isoformat())
		entry = SimpleNamespace(source=core, current=farm, reserved_since=created)
		valid = dict(dc.scheduling.reservation_status(farm), creator={"login": c.bot}, created_at=now.isoformat())
		for result in ({"unexpected": 1}, dict(valid, creator={"login": "other"}), dict(valid, state="success"),
				dict(valid, created_at=created.isoformat()),
				dict(valid, created_at=(now + timedelta(minutes=5)).isoformat())):
			with self.subTest(result=result), patch.object(c, "pr", side_effect=lambda repo, number: core if repo == dc.CORE else farm), \
					patch.object(c, "main", return_value=A), patch.object(c, "validate_candidate"), \
					patch.object(c, "queue_reservation", return_value=None), patch.object(c, "gate") as gate, \
					patch.object(c, "write", return_value=result) as write:
				with self.assertRaises(dc.scheduling.AmbiguousWrite):
					c.renew_queue(entry, A)
				write.assert_called_once()
				gate.assert_not_called()

	def test_scheduling_marker_cannot_be_a_required_check(self):
		rules = {"enforcement": "active", "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
			"bypass_actors": [], "rules": [{"type": "pull_request"}, {"type": "deletion"}, {"type": "non_fast_forward"},
				{"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": True,
					"required_status_checks": [{"context": dc.FARM_GATE, "integration_id": 42},
						{"context": "farm-baseline", "integration_id": 15368}]}}]}
		self.assertTrue(dc.valid_rules(rules, dc.FARM_GATE, 42, {"farm-baseline"}))
		rules["rules"][-1]["parameters"]["required_status_checks"].append(
			{"context": dc.scheduling.RESERVATION_CONTEXT, "integration_id": 42})
		self.assertFalse(dc.valid_rules(rules, dc.FARM_GATE, 42, {"farm-baseline"}))

if __name__ == "__main__":
	unittest.main()
