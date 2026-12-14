"""Read-only combined candidate review; never grant a status or merge."""
from dataclasses import dataclass
import re

FARM = "wikidebates/wikidebates-mediawiki-farm"
SHA = re.compile(r"[0-9a-f]{40}")


def require_sha(value):
	if type(value) is not str or not SHA.fullmatch(value):
		raise ValueError("Invalid review commit identity")
	return value


@dataclass(frozen=True)
class SourceObservation:
	slug: str
	number: int
	head: str
	main: str
	merge: str
	merged: bool


@dataclass(frozen=True)
class FarmObservation:
	number: int
	head: str
	merge: str
	draft: bool


@dataclass(frozen=True)
class BatchObservation:
	farm: FarmObservation
	sources: tuple

	@property
	def pending_sources(self):
		return tuple(s.slug for s in self.sources if not s.merged)

	@property
	def phase(self):
		if not self.pending_sources:
			return "all_sources_merged"
		if any(s.merged for s in self.sources):
			return "partially_merged"
		return "awaiting_sources"


class BatchReviewer:
	"""Re-observe the exact combined tree, full CI and every source.

	The trusted caller supplies the existing coordinator instances and a
	read-only verifier of current Farm rules and slot ownership/expiry.
	This is not a distributed lock, durable authorization, or merge grant.
	A failed read raises; there is no success fallback or compensating write.
	"""

	def __init__(self, store, coordinators, verify_farm_slot):
		self.store = store
		self.farm = store.coordinator
		self.coordinators = coordinators
		self.verify_farm_slot = verify_farm_slot

	def check_slot(self, plan):
		if (self.farm.main(FARM) != plan.farm_base
				or self.verify_farm_slot(plan) is not True
				or self.farm.main(FARM) != plan.farm_base):
			raise ValueError("Batch base, Farm protection or slot changed")

	def observe_farm(self, plan, number):
		pr = self.farm.pr(FARM, number)
		if (pr.get("number") != number or type(pr.get("draft")) is not bool
				or self.store.restore_pr(pr, plan.farm_base) != plan):
			raise ValueError("Combined candidate changed")
		head = require_sha(pr["head"]["sha"])
		merge = require_sha(self.farm.exact_pr_merge(FARM, pr, plan.farm_base))
		return pr, FarmObservation(number, head, merge, pr["draft"])

	def observe_source(self, plan, member):
		c = self.coordinators.get(member.slug)
		if (c is None or c.mode != "active" or c.repo != member.repo
				or c.pin_path != member.pin or c.component != self.store.registry.get(member.slug)
				or member.slug not in self.store.active):
			raise ValueError("Batch component policy changed")
		c.verify_rules()
		pr = c.pr(member.repo, member.number)
		if (pr.get("number") != member.number or pr.get("draft") is not False
				or pr.get("head", {}).get("sha") != member.head
				or (pr["head"].get("repo") or {}).get("full_name") != member.repo
				or (pr["base"].get("repo") or {}).get("full_name") != member.repo
				or not c.source_allowed(pr)):
			raise ValueError("Batch source identity or selection changed")
		main = require_sha(c.main(member.repo))
		pin = require_sha(c.pin(plan.farm_base))
		if pin == member.head or not c.ancestor(member.repo, pin, member.head):
			raise ValueError("Batch source would discard or duplicate the current pin")
		if pr.get("state") == "open" and pr.get("merged") is False:
			merge = require_sha(c.exact_pr_merge(member.repo, pr, main))
			merged = False
		elif pr.get("state") == "closed" and pr.get("merged") is True:
			c.merged_core(pr, member.head, main)
			merge = require_sha(pr.get("merge_commit_sha"))
			merged = True
		else:
			raise ValueError("Batch source is not open or exactly merged")
		return SourceObservation(member.slug, member.number, member.head, main, merge, merged)

	def review(self, plan, number):
		if type(number) is not int or number < 1:
			raise ValueError("Invalid batch PR number")
		self.check_slot(plan)
		pr, farm = self.observe_farm(plan, number)
		sources = tuple(self.observe_source(plan, m) for m in plan.members)
		# The existing exact-merge verifier proves head and synthetic merge
		# share the tested tree. Require the union on this PR and the stricter
		# repository provenance check, not separate member CI successes.
		self.farm.farm_tests(pr, farm.merge, dict(plan.checks), ordinary=True)
		_, observed_farm = self.observe_farm(plan, number)
		observed_sources = tuple(self.observe_source(plan, m) for m in plan.members)
		self.check_slot(plan)
		if observed_farm != farm or observed_sources != sources:
			raise ValueError("Combined candidate or source changed during review")
		return BatchObservation(farm, sources)
