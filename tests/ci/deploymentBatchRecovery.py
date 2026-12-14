"""Historical batch identity and bounded reservation; no gate or merge writes."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re

FARM = "wikidebates/wikidebates-mediawiki-farm"
BRANCH = re.compile(r"deploy-coordinated/batch-v1-([0-9a-f]{40})-([0-9a-f]{64})")
SHA = re.compile(r"[0-9a-f]{40}")
TURN = timedelta(minutes=45)


def require_sha(value):
	if type(value) is not str or not SHA.fullmatch(value):
		raise ValueError("Invalid recovery commit identity")
	return value


def utc(value):
	if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
		raise ValueError("Invalid recovery timestamp")
	return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class HistoricalBatch:
	plan: object
	number: int
	head: str
	branch: str
	created_at: datetime
	closed: bool
	current_base: bool

	@property
	def expires_at(self):
		return self.created_at + TURN

	def phase(self, now):
		now = utc(now)
		if now < self.created_at:
			raise ValueError("Future batch reservation")
		if self.closed:
			return "closed"
		if not self.current_base:
			return "stale"
		return "expired" if now >= self.expires_at else "active"

	def identity(self):
		return self.plan, self.number, self.head, self.branch, self.created_at


class HistoricalBatchStore:
	"""Restore an exact old candidate even after base drift or closure.

	The underlying store must reconstruct the manifest using the trusted
	registry and immutable Git objects. Policy or access drift that prevents
	reconstruction must stop recovery. An identified batch is NOT a free
	slot: source and Farm grants must still be withdrawn and checked.
	"""

	def __init__(self, store):
		self.store = store
		self.farm = store.coordinator

	def observe(self, number, now):
		if type(number) is not int or number < 1:
			raise ValueError("Invalid batch PR number")
		now = utc(now)
		pr = self.farm.pr(FARM, number)
		head, base = pr["head"], pr["base"]
		if (pr.get("number") != number or pr.get("state") not in ("open", "closed")
				or (pr.get("user") or {}).get("login") != self.farm.bot
				or (head.get("repo") or {}).get("full_name") != FARM
				or (base.get("repo") or {}).get("full_name") != FARM or base.get("ref") != "main"
				or pr.get("html_url") != f"https://github.com/{FARM}/pull/{number}"):
			raise ValueError("Unexpected historical batch PR identity")
		branch = head.get("ref")
		match = BRANCH.fullmatch(branch) if type(branch) is str else None
		if match is None:
			raise ValueError("Invalid historical batch branch")
		sha = require_sha(head.get("sha"))
		original_base = match[1]
		plan = self.store.read_child(sha, branch, original_base)
		if plan.farm_base != original_base or plan.branch() != branch:
			raise ValueError("Historical batch manifest does not match branch")
		ref = self.store.read_ref(branch)
		closed = pr["state"] == "closed"
		if ref != sha and not (closed and ref is None):
			raise ValueError("Historical batch branch was replaced or disappeared")
		created = utc(datetime.fromisoformat(pr["created_at"].replace("Z", "+00:00")))
		if created > now:
			raise ValueError("Future batch reservation")
		main = require_sha(self.farm.main(FARM))
		current = main == original_base and require_sha(base.get("sha")) == original_base
		return HistoricalBatch(plan, number, sha, branch, created, closed, current)

	def reobserve(self, previous, now):
		"""Re-read historical identity; expiry and closure cannot reset age."""
		live = self.observe(previous.number, now)
		if live.identity() != previous.identity():
			raise ValueError("Historical batch identity changed during recovery")
		return live


def require_unique_slot(batches, now):
	"""No second admission while any batch is unresolved, even if expired.

	The caller must supply a complete inventory of unresolved batch PRs,
	including closed candidates with outstanding grant journals. This helper
	never proves that a closed or stale candidate is safe to forget.
	"""
	now = utc(now)
	if len(batches) > 1:
		raise ValueError("Ambiguous unresolved batch inventory")
	if not batches:
		return None
	batch = batches[0]
	batch.phase(now)
	return batch
