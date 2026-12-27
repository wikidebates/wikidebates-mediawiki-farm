"""Conservative scheduling and immutable tree proof for the deployment coordinator.

This module cannot publish a success status or merge a pull request. The
trusted coordinator retains all source, Farm CI and final freshness gates.
"""
import hashlib
import http.client
import json
import re
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

SHA = re.compile(r"[0-9a-f]{40}")
# Long enough for the normal integration campaign, but not an unbounded lease.
RESERVATION = timedelta(minutes=45)
# Ordinary PRs enter with exact CI already complete; they need only a merge window.
ORDINARY_RESERVATION = timedelta(minutes=10)
RESERVATION_CONTEXT = "coordinated-delivery-slot"
RESERVATION_DESCRIPTION = "Scheduling reservation only; not a validation"
TRANSIENT_HTTP = {408, 500, 502, 503, 504}


class AmbiguousWrite(Exception):
	"""The request may have been committed; stop, never replay the mutation."""


def request_json(req, on_attempt, on_retry):
	"""Retry only side-effect-free reads, at most three actual requests.

	Rate/permission failures retain the caller's existing handling. An
	ambiguous mutation stops the entire reconciliation, including compensating
	status writes. The next invocation must rediscover the real GitHub state.
	"""
	read = req.get_method() == "GET" and req.data is None
	for attempt in range(3 if read else 1):
		on_attempt()
		delay = 2 ** attempt
		try:
			with urllib.request.urlopen(req, timeout=30) as response:
				raw = response.read()
				value = json.loads(raw) if raw else None
				# Every coordinator mutation expects a nonempty JSON object.
				# A syntactically valid but unusable response is still uncertain.
				if not read and (type(value) is not dict or not value):
					raise AmbiguousWrite("Unusable mutation response; reconcile before another write")
				return value
		except urllib.error.HTTPError as error:
			if not read and (error.code == 408 or 500 <= error.code < 600):
				error.close()
				raise AmbiguousWrite("Uncertain mutation response; reconcile before another write") from None
			if not read or error.code not in TRANSIENT_HTTP or attempt == 2:
				raise
			retry = (error.headers or {}).get("retry-after")
			# Do not sleep indefinitely or ignore a server's longer cooldown.
			if retry is not None:
				if not re.fullmatch(r"[0-9]{1,2}", str(retry)) or int(retry) > 5:
					raise
				delay = max(delay, int(retry))
			error.close()
		except (http.client.HTTPException, urllib.error.URLError, OSError, ValueError) as error:
			if not read:
				raise AmbiguousWrite("Uncertain mutation response; reconcile before another write") from None
			reason = error.reason if isinstance(error, urllib.error.URLError) else error
			if isinstance(reason, ssl.SSLError) or attempt == 2:
				raise RuntimeError("API read failed; no write authorized") from None
		on_retry()
		time.sleep(delay)
	raise RuntimeError("Unreachable request retry state")


def git_tree_sha(entries):
	"""Hash the actual Git tree representation, including modes and names."""
	modes = {"040000": "tree", "100644": "blob", "100755": "blob",
		"120000": "blob", "160000": "commit"}
	seen, records = set(), []
	for entry in entries:
		name, mode, kind, sha = (entry[key] for key in ("path", "mode", "type", "sha"))
		if (type(name) is not str or not name or name in (".", "..") or "/" in name or "\0" in name
				or name in seen or type(mode) is not str or mode not in modes or modes[mode] != kind
				or type(sha) is not str or not SHA.fullmatch(sha)):
			raise ValueError("Invalid Git tree entry")
		seen.add(name)
		name = name.encode("utf-8")
		# Git orders directories as names with a trailing slash.
		records.append((name + (b"/" if kind == "tree" else b""),
			mode.lstrip("0").encode("ascii") + b" " + name + b"\0" + bytes.fromhex(sha)))
	raw = b"".join(record for _, record in sorted(records))
	return hashlib.sha1(f"tree {len(raw)}\0".encode("ascii") + raw, usedforsecurity=False).hexdigest()


def expected_gitlink_tree(get_tree, base_tree, path, head):
	"""Prove the whole tree after replacing exactly one existing gitlink."""
	if (type(base_tree) is not str or not SHA.fullmatch(base_tree)
			or type(head) is not str or not SHA.fullmatch(head) or type(path) is not str):
		raise ValueError("Invalid gitlink replacement")
	parts = path.split("/")
	if any(not part or part in (".", "..") or "\0" in part for part in parts):
		raise ValueError("Invalid gitlink path")

	def replace(tree, depth):
		data = get_tree(tree)
		if (not isinstance(data, dict) or data.get("sha") != tree or data.get("truncated") is not False
				or type(data.get("tree")) is not list or git_tree_sha(data["tree"]) != tree):
			raise ValueError("Incomplete or unverified Git tree")
		entries = [dict(entry) for entry in data["tree"]]
		entry = next((entry for entry in entries if entry["path"] == parts[depth]), None)
		if entry is None:
			raise ValueError("Missing gitlink path")
		if depth == len(parts) - 1:
			if entry["mode"] != "160000" or entry["type"] != "commit":
				raise ValueError("Not an existing gitlink")
			entry["sha"] = head
		else:
			if entry["mode"] != "040000" or entry["type"] != "tree":
				raise ValueError("Not an existing gitlink directory")
			entry["sha"] = replace(entry["sha"], depth + 1)
		return git_tree_sha(entries)

	return replace(base_tree, 0)


def npm_tree_blobs(get_tree, base_tree, head_tree, directory):
	"""Prove exactly a regular npm lockfile and optionally manifest changed."""
	def entries(tree):
		data = get_tree(tree)
		if (not isinstance(data, dict) or data.get("sha") != tree or data.get("truncated") is not False
				or type(data.get("tree")) is not list or git_tree_sha(data["tree"]) != tree):
			raise ValueError("Incomplete npm Git tree")
		return {row["path"]: (row["mode"], row["type"], row["sha"]) for row in data["tree"]}

	for part in directory.split("/") if directory else ():
		old, new = entries(base_tree), entries(head_tree)
		a, b = old.pop(part, None), new.pop(part, None)
		if old != new or not a or not b or a[:2] != ("040000", "tree") or b[:2] != a[:2]:
			raise ValueError("Npm update changes another path")
		base_tree, head_tree = a[2], b[2]
	old, new = entries(base_tree), entries(head_tree)
	pairs = []
	for path in ("package.json", "package-lock.json"):
		a, b = old.pop(path, None), new.pop(path, None)
		if not a or not b or a[:2] != ("100644", "blob") or b[:2] != a[:2]:
			raise ValueError("Npm update requires regular tracked files")
		pairs.append((a[2], b[2]))
	if old != new or pairs[1][0] == pairs[1][1]:
		raise ValueError("Npm update changes another path or has no changed lockfile")
	return pairs[0]


def safe_dev_manifest(before, after):
	"""Only existing dev dependencies may receive non-breaking version bumps."""
	if (not isinstance(before, dict) or not isinstance(after, dict)
			or before.get("private") is not True or after.get("private") is not True
			or any(before.get(key) or after.get(key) for key in
				("dependencies", "optionalDependencies", "peerDependencies", "workspaces"))):
		return False
	old, new = dict(before), dict(after)
	a, b = old.pop("devDependencies", None), new.pop("devDependencies", None)
	if old != new or not isinstance(a, dict) or not isinstance(b, dict) or a.keys() != b.keys():
		return False
	def version(value):
		return re.fullmatch(r"([~^]?)(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value) if isinstance(value, str) else None
	for name in a:
		if a[name] == b[name]:
			continue
		left, right = version(a[name]), version(b[name])
		if not left or not right or left[1] != right[1]:
			return False
		x, y = tuple(map(int, left.groups()[1:])), tuple(map(int, right.groups()[1:]))
		if x[0] != y[0] or (x[0] == 0 and x[1] != y[1]) or y <= x:
			return False
	return True


def timestamp(value):
	if type(value) is not str:
		raise ValueError("Missing queue timestamp")
	stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
	if stamp.tzinfo is None:
		raise ValueError("Missing queue timezone")
	return stamp.astimezone(timezone.utc)


def reservation_status(pr):
	"""A non-required scheduling marker, never a successful check or gate."""
	return {"context": RESERVATION_CONTEXT, "state": "pending",
		"description": RESERVATION_DESCRIPTION, "target_url": pr["html_url"]}


def reservation_timestamp(pr, statuses, bot):
	"""Read the newest bot-owned marker from the exact candidate's status history."""
	expected = reservation_status(pr)
	for row in statuses:
		if row.get("context") != RESERVATION_CONTEXT or (row.get("creator") or {}).get("login") != bot:
			continue
		if any(row.get(key) != value for key, value in expected.items()):
			raise ValueError("Invalid scheduling reservation marker")
		return timestamp(row.get("created_at"))
	return None


@dataclass(frozen=True)
class QueueEntry:
	coordinator: object
	source: dict
	candidates: tuple
	current: dict | None
	waiting_since: datetime
	reserved_since: datetime | None
	expires_at: datetime | None
	ordinary: bool = False

	def key(self):
		return ("farm" if self.ordinary else self.coordinator.component.slug, self.source["number"])

	def expired(self, now):
		return self.expires_at is not None and now >= self.expires_at

	def order(self, now):
		# Every expired candidate competes by its last admitted turn, whether
		# its source has merged or not. A renewed turn moves it to the tail.
		phase = 0 if self.reserved_since is not None and not self.expired(now) else 1
		# An ordinary PR already had its validated merge window. Give other
		# ready work a turn before renewing it, even if it arrived later.
		if self.ordinary and self.expired(now):
			phase = 2
		age = self.reserved_since if phase == 0 else self.waiting_since
		return phase, age, *self.key()


def queue_entry(coordinator, source, candidates, farm_base, identity, now, reservation=None):
	"""Reconstruct waiting age and bounded turns from PRs and bot-owned markers.

	Only an exact current candidate can reserve the slot. The most recent
	candidate's last turn also survives a Farm base change. Fresh candidates
	need no extra status lookup; at most two older candidate histories are read.
	A changed source head never inherits a reservation for the previous head.
	"""
	source_time = timestamp(source["created_at"])
	if source_time > now:
		raise ValueError("Future source PR timestamp")
	matching = []
	for candidate in candidates:
		key = identity(candidate, coordinator.component.slug)
		if key and key[:2] == (source["number"], source["head"]["sha"]) and candidate["state"] == "open":
			created = timestamp(candidate["created_at"])
			if created > now:
				raise ValueError("Future candidate PR timestamp")
			matching.append((candidate, key[2], created))
	current = [row for row in matching if row[1] == farm_base]
	if len(current) > 1:
		raise ValueError("Ambiguous current queue candidate")
	ages = {}

	def last_turn(row):
		candidate, _, created = row
		number = candidate["number"]
		if number not in ages:
			mark = reservation(candidate) if reservation and now >= created + RESERVATION else None
			if mark is not None and (not isinstance(mark, datetime) or mark.tzinfo is None or
					mark < created + RESERVATION or mark > now):
				raise ValueError("Invalid scheduling reservation timestamp")
			ages[number] = mark if mark is not None else created
		return ages[number]

	latest = max(matching, key=lambda row: (row[2], row[0]["number"])) if matching else None
	reserved = last_turn(current[0]) if current else None
	waiting = max(last_turn(latest) if latest else source_time, reserved or source_time)
	return QueueEntry(coordinator, source, tuple(candidates), current[0][0] if current else None,
		waiting, reserved, reserved + RESERVATION if reserved else None)


def ordinary_entry(coordinator, pr, now, reservation):
	"""An ordinary PR has a turn only after a bot-owned marker is observed.

	An arbitrary creation date cannot reserve the shared slot. A marker is
	read from the exact head; a changed head is a new validation input.
	"""
	created = timestamp(pr["created_at"])
	if created > now:
		raise ValueError("Future Farm PR timestamp")
	mark = reservation(pr)
	if mark is not None and (not isinstance(mark, datetime) or mark.tzinfo is None or
			mark < created or mark > now):
		raise ValueError("Invalid ordinary reservation timestamp")
	return QueueEntry(coordinator, pr, (), pr, mark or created, mark,
		mark + ORDINARY_RESERVATION if mark is not None else None, True)


def require_distinct_status_commits(prs, repo):
	"""Commit statuses are not PR-scoped; refuse an ambiguous live inventory.

	Do not grant one PR a success that would also release another PR. The
	merge ref is included because a status can be attached there as well.
	"""
	owners = {}
	numbers = set()
	for pr in prs:
		number = pr["number"]
		if number in numbers:
			raise ValueError(f"{repo}: duplicate PR inventory")
		numbers.add(number)
		for sha in {pr["head"]["sha"], pr.get("merge_commit_sha")} - {None}:
			if type(sha) is not str or not SHA.fullmatch(sha):
				raise ValueError(f"{repo}: invalid PR commit identity")
			if sha in owners and owners[sha] != number:
				raise ValueError(f"{repo}: PRs share a status commit; inspect before admission")
			owners[sha] = number


def choose_entry(entries, now, eligible):
	"""Return at most one owner. A blocked source cannot prevent inspecting peers.

	The caller's eligibility callback must perform the live checks and require
	completed exact Farm CI for an expired candidate. Unexpected errors abort;
	they are not silently converted to an eligible release.
	"""
	for entry in sorted(entries, key=lambda value: value.order(now)):
		if eligible(entry, entry.expired(now)):
			return entry
	return None


def reconcile_active(coordinators, managed, farm_base, identity, now, blocked, superseded,
		*, ordinary, farm_coordinator, peers=()):
	"""One release slot per pass across all configured participants.

	The queue is reconstructed from durable GitHub PRs. Before admitting the
	owner, withdraw competing known candidate grants. A transport/permission
	failure during planning or withdrawal stops admission, never fails open.
	Ordinary PRs share admission, including explicitly authorized automatic paths.
	"""
	entries, obsolete = [], []
	require_distinct_status_commits([*ordinary, *(pr for groups in managed.values()
		for candidates in groups.values() for pr in candidates)], "Farm")
	for coordinator in coordinators:
		old = managed[coordinator.component.slug]
		open_sources = coordinator.open_prs(coordinator.repo)
		require_distinct_status_commits(open_sources, coordinator.repo)
		sources = {pr["number"]: pr for pr in open_sources}
		for number in old.keys() - sources.keys():
			sources[number] = coordinator.pr(coordinator.repo, number)
		for number, source in sources.items():
			candidates = old.get(number, [])
			if not coordinator.source_allowed(source):
				obsolete.extend((coordinator, candidate) for candidate in candidates)
				continue
			entries.append(queue_entry(coordinator, source, candidates, farm_base, identity, now,
				coordinator.queue_reservation))

	for pr in ordinary:
		if farm_coordinator.ordinary_queue_allowed(pr, farm_base):
			entries.append(ordinary_entry(farm_coordinator, pr, now, farm_coordinator.queue_reservation))

	reasons, discarded, decisions = {}, set(), {}

	def eligible(entry, expired):
		key = entry.key()
		if key in decisions:
			return decisions[key]
		try:
			if entry.ordinary:
				farm_coordinator.ordinary_queue_eligible(entry, farm_base, peers, expired)
			else:
				entry.coordinator.queue_eligible(entry, farm_base, expired)
			decisions[key] = True
			return True
		except superseded as error:
			discarded.add(key)
			obsolete.extend((entry.coordinator, candidate) for candidate in entry.candidates)
			print(f"{key[0]} #{key[1]}: {error}")
		except blocked as error:
			reasons[key] = str(error)
		decisions[key] = False
		return False

	owner = choose_entry(entries, now, eligible)
	# Do not renew a sole expired ordinary owner merely to keep its gate.
	# Let a later ready arrival take the slot on the next reconciliation.
	# If multiple expired ordinary PRs are ready, renew to rotate them.
	renew_ordinary = (owner is not None and owner.ordinary and owner.expired(now)
		and any(eligible(entry, entry.expired(now)) for entry in entries if entry is not owner))
	wait_reason = "No eligible shared delivery owner"
	owner_url = None
	if owner is not None:
		label = f"{owner.key()[0]} #{owner.key()[1]}"
		wait_reason = f"Waiting for the shared delivery slot: {label}"
		if owner.expires_at is not None and not owner.expired(now):
			wait_reason += " (until " + owner.expires_at.strftime("%H:%M UTC") + ")"
		owner_url = owner.source.get("html_url")
		print(f"Selected delivery owner {label}; observed reservation expires={owner.expires_at}")
	# A single failed revocation must prevent issuing a competing success.
	for coordinator, candidate in obsolete:
		coordinator.close(candidate)
	for entry in entries:
		if entry is owner or entry.ordinary:
			continue
		key = entry.key()
		if key not in discarded:
			# Report a pending source even before its first Farm candidate exists.
			entry.coordinator.defer_queue(entry, farm_base, reasons.get(key, wait_reason))
	for pr in ordinary:
		if owner is not None and owner.ordinary and owner.source["number"] == pr["number"]:
			continue
		key = ("farm", pr["number"])
		farm_coordinator.defer_ordinary(pr, farm_base, reasons.get(key, wait_reason),
			owner_url if key not in reasons else None)
	if owner is not None:
		if owner.ordinary:
			# The trusted coordinator alone decides the automatic merge policy.
			if owner.reserved_since is None or renew_ordinary:
				farm_coordinator.reserve_ordinary(owner, farm_base, peers)
			farm_coordinator.reconcile_ordinary_slot(owner, farm_base, peers)
		else:
			if owner.expired(now):
				# Persist only a scheduling turn, after exact CI eligibility and
				# withdrawal of competing grants. An uncertain write stops here.
				owner.coordinator.renew_queue(owner, farm_base)
			owner.coordinator.reconcile_core(owner.source["number"], owner.candidates,
				expected_head=owner.source["head"]["sha"], expected_farm_base=farm_base)
	print(f"Delivery queue: entries={len(entries)}, deferred={len(entries) - int(owner is not None)}, "
		f"owner={':'.join(map(str, owner.key())) if owner else 'none'}")
	return owner is not None
