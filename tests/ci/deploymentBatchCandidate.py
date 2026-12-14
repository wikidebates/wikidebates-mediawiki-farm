"""Draft-only batch storage adapter. No CI grants or merge operations."""
import re
import urllib.parse

import deploymentBatching as batching
import deploymentScheduling as scheduling

FARM = "wikidebates/wikidebates-mediawiki-farm"
MESSAGE_PREFIX = "Wikidebates combined candidate v1\n\n"


class BatchCandidateStore:
	"""Use the existing coordinator API, including its non-replayed mutations.

	The trusted caller must hold the shared slot and supply a fresh policy
	and source verifier. This adapter does not authorize or renew a slot.
	The manifest is stored in the immutable candidate commit, not the PR body.
	"""

	def __init__(self, coordinator, registry, active, authorize_preparation):
		self.coordinator = coordinator
		self.registry = registry
		self.active = active
		self.authorize_preparation = authorize_preparation

	def base_tree(self, base):
		commit = self.coordinator.commit(FARM, base)
		if commit.get("sha") != base:
			raise ValueError("Unverified Farm base commit")
		return commit["tree"]["sha"]

	def restore(self, raw, branch, base):
		return batching.restore_plan(raw, branch, base, self.base_tree(base),
			self.registry, self.active, lambda sha: self.coordinator.get(FARM, "/git/trees/" + sha))

	def require_live_preparation(self, plan):
		if (self.coordinator.main(FARM) != plan.farm_base
				or self.authorize_preparation(plan) is not True
				or self.coordinator.main(FARM) != plan.farm_base):
			raise ValueError("Batch slot, policy, source or Farm base changed")

	def read_child(self, sha, branch, base):
		if type(sha) is not str or not scheduling.SHA.fullmatch(sha):
			raise ValueError("Invalid candidate commit SHA")
		commit = self.coordinator.commit(FARM, sha)
		message = commit.get("message")
		if (commit.get("sha") != sha or [p["sha"] for p in commit["parents"]] != [base]
				or type(message) is not str or not message.startswith(MESSAGE_PREFIX)):
			raise ValueError("Batch candidate commit identity changed")
		plan = self.restore(message[len(MESSAGE_PREFIX):], branch, base)
		if commit["tree"]["sha"] != plan.tree:
			raise ValueError("Batch candidate tree changed")
		return plan

	def read_ref(self, branch):
		if type(branch) is not str or not re.fullmatch(
				re.escape(batching.BRANCH_PREFIX) + r"[0-9a-f]{40}-[0-9a-f]{64}", branch):
			raise ValueError("Invalid batch branch")
		ref = self.coordinator.get(FARM, "/git/ref/heads/" + urllib.parse.quote(branch, safe="/"), missing=True)
		if ref is None:
			return None
		obj = ref.get("object") or {}
		if (ref.get("ref") != "refs/heads/" + branch or obj.get("type") != "commit"
				or type(obj.get("sha")) is not str or not scheduling.SHA.fullmatch(obj["sha"])):
			raise ValueError("Invalid batch ref identity")
		return obj["sha"]

	def restore_pr(self, pr, base):
		if (pr.get("state") != "open" or (pr.get("user") or {}).get("login") != self.coordinator.bot
				or (pr["head"].get("repo") or {}).get("full_name") != FARM
				or (pr["base"].get("repo") or {}).get("full_name") != FARM
				or pr["base"]["ref"] != "main" or pr["base"]["sha"] != base):
			raise ValueError("Unexpected batch PR identity")
		branch, sha = pr["head"]["ref"], pr["head"]["sha"]
		if self.read_ref(branch) != sha:
			raise ValueError("Batch PR and branch head differ")
		return self.read_child(sha, branch, base)

	def find(self, plan):
		value = urllib.parse.quote("wikidebates:" + plan.branch(), safe="")
		rows = list(self.coordinator.api.pages(FARM, "/pulls?state=all&base=main&head=" + value))
		if not rows:
			return None
		if len(rows) != 1:
			raise ValueError("Ambiguous batch PR inventory")
		pr = self.coordinator.pr(FARM, rows[0]["number"])
		if (pr["number"] != rows[0]["number"] or pr.get("draft") is not True
				or self.restore_pr(pr, plan.farm_base) != plan):
			raise ValueError("Existing batch PR is not the expected open draft")
		return pr

	def ensure(self, plan):
		"""Create or recover one deterministic draft. Never replay a failed write."""
		if self.restore(plan.canonical_manifest(), plan.branch(), plan.farm_base) != plan:
			raise ValueError("Batch plan no longer matches trusted inputs")
		self.require_live_preparation(plan)
		pr = self.find(plan)
		if pr is not None:
			self.coordinator.api.note_candidate(created=False)
			return pr
		branch = plan.branch()
		sha = self.read_ref(branch)
		if sha is None:
			tree = self.coordinator.write(FARM, "/git/trees", {"base_tree": self.base_tree(plan.farm_base), "tree": [
				{"path": m.pin, "mode": "160000", "type": "commit", "sha": m.head} for m in plan.members
			]})
			if tree.get("sha") != plan.tree:
				raise ValueError("GitHub created a different batch tree")
			commit = self.coordinator.write(FARM, "/git/commits", {"message": MESSAGE_PREFIX + plan.canonical_manifest(),
				"tree": plan.tree, "parents": [plan.farm_base]})
			sha = commit["sha"]
			if self.read_child(sha, branch, plan.farm_base) != plan:
				raise ValueError("New batch commit does not match the plan")
			self.require_live_preparation(plan)
			self.coordinator.write(FARM, "/git/refs", {"ref": "refs/heads/" + branch, "sha": sha})
		if self.read_ref(branch) != sha or self.read_child(sha, branch, plan.farm_base) != plan:
			raise ValueError("Existing batch ref does not match the plan")
		self.require_live_preparation(plan)
		# An orphan ref after an interrupted request is recovered without
		# creating another commit. A concurrently created PR is reread.
		pr = self.find(plan)
		if pr is not None:
			self.coordinator.api.note_candidate(created=False)
			return pr
		receipt = self.coordinator.write(FARM, "/pulls", {"title": "Preflight combined deployment " + plan.digest()[:12],
			"head": branch, "base": "main", "draft": True,
			"body": "Combined candidate. Manifest is in the immutable candidate commit. Do not mark ready or merge manually."})
		pr = self.find(plan)
		if pr is None or pr["number"] != receipt.get("number") or pr["head"]["sha"] != sha:
			raise ValueError("Unverified batch PR receipt; reconcile before another write")
		self.coordinator.api.note_candidate(created=True)
		return pr
