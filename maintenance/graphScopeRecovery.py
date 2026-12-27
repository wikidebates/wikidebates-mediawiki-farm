"""Graph scope recovery decisions for an authenticated delivery operation.

This module deliberately has no journal writer, config writer, command,
network, signing, or authorization implementation. Its inputs are private
evidence supplied by the existing authorized adapter under its locks.
The shared operation journal must commit a replacement claim before a
configuration write. A returned action is never an authorization.
"""
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
	from graphScopeObservation import ScopeWitness

from graphScopeContinuity import (
	LANGUAGES, MAX_HISTORY, Receipt, Rotation, checked_receipt, config_bytes,
	digest, pair, replacement, require, valid_hex,
)

# These are projections of the shared delivery journal, not a second
# persistent journal or an independent state transition authority.
PHASES = ("approved", "prepared", "attempted", "committed")


@dataclass(frozen=True)
class RecoveryDecision:
	state: str
	action: str | None = None


@dataclass(frozen=True)
class Observation:
	"""Trusted adapter observation under the shared locks, not MCP input.

	Authorization is rechecked by the existing independent authority for
	this exact operation (including expiry/revocation). The operation and
	journal digests bind the authenticated plan, not just its target.
	The live hash, scope values, seals and review are freshly observed.
	"""
	installed: tuple
	operation_digest: str = field(repr=False)
	journal_operation_digest: str = field(repr=False)
	authorized: bool
	review_matches: bool
	both_seals_current: bool
	cli_reader: str = field(repr=False)
	fpm_reader: str = field(repr=False)
	cli_scope: str | bool = field(repr=False)
	fpm_scope: str | bool = field(repr=False)
	live_configuration: bytes = field(repr=False)
	# The pure reducer can be exercised independently; the authenticated
	# handoff/file adapter requires the exact historical witness.
	predecessor_witness: "ScopeWitness | None" = field(default=None, repr=False)


def checked_plan(plan):
	require(isinstance(plan, Rotation) and plan.language in LANGUAGES,
		"RECOVERY_PLAN")
	require(type(plan.recover_stale) is bool, "RECOVERY_PLAN")
	pair(plan.predecessor)
	pair(plan.successor)
	require(plan.predecessor[0] != plan.successor[0] and
		valid_hex(plan.before_sha256) and valid_hex(plan.after_sha256) and
		type(plan.prior_rebinds) is int and 0 <= plan.prior_rebinds < MAX_HISTORY,
		"RECOVERY_PLAN")
	# Recover the exact original bytes from the one-literal replacement.
	# This independently checks both hashes; it cannot grant permission.
	original = replacement(plan.candidate, plan.reviewed_contract,
		plan.previous_contract)
	require(digest(original) == plan.before_sha256 and
		digest(plan.candidate) == plan.after_sha256 and
		plan.before_sha256 != plan.after_sha256, "RECOVERY_PLAN")
	return original


def checked_target(plan, receipt, original):
	if receipt is None:
		return "absent"
	require(isinstance(receipt, Receipt) and receipt.restored is False and
		type(receipt.prepared) is dict, "RECOVERY_RECEIPT")
	p = receipt.prepared
	require(receipt.name == "scope-rebind-v1-" + plan.successor[0] + "-" + plan.language and
		receipt.original == original and p.get("language") == plan.language and
		(p.get("farm"), p.get("core")) == plan.successor and
		p.get("previous_contract") == plan.previous_contract and
		p.get("reviewed_contract") == plan.reviewed_contract and
		p.get("before_sha256") == plan.before_sha256 and
		p.get("after_sha256") == plan.after_sha256, "RECOVERY_RECEIPT")
	if receipt.committed is None:
		return "prepared"
	checked_receipt(receipt, plan.language)
	return "committed"


def recovery_decision(plan, phase, receipt, observation):
	"""Classify a stopped or new operation without a configuration write.

	Actions are one-step recommendations for the authenticated adapter.
	begin-replacement is available ONLY in the prepared phase, with the
	original bytes present and matching fresh evidence. The adapter must
	claim the attempted phase durably and revalidate the evidence before
	its single atomic replacement in the same live invocation. No restart
	in attempted phase is allowed to issue another replacement.
	"""
	original = checked_plan(plan)
	require(phase in PHASES and isinstance(observation, Observation),
		"RECOVERY_PHASE")
	require(valid_hex(observation.operation_digest) and
		observation.operation_digest == observation.journal_operation_digest,
		"RECOVERY_OPERATION_MISMATCH")
	require(pair(observation.installed) == plan.successor, "RECOVERY_RELEASE_CHANGED")
	record = checked_target(plan, receipt, original)
	live = config_bytes(observation.live_configuration)
	if live == original:
		position = "before"
	elif live == plan.candidate:
		position = "after"
	else:
		return RecoveryDecision("configuration-diverged")
	# Never use an expired/revoked approval to complete, repeat, or restore
	# a write. If the candidate may be live, the operator/authority needs
	# a separately authorized reconciliation; this reducer cannot revoke
	# the actual scope. Global graph guards remain independent.
	if observation.authorized is not True:
		return RecoveryDecision("reconciliation-required" if position == "after" or
			phase in ("attempted", "committed") else "authorization-refused")
	if observation.review_matches is not True or (
		observation.cli_reader, observation.fpm_reader) != (
			plan.reviewed_contract, plan.reviewed_contract):
		return RecoveryDecision("review-mismatch")
	# Check the durable phase/receipt/bytes relation before allowing any
	# action. In particular, a before image after an attempted write is
	# ambiguous: the write may have run and then been reverted.
	if phase == "approved":
		if position != "before" or record not in ("absent", "prepared"):
			return RecoveryDecision("reconciliation-required")
		action = "prepare-receipt" if record == "absent" else "acknowledge-prepared"
	elif phase == "prepared":
		if position != "before" or record != "prepared":
			return RecoveryDecision("reconciliation-required")
		action = "begin-replacement"
	elif phase == "attempted":
		if position != "after" or record not in ("prepared", "committed"):
			return RecoveryDecision("reconciliation-required")
		action = "commit-receipt" if record == "prepared" else "acknowledge-committed"
	else:
		if position != "after" or record != "committed":
			return RecoveryDecision("reconciliation-required")
		action = None
	# A completed file replacement is not a successful runtime handoff.
	# Observe both SAPIs independently, with the exact next reader, before
	# acknowledging any completed receipt. Cache invalidation and re-probe
	# are separate guarded adapter operations, not a second file write.
	expected_scope = plan.previous_contract if position == "before" else plan.reviewed_contract
	if (observation.cli_scope, observation.fpm_scope) != (expected_scope, expected_scope):
		return RecoveryDecision("sapi-mismatch")
	if observation.both_seals_current is not True:
		return RecoveryDecision("pending-seals")
	return RecoveryDecision("complete" if phase == "committed" else "ready", action)


def next_language(decisions):
	"""One step per delivery invocation, never repeat a completed FR.

	Disabled/unchanged scopes must be independently observed by the adapter;
	they are not inferred from absence of a receipt. A refused language
	blocks progression; a previously committed language is not rewritten.
	"""
	require(type(decisions) is dict and set(decisions) == set(LANGUAGES) and
		all(isinstance(d, RecoveryDecision) for d in decisions.values()),
		"RECOVERY_LANGUAGES")
	for lang in LANGUAGES:
		decision = decisions[lang]
		if decision.state in ("complete", "disabled", "unchanged") and decision.action is None:
			continue
		return lang, decision
	return None, RecoveryDecision("complete")
