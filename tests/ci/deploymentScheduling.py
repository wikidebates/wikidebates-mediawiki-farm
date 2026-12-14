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
	"""Derive the exact whole tree after replacing precisely one existing gitlink.

	Only immutable, non-recursive tree objects are read. Check each Git object's
	identity and completeness, then recompute every ancestor tree locally. A
	matching resulting tree proves there are no other file/mode/gitlink changes.
	This is source identity, not proof of CI success.
	"""
	parts = path.split("/")
	if (not parts or any(not part or part in (".", "..") for part in parts)
			or not SHA.fullmatch(base_tree) or not SHA.fullmatch(head)):
		raise ValueError("Invalid gitlink replacement")

	def replace(tree, index):
		data = get_tree(tree)
		if (not isinstance(data, dict) or data.get("sha") != tree or data.get("truncated") is not False
				or type(data.get("tree")) is not list or git_tree_sha(data["tree"]) != tree):
			raise ValueError("Incomplete or unverified Git tree")
		entries = [dict(entry) for entry in data["tree"]]
		entry = next((entry for entry in entries if entry["path"] == parts[index]), None)
		if entry is None:
			raise ValueError("Missing gitlink path")
		if index == len(parts) - 1:
			if entry["mode"] != "160000" or entry["type"] != "commit":
				raise ValueError("Not an existing gitlink")
			entry["sha"] = head
		else:
			if entry["mode"] != "040000" or entry["type"] != "tree":
				raise ValueError("Not an existing gitlink directory")
			entry["sha"] = replace(entry["sha"], index + 1)
		return git_tree_sha(entries)

	return replace(base_tree, 0)


def timestamp(value):
	if type(value) is not str:
		raise ValueError("Missing queue timestamp")
	stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
	if stamp.tzinfo is None:
		raise ValueError("Missing queue timezone")
	return stamp.astimezone(timezone.utc)


@dataclass(frozen=True)
class QueueEntry:
	coordinator: object
	source: dict
	candidates: tuple
	current: dict | None
	waiting_since: datetime
	expires_at: datetime | None

	def expired(self, now):
		return self.expires_at is not None and now >= self.expires_at

	def order(self, now):
		# Keep a live reservation. After expiry, a merged source can finish
		# autonomously: it competes with new work by its existing waiting age.
		# An expired open source may still await a human merge indefinitely;
		# do not let it renew its reservation ahead of all waiting work.
		# The eligibility callback still requires exact Farm CI on expiry.
		if self.current and not self.expired(now):
			phase = 0
		elif self.current and not (self.source.get("state") == "closed" and self.source.get("merged") is True):
			phase = 2
		else:
			phase = 1
		age = timestamp(self.current["created_at"]) if phase == 0 else self.waiting_since
		return phase, age, self.coordinator.component.slug, self.source["number"]


def queue_entry(coordinator, source, candidates, farm_base, identity, now):
	"""Use GitHub's durable PR creation dates; never reset deferred candidates.

	Old candidates retain their age until this source gets its next slot. A
	candidate for a changed source head cannot reserve the new source head.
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
	current = [candidate for candidate, base, _ in matching if base == farm_base]
	if len(current) > 1:
		raise ValueError("Ambiguous current queue candidate")
	# A source that already consumed a slot carries its newest admitted PR's
	# timestamp; deferred sources keep their older candidate (or source) date.
	waiting = max((created for _, _, created in matching), default=source_time)
	return QueueEntry(coordinator, source, tuple(candidates), current[0] if current else None,
		waiting, timestamp(current[0]["created_at"]) + RESERVATION if current else None)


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


def reconcile_active(coordinators, managed, farm_base, identity, now, blocked, superseded):
	"""One active coordinated release per pass, across all enabled components.

	The queue is reconstructed from durable GitHub PRs. Before admitting the
	owner, withdraw competing known candidate grants. A transport/permission
	failure during planning or withdrawal stops admission, never fails open.
	This intentionally does not change ordinary Farm PR merge policy.
	"""
	entries, obsolete = [], []
	for coordinator in coordinators:
		old = managed[coordinator.component.slug]
		sources = {pr["number"]: pr for pr in coordinator.open_prs(coordinator.repo)}
		for number in old.keys() - sources.keys():
			sources[number] = coordinator.pr(coordinator.repo, number)
		for number, source in sources.items():
			candidates = old.get(number, [])
			if not coordinator.source_allowed(source):
				obsolete.extend((coordinator, candidate) for candidate in candidates)
				continue
			entries.append(queue_entry(coordinator, source, candidates, farm_base, identity, now))

	reasons, discarded = {}, set()

	def eligible(entry, expired):
		key = (entry.coordinator.component.slug, entry.source["number"])
		try:
			entry.coordinator.queue_eligible(entry, farm_base, expired)
			return True
		except superseded as error:
			discarded.add(key)
			obsolete.extend((entry.coordinator, candidate) for candidate in entry.candidates)
			print(f"{key[0]} #{key[1]}: {error}")
		except blocked as error:
			reasons[key] = str(error)
		return False

	owner = choose_entry(entries, now, eligible)
	# A single failed revocation must prevent issuing a competing success.
	for coordinator, candidate in obsolete:
		coordinator.close(candidate)
	for entry in entries:
		if entry is owner:
			continue
		key = (entry.coordinator.component.slug, entry.source["number"])
		if key not in discarded and entry.candidates:
			entry.coordinator.defer_queue(entry, farm_base, reasons.get(key, "Waiting for the coordinated delivery slot"))
	if owner is not None:
		owner.coordinator.reconcile_core(owner.source["number"], owner.candidates,
			expected_head=owner.source["head"]["sha"], expected_farm_base=farm_base)
	print(f"Delivery queue: entries={len(entries)}, deferred={len(entries) - int(owner is not None)}, "
		f"owner={owner.coordinator.component.slug + ':' + str(owner.source['number']) if owner else 'none'}")
	return owner is not None
