#!/usr/bin/env python3
"""Trusted-main coordinator for exact public component/Farm gitlink releases.

No candidate checkout, subprocess, artifact download, or secret in candidate CI.
All writes are through installation tokens; never bypass branch protections.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass

import deploymentScheduling as scheduling
import deploymentBatching as batching

CORE = "wikidebates/wikidebates-core"
FARM = "wikidebates/wikidebates-mediawiki-farm"
PIN = "extensions/Wikidebates"
PREFIX = "deploy-coordinated/core-"
PILOT_LABEL = "deployment-pilot"
CORE_GATE = "farm-preflight"
FARM_GATE = "deployment-ready"
SHA = r"[0-9a-f]{40}"
RESERVED_PREFIX = "deploy-coordinated/"
# Both language jobs must pass on the exact candidate, including the
# exact public Minerva and Vector gitlinks (no upstream skin substitute).
REVIEWED_HTTP_CHECKS = {
	"reviewed-graph-html-http (fr)": "reviewed-graph-html-http.yml",
	"reviewed-graph-html-http (en)": "reviewed-graph-html-http.yml",
}
CHECKS = {
	**REVIEWED_HTTP_CHECKS,
	"farm-baseline": "main-required-baseline.yml",
	"integrated": "farm-cross-extension-checks.yml",
	"pinned-core": "wikidebates-cache-submodule.yml",
	"gitlinks": "pinned-dependencies-audit.yml",
	"seo-release": "seo-release-benchmark.yml",
}
CORE_REQUIRED = {"php (8.4)", "mediawiki-143 (8.4)", "javascript", "browser"}
PATCH_RELEASE_PREFIX = "auto-mediawiki/"
PATCH_RELEASE_CHECKS = {
	**CHECKS,
	"composer-security": "composer-security-audit.yml",
	"php": "pageforms-integration-checks.yml",
	"interlanguage": "interlanguage-php-checks.yml",
	"loader-http-bundles": "loader-http-bundles.yml",
	"native-only-retirement (fr)": "smw-retirement-rehearsal.yml",
	"native-only-retirement (en)": "smw-retirement-rehearsal.yml",
}


def patch_release_identity(ref):
	match = re.fullmatch(PATCH_RELEASE_PREFIX + r"(1\.43\.(?:0|[1-9][0-9]*))-(" + SHA + r")-(" + SHA + r")", ref)
	return match.groups() if match else None


@dataclass(frozen=True)
class Component:
	slug: str
	repo: str
	pin: str
	ruleset: int | None
	required: set
	checks: dict


CORE_COMPONENT = Component("core", CORE, PIN, 27838884, CORE_REQUIRED, CHECKS)
PUBLIC_CHECKS = {
	"farm-baseline": "main-required-baseline.yml",
	"gitlinks": "pinned-dependencies-audit.yml",
	"component-smoke": "public-component-smoke.yml",
}
# Explicit public, direct gitlinks only. Never accept a repository or pin from an event.
COMPONENTS = {
	"core": CORE_COMPONENT,
	"wikiseo": Component("wikiseo", "wikidebates/WikiSEO", "extensions/WikiSEO", 28079197,
		{"php84", "integration"}, {**PUBLIC_CHECKS, **{"interlanguage": "interlanguage-php-checks.yml", "seo-release": "seo-release-benchmark.yml"}}),
	"interlanguage": Component("interlanguage", "wikidebates/Interlanguage", "extensions/Interlanguage", 28079191,
		{"regression"}, {**PUBLIC_CHECKS, **{"interlanguage": "interlanguage-php-checks.yml"}}),
	"vector": Component("vector", "wikidebates/wikidebates-mediawiki-vector", "skins/Vector", 27866806,
		{"component-baseline"}, {**PUBLIC_CHECKS, **REVIEWED_HTTP_CHECKS, **{"interlanguage": "interlanguage-php-checks.yml", "php": "pageforms-integration-checks.yml"}}),
	# Resolve Minerva's new repository-owned protect-default ruleset at runtime.
	# No guessed rule ID or automatic activation from a visibility change.
	"minerva": Component("minerva", "wikidebates/MinervaNeue", "skins/MinervaNeue", None,
		{"php-lint (8.4)", "php-lint (8.1)", "javascript-unit", "farm-integration", "minerva-search-http"},
		{**PUBLIC_CHECKS, **REVIEWED_HTTP_CHECKS, "integrated": "farm-cross-extension-checks.yml",
			"interlanguage": "interlanguage-php-checks.yml", "php": "pageforms-integration-checks.yml"}),
	"replacetext": Component("replacetext", "wikidebates/wikidebates-replacetext-custom", "extensions/ReplaceText", 27866809,
		{"component-baseline"}, {**PUBLIC_CHECKS, **{}}),
	"thanks": Component("thanks", "wikidebates/wikidebates-thanks", "extensions/Thanks", 27866808,
		{"component-baseline"}, {**PUBLIC_CHECKS, **{}}),
	"contactpage": Component("contactpage", "wikidebates/wikidebates-contactpage", "extensions/ContactPage", 27866810,
		{"component-baseline"}, {**PUBLIC_CHECKS, **{}}),
	"hitcounters": Component("hitcounters", "wikidebates/wikidebates-hitcounters", "extensions/HitCounters", 27866812,
		{"component-baseline"}, {**PUBLIC_CHECKS, **{}}),
}


def component_modes(raw):
	modes = json.loads(raw or "{}")
	if not isinstance(modes, dict) or any(
		(slug not in COMPONENTS and slug != "veforall") or slug == "core" or mode not in ("pilot", "active")
		for slug, mode in modes.items()
	):
		raise ValueError("Invalid DEPLOYMENT_COMPONENTS: use known non-Core slugs and pilot/active")
	# Old repository variables may still mention the retired standalone editor.
	# Accept only its previously valid modes, then exclude it from coordination.
	if "veforall" in modes:
		print("Ignoring retired veforall component; remove it from DEPLOYMENT_COMPONENTS", file=sys.stderr)
		del modes["veforall"]
	return modes


def additional_repositories(raw):
	return ",".join(COMPONENTS[slug].repo.split("/", 1)[1] for slug in sorted(component_modes(raw)))


class Blocked(Exception):
	"""An expected condition that must not produce a successful gate."""


class Superseded(Blocked):
	"""A later merged Core tree has replaced this candidate."""


class ApiHalt(Exception):
	"""Stop the whole reconciliation on API throttling or access denial."""

	def __init__(self, repo, path, error):
		headers = error.headers or {}
		def integer(name):
			value = headers.get(name, "")
			return int(value) if re.fullmatch(r"[0-9]{1,12}", str(value)) else None

		remaining = integer("x-ratelimit-remaining")
		reset = integer("x-ratelimit-reset")
		retry = integer("retry-after")
		# Inspect a bounded body only to classify; never log arbitrary API content.
		try:
			body = error.read(4096).decode("utf-8", "replace").lower()
		except (AttributeError, OSError):
			body = ""
		limited = error.code == 429 or remaining == 0 or retry is not None or "rate limit" in body or "abuse" in body
		self.delay = 0
		if limited:
			self.delay = max(retry or 0, (max(0, reset - int(time.time())) + 1)
				if remaining == 0 and reset is not None else 0)
			if not self.delay:
				self.delay = 60
		super().__init__(f"{repo}: {path}: HTTP {error.code}; "
			f"{'rate limited' if limited else 'access forbidden'}; "
			f"remaining={remaining}, reset={reset}, retry_after={retry}; stop reconciliation")


class Api:
	def __init__(self, core_token, farm_token, additional=None, *, read_only=False):
		self.read_only = read_only
		self.tokens = {CORE: core_token, FARM: farm_token, **(additional or {})}
		self.immutable = {}
		self.requests = 0
		self.cache_hits = 0
		self.read_retries = 0
		self.write_requests = 0
		self.compare_requests = 0
		self.candidates_created = 0
		self.candidates_reused = 0

	def summary(self):
		return (f"API requests={self.requests}, immutable cache hits={self.cache_hits}, "
			f"read retries={self.read_retries}, writes={self.write_requests}, compares={self.compare_requests}, "
			f"candidates created={self.candidates_created}, reused={self.candidates_reused}")

	def note_candidate(self, created):
		if created:
			self.candidates_created += 1
		else:
			self.candidates_reused += 1

	def request(self, repo, path, method="GET", data=None, missing=False):
		if self.read_only and (method != "GET" or data is not None):
			raise RuntimeError("Read-only batch preview prohibits API mutations")
		# Git objects and comparisons of two full object IDs cannot change.
		# Never cache PRs, branch heads, statuses, checks, rules or missing objects.
		cacheable = method == "GET" and data is None and bool(re.fullmatch(
			r"/(?:git/(?:commits|trees)/" + SHA + r"|compare/" + SHA + r"\.\.\." + SHA + r"(?:\?per_page=1)?)", path))
		cache_key = (repo, path)
		if cacheable and cache_key in self.immutable:
			self.cache_hits += 1
			return self.immutable[cache_key]
		url = "https://api.github.com" + ("/graphql" if path == "/graphql" else "/repos/" + repo + path)
		req = urllib.request.Request(
			url, data=None if data is None else json.dumps(data).encode(), method=method,
			headers={"Authorization": "Bearer " + self.tokens[repo], "Accept": "application/vnd.github+json",
				"Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28",
				"User-Agent": "wikidebates-deployment-coordinator"},
		)
		def attempted():
			self.requests += 1
			self.write_requests += int(method != "GET")
			self.compare_requests += int(path.startswith("/compare/"))

		def retried():
			self.read_retries += 1

		try:
			value = scheduling.request_json(req, attempted, retried)
			if cacheable and value is not None:
				self.immutable[cache_key] = value
			return value
		except urllib.error.HTTPError as error:
			if missing and error.code == 404:
				return None
			if error.code in (403, 429):
				# Not a per-PR RuntimeError: stop rather than flood the API.
				raise ApiHalt(repo, path, error) from None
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


def candidate_branch(number, head, base, slug="core"):
	if slug not in COMPONENTS or not re.fullmatch(SHA, head) or not re.fullmatch(SHA, base) or number < 1:
		raise ValueError("Invalid candidate identity")
	return f"{RESERVED_PREFIX}{slug}-{number}-{head}-{base}"


def candidate_identity(pr, slug="core"):
	pattern = re.escape(RESERVED_PREFIX + slug + "-") + r"([1-9][0-9]*)-(" + SHA + r")-(" + SHA + r")"
	match = re.fullmatch(pattern, pr["head"]["ref"])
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
		and scheduling.RESERVATION_CONTEXT not in contexts
		and (gate is None or contexts.get(gate) == app_id)
		and all(contexts.get(name) == 15368 for name in original)
		and {"pull_request", "deletion", "non_fast_forward"} <= set(rules)
		and (not core or rules["pull_request"].get("allowed_merge_methods") == ["merge"])
	)


class Coordinator:
	def __init__(self, api, bot, mode, app_id, component=CORE_COMPONENT):
		self.component = component
		self.repo = component.repo
		self.pin_path = component.pin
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
		result = self.get(repo, f"/compare/{ancestor}...{descendant}?per_page=1", missing=True)
		return bool(result and result["status"] in ("ahead", "identical")
			and result["merge_base_commit"]["sha"] == ancestor)

	def pin(self, farm_sha):
		tree = self.commit(FARM, farm_sha)["tree"]["sha"]
		parts = self.pin_path.split("/")
		for index, part in enumerate(parts):
			entries = self.get(FARM, "/git/trees/" + tree)["tree"]
			entry = next((item for item in entries if item["path"] == part), None)
			if index == len(parts) - 1:
				if not entry or entry["mode"] != "160000" or entry["type"] != "commit":
					raise Blocked("Invalid gitlink: " + self.pin_path)
				return entry["sha"]
			if not entry or entry["type"] != "tree":
				raise Blocked("Missing gitlink directory: " + self.pin_path)
			tree = entry["sha"]
		raise Blocked("Empty gitlink path")

	def pr(self, repo, number):
		return self.get(repo, "/pulls/" + str(number))

	def open_prs(self, repo):
		return list(self.api.pages(repo, "/pulls?state=open&base=main"))

	def exact_pr_merge(self, repo, pr, base):
		head = pr["head"]["sha"]
		merge = pr.get("merge_commit_sha")
		if pr["state"] != "open" or pr["base"]["ref"] != "main" or pr["base"]["sha"] != base or not merge:
			raise Blocked("Waiting for the current PR merge reference")
		h = self.commit(repo, head, missing=True)
		if not h or (base not in parent_shas(h) and not self.ancestor(repo, base, head)):
			raise Blocked("Update the PR branch from main")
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

	def expected_candidate_tree(self, base, head):
		# Recompute the exact single-gitlink replacement from immutable Git
		# objects, not a possibly truncated REST compare file inventory.
		base_tree = self.commit(FARM, base)["tree"]["sha"]
		try:
			tree = scheduling.expected_gitlink_tree(
				lambda sha: self.get(FARM, "/git/trees/" + sha), base_tree, self.pin_path, head)
		except (ValueError, KeyError, TypeError) as error:
			raise Blocked("Cannot prove the exact candidate gitlink tree") from error
		if tree == base_tree:
			raise Blocked("Candidate does not change the registered gitlink")
		return tree

	def check_pinned_child(self, farm_head, head, base):
		commit = self.commit(FARM, farm_head)
		if parent_shas(commit) != [base] or commit["tree"]["sha"] != self.expected_candidate_tree(base, head):
			raise Blocked("Deployment commit is not the expected pinned child")

	def validate_candidate(self, pr, number, head, base):
		if (candidate_identity(pr, self.component.slug) != (number, head, base)
				or repo_name(pr["head"].get("repo")) != FARM
				or pr["user"]["login"] != self.bot or pr["base"]["ref"] != "main"):
			raise Blocked("Unexpected deployment PR identity")
		self.check_pinned_child(pr["head"]["sha"], head, base)

	def find_candidate(self, number, head, base):
		branch = candidate_branch(number, head, base, self.component.slug)
		filter_value = urllib.parse.quote("wikidebates:" + branch, safe="")
		existing = list(self.api.pages(FARM, "/pulls?state=all&base=main&head=" + filter_value))
		if not existing:
			return None
		if len(existing) != 1:
			raise Blocked("More than one PR for the candidate branch")
		pr = self.pr(FARM, existing[0]["number"])
		if pr["state"] != "open":
			raise Blocked("Matching deployment PR was closed; inspect it manually")
		self.validate_candidate(pr, number, head, base)
		return pr

	def candidate_ref(self, number, head, base):
		branch = candidate_branch(number, head, base, self.component.slug)
		refpath = "/git/ref/heads/" + urllib.parse.quote(branch, safe="/")
		ref = self.get(FARM, refpath, missing=True)
		if ref:
			self.check_pinned_child(ref["object"]["sha"], head, base)
		return branch, refpath, ref

	def ensure_candidate(self, number, head, base):
		pr = self.find_candidate(number, head, base)
		if pr is not None:
			self.api.note_candidate(created=False)
			return pr
		branch, refpath, ref = self.candidate_ref(number, head, base)
		if not ref:
			expected_tree = self.expected_candidate_tree(base, head)
			base_tree = self.commit(FARM, base)["tree"]["sha"]
			tree = self.write(FARM, "/git/trees", {"base_tree": base_tree, "tree": [
				{"path": self.pin_path, "mode": "160000", "type": "commit", "sha": head},
			]})
			if tree["sha"] != expected_tree:
				raise Blocked("GitHub created a different candidate tree")
			commit = self.write(FARM, "/git/commits", {
				"message": f"Prepare exact {self.component.slug} #{number} ({head})",
				"tree": tree["sha"], "parents": [base],
			})
			self.check_pinned_child(commit["sha"], head, base)
			self.write(FARM, "/git/refs", {"ref": "refs/heads/" + branch, "sha": commit["sha"]})
			ref = self.get(FARM, refpath)
		self.check_pinned_child(ref["object"]["sha"], head, base)
		if self.main(FARM) != base:
			raise Blocked("Farm main changed while preparing the PR")
		pr = self.write(FARM, "/pulls", {
			"title": f"Preflight deployment of {self.component.slug} #{number}",
			"head": branch, "base": "main", "draft": True,
			"body": f"Coordinated deployment of {self.repo}#{number}.\n\n"
				f"Source candidate: {head}\nFarm base: {base}\n\n"
				"Do not mark ready or merge manually. The coordinator verifies the exact tested tree.",
		})
		self.validate_candidate(pr, number, head, base)
		self.api.note_candidate(created=True)
		return pr

	def farm_tests(self, pr, merge, checks_required=None, *, ordinary=False):
		head = pr["head"]["sha"]
		allowed = {head, merge}
		expected_head_repo = repo_name(pr["head"].get("repo")) if ordinary else FARM
		if not expected_head_repo:
			raise Blocked("Missing workflow head repository identity")
		all_checks = {}
		for sha in allowed:
			for check in self.api.pages(FARM, f"/commits/{sha}/check-runs?filter=latest", "check_runs"):
				all_checks[check["id"]] = check
		now = datetime.now(timezone.utc)
		runs = {}
		for name, workflow in (self.component.checks if checks_required is None else checks_required).items():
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
			if match[1] not in runs:
				runs[match[1]] = self.get(FARM, "/actions/runs/" + match[1])
			run = runs[match[1]]
			if (run["event"] != "pull_request" or run["head_sha"] not in allowed
					or run["head_branch"] != pr["head"]["ref"]
					or repo_name(run.get("head_repository")) != expected_head_repo
					or (ordinary and repo_name(run.get("repository")) != FARM)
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
		if pr["state"] == "open" and pr["user"]["login"] == self.bot and candidate_identity(pr, self.component.slug):
			self.write(FARM, "/pulls/" + str(pr["number"]), {"state": "closed"}, "PATCH")

	def merged_core(self, core_pr, head, core_main):
		merge = core_pr.get("merge_commit_sha")
		if not core_pr.get("merged") or not merge or not self.ancestor(self.repo, merge, core_main):
			raise Blocked("Core merge not on main")
		h = self.commit(self.repo, head)
		m = self.commit(self.repo, merge)
		if not merged_tree_matches(h, m, head) or not self.ancestor(self.repo, head, core_main):
			raise Blocked("Core merge did not preserve the exact tested tree")
		if self.commit(self.repo, core_main)["tree"]["sha"] != h["tree"]["sha"]:
			raise Superseded("A newer Core tree supersedes this deployment")

	def selected(self, pr):
		return self.mode == "active" or PILOT_LABEL in {label["name"] for label in pr.get("labels", [])}

	def source_allowed(self, pr):
		return (pr["base"]["ref"] == "main" and repo_name(pr["head"].get("repo")) == self.repo
			and self.selected(pr) and not pr.get("draft") and
			(pr["state"] == "open" or pr.get("merged")))

	def queue_reservation(self, pr):
		return scheduling.reservation_timestamp(pr,
			self.api.pages(FARM, f"/commits/{pr['head']['sha']}/statuses"), self.bot)

	def renew_queue(self, entry, farm_base):
		# An expired candidate has already passed the exact Farm checks during
		# eligibility. A scheduling marker is not a gate or a CI attestation.
		snapshot = entry.current
		if snapshot is None or entry.reserved_since is None:
			raise RuntimeError("No candidate reservation to renew")
		source = self.pr(self.repo, entry.source["number"])
		pr = self.pr(FARM, snapshot["number"])
		if (self.main(FARM) != farm_base or not self.source_allowed(source)
				or source["number"] != entry.source["number"]
				or source["head"]["sha"] != entry.source["head"]["sha"]
				or pr["number"] != snapshot["number"] or pr["state"] != "open"
				or pr["head"]["sha"] != snapshot["head"]["sha"]):
			raise RuntimeError("Source or candidate changed before reservation renewal")
		try:
			self.validate_candidate(pr, source["number"], source["head"]["sha"], farm_base)
		except Blocked as error:
			raise RuntimeError("Candidate identity changed before reservation renewal") from error
		observed = self.queue_reservation(pr) or scheduling.timestamp(pr["created_at"])
		if observed != entry.reserved_since or datetime.now(timezone.utc) < observed + scheduling.RESERVATION:
			raise RuntimeError("Reservation changed or has not expired")
		# Unlike a gate update, this deliberately appends a new timestamp only
		# after a complete turn has expired. Never replay a lost response.
		result = self.write(FARM, "/statuses/" + pr["head"]["sha"], scheduling.reservation_status(pr))
		try:
			mark = scheduling.reservation_timestamp(pr, [result], self.bot)
			if mark is None or mark < observed + scheduling.RESERVATION:
				raise ValueError("Invalid renewed reservation")
		except (ValueError, KeyError, TypeError, AttributeError):
			raise scheduling.AmbiguousWrite("Unverified reservation response; reconcile before another write") from None

	def queue_eligible(self, entry, farm_base, expired):
		# Planning never grants a gate. Admission repeats the original live
		# verification, and the final merge checks remain unchanged.
		source = self.pr(self.repo, entry.source["number"])
		head = entry.source["head"]["sha"]
		if not self.source_allowed(source) or source["head"]["sha"] != head:
			raise Blocked("Source changed during queue selection")
		core_main = self.main(self.repo)
		if source["state"] == "open":
			self.exact_pr_merge(self.repo, source, core_main)
		else:
			self.merged_core(source, head, core_main)
		pin = self.pin(farm_base)
		if pin == head:
			return
		if not self.ancestor(self.repo, pin, head):
			raise Blocked("Candidate would discard the currently pinned Core history")
		if entry.current is None:
			# A deliberately closed deterministic PR or malformed orphan ref
			# must not monopolize the queue before any candidate is created.
			if self.find_candidate(source["number"], head, farm_base) is not None:
				raise Blocked("Candidate inventory changed during queue selection")
			self.candidate_ref(source["number"], head, farm_base)
		else:
			pr = self.pr(FARM, entry.current["number"])
			if pr["state"] != "open" or pr["head"]["sha"] != entry.current["head"]["sha"]:
				raise Blocked("Farm candidate changed during queue selection")
			self.validate_candidate(pr, source["number"], head, farm_base)
			if expired:
				self.farm_tests(pr, self.exact_pr_merge(FARM, pr, farm_base))

	def defer_queue(self, entry, farm_base, reason):
		# Do not close deferred candidates: their immutable creation date is
		# the waiting ticket. Withdraw competing known gates before admission.
		source = self.pr(self.repo, entry.source["number"])
		if (source["state"] == "open" and source["base"]["ref"] == "main"
				and repo_name(source["head"].get("repo")) == self.repo):
			self.gate(self.repo, source, CORE_GATE, "pending", reason)
		for snapshot in entry.candidates:
			identity = candidate_identity(snapshot, self.component.slug)
			if identity is None or identity[2] != farm_base:
				continue
			pr = self.pr(FARM, snapshot["number"])
			if pr["state"] != "open":
				continue
			if (pr["user"]["login"] != self.bot or repo_name(pr["head"].get("repo")) != FARM
					or candidate_identity(pr, self.component.slug) != identity
					or pr["head"]["sha"] != snapshot["head"]["sha"]):
				raise RuntimeError("Competing candidate identity changed")
			self.gate(FARM, pr, FARM_GATE, "pending", reason)

	def invalidate_release(self, number, candidates):
		live = self.pr(self.repo, number)
		if live["state"] == "open" and repo_name(live["head"].get("repo")) == self.repo:
			self.gate(self.repo, live, CORE_GATE, "pending", "Coordinator verification failed")
		for candidate in candidates:
			candidate = self.pr(FARM, candidate["number"])
			if candidate["state"] == "open":
				self.gate(FARM, candidate, FARM_GATE, "pending", "Coordinator verification failed")

	def reconcile_core(self, number, old_prs, *, expected_head=None, expected_farm_base=None):
		try:
			self.reconcile_release(number, old_prs, expected_head, expected_farm_base)
		except (RuntimeError, KeyError, urllib.error.URLError, TimeoutError) as error:
			if expected_head is not None:
				# Preserve the previous best-effort invalidation for the queued
				# owner; ambiguous mutation/permission halts are not caught.
				try:
					self.invalidate_release(number, old_prs)
				except (RuntimeError, KeyError, urllib.error.URLError, TimeoutError) as invalidation_error:
					raise RuntimeError(f"{error}; could not invalidate: {invalidation_error}") from None
			raise

	def reconcile_release(self, number, old_prs, expected_head, expected_farm_base):
		core_pr = self.pr(self.repo, number)
		head = core_pr["head"]["sha"]
		if not self.source_allowed(core_pr):
			for pr in old_prs:
				self.close(pr)
			return
		core_main = self.main(self.repo)
		farm_base = self.main(FARM)
		if expected_head is not None and (head != expected_head or farm_base != expected_farm_base):
			self.invalidate_release(number, old_prs)
			return
		core_merge = None
		try:
			if core_pr["state"] == "open":
				core_merge = self.exact_pr_merge(self.repo, core_pr, core_main)
			else:
				self.merged_core(core_pr, head, core_main)
			pin = self.pin(farm_base)
			if pin == head:
				for pr in old_prs:
					self.close(pr)
				if core_pr["state"] == "open":
					self.gate(self.repo, core_pr, CORE_GATE, "success", "Exact Core pin already deployed", merge=core_merge)
				return
			if not self.ancestor(self.repo, pin, head):
				raise Blocked("Candidate would discard the currently pinned Core history")
			farm_pr = self.ensure_candidate(number, head, farm_base)
		except Superseded as error:
			for pr in old_prs:
				self.close(pr)
			print(f"{self.component.slug} #{number}: {error}")
			return
		except Blocked as error:
			if core_pr["state"] == "open":
				self.gate(self.repo, core_pr, CORE_GATE, "pending", str(error))
			else:
				print(f"{self.component.slug} #{number}: {error}")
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
			live_core = self.pr(self.repo, number)
			live_farm = self.pr(FARM, farm_pr["number"])
			if (self.main(FARM) != farm_base or self.main(self.repo) != core_main
					or live_core["head"]["sha"] != head or live_core["state"] != core_pr["state"]
					or live_farm["head"]["sha"] != farm_pr["head"]["sha"]
					or live_farm["state"] != "open" or live_farm.get("merge_commit_sha") != farm_merge
					or not self.selected(live_core) or live_core.get("draft")):
				raise Blocked("PR or main changed during verification")
			if core_pr["state"] == "open":
				if live_core.get("merge_commit_sha") != core_merge:
					raise Blocked("Core merge reference changed")
				self.gate(FARM, farm_pr, FARM_GATE, "pending", "Waiting for Core merge", core_pr["html_url"], farm_merge)
				self.gate(self.repo, core_pr, CORE_GATE, "success",
					f"Exact Farm candidate passed all {len(self.component.checks)} checks", target, core_merge)
				print(f"{self.component.slug} #{number}: preflight passed in Farm #{farm_pr['number']}")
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
			if self.main(FARM) != farm_base or self.main(self.repo) != core_main:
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
				self.gate(self.repo, core_pr, CORE_GATE, "pending", str(error), target)
			print(f"{self.component.slug} #{number}: {error}")

	def verify_patch_release(self, pr, base, merge):
		identity = patch_release_identity(pr["head"]["ref"])
		if (not identity or pr["user"]["login"] != self.bot or pr.get("draft")
				or repo_name(pr["head"].get("repo")) != FARM or identity[1] != base):
			raise Blocked("Invalid automatic MediaWiki patch release identity")
		head = self.commit(FARM, pr["head"]["sha"])
		if parent_shas(head) != [base] or head["tree"]["sha"] != identity[2]:
			raise Blocked("Automatic MediaWiki candidate changed")
		self.farm_tests(pr, merge, PATCH_RELEASE_CHECKS)

	def ordinary_queue_allowed(self, pr, farm_base):
		return (pr["state"] == "open" and not pr.get("draft") and pr["base"]["ref"] == "main"
			and pr["base"]["sha"] == farm_base and bool(repo_name(pr["head"].get("repo")))
			and not pr["head"]["ref"].startswith(RESERVED_PREFIX))

	def same_ordinary_snapshot(self, snapshot, live):
		return (live["number"] == snapshot["number"] and live["head"]["sha"] == snapshot["head"]["sha"]
			and live["head"]["ref"] == snapshot["head"]["ref"]
			and repo_name(live["head"].get("repo")) == repo_name(snapshot["head"].get("repo"))
			and live["base"]["ref"] == snapshot["base"]["ref"] and live["base"]["sha"] == snapshot["base"]["sha"]
			and live.get("merge_commit_sha") == snapshot.get("merge_commit_sha"))

	def ordinary_live(self, snapshot, farm_base):
		pr = self.pr(FARM, snapshot["number"])
		if (not self.ordinary_queue_allowed(pr, farm_base) or not self.same_ordinary_snapshot(snapshot, pr)
				or self.main(FARM) != farm_base):
			raise Blocked("Ordinary Farm PR or main changed during queue selection")
		return pr

	def ordinary_tree(self, pr, base, peers):
		# Retain the original exact merge and registered gitlink checks.
		merge = self.exact_pr_merge(FARM, pr, base)
		if pr["head"]["ref"].startswith(RESERVED_PREFIX):
			raise Blocked("Reserved deployment branch is not an ordinary Farm PR")
		for coordinator in (self, *peers):
			pin = coordinator.pin(merge)
			if pin != coordinator.pin(base) and not coordinator.ancestor(
					coordinator.repo, pin, coordinator.main(coordinator.repo)):
				raise Blocked("Gitlink not reachable from main: " + coordinator.pin_path)
		return merge

	def ordinary_queue_eligible(self, entry, farm_base, peers, expired):
		pr = self.ordinary_live(entry.source, farm_base)
		merge = self.ordinary_tree(pr, farm_base, peers)
		if pr["head"]["ref"].startswith(PATCH_RELEASE_PREFIX):
			self.verify_patch_release(pr, farm_base, merge)
		elif expired:
			# A first bounded turn can protect an ongoing CI campaign. A new
			# turn after expiry is available only with fresh exact baseline CI.
			self.farm_tests(pr, merge, {"farm-baseline": "main-required-baseline.yml"}, ordinary=True)
		return pr

	def reserve_ordinary(self, entry, farm_base, peers):
		try:
			pr = self.ordinary_queue_eligible(entry, farm_base, peers, entry.reserved_since is not None)
		except Blocked as error:
			raise RuntimeError("Ordinary Farm candidate changed before reservation") from error
		observed = self.queue_reservation(pr)
		if observed != entry.reserved_since:
			raise RuntimeError("Ordinary reservation changed")
		now = datetime.now(timezone.utc)
		minimum = scheduling.timestamp(pr["created_at"]) if observed is None else observed + scheduling.RESERVATION
		if now < minimum or self.main(FARM) != farm_base:
			raise RuntimeError("Ordinary reservation has not expired or Farm main changed")
		result = self.write(FARM, "/statuses/" + pr["head"]["sha"], scheduling.reservation_status(pr))
		try:
			mark = scheduling.reservation_timestamp(pr, [result], self.bot)
			if mark is None or mark < minimum or mark > datetime.now(timezone.utc):
				raise ValueError("Invalid ordinary reservation receipt")
		except (ValueError, KeyError, TypeError, AttributeError):
			raise scheduling.AmbiguousWrite("Unverified ordinary reservation; reconcile before another write") from None

	def defer_ordinary(self, snapshot, farm_base, reason):
		# Stale base refs cannot merge under the existing strict rules. A
		# current draft can become ready: hold its old grants too.
		if snapshot["base"]["ref"] != "main" or snapshot["base"]["sha"] != farm_base:
			return
		pr = self.pr(FARM, snapshot["number"])
		if pr["state"] != "open":
			return
		if not self.same_ordinary_snapshot(snapshot, pr):
			raise RuntimeError("Competing ordinary PR changed before withdrawal")
		print(f"Farm #{pr['number']} deferred: {reason}")
		self.gate(FARM, pr, FARM_GATE, "pending", "Waiting for the shared delivery slot")

	def reconcile_ordinary_slot(self, entry, farm_base, peers):
		try:
			pr = self.ordinary_live(entry.source, farm_base)
		except Blocked as error:
			raise RuntimeError("Ordinary Farm candidate changed before admission") from error
		self.ordinary_farm(pr, peers, queued_base=farm_base)

	def ordinary_farm(self, pr, peers=(), *, queued_base=None):
		# The gate is branch-wide. Ordinary PRs retain their original merge
		# policy; only the automatic MediaWiki patch-release path may merge.
		try:
			base = self.main(FARM)
			if queued_base is not None and (base != queued_base or not self.ordinary_queue_allowed(pr, base)):
				raise Blocked("Ordinary Farm PR or main changed after queue selection")
			merge = self.ordinary_tree(pr, base, peers)
			patch_release = pr["head"]["ref"].startswith(PATCH_RELEASE_PREFIX)
			if patch_release:
				self.verify_patch_release(pr, base, merge)
			elif queued_base is not None:
				self.farm_tests(pr, merge, {"farm-baseline": "main-required-baseline.yml"}, ordinary=True)
			live = self.pr(FARM, pr["number"])
			if (self.main(FARM) != base or live["state"] != "open" or live["head"]["sha"] != pr["head"]["sha"]
					or live.get("merge_commit_sha") != merge or (patch_release and live.get("draft"))
					or (queued_base is not None and (not self.ordinary_queue_allowed(live, base)
						or not self.same_ordinary_snapshot(pr, live)))):
				raise Blocked("Farm PR or main changed")
			self.gate(FARM, pr, FARM_GATE, "success",
				"Exact automatic MediaWiki release passed all checks" if patch_release else "Ordinary Farm PR: coordinated pins are safe",
				merge=merge)
			if patch_release and self.mode == "active":
				if self.main(FARM) != base:
					raise Blocked("Farm main changed before patch release merge")
				result = self.write(FARM, f"/pulls/{pr['number']}/merge", {
					"sha": pr["head"]["sha"], "merge_method": "merge",
				}, "PUT")
				if not result.get("merged"):
					raise RuntimeError("GitHub did not merge automatic MediaWiki patch release")
				print(f"Merged MediaWiki patch release Farm #{pr['number']}: {result['sha']}")
		except Blocked as error:
			self.gate(FARM, pr, FARM_GATE, "pending", str(error))

	def verify_rules(self, require_gate=True):
		ruleset_id = self.component.ruleset
		if ruleset_id is None:
			# Only the fixed public Minerva repository may use dynamic discovery.
			# Refuse inherited, ambiguous, inactive or truncated inventories.
			if self.component.slug != "minerva" or self.repo != "wikidebates/MinervaNeue":
				raise RuntimeError("Unknown dynamic protection target")
			metadata = self.get(self.repo, "")
			if (metadata.get("id") != 1320325664 or metadata.get("full_name") != self.repo
					or metadata.get("private") is not False or metadata.get("default_branch") != "main"):
				raise RuntimeError("Minerva public repository identity not verified")
			inventory = self.get(self.repo, "/rulesets?includes_parents=false&per_page=100&page=1")
			if not isinstance(inventory, list) or len(inventory) >= 100:
				raise RuntimeError("Minerva ruleset inventory incomplete")
			def owned(row):
				return (isinstance(row, dict) and row.get("name") == "protect-default"
					and row.get("target") == "branch" and row.get("source_type") == "Repository"
					and row.get("source") == self.repo)
			matches = [row for row in inventory if owned(row)]
			if (len(matches) != 1 or matches[0].get("enforcement") != "active"
					or type(matches[0].get("id")) is not int or matches[0]["id"] <= 0):
				raise RuntimeError("Minerva active repository protection not verified")
			ruleset_id = matches[0]["id"]
			rules = self.get(self.repo, "/rulesets/" + str(ruleset_id))
			if not owned(rules) or rules.get("id") != ruleset_id or rules.get("bypass_actors") != []:
				raise RuntimeError("Minerva ruleset identity or bypass policy differs")
		else:
			rules = self.get(self.repo, "/rulesets/" + str(ruleset_id))
		if not valid_rules(rules, CORE_GATE if require_gate else None, self.app_id, self.component.required, True):
			raise RuntimeError("Strict component protections not verified: " + self.repo)

	def reconcile_component(self, managed):
		numbers = set(managed)
		for pr in self.open_prs(self.repo):
			if self.selected(pr) and not pr.get("draft") and repo_name(pr["head"].get("repo")) == self.repo:
				numbers.add(pr["number"])
		errors = []
		for number in sorted(numbers):
			try:
				self.reconcile_core(number, managed.get(number, []))
			except (RuntimeError, KeyError, urllib.error.URLError, TimeoutError) as error:
				errors.append(f"{self.repo} #{number}: {error}")
				# Best-effort invalidation: never turn an API error into a green gate.
				try:
					self.invalidate_release(number, managed.get(number, []))
				except (RuntimeError, KeyError, urllib.error.URLError, TimeoutError) as invalidation_error:
					errors.append(f"Could not invalidate {self.repo} #{number}: {invalidation_error}")
		return errors

	def reconcile_ordinary(self, ordinary, peers):
		# The active Farm rules require up-to-date branches. The list response
		# already supplies the base SHA. Do not spend API quota repeatedly
		# evaluating drafts or stale branches that cannot currently merge.
		# A fresh list on the next event/scheduled pass admits updated branches.
		base = self.main(FARM)
		skipped = 0
		errors = []
		for pr in ordinary:
			if pr.get("draft") or pr["base"]["sha"] != base:
				skipped += 1
				continue
			try:
				self.ordinary_farm(self.pr(FARM, pr["number"]), peers)
			except (RuntimeError, KeyError, urllib.error.URLError, TimeoutError) as error:
				errors.append(f"Farm #{pr['number']}: {error}")
		print(f"Ordinary Farm PRs: considered={len(ordinary) - skipped}, draft/stale={skipped}")
		return errors

	def preview_batch_plan(self, entries, owner, now, eligible, base, peers):
		"""Observe the real queue winner and a possible batch without mutations."""
		if self.api.read_only is not True or self.main(FARM) != base:
			raise RuntimeError("Batch preview requires read-only API and current Farm base")
		def prospective(entry, expired):
			return (entry.coordinator.pin(base) != entry.source["head"]["sha"]
				and eligible(entry, expired))
		if (owner is None or batching.new_member(owner) is None
				or owner.coordinator.pin(base) == owner.source["head"]["sha"]):
			selected = ()
		else:
			selected = batching.select_new_batch(entries, owner, now, prospective)
		plan = None
		if selected:
			active = {c.component.slug for c in (self, *peers) if c.mode == "active"}
			members = tuple(batching.new_member(e) for e in selected)
			plan = batching.build_plan(base, self.commit(FARM, base)["tree"]["sha"], members,
				COMPONENTS, active, lambda sha: self.get(FARM, "/git/trees/" + sha))
		if self.main(FARM) != base:
			raise RuntimeError("Farm base changed during batch preview")
		if plan is None:
			print("Batch preview: no compatible new batch at this observation")
		else:
			print("Batch preview: " + plan.canonical_manifest())
			print("Batch preview identity: " + plan.digest())
		return plan

	def run(self, peers=(), *, preview_batch=False):
		if preview_batch and (self.mode != "active" or self.api.read_only is not True):
			raise RuntimeError("Batch preview requires active mode and read-only API")
		if self.mode == "active":
			self.verify_rules()
			rules = self.get(FARM, "/rulesets/27838844")
			if not valid_rules(rules, FARM_GATE, self.app_id, {"farm-baseline"}):
				raise RuntimeError("Active mode requires strict, App-bound protections: " + FARM)
		coordinators = (self, *peers)
		managed = {c.component.slug: {} for c in coordinators}
		ordinary = []
		for pr in self.open_prs(FARM):
			if preview_batch and pr["head"]["ref"].startswith(batching.BRANCH_PREFIX):
				raise RuntimeError("Existing batch candidate requires explicit recovery review")
			owner = None
			if pr["user"]["login"] == self.bot:
				for c in coordinators:
					identity = candidate_identity(pr, c.component.slug)
					if identity:
						managed[c.component.slug].setdefault(identity[0], []).append(pr)
						owner = c
						break
			if owner is None:
				ordinary.append(pr)
		if self.mode == "active":
			try:
				for c in peers:
					if c.mode == "active":
						c.verify_rules()
					elif c.component.slug == "minerva":
						c.verify_rules(require_gate=False)
				base = self.main(FARM)
				options = {"ordinary": ordinary, "farm_coordinator": self, "peers": peers}
				if preview_batch:
					options["preview"] = lambda entries, owner, now, eligible: self.preview_batch_plan(
						entries, owner, now, eligible, base, peers)
				scheduling.reconcile_active(coordinators, managed, base, candidate_identity,
					datetime.now(timezone.utc), Blocked, Superseded, **options)
			except (RuntimeError, KeyError, ValueError, urllib.error.URLError, TimeoutError) as error:
				print(f"Shared delivery queue: {error}", file=sys.stderr)
				return 1
			return 0
		# Standalone pilot mode preserves its previous non-merging behavior.
		errors = []
		for c in coordinators:
			try:
				if c.component.slug == "minerva":
					c.verify_rules(require_gate=False)
				errors.extend(c.reconcile_component(managed[c.component.slug]))
			except (RuntimeError, KeyError, urllib.error.URLError, TimeoutError) as error:
				errors.append(f"{c.repo}: {error}")
		for error in errors:
			print(error, file=sys.stderr)
		return 1 if errors else 0


def main(*, preview_batch=False):
	mode = os.environ.get("DEPLOYMENT_MODE", "")
	if preview_batch and mode != "active":
		raise RuntimeError("Batch preview requires active mode")
	if mode not in ("pilot", "active"):
		print("Coordinator disabled")
		return 0
	modes = component_modes(os.environ.get("DEPLOYMENT_COMPONENTS"))
	if modes and mode != "active":
		raise RuntimeError("Additional components require the existing active Core coordinator")
	token = os.environ.get("COMPONENT_TOKEN")
	if modes and not token:
		raise RuntimeError("Additional component installation token missing")
	api = Api(os.environ["CORE_TOKEN"], os.environ["FARM_TOKEN"],
		{COMPONENTS[slug].repo: token for slug in modes}, read_only=preview_batch)
	bot = os.environ["APP_SLUG"] + "[bot]"
	app_id = int(os.environ.get("DEPLOYMENT_APP_ID") or "0")
	peers = tuple(Coordinator(api, bot, modes[slug], app_id, COMPONENTS[slug]) for slug in sorted(modes))
	try:
		return Coordinator(api, bot, mode, app_id).run(peers, preview_batch=preview_batch)
	except scheduling.AmbiguousWrite as error:
		print(str(error), file=sys.stderr, flush=True)
		return 1
	except ApiHalt as error:
		print(str(error), file=sys.stderr, flush=True)
		if error.delay:
			# Keep the serialized workflow slot during a short cooldown so
			# queued events do not immediately retry. Never retry in this run.
			delay = min(error.delay, 600)
			print(f"API cooldown: {delay}s; retry no earlier than {error.delay}s",
				file=sys.stderr, flush=True)
			time.sleep(delay)
		return 1
	finally:
		print(api.summary(), flush=True)


if __name__ == "__main__":
	if sys.argv[1:] == ["--additional-repositories"]:
		print(additional_repositories(os.environ.get("DEPLOYMENT_COMPONENTS")))
	elif sys.argv[1:] == ["--preview-batch"]:
		sys.exit(main(preview_batch=True))
	elif not sys.argv[1:]:
		sys.exit(main())
	else:
		sys.exit("Unsupported coordinator option")
