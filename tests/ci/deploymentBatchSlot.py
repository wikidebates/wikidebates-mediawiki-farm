"""Bounded durable batch slot, using bot-owned pending statuses on a fixed anchor."""
from dataclasses import dataclass
from datetime import datetime, timezone
import re
import urllib.parse

import deploymentBatchGrants as grants
import deploymentBatchRecovery as recovery

FARM = recovery.FARM
# First protected-main release containing the read-only batch foundation.
ANCHOR = "5ae7fec3c9a42f0c62d10fc7b07d041211201536"
CONTEXT = "coordinated-batch-slot-v1"
FARM_GATE = "deployment-ready"
# GitHub limits a status context on one SHA to 1000 writes. Leave room for
# cleanup and explicit reviewed rotation; never silently start a new ledger.
MAX_SEQUENCE = 950
URL = "https://github.com/" + FARM


@dataclass(frozen=True)
class Slot:
	sequence: int
	phase: str
	started: int = 0
	branch: str = ""
	number: int = 0
	head: str = ""
	merge: str = ""

	def payload(self):
		if type(self.sequence) is not int or not 1 <= self.sequence <= MAX_SEQUENCE:
			raise ValueError("Invalid batch slot sequence")
		if type(self.started) is not int or self.started < 0:
			raise ValueError("Invalid batch slot timestamp")
		description = f"WD batch slot v1 {self.sequence} {self.phase} {self.started}"
		if self.phase == "idle" and not any((self.started, self.branch, self.number, self.head, self.merge)):
			target = URL + "/commit/" + ANCHOR
		elif (self.phase == "preparing" and self.started and recovery.BRANCH.fullmatch(self.branch)
				and not any((self.number, self.head, self.merge))):
			target = URL + "/tree/" + self.branch
		elif (self.phase in ("attached", "publishing") and self.started and not self.branch
				and type(self.number) is int and self.number > 0):
			description += " " + recovery.require_sha(self.head)
			if self.phase == "publishing":
				description += " " + recovery.require_sha(self.merge)
			elif self.merge:
				raise ValueError("Unexpected Farm merge identity")
			target = URL + "/pull/" + str(self.number)
		else:
			raise ValueError("Invalid batch slot shape")
		if len(description) > 140:
			raise ValueError("Oversize batch slot marker")
		return {"context": CONTEXT, "state": "pending", "description": description, "target_url": target}

	def expired(self, now):
		return self.phase != "idle" and recovery.utc(now).timestamp() >= self.started + recovery.TURN.total_seconds()


def parse(row):
	description, target = row.get("description"), row.get("target_url")
	if type(description) is not str or type(target) is not str:
		raise ValueError("Invalid batch slot marker")
	match = re.fullmatch(r"WD batch slot v1 ([1-9][0-9]*) (idle|preparing|attached|publishing) (0|[1-9][0-9]*)(?: ([0-9a-f]{40}))?(?: ([0-9a-f]{40}))?", description)
	if match is None:
		raise ValueError("Invalid batch slot marker")
	sequence, phase, started = int(match[1]), match[2], int(match[3])
	branch = target.removeprefix(URL + "/tree/") if phase == "preparing" else ""
	number = 0
	if phase in ("attached", "publishing"):
		pr = re.fullmatch(re.escape(URL) + r"/pull/([1-9][0-9]*)", target)
		if pr is None:
			raise ValueError("Invalid batch slot PR")
		number = int(pr[1])
	slot = Slot(sequence, phase, started, branch, number, match[4] or "", match[5] or "")
	if any(row.get(k) != v for k, v in slot.payload().items()):
		raise ValueError("Noncanonical batch slot marker")
	return slot


class BatchSlotJournal:
	"""The serialized coordinator is the sole writer; this is not a CAS lock.

	Absence is not idle. Initialization/rotation require explicit reviewed
	inventory verification. A marker cannot authorize a CI result or merge.
	"""

	def __init__(self, farm):
		self.farm = farm

	def read(self):
		for row in self.farm.api.pages(FARM, f"/commits/{ANCHOR}/statuses"):
			if row.get("context") == CONTEXT and (row.get("creator") or {}).get("login") == self.farm.bot:
				return parse(row)
		return None

	def change(self, previous, next_slot, verify):
		if (next_slot.sequence != (previous.sequence + 1 if previous else 1)
				or self.read() != previous or verify() is not True or self.read() != previous):
			raise ValueError("Batch slot or independent verification changed")
		self.farm.write(FARM, f"/statuses/{ANCHOR}", next_slot.payload())
		if self.read() != next_slot:
			raise ValueError("Batch slot write not observed; reconcile before another write")
		return next_slot

	def initialize(self, verify_empty_history):
		return self.change(None, Slot(1, "idle"), verify_empty_history)

	def reserve(self, previous, plan, now, verify_preparation):
		if previous is None or previous.phase != "idle" or previous.sequence > MAX_SEQUENCE - 4:
			raise ValueError("Batch slot unavailable or requires reviewed rotation")
		started = int(recovery.utc(now).timestamp())
		return self.change(previous, Slot(previous.sequence + 1, "preparing", started, plan.branch()), verify_preparation)

	def attach(self, previous, batch, verify_identity):
		# Recover even an expired or closed PR. Never reset the original turn.
		if (previous.phase != "preparing" or batch.branch != previous.branch
				or batch.created_at.timestamp() < previous.started):
			raise ValueError("Batch candidate does not match prepared slot")
		return self.change(previous, Slot(previous.sequence + 1, "attached", previous.started,
			number=batch.number, head=batch.head), verify_identity)

	def publishing(self, previous, observation, now, verify_review):
		if (previous.phase != "attached" or previous.expired(now)
				or observation.phase != "all_sources_merged" or observation.farm.number != previous.number
				or observation.farm.head != previous.head):
			raise ValueError("Batch not eligible to record Farm grant intent")
		return self.change(previous, Slot(previous.sequence + 1, "publishing", previous.started,
			number=previous.number, head=previous.head, merge=observation.farm.merge), verify_review)

	def release(self, previous, verify_retired):
		if previous is None or previous.phase == "idle":
			raise ValueError("No batch slot to retire")
		return self.change(previous, Slot(previous.sequence + 1, "idle"), verify_retired)


class BatchRetirement:
	"""Actual recovery writes, callable only by the future protected scheduler.

	Revoke the Farm grant before source grants, then close and re-observe.
	The durable slot retains exact historical targets until all are safe.
	No success status or merge operation exists in this path.
	"""

	def __init__(self, journal, history, coordinators, verify_policy, now=lambda: datetime.now(timezone.utc)):
		self.journal, self.history = journal, history
		self.farm, self.coordinators = journal.farm, coordinators
		self.verify_policy, self.now = verify_policy, now

	def recover_preparing(self, slot):
		if slot.phase != "preparing" or self.journal.read() != slot or self.verify_policy() is not True:
			raise ValueError("Unverified preparing batch slot")
		query = urllib.parse.quote("wikidebates:" + slot.branch, safe="")
		rows = list(self.farm.api.pages(FARM, "/pulls?state=all&base=main&head=" + query))
		if len(rows) > 1:
			raise ValueError("Ambiguous prepared batch PR inventory")
		if rows:
			batch = self.history.observe(rows[0]["number"], self.now())
			return self.journal.attach(slot, batch, lambda: self.verify_policy() is True
				and self.history.reobserve(batch, self.now()).identity() == batch.identity())
		# No grants are permitted before attach. Keep the reservation unless
		# expiry/base drift is observed; leave a verified orphan ref reusable.
		base = recovery.BRANCH.fullmatch(slot.branch)[1]
		if not slot.expired(self.now()) and self.farm.main(FARM) == base:
			return slot
		ref = self.history.store.read_ref(slot.branch)
		if ref is not None:
			self.history.store.read_child(ref, slot.branch, base)
		return self.journal.release(slot, lambda: self.verify_policy() is True
			and not list(self.farm.api.pages(FARM, "/pulls?state=all&base=main&head=" + query))
			and self.history.store.read_ref(slot.branch) == ref)

	def retire(self, slot):
		if slot.phase not in ("attached", "publishing") or self.journal.read() != slot:
			raise ValueError("Unverified attached batch slot")
		batch = self.history.observe(slot.number, self.now())
		if batch.head != slot.head or batch.created_at.timestamp() < slot.started:
			raise ValueError("Historical batch does not match slot")
		url = URL + "/pull/" + str(batch.number)
		def owned():
			return (self.journal.read() == slot and self.verify_policy() is True
				and self.history.reobserve(batch, self.now()).identity() == batch.identity())
		def require_owner():
			if not owned():
				raise ValueError("Batch recovery owner changed")
		def farm_targets():
			pr = self.farm.pr(FARM, batch.number)
			if pr["head"]["sha"] != slot.head:
				raise ValueError("Farm candidate changed during recovery")
			return tuple(dict.fromkeys(recovery.require_sha(sha) for sha in
				(slot.head, slot.merge, pr.get("merge_commit_sha")) if sha))
		def success(repo, sha, context, coordinator):
			for row in coordinator.api.pages(repo, f"/commits/{sha}/statuses"):
				if row.get("context") == context and (row.get("creator") or {}).get("login") == coordinator.bot:
					if row.get("state") not in ("pending", "success", "error", "failure"):
						raise ValueError("Unknown gate state")
					if row["state"] != "success":
						return False
					if row.get("target_url") != url:
						raise ValueError("Gate belongs to another delivery")
					return True
			return False
		require_owner()
		targets = farm_targets()
		for sha in targets:
			if success(FARM, sha, FARM_GATE, self.farm) and (slot.phase != "publishing" or sha not in (slot.head, slot.merge)):
				raise ValueError("Unjournaled Farm grant")
		for sha in targets:
			require_owner()
			if success(FARM, sha, FARM_GATE, self.farm):
				self.farm.status(FARM, sha, FARM_GATE, "pending", "Combined candidate withdrawn", url)
				if success(FARM, sha, FARM_GATE, self.farm):
					raise ValueError("Farm grant withdrawal not observed")
		source_journal = grants.BatchGrantJournal(self.farm, lambda plan, head: plan == batch.plan and head == slot.head and owned())
		intents = source_journal.read(batch.plan, slot.head)
		intent_slugs = {intent.slug for intent in intents}
		for m in batch.plan.members:
			c = self.coordinators.get(m.slug)
			if c is None or c.repo != m.repo or c.bot != self.farm.bot:
				raise ValueError("Batch recovery source not verified")
			if success(m.repo, m.head, grants.SOURCE_GATE, c) and m.slug not in intent_slugs:
				raise ValueError("Unjournaled source grant")
		source_journal.withdraw(batch.plan, slot.head, batch.number, self.coordinators)
		def revoked():
			require_owner()
			if source_journal.read(batch.plan, slot.head) != intents:
				return False
			if any(success(FARM, sha, FARM_GATE, self.farm) for sha in farm_targets()):
				return False
			for m in batch.plan.members:
				c = self.coordinators[m.slug]
				if success(m.repo, m.head, grants.SOURCE_GATE, c):
					return False
			for intent in intents:
				c = self.coordinators[intent.slug]
				if any(success(intent.repo, sha, grants.SOURCE_GATE, c) for sha in intent.targets()):
					return False
			return True
		if not revoked():
			raise ValueError("Batch grants still active")
		if not self.history.reobserve(batch, self.now()).closed:
			require_owner()
			self.farm.write(FARM, f"/pulls/{batch.number}", {"state": "closed"}, "PATCH")
		return self.journal.release(slot, lambda: self.history.reobserve(batch, self.now()).closed and revoked())
