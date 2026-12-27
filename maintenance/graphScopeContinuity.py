"""Pure scope-continuity checks for a separately authorized release adapter.

No filesystem, subprocess, PHP, policy, signing, or production entry point.
The caller must hold the existing locks and authenticate the private receipt
inventory, configuration bytes, activation anchor and reviewed release plan.
A successful calculation is not authorization to install the returned bytes.
"""
from dataclasses import dataclass, field
import hashlib
import re

SETTING = b"wgWikidebatesNativeGraphScopedReadContract"
SHA = re.compile(r"[0-9a-f]{40}\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")
MAX_HISTORY = 128
MAX_CONFIG = 262144
LANGUAGES = ("fr", "en")


class Refused(ValueError):
	pass


def require(condition, reason):
	if not condition:
		raise Refused(reason)


def digest(data):
	return hashlib.sha256(data).hexdigest()


def valid_hex(value):
	return isinstance(value, str) and HEX.fullmatch(value) is not None


def pair(value):
	require(type(value) is tuple and len(value) == 2 and
		all(isinstance(x, str) and SHA.fullmatch(x) for x in value),
		"INVALID_RELEASE_PAIR")
	return value


def line(contract):
	require(valid_hex(contract), "INVALID_SCOPE_CONTRACT")
	return b"\n$" + SETTING + b" = '" + contract.encode("ascii") + b"';\n"


def config_bytes(data):
	require(type(data) is bytes and 0 < len(data) <= MAX_CONFIG, "CONFIG_SIZE_OR_TYPE")
	return data


def replacement(original, old, new):
	# Deliberately refuse even a second textual occurrence of the setting.
	# The adapter still has to verify PHP token shape and actual CLI/FPM
	# values; this is not a PHP parser.
	config_bytes(original)
	before, after = line(old), line(new)
	require(old != new and original.count(SETTING) == 1 and
		original.count(before) == 1 and after not in original,
		"SCOPE_ASSIGNMENT_NOT_UNIQUE")
	return original.replace(before, after, 1)


@dataclass(frozen=True)
class Receipt:
	"""One already authenticated, bounded private V1/V2 receipt directory."""
	name: str
	original: bytes = field(repr=False)
	prepared: dict = field(repr=False)
	committed: dict = field(repr=False)
	restored: bool


@dataclass(frozen=True)
class Lineage:
	last_pair: tuple
	contracts: tuple

	@property
	def prior_rebinds(self):
		return len(self.contracts) - 1


@dataclass(frozen=True)
class Rotation:
	language: str
	predecessor: tuple
	successor: tuple
	previous_contract: str
	reviewed_contract: str
	before_sha256: str
	after_sha256: str
	prior_rebinds: int
	candidate: bytes = field(repr=False)
	recover_stale: bool = False


def checked_receipt(receipt, lang):
	require(isinstance(receipt, Receipt) and receipt.restored is False and
		type(receipt.prepared) is dict and type(receipt.committed) is dict,
		"RECEIPT_NOT_COMMITTED")
	data = config_bytes(receipt.original)
	p, c = receipt.prepared, receipt.committed
	require(p.get("language") == lang and c.get("language") == lang and
		c.get("scope_enabled") is True and c.get("cli_fpm") is True and
		c.get("both_seals_current") is True and p.get("before_sha256") == digest(data) and
		valid_hex(p.get("after_sha256")), "RECEIPT_NOT_COMMITTED")
	return p, data


def successor(before, after, verify_successor):
	# The trusted adapter verifies both exact Git pins, both ancestry
	# relationships and the successor Farm gitlink. Core may be unchanged.
	pair(before)
	pair(after)
	require(before[0] != after[0] and verify_successor(before, after) is True,
		"RELEASE_NOT_DESCENDANT")


def verify_lineage(lang, activation, activation_pair, receipts, current_contract,
		verify_successor):
	require(lang in LANGUAGES and valid_hex(current_contract), "INVALID_SCOPE")
	pair(activation_pair)
	require(isinstance(activation, Receipt) and activation.name == "scope-activation-v1-" + lang,
		"INVALID_ACTIVATION")
	require(type(receipts) in (tuple, list) and len(receipts) <= MAX_HISTORY,
		"HISTORY_LIMIT")
	p, baseline = checked_receipt(activation, lang)
	require(SETTING not in baseline, "INVALID_ACTIVATION")
	pattern = re.compile(r"scope-rebind-v1-([0-9a-f]{40})-" + lang + r"\Z")
	transitions = {}
	names = set()
	for receipt in receipts:
		prepared, original = checked_receipt(receipt, lang)
		require(isinstance(receipt.name, str), "HISTORY_NAME")
		match = pattern.fullmatch(receipt.name)
		require(match is not None and receipt.name not in names, "HISTORY_NAME")
		names.add(receipt.name)
		old, new = prepared.get("previous_contract"), prepared.get("reviewed_contract")
		candidate = replacement(original, old, new)
		release = pair((prepared.get("farm"), prepared.get("core")))
		require(release[0] == match[1] and old not in transitions and
			prepared["after_sha256"] == digest(candidate), "HISTORY_NOT_PROVEN")
		transitions[old] = (new, release)
	starts = [value for value in set(transitions) | {current_contract}
		if p["after_sha256"] == digest(baseline + line(value))]
	require(len(starts) == 1, "ACTIVATION_NOT_PROVEN")
	contract, release = starts[0], activation_pair
	contracts = [contract]
	visited = {contract}
	while contract in transitions:
		next_contract, next_release = transitions[contract]
		require(next_contract not in visited, "HISTORY_CYCLE")
		successor(release, next_release, verify_successor)
		contract, release = next_contract, next_release
		contracts.append(contract)
		visited.add(contract)
	require(len(contracts) == len(transitions) + 1 and contract == current_contract,
		"HISTORY_DISCONNECTED")
	return Lineage(release, tuple(contracts))


def plan_rotation(*, lang, activation, activation_pair, receipts, predecessor,
		next_release, reader_contract, scope_value, next_contract, configuration,
		expected_before_sha256, verify_successor, recover_stale=False):
	"""Return exact replacement bytes for a proven historical opt-in.

	Expected-before hash and both contracts come from the separately
	reviewed transition and independently verified predecessor. A disabled,
	malformed, or already-current scope is not a rotation. A stale literal
	requires an explicitly selected recovery and a complete committed lineage. Caller
	must check consent, expiry, revocation, complete inventory (including
	uncommitted attempts), file identity, PHP syntax, both seals and actual
	SAPI values. Do not write or replay solely on the basis of this result.
	"""
	require(type(recover_stale) is bool and valid_hex(reader_contract) and
		valid_hex(scope_value) and valid_hex(next_contract) and next_contract != scope_value and
		((scope_value != reader_contract) if recover_stale else (scope_value == reader_contract)),
		"SCOPE_NOT_ROTATABLE")
	config_bytes(configuration)
	require(valid_hex(expected_before_sha256) and digest(configuration) == expected_before_sha256,
		"CONFIG_CHANGED")
	history = verify_lineage(lang, activation, activation_pair, receipts, scope_value,
		verify_successor)
	# A reviewed runtime-neutral release may have advanced the Farm without
	# a rotation. The trusted adapter proves that exact predecessor.
	pair(predecessor)
	# Recovery is for a historically committed opt-in superseded by a
	# reviewed release, not unexplained drift within the same release.
	require(not recover_stale or history.last_pair != predecessor, "SCOPE_RECOVERY_LINEAGE")
	if history.last_pair != predecessor:
		successor(history.last_pair, predecessor, verify_successor)
	successor(predecessor, next_release, verify_successor)
	require(next_contract not in history.contracts, "CONTRACT_REUSE")
	require(history.prior_rebinds < MAX_HISTORY, "HISTORY_LIMIT")
	candidate = replacement(configuration, scope_value, next_contract)
	return Rotation(lang, predecessor, next_release, scope_value, next_contract,
		expected_before_sha256, digest(candidate), history.prior_rebinds, candidate, recover_stale)
