"""Pure batch planning. No GitHub writes, validation grants or merges."""
import hashlib
import json
import re
from dataclasses import dataclass

import deploymentScheduling as scheduling

MAX_MEMBERS = 3
MAX_MANIFEST_BYTES = 8192
BRANCH_PREFIX = "deploy-coordinated/batch-v1-"


@dataclass(frozen=True)
class BatchMember:
	slug: str
	repo: str
	number: int
	head: str
	pin: str


@dataclass(frozen=True)
class BatchPlan:
	farm_base: str
	tree: str
	members: tuple
	checks: tuple

	def manifest(self):
		return {
			"version": 1,
			"farm_base": self.farm_base,
			"tree": self.tree,
			"members": [{"slug": m.slug, "repo": m.repo, "number": m.number,
				"head": m.head, "pin": m.pin} for m in self.members],
			"checks": dict(self.checks),
		}

	def canonical_manifest(self):
		return json.dumps(self.manifest(), sort_keys=True, separators=(",", ":"), ensure_ascii=True)

	def digest(self):
		return hashlib.sha256(self.canonical_manifest().encode("ascii")).hexdigest()

	def branch(self):
		return BRANCH_PREFIX + self.farm_base + "-" + self.digest()


def new_member(entry):
	"""Snapshot a new active managed candidate, never an existing exact candidate.

	This is only a structural filter; the coordinator must independently
	verify source selection, policy, ancestry, live identity and CI.
	"""
	if (entry.ordinary or entry.current is not None or entry.reserved_since is not None
			or entry.expires_at is not None or entry.coordinator.mode != "active"):
		return None
	component = entry.coordinator.component
	source = entry.source
	if (source.get("draft") is not False or source.get("base", {}).get("ref") != "main"
			or not (source.get("state") == "open" or
				(source.get("state") == "closed" and source.get("merged") is True))):
		return None
	head = source.get("head") or {}
	if (head.get("repo") or {}).get("full_name") != component.repo:
		return None
	number, sha = source.get("number"), head.get("sha")
	if type(number) is not int or number < 1 or type(sha) is not str or not scheduling.SHA.fullmatch(sha):
		raise ValueError("Invalid batch source identity")
	return BatchMember(component.slug, component.repo, number, sha, component.pin)


def select_new_batch(entries, owner, now, eligible):
	"""Extend the existing queue winner, without leapfrogging the next entry.

	Only contiguous, new active managed entries on distinct repos/gitlinks
	may join. Keep ordinary PRs, pilots, existing candidates, and failed
	eligibility checks as queue barriers. The owner was selected by the
	ordinary queue algorithm; unexpected verifier errors propagate.
	Return an empty tuple to preserve the original single-owner path.
	"""
	ordered = sorted(entries, key=lambda e: e.order(now))
	keys = [e.key() for e in ordered]
	if len(keys) != len(set(keys)):
		raise ValueError("Duplicate queue entry")
	if owner is None:
		return ()
	positions = [i for i, entry in enumerate(ordered) if entry is owner]
	if len(positions) != 1:
		raise ValueError("Batch owner is not in the queue snapshot")
	first = new_member(owner)
	if first is None:
		return ()
	selected, members = [owner], [first]
	for entry in ordered[positions[0] + 1:]:
		member = new_member(entry)
		if member is None or any(member.slug == m.slug or member.repo == m.repo
				or member.pin == m.pin for m in members):
			break
		if not eligible(entry, False):
			break
		selected.append(entry)
		members.append(member)
		if len(selected) == MAX_MEMBERS:
			break
	return tuple(selected) if len(selected) >= 2 else ()


def build_plan(farm_base, base_tree, members, registry, active, get_tree):
	"""Bind trusted component identities, union of checks and exact Git tree.

	The caller supplies the protected coordinator registry and live active
	component set, not event/PR-provided registry or permissions. This
	manifest describes inputs only: it is not evidence that checks passed.
	"""
	if (type(farm_base) is not str or not scheduling.SHA.fullmatch(farm_base)
			or type(base_tree) is not str or not scheduling.SHA.fullmatch(base_tree)
			or type(members) not in (tuple, list) or not 2 <= len(members) <= MAX_MEMBERS):
		raise ValueError("Invalid batch identity")
	slugs, repos, pins, checks = set(), set(), set(), {}
	for m in members:
		if (type(m) is not BatchMember or type(m.slug) is not str or not re.fullmatch(r"[a-z0-9]+", m.slug)
				or type(m.repo) is not str or type(m.pin) is not str
				or type(m.number) is not int or m.number < 1 or type(m.head) is not str
				or not scheduling.SHA.fullmatch(m.head)):
			raise ValueError("Invalid batch member")
		component = registry.get(m.slug)
		if (component is None or m.slug not in active or component.slug != m.slug
				or component.repo != m.repo or component.pin != m.pin):
			raise ValueError("Unregistered or inactive batch member")
		if m.slug in slugs or m.repo in repos or m.pin in pins:
			raise ValueError("Duplicate batch component, repository or pin")
		slugs.add(m.slug)
		repos.add(m.repo)
		pins.add(m.pin)
		if type(component.checks) is not dict or not component.checks:
			raise ValueError("Missing batch check inventory")
		for name, workflow in component.checks.items():
			if (type(name) is not str or not name.strip() or type(workflow) is not str
					or not re.fullmatch(r"[A-Za-z0-9_.-]+\.ya?ml", workflow)):
				raise ValueError("Invalid batch check inventory")
			if name in checks and checks[name] != workflow:
				raise ValueError("Conflicting batch check provenance")
			checks[name] = workflow
	ordered = tuple(sorted(members, key=lambda m: m.slug))
	cache = {}

	def read(sha):
		if sha not in cache:
			cache[sha] = get_tree(sha)
		return cache[sha]

	for m in ordered:
		if scheduling.expected_gitlink_tree(read, base_tree, m.pin, m.head) == base_tree:
			raise ValueError("Batch member is already pinned")
	tree = scheduling.expected_gitlinks_tree(read, base_tree, [(m.pin, m.head) for m in ordered])
	return BatchPlan(farm_base, tree, ordered, tuple(sorted(checks.items())))



def restore_plan(raw, branch, farm_base, base_tree, registry, active, get_tree):
	"""Reconstruct a manifest from durable metadata, not from its assertions.

	The caller still verifies the bot-owned PR, repository, branch ref,
	candidate parents, live source state and exact CI independently.
	A changed policy, base, member or check inventory invalidates restoration.
	Never treat the digest as authorization or evidence of successful CI.
	"""
	if (type(raw) is not str or not raw.isascii() or not 1 <= len(raw) <= MAX_MANIFEST_BYTES
			or type(branch) is not str or type(farm_base) is not str
			or not scheduling.SHA.fullmatch(farm_base)):
		raise ValueError("Invalid batch manifest envelope")
	expected_branch = BRANCH_PREFIX + farm_base + "-" + hashlib.sha256(raw.encode("ascii")).hexdigest()
	if branch != expected_branch:
		raise ValueError("Batch manifest does not match branch")
	try:
		data = json.loads(raw)
		if (type(data) is not dict or set(data) != {"version", "farm_base", "tree", "members", "checks"}
				or type(data["version"]) is not int or data["version"] != 1 or data["farm_base"] != farm_base
				or type(data["members"]) is not list or not 2 <= len(data["members"]) <= MAX_MEMBERS):
			raise ValueError("Invalid batch manifest schema")
		members = tuple(BatchMember(**member) for member in data["members"])
	except (TypeError, ValueError, RecursionError) as error:
		raise ValueError("Invalid batch manifest schema") from error
	plan = build_plan(farm_base, base_tree, members, registry, active, get_tree)
	if raw != plan.canonical_manifest():
		raise ValueError("Noncanonical or stale batch manifest")
	return plan
