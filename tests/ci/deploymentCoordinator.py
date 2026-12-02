#!/usr/bin/env python3
"""Trusted-main coordinator for the exact Core/Farm gitlink release.

No candidate checkout, subprocess, artifact download, or secret in candidate CI.
All writes are through installation tokens; never bypass branch protections.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

CORE = "wikidebates/wikidebates-core"
FARM = "wikidebates/wikidebates-mediawiki-farm"
PIN = "extensions/Wikidebates"
PREFIX = "deploy-coordinated/core-"
PILOT_LABEL = "deployment-pilot"
CORE_GATE = "farm-preflight"
FARM_GATE = "deployment-ready"
SHA = r"[0-9a-f]{40}"
BRANCH = re.compile(r"^" + PREFIX + r"([1-9][0-9]*)-(" + SHA + r")-(" + SHA + r")$")
CHECKS = {
	"farm-baseline": "main-required-baseline.yml",
	"integrated": "farm-cross-extension-checks.yml",
	"pinned-core": "wikidebates-cache-submodule.yml",
	"gitlinks": "pinned-dependencies-audit.yml",
	"seo-release": "seo-release-benchmark.yml",
}
CORE_REQUIRED = {"php (8.4)", "mediawiki-143 (8.4)", "javascript", "browser"}


class Blocked(Exception):
	"""An expected condition that must not produce a successful gate."""


class Superseded(Blocked):
	"""A later merged Core tree has replaced this candidate."""


class Api:
	def __init__(self, core_token, farm_token):
		self.tokens = {CORE: core_token, FARM: farm_token}

	def request(self, repo, path, method="GET", data=None, missing=False):
		url = "https://api.github.com" + ("/graphql" if path == "/graphql" else "/repos/" + repo + path)
		req = urllib.request.Request(
			url, data=None if data is None else json.dumps(data).encode(), method=method,
			headers={"Authorization": "Bearer " + self.tokens[repo], "Accept": "application/vnd.github+json",
				"Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28",
				"User-Agent": "wikidebates-deployment-coordinator"},
		)
		try:
			with urllib.request.urlopen(req, timeout=30) as response:
				raw = response.read()
				return json.loads(raw) if raw else None
		except urllib.error.HTTPError as error:
			if missing and error.code == 404:
				return None
			# Never print credentials or arbitrary response bodies.
			raise RuntimeError(f"{repo}: {method} {path}: HTTP {error.code}") from None

	def pages(self, repo, path, key=None):
		for page in range(1, 21):
			joiner = "&" if "?" in path else "?"
			response = self.request(repo, f"{path}{joiner}per_page=100&page={page}")
			items = response[key] if key else response
			yield from items
			if len(items) < 100:
				return
		raise RuntimeError(f"Pagination limit exceeded: {repo} {path}")


def repo_name(value):
	return value if isinstance(value, str) else (value or {}).get("full_name")


def candidate_branch(number, head, base):
	if not re.fullmatch(SHA, head) or not re.fullmatch(SHA, base) or number < 1:
		raise ValueError("Invalid candidate identity")
	return f"{PREFIX}{number}-{head}-{base}"


def candidate_identity(pr):
	match = BRANCH.fullmatch(pr["head"]["ref"])
	return (int(match[1]), match[2], match[3]) if match else None


def parent_shas(commit):
	return [parent["sha"] for parent in commit["parents"]]


def same_merge_tree(base, head, head_commit, merge_commit):
	return (
		parent_shas(merge_commit) == [base, head]
		and head_commit["tree"]["sha"] == merge_commit["tree"]["sha"]
	)


def merged_tree_matches(head_commit, merge_commit, head):
	return (
		len(parent_shas(merge_commit)) == 2 and parent_shas(merge_commit)[1] == head
		and head_commit["tree"]["sha"] == merge_commit["tree"]["sha"]
	)


def valid_rules(ruleset, gate, app_id, original, core=False):
	if ruleset.get("enforcement") != "active":
		return False
	conditions = ruleset.get("conditions", {}).get("ref_name", {})
	if conditions.get("exclude") or not ({"~DEFAULT_BRANCH", "refs/heads/main"} & set(conditions.get("include", []))):
		return False
	if ruleset.get("bypass_actors"):
		return False
	rules = {rule["type"]: rule.get("parameters", {}) for rule in ruleset["rules"]}
	checks = rules.get("required_status_checks", {})
	contexts = {check["context"]: check.get("integration_id") for check in checks.get("required_status_checks", [])}
	return (
		checks.get("strict_required_status_checks_policy") is True
		and contexts.get(gate) == app_id
		and all(contexts.get(name) == 15368 for name in original)
		and {"pull_request", "deletion", "non_fast_forward"} <= set(rules)
		and (not core or rules["pull_request"].get("allowed_merge_methods") == ["merge"])
	)


class Coordinator:
	def __init__(self, api, bot, mode, app_id):
		self.api = api
		self.bot = bot
		self.mode = mode
		self.app_id = app_id

	def get(self, repo, path, missing=False):
		return self.api.request(repo, path, missing=missing)

	def write(self, repo, path, data, method="POST"):
		return self.api.request(repo, path, method, data)

	def main(self, repo):
		return self.get(repo, "/branches/main")["commit"]["sha"]

	def commit(self, repo, sha, missing=False):
		return self.get(repo, "/git/commits/" + sha, missing=missing)

	def ancestor(self, repo, ancestor, descendant):
		if ancestor == descendant:
			return True
		result = self.get(repo, f"/compare/{ancestor}...{descendant}", missing=True)
		return bool(result and result["status"] in ("ahead", "identical")
			and result["merge_base_commit"]["sha"] == ancestor)

	def pin(self, farm_sha):
		tree = self.commit(FARM, farm_sha)["tree"]["sha"]
		entries = self.get(FARM, "/git/trees/" + tree)["tree"]
		extensions = next((entry for entry in entries if entry["path"] == "extensions" and entry["type"] == "tree"), None)
		if not extensions:
			raise Blocked("Farm extensions directory missing")
		entries = self.get(FARM, "/git/trees/" + extensions["sha"])["tree"]
		entry = next((entry for entry in entries if entry["path"] == "Wikidebates"), None)
		if not entry or entry["mode"] != "160000" or entry["type"] != "commit":
			raise Blocked("Invalid Wikidebates gitlink")
		return entry["sha"]

	def pr(self, repo, number):
		return self.get(repo, "/pulls/" + str(number))

	def open_prs(self, repo):
		return list(self.api.pages(repo, "/pulls?state=open&base=main"))

	def exact_pr_merge(self, repo, pr, base):
		head = pr["head"]["sha"]
		merge = pr.get("merge_commit_sha")
		if pr["state"] != "open" or pr["base"]["ref"] != "main" or pr["base"]["sha"] != base or not merge:
			raise Blocked("Waiting for the current PR merge reference")
		if not self.ancestor(repo, base, head):
			raise Blocked("Update the PR branch from main")
		h = self.commit(repo, head, missing=True)
		m = self.commit(repo, merge, missing=True)
		if not h or not m or not same_merge_tree(base, head, h, m):
			raise Blocked("PR merge tree not identical to tested head")
		return merge

	def status(self, repo, sha, context, state, description, target=None):
		if not sha:
			return
		description = description[:140]
		# The combined status response omits creator. List status history in
		# newest-first order so unchanged bot-owned statuses need no write.
		current = self.api.pages(repo, f"/commits/{sha}/statuses")
		for entry in current:
			if entry["context"] == context:
				if ((entry.get("creator") or {}).get("login") == self.bot and entry["state"] == state
						and entry.get("description") == description and entry.get("target_url") == target):
					return
				break
		data = {"context": context, "state": state, "description": description}
		if target:
			data["target_url"] = target
		self.write(repo, f"/statuses/{sha}", data)

	def gate(self, repo, pr, context, state, reason, target=None, merge=None):
		self.status(repo, pr["head"]["sha"], context, state, reason, target)
		# GitHub can evaluate a synthetic merge commit rather than the PR head.
		# Never put success on an unverified synthetic commit.
		if merge and merge != pr["head"]["sha"]:
			self.status(repo, merge, context, state, reason, target)
		elif state != "success" and pr["state"] == "open" and pr.get("merge_commit_sha"):
			self.status(repo, pr["merge_commit_sha"], context, state, reason, target)

	def validate_candidate(self, pr, number, head, base):
		if (candidate_identity(pr) != (number, head, base)
				or repo_name(pr["head"].get("repo")) != FARM
				or pr["user"]["login"] != self.bot or pr["base"]["ref"] != "main"):
			raise Blocked("Unexpected deployment PR identity")
		farm_head = pr["head"]["sha"]
		commit = self.commit(FARM, farm_head)
		if parent_shas(commit) != [base] or self.pin(farm_head) != head:
			raise Blocked("Deployment commit is not the expected pinned child")
		diff = self.get(FARM, f"/compare/{base}...{farm_head}")
		if [entry["filename"] for entry in diff["files"]] != [PIN]:
			raise Blocked("Deployment PR changes more than the Core gitlink")

	def ensure_candidate(self, number, head, base):
		branch = candidate_branch(number, head, base)
		filter_value = urllib.parse.quote("wikidebates:" + branch, safe="")
		existing = list(self.api.pages(FARM, "/pulls?state=all&base=main&head=" + filter_value))
		if existing:
			if len(existing) != 1:
				raise Blocked("More than one PR for the candidate branch")
			pr = self.pr(FARM, existing[0]["number"])
			if pr["state"] != "open":
				raise Blocked("Matching deployment PR was closed; inspect it manually")
			self.validate_candidate(pr, number, head, base)
			return pr
		refpath = "/git/ref/heads/" + urllib.parse.quote(branch, safe="/")
		ref = self.get(FARM, refpath, missing=True)
		if not ref:
			base_tree = self.commit(FARM, base)["tree"]["sha"]
			tree = self.write(FARM, "/git/trees", {"base_tree": base_tree, "tree": [
				{"path": PIN, "mode": "160000", "type": "commit", "sha": head},
			]})
			commit = self.write(FARM, "/git/commits", {
				"message": f"Prepare exact Core #{number} ({head})",
				"tree": tree["sha"], "parents": [base],
			})
			self.write(FARM, "/git/refs", {"ref": "refs/heads/" + branch, "sha": commit["sha"]})
			ref = self.get(FARM, refpath)
		farm_head = ref["object"]["sha"]
		diff = self.get(FARM, f"/compare/{base}...{farm_head}")
		if (parent_shas(self.commit(FARM, farm_head)) != [base] or self.pin(farm_head) != head
				or [entry["filename"] for entry in diff["files"]] != [PIN]):
			raise Blocked("Existing deployment branch does not match the candidate")
		if self.main(FARM) != base:
			raise Blocked("Farm main changed while preparing the PR")
		pr = self.write(FARM, "/pulls", {
			"title": f"Preflight deployment of Core #{number}",
			"head": branch, "base": "main", "draft": True,
			"body": f"Coordinated deployment of {CORE}#{number}.\n\n"
				f"Core candidate: {head}\nFarm base: {base}\n\n"
				"Do not mark ready or merge manually. The coordinator verifies the exact tested tree.",
		})
		self.validate_candidate(pr, number, head, base)
		return pr

	def farm_tests(self, pr, merge):
		head = pr["head"]["sha"]
		allowed = {head, merge}
		all_checks = {}
		for sha in allowed:
			for check in self.api.pages(FARM, f"/commits/{sha}/check-runs?filter=latest", "check_runs"):
				all_checks[check["id"]] = check
		now = datetime.now(timezone.utc)
		for name, workflow in CHECKS.items():
			checks = [check for check in all_checks.values() if check["name"] == name
				and (check.get("app") or {}).get("id") == 15368 and check.get("head_sha") in allowed]
			if not checks:
				raise Blocked("Waiting for Farm: " + name)
			# A newly queued rerun may have no started_at yet. Prefer the latest ID.
			check = max(checks, key=lambda item: item["id"])
			pattern = r"https://github\.com/" + re.escape(FARM) + r"/actions/runs/([0-9]+)/job/[0-9]+"
			match = re.fullmatch(pattern, check.get("details_url") or "")
			if not match:
				raise Blocked("Unverified check origin: " + name)
			run = self.get(FARM, "/actions/runs/" + match[1])
			if (run["event"] != "pull_request" or run["head_sha"] not in allowed
					or run["head_branch"] != pr["head"]["ref"]
					or repo_name(run.get("head_repository")) != FARM
					or run["path"].split("@")[0] != ".github/workflows/" + workflow):
				raise Blocked("Unexpected workflow provenance: " + name)
			if check["status"] != "completed" or run["status"] != "completed":
				raise Blocked("Waiting for Farm: " + name)
			if check["conclusion"] != "success" or run["conclusion"] != "success":
				raise Blocked("Farm check did not succeed: " + name)
			completed = datetime.fromisoformat(check["completed_at"].replace("Z", "+00:00"))
			if now - completed >= timedelta(days=7):
				raise Blocked("Farm check expired; rerun: " + name)

	def close(self, pr):
		if pr["state"] == "open" and pr["user"]["login"] == self.bot and candidate_identity(pr):
			self.write(FARM, "/pulls/" + str(pr["number"]), {"state": "closed"}, "PATCH")

	def merged_core(self, core_pr, head, core_main):
		merge = core_pr.get("merge_commit_sha")
		if not core_pr.get("merged") or not merge or not self.ancestor(CORE, merge, core_main):
			raise Blocked("Core merge not on main")
		h = self.commit(CORE, head)
		m = self.commit(CORE, merge)
		if not merged_tree_matches(h, m, head) or not self.ancestor(CORE, head, core_main):
			raise Blocked("Core merge did not preserve the exact tested tree")
		if self.commit(CORE, core_main)["tree"]["sha"] != h["tree"]["sha"]:
			raise Superseded("A newer Core tree supersedes this deployment")

	def selected(self, pr):
		return self.mode == "active" or PILOT_LABEL in {label["name"] for label in pr.get("labels", [])}

	def reconcile_core(self, number, old_prs):
		core_pr = self.pr(CORE, number)
		head = core_pr["head"]["sha"]
		if (core_pr["base"]["ref"] != "main" or repo_name(core_pr["head"].get("repo")) != CORE
				or not self.selected(core_pr) or core_pr.get("draft") or
				(core_pr["state"] != "open" and not core_pr.get("merged"))):
			for pr in old_prs:
				self.close(pr)
			return
		core_main = self.main(CORE)
		farm_base = self.main(FARM)
		core_merge = None
		try:
			if core_pr["state"] == "open":
				core_merge = self.exact_pr_merge(CORE, core_pr, core_main)
			else:
				self.merged_core(core_pr, head, core_main)
			pin = self.pin(farm_base)
			if pin == head:
				for pr in old_prs:
					self.close(pr)
				if core_pr["state"] == "open":
					self.gate(CORE, core_pr, CORE_GATE, "success", "Exact Core pin already deployed", merge=core_merge)
				return
			if not self.ancestor(CORE, pin, head):
				raise Blocked("Candidate would discard the currently pinned Core history")
			farm_pr = self.ensure_candidate(number, head, farm_base)
		except Superseded as error:
			for pr in old_prs:
				self.close(pr)
			print(f"Core #{number}: {error}")
			return
		except Blocked as error:
			if core_pr["state"] == "open":
				self.gate(CORE, core_pr, CORE_GATE, "pending", str(error))
			else:
				print(f"Core #{number}: {error}")
			return
		for pr in old_prs:
			if pr["number"] != farm_pr["number"]:
				self.close(pr)
		farm_pr = self.pr(FARM, farm_pr["number"])
		target = farm_pr["html_url"]
		try:
			self.validate_candidate(farm_pr, number, head, farm_base)
			farm_merge = self.exact_pr_merge(FARM, farm_pr, farm_base)
			self.farm_tests(farm_pr, farm_merge)
			# Re-read both PRs and both bases before issuing either success.
			live_core = self.pr(CORE, number)
			live_farm = self.pr(FARM, farm_pr["number"])
			if (self.main(FARM) != farm_base or self.main(CORE) != core_main
					or live_core["head"]["sha"] != head or live_core["state"] != core_pr["state"]
					or live_farm["head"]["sha"] != farm_pr["head"]["sha"]
					or live_farm["state"] != "open" or live_farm.get("merge_commit_sha") != farm_merge
					or not self.selected(live_core) or live_core.get("draft")):
				raise Blocked("PR or main changed during verification")
			if core_pr["state"] == "open":
				if live_core.get("merge_commit_sha") != core_merge:
					raise Blocked("Core merge reference changed")
				self.gate(FARM, farm_pr, FARM_GATE, "pending", "Waiting for Core merge", core_pr["html_url"], farm_merge)
				self.gate(CORE, core_pr, CORE_GATE, "success", "Exact Farm candidate passed all five checks", target, core_merge)
				print(f"Core #{number}: preflight passed in Farm #{farm_pr['number']}")
				return
			self.merged_core(live_core, head, core_main)
			self.gate(FARM, farm_pr, FARM_GATE, "success", "Exact tested Core tree merged and reachable", core_pr["html_url"], farm_merge)
			if self.mode != "active":
				print(f"Pilot: Farm #{farm_pr['number']} is validated but remains draft")
				return
			if farm_pr.get("draft"):
				result = self.write(FARM, "/graphql", {"query": "mutation($id:ID!){markPullRequestReadyForReview(input:{pullRequestId:$id}){pullRequest{isDraft}}}",
					"variables": {"id": farm_pr["node_id"]}})
				if result.get("errors") or result["data"]["markPullRequestReadyForReview"]["pullRequest"]["isDraft"]:
					raise RuntimeError("Unable to mark the validated deployment ready")
			if self.main(FARM) != farm_base or self.main(CORE) != core_main:
				raise Blocked("main changed before deployment merge")
			result = self.write(FARM, f"/pulls/{farm_pr['number']}/merge", {
				"sha": farm_pr["head"]["sha"], "merge_method": "merge",
			}, "PUT")
			if not result.get("merged"):
				raise RuntimeError("GitHub did not merge deployment PR")
			print(f"Deployed Farm #{farm_pr['number']}: {result['sha']}")
		except Blocked as error:
			self.gate(FARM, farm_pr, FARM_GATE, "pending", str(error), core_pr["html_url"])
			if core_pr["state"] == "open":
				self.gate(CORE, core_pr, CORE_GATE, "pending", str(error), target)
			print(f"Core #{number}: {error}")

	def ordinary_farm(self, pr):
		# The gate is branch-wide. Ordinary Farm PRs are not coordinated, but
		# must never introduce an unmerged Core pin, even if created manually.
		try:
			base = self.main(FARM)
			merge = self.exact_pr_merge(FARM, pr, base)
			pin = self.pin(merge)
			if pin != self.pin(base) and not self.ancestor(CORE, pin, self.main(CORE)):
				raise Blocked("Core gitlink is not reachable from Core main")
			live = self.pr(FARM, pr["number"])
			if (self.main(FARM) != base or live["state"] != "open" or live["head"]["sha"] != pr["head"]["sha"]
					or live.get("merge_commit_sha") != merge):
				raise Blocked("Farm PR or main changed")
			self.gate(FARM, pr, FARM_GATE, "success", "Ordinary Farm PR: Core pin is safe", merge=merge)
		except Blocked as error:
			self.gate(FARM, pr, FARM_GATE, "pending", str(error))

	def run(self):
		if self.mode == "active":
			for repo, rid, gate, original in (
				(CORE, 27838884, CORE_GATE, CORE_REQUIRED),
				(FARM, 27838844, FARM_GATE, {"farm-baseline"}),
			):
				rules = self.get(repo, "/rulesets/" + str(rid))
				if not valid_rules(rules, gate, self.app_id, original, repo == CORE):
					raise RuntimeError("Active mode requires strict, App-bound protections: " + repo)
		managed = {}
		ordinary = []
		for pr in self.open_prs(FARM):
			identity = candidate_identity(pr)
			if identity and pr["user"]["login"] == self.bot:
				managed.setdefault(identity[0], []).append(pr)
			else:
				ordinary.append(pr)
		numbers = set(managed)
		for pr in self.open_prs(CORE):
			if self.selected(pr) and not pr.get("draft") and repo_name(pr["head"].get("repo")) == CORE:
				numbers.add(pr["number"])
		errors = []
		for number in sorted(numbers):
			try:
				self.reconcile_core(number, managed.get(number, []))
			except (RuntimeError, KeyError, urllib.error.URLError, TimeoutError) as error:
				errors.append(f"Core #{number}: {error}")
		if self.mode == "active":
			for pr in ordinary:
				try:
					self.ordinary_farm(self.pr(FARM, pr["number"]))
				except (RuntimeError, KeyError, urllib.error.URLError, TimeoutError) as error:
					errors.append(f"Farm #{pr['number']}: {error}")
		for error in errors:
			print(error, file=sys.stderr)
		return 1 if errors else 0


def main():
	mode = os.environ.get("DEPLOYMENT_MODE", "")
	if mode not in ("pilot", "active"):
		print("Coordinator disabled")
		return 0
	api = Api(os.environ["CORE_TOKEN"], os.environ["FARM_TOKEN"])
	return Coordinator(api, os.environ["APP_SLUG"] + "[bot]", mode,
		int(os.environ.get("DEPLOYMENT_APP_ID") or "0")).run()


if __name__ == "__main__":
	sys.exit(main())
