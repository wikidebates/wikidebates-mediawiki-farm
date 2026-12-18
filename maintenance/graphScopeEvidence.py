"""Read-only evidence for graph scope continuity, under existing release locks.

The adapter must supply its authenticated private campaign directory, a trusted
activation anchor and the known Farm checkout. Ownership and hashes here are
not consent, nor proof that a receipt inventory is the authorized one.
No discovery, production command, network access or file replacement.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from graphScopeContinuity import (
	LANGUAGES, MAX_CONFIG, MAX_HISTORY, Receipt, Refused, checked_receipt, digest, pair, require,
)

MAX_STATE_ENTRIES = 4096
MAX_JSON = 65536
ACTIVATION = re.compile(r"scope-activation-v1-(fr|en)\Z")
REBIND = re.compile(r"scope-rebind-v1-([0-9a-f]{40})-(fr|en)\Z")
FILES = {"original.php", "prepared.json", "committed.json"}
PREPARED = {"language", "before_sha256", "after_sha256", "mtime_ns", "atime_ns", "mode", "gid"}
REBIND_FIELDS = {"farm", "core", "previous_contract", "reviewed_contract"}
COMMITTED = {"language", "scope_enabled", "cli_fpm", "both_seals_current"}
CORE_PATH = "extensions/Wikidebates"
GIT = "/usr/bin/git"
GIT_ENV = {
	"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
	"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
	"GIT_OPTIONAL_LOCKS": "0", "GIT_NO_REPLACE_OBJECTS": "1",
	"GIT_GRAFT_FILE": "/dev/null", "GIT_NO_LAZY_FETCH": "1",
	"GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0",
}


def canonical(path):
	p = Path(path)
	require(p.is_absolute() and p.resolve(strict=True) == p, "EVIDENCE_PATH")
	return p


def identity(info):
	# Reading may change atime. Compare identity and mutation metadata, not
	# atime, at each boundary. No path or private bytes in error messages.
	return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
		info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def unchanged(fd, name, parent, before):
	require(identity(os.fstat(fd)) == identity(before) ==
		identity(os.stat(name, dir_fd=parent, follow_symlinks=False)),
		"PRIVATE_EVIDENCE_CHANGED")


@contextmanager
def directory(name, parent=None):
	fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
		dir_fd=parent)
	try:
		before = os.fstat(fd)
		require(stat.S_ISDIR(before.st_mode) and before.st_uid == os.geteuid() and
			stat.S_IMODE(before.st_mode) == 0o700, "PRIVATE_DIRECTORY")
		unchanged(fd, name, parent, before)
		yield fd
		unchanged(fd, name, parent, before)
	finally:
		os.close(fd)


def names(fd, limit):
	result = set()
	# A fresh directory descriptor avoids sharing the enumeration offset.
	with directory(".", fd) as listing:
		with os.scandir(listing) as entries:
			for count, entry in enumerate(entries, 1):
				require(count <= limit, "PRIVATE_INVENTORY_LIMIT")
				result.add(entry.name)
	return result


def read_private(fd, name, maximum):
	file_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
		dir_fd=fd)
	with os.fdopen(file_fd, "rb") as stream:
		before = os.fstat(stream.fileno())
		require(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid() and
			stat.S_IMODE(before.st_mode) == 0o600 and before.st_nlink == 1 and
			0 < before.st_size <= maximum, "PRIVATE_FILE")
		unchanged(stream.fileno(), name, fd, before)
		data = stream.read(maximum + 1)
		require(len(data) == before.st_size, "PRIVATE_EVIDENCE_CHANGED")
		unchanged(stream.fileno(), name, fd, before)
		return data


def unique_object(items):
	result = {}
	for key, value in items:
		require(key not in result, "RECEIPT_DUPLICATE_KEY")
		result[key] = value
	return result


def invalid_constant(_):
	raise Refused("RECEIPT_JSON")


def json_record(fd, name, maximum=MAX_JSON):
	try:
		record = json.loads(read_private(fd, name, maximum).decode("utf-8"),
			object_pairs_hook=unique_object, parse_constant=invalid_constant)
	except Refused:
		raise
	except (ValueError, UnicodeError, RecursionError):
		raise Refused("RECEIPT_JSON") from None
	require(type(record) is dict, "RECEIPT_JSON")
	return record


def prepared_record(fd, *, activation):
	p = json_record(fd, "prepared.json")
	require(set(p) == (PREPARED if activation else PREPARED | REBIND_FIELDS) and
		type(p["mode"]) is int and p["mode"] in (0o600, 0o640, 0o644) and all(
			type(p[key]) is int and p[key] >= 0 for key in ("mtime_ns", "atime_ns", "gid")),
		"RECEIPT_SHAPE")
	return p


def load_receipt(parent, name, lang, *, activation):
	with directory(name, parent) as fd:
		# A successful legacy operation has exactly these files. Never skip
		# a restored, prepared-only or partially written operation in history.
		require(names(fd, 16) == FILES, "RECEIPT_INCOMPLETE_OR_RESTORED")
		p = prepared_record(fd, activation=activation)
		c = json_record(fd, "committed.json")
		require(set(c) == COMMITTED, "RECEIPT_SHAPE")
		record = Receipt(name, read_private(fd, "original.php", MAX_CONFIG), p, c, False)
		checked_receipt(record, lang)
		return record


def load_history(state, lang):
	"""Return activation and all committed rebinds for one exact language.

	Caller owns the Farm and campaign locks. Reject malformed reserved names
	(including unknown receipt versions), but leave other valid-language
	receipt directories for that language's own validation/recovery.
	"""
	require(lang in LANGUAGES, "INVALID_SCOPE")
	try:
		with directory(canonical(state)) as root:
			activation_name = "scope-activation-v1-" + lang
			inventory = names(root, MAX_STATE_ENTRIES)
			history = []
			for name in sorted(inventory):
				if not name.startswith(("scope-activation-", "scope-rebind-")):
					continue
				a, r = ACTIVATION.fullmatch(name), REBIND.fullmatch(name)
				require(a is not None or r is not None, "HISTORY_NAME")
				if r is not None and r[2] == lang:
					history.append(name)
			require(activation_name in inventory, "INVALID_ACTIVATION")
			require(len(history) <= MAX_HISTORY, "HISTORY_LIMIT")
			activation = load_receipt(root, activation_name, lang, activation=True)
			receipts = tuple(load_receipt(root, name, lang, activation=False) for name in history)
			require(names(root, MAX_STATE_ENTRIES) == inventory, "PRIVATE_EVIDENCE_CHANGED")
			return activation, receipts
	except (OSError, RuntimeError):
		raise Refused("PRIVATE_EVIDENCE_UNAVAILABLE") from None


def load_target_receipt(state, lang, release):
	"""Observe only the exact expected successor receipt for recovery.

	Never use this to omit a directory from load_history(). A pending receipt
	is not part of a proved lineage. The shared journal's authenticated
	operation binding and a separately verified plan are required by the
	recovery decision. Incomplete/extra files (including rollback remnants)
	refuse; no directory or record is created, removed, or repaired here.
	"""
	require(lang in LANGUAGES, "INVALID_SCOPE")
	farm, _ = pair(release)
	name = "scope-rebind-v1-" + farm + "-" + lang
	try:
		with directory(canonical(state)) as root:
			inventory = names(root, MAX_STATE_ENTRIES)
			if name not in inventory:
				return None
			with directory(name, root) as fd:
				files = names(fd, 16)
				require(files in (FILES, FILES - {"committed.json"}),
					"RECEIPT_INCOMPLETE_OR_RESTORED")
				p = prepared_record(fd, activation=False)
				c = json_record(fd, "committed.json") if files == FILES else None
				original = read_private(fd, "original.php", MAX_CONFIG)
				require(p["language"] == lang and (p["farm"], p["core"]) == release and
					p["before_sha256"] == digest(original), "RECEIPT_TARGET_MISMATCH")
				if c is not None:
					require(set(c) == COMMITTED, "RECEIPT_SHAPE")
					checked_receipt(Receipt(name, original, p, c, False), lang)
				return Receipt(name, original, p, c, False)
	except (OSError, RuntimeError):
		raise Refused("PRIVATE_EVIDENCE_UNAVAILABLE") from None


def git(root, *args, allowed=(0,)):
	# Fixed builtins and immutable validated SHA arguments only; reject
	# inherited repository overrides, replacement objects, grafts and
	# network transports. The trusted adapter owns these Git directories.
	try:
		result = subprocess.run(
			[GIT, "--no-replace-objects", "--no-optional-locks", "-C", str(root), *args],
			env=GIT_ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
			stderr=subprocess.DEVNULL, timeout=15, check=False)
	except (OSError, subprocess.SubprocessError):
		raise Refused("GIT_EVIDENCE_UNAVAILABLE") from None
	require(result.returncode in allowed and len(result.stdout) <= 8192, "GIT_EVIDENCE_UNAVAILABLE")
	return result


class GitHistory:
	"""Prove immutable release pairs from two local, non-shallow repositories.

	This checks history and gitlinks, not approval, installed HEAD, working
	tree cleanliness or the active review. Do not retain it across releases.
	"""

	def __init__(self, farm):
		try:
			self.farm = canonical(farm)
			self.core = canonical(self.farm / CORE_PATH)
		except (OSError, RuntimeError):
			raise Refused("GIT_EVIDENCE_UNAVAILABLE") from None
		for root in (self.farm, self.core):
			require(git(root, "rev-parse", "--show-toplevel").stdout ==
				os.fsencode(root) + b"\n", "GIT_REPOSITORY_ROOT")
			require(git(root, "rev-parse", "--is-shallow-repository").stdout ==
				b"false\n", "GIT_SHALLOW_HISTORY")
			# Do not trigger even a lazy promisor fetch when an object is
			# missing. Full local history is a prerequisite.
			require(git(root, "config", "--get-regexp",
				r"^(extensions\.partialclone|remote\..*\.promisor)$",
				allowed=(0, 1)).returncode == 1, "GIT_PARTIAL_HISTORY")

	def verify_pair(self, release):
		farm, core = pair(release)
		for root, sha in ((self.farm, farm), (self.core, core)):
			require(git(root, "cat-file", "-t", sha).stdout == b"commit\n",
				"GIT_NOT_COMMIT")
		link = git(self.farm, "ls-tree", "-z", farm, "--", CORE_PATH).stdout
		require(link == b"160000 commit " + core.encode("ascii") + b"\t" +
			CORE_PATH.encode("ascii") + b"\0", "GITLINK_MISMATCH")

	def __call__(self, before, after):
		self.verify_pair(before)
		self.verify_pair(after)
		if before[0] == after[0]:
			return False
		return all(git(root, "merge-base", "--is-ancestor", a, b,
			allowed=(0, 1)).returncode == 0
			for root, a, b in zip((self.farm, self.core), before, after))
