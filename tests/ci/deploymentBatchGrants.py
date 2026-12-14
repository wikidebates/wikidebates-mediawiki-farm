"""Durable intent for combined source grants; never issues a success status."""
from dataclasses import dataclass
import re

FARM = "wikidebates/wikidebates-mediawiki-farm"
PREFIX = "coordinated-batch-grant-v1/"
DESCRIPTION = "Combined source grant intent; not an approval"
SOURCE_GATE = "farm-preflight"
SHA = re.compile(r"[0-9a-f]{40}")


def require_sha(value):
	if type(value) is not str or not SHA.fullmatch(value):
		raise ValueError("Invalid grant commit identity")
	return value


@dataclass(frozen=True)
class GrantIntent:
	slug: str
	repo: str
	number: int
	head: str
	merge: str

	def payload(self):
		return {"context": PREFIX + self.slug, "state": "pending",
			"description": DESCRIPTION,
			"target_url": f"https://github.com/{self.repo}/commit/{self.merge}"}

	def targets(self):
		return tuple(dict.fromkeys((self.head, self.merge)))


def member_index(plan):
	members = {m.slug: m for m in plan.members}
	if len(members) != len(plan.members) or not 2 <= len(members) <= 3:
		raise ValueError("Invalid grant member inventory")
	return members


def intent_for(plan, source):
	member = member_index(plan).get(source.slug)
	if (member is None or source.number != member.number or source.head != member.head
			or source.merged is not False):
		raise ValueError("Grant source is not an exact pending batch member")
	return GrantIntent(member.slug, member.repo, member.number,
		require_sha(member.head), require_sha(source.merge))


def read_intents(plan, statuses, bot):
	"""Reconstruct all bot-owned intents, not merely the newest status.

	One merge identity per member is permitted. A different synthetic merge
	must invalidate the old batch rather than replace its recorded intent.
	Untrusted actors cannot supply or remove an intent.
	"""
	members = member_index(plan)
	found = {}
	for row in statuses:
		context = row.get("context")
		if (type(context) is not str or not context.startswith(PREFIX)
				or (row.get("creator") or {}).get("login") != bot):
			continue
		slug = context[len(PREFIX):]
		member = members.get(slug)
		if member is None:
			raise ValueError("Unknown batch grant member")
		url = row.get("target_url")
		prefix = f"https://github.com/{member.repo}/commit/"
		if type(url) is not str or not url.startswith(prefix):
			raise ValueError("Invalid grant intent target")
		intent = GrantIntent(slug, member.repo, member.number,
			require_sha(member.head), require_sha(url[len(prefix):]))
		if any(row.get(k) != v for k, v in intent.payload().items()):
			raise ValueError("Invalid grant intent marker")
		if slug in found and found[slug] != intent:
			raise ValueError("Conflicting historical batch grant intents")
		found[slug] = intent
	return tuple(found[slug] for slug in sorted(found))


def latest_bot_gate(rows, bot):
	for row in rows:
		if row.get("context") == SOURCE_GATE and (row.get("creator") or {}).get("login") == bot:
			if row.get("state") not in ("success", "pending", "failure", "error"):
				raise ValueError("Unknown source gate state")
			return row
	return None


class BatchGrantJournal:
	"""Persist grant identities before a caller could issue a source success.

	The caller must prove candidate/slot ownership and revalidate the whole
	batch via verify_owner before every operation. This adapter does not
	authorize source merges, advance the slot, close PRs, or write Farm gates.
	No uncertain write is replayed here.
	"""

	def __init__(self, farm, verify_owner):
		self.farm = farm
		self.verify_owner = verify_owner

	def read(self, plan, farm_head):
		rows = self.farm.api.pages(FARM, f"/commits/{require_sha(farm_head)}/statuses")
		return read_intents(plan, rows, self.farm.bot)

	def record(self, plan, farm_head, source):
		intent = intent_for(plan, source)
		if self.verify_owner(plan, farm_head) is not True:
			raise ValueError("Batch grant owner not verified")
		observed = {item.slug: item for item in self.read(plan, farm_head)}
		if intent.slug in observed:
			if observed[intent.slug] != intent:
				raise ValueError("Batch source merge identity changed")
			return intent
		if self.verify_owner(plan, farm_head) is not True:
			raise ValueError("Batch grant owner changed")
		self.farm.write(FARM, f"/statuses/{farm_head}", intent.payload())
		if intent not in self.read(plan, farm_head):
			raise ValueError("Unverified grant intent; reconcile before another write")
		return intent

	def withdraw(self, plan, farm_head, batch_number, coordinators):
		"""Revoke historical exact source successes before releasing a batch.

		Only the bot's own gate targeting this exact Farm PR is touched. Read
		all targets before the first write. The recovery owner verifier must
		remain valid even for an expired/partially merged batch; if ownership
		or policy cannot be established, stop without releasing the slot.
		"""
		if type(batch_number) is not int or batch_number < 1:
			raise ValueError("Invalid batch PR number")
		url = f"https://github.com/{FARM}/pull/{batch_number}"
		if self.verify_owner(plan, farm_head) is not True:
			raise ValueError("Batch recovery owner not verified")
		intents = self.read(plan, farm_head)
		targets = []
		for intent in intents:
			c = coordinators.get(intent.slug)
			if c is None or c.repo != intent.repo or c.bot != self.farm.bot:
				raise ValueError("Batch recovery component not verified")
			for sha in intent.targets():
				targets.append((c, intent.repo, sha))

		def gate(c, repo, sha):
			return latest_bot_gate(c.api.pages(repo, f"/commits/{sha}/statuses"), c.bot)

		def owns_success(row):
			if row is None or row["state"] != "success":
				return False
			if row.get("target_url") != url:
				raise ValueError("Source grant belongs to a different delivery")
			return True

		for c, repo, sha in targets:
			owns_success(gate(c, repo, sha))
		for c, repo, sha in targets:
			if self.verify_owner(plan, farm_head) is not True:
				raise ValueError("Batch recovery owner changed")
			if owns_success(gate(c, repo, sha)):
				c.status(repo, sha, SOURCE_GATE, "pending", "Combined candidate withdrawn", url)
				if owns_success(gate(c, repo, sha)):
					raise ValueError("Source grant withdrawal not observed")
		if self.verify_owner(plan, farm_head) is not True or self.read(plan, farm_head) != intents:
			raise ValueError("Batch recovery inventory changed")
		for c, repo, sha in targets:
			if owns_success(gate(c, repo, sha)):
				raise ValueError("Source grant still active")
		return len(targets)
