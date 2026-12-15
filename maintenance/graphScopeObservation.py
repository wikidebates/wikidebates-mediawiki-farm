"""Bind private native scope observations to reviewed release evidence.

No HTTP endpoint, transport, configuration mutation, or approval. A
trusted adapter supplies the actual authenticated CLI and FPM results,
staged derivation and native dependency status; these are not MCP input.
"""
from dataclasses import dataclass, field, replace
import json

from graphScopeContinuity import LANGUAGES, digest, require, valid_hex
from graphScopeRecovery import Observation

OBSERVATION_FIELDS = {
	"format", "language", "descriptor_sha256", "contract", "scope_value", "scope_enabled",
	"sapi", "epoch", "observed_at", "identity_review", "physical_sha256", "instance_sha256",
	"publication_rows", "clean_fence",
}
DERIVATION_FIELDS = {"format", "language", "descriptor_sha256", "contract"}
# A receipt collected earlier is not a fresh observation. The caller's
# clock is the local trusted host clock, not a request timestamp.
MAX_AGE = 20


@dataclass(frozen=True)
class ScopeWitness:
	language: str
	descriptor_sha256: str = field(repr=False)
	contract: str = field(repr=False)
	scope_value: str | bool = field(repr=False)
	scope_enabled: bool
	epoch: int
	identity_review: str = field(repr=False)
	physical_sha256: str = field(repr=False)
	instance_sha256: str = field(repr=False)
	observed_at: int


def predecessor_witness_digest(plan, witness, expected_previous_review):
	"""Canonical commitment to the exact authenticated pre-handoff witness.

	No freshness claim is made during recovery. The caller must capture
	the witness while fresh and authorize this commitment before handoff.
	Re-observing a different predecessor after approval cannot replace it.
	"""
	require(type(witness) is ScopeWitness and witness.language == plan.language and
		valid_hex(expected_previous_review) and
		witness.descriptor_sha256 == expected_previous_review and
		witness.contract == plan.previous_contract and valid_hex(witness.contract) and
		witness.scope_value == witness.contract and witness.scope_enabled is True and
		type(witness.epoch) is int and witness.epoch > 0 and
		type(witness.observed_at) is int and witness.observed_at > 0 and
		all(valid_hex(value) for value in (witness.identity_review,
			witness.physical_sha256, witness.instance_sha256)), "SCOPE_PREDECESSOR_BINDING")
	return digest(json.dumps({
		"type": "wikidebates-graph-scope-predecessor-witness-v1",
		"language": witness.language,
		"descriptor_sha256": witness.descriptor_sha256,
		"contract": witness.contract,
		"scope_value": witness.scope_value,
		"scope_enabled": witness.scope_enabled,
		"epoch": witness.epoch,
		"identity_review": witness.identity_review,
		"physical_sha256": witness.physical_sha256,
		"instance_sha256": witness.instance_sha256,
		"observed_at": witness.observed_at,
	}, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii"))


def derived_contract(result, lang, expected_descriptor):
	require(lang in LANGUAGES and valid_hex(expected_descriptor) and type(result) is dict and
		set(result) == DERIVATION_FIELDS and result["format"] == "graph-scope-derived-v1" and
		result["language"] == lang and result["descriptor_sha256"] == expected_descriptor and
		valid_hex(result["contract"]), "SCOPE_DERIVATION")
	return result["contract"]


def check_sapi(result, lang, sapi, descriptor, identity_review, now):
	require(type(result) is dict and set(result) == OBSERVATION_FIELDS and
		result["format"] == "graph-scope-observation-v1" and
		result["language"] == lang and result["sapi"] == sapi and
		result["descriptor_sha256"] == descriptor and result["identity_review"] == identity_review and
		all(valid_hex(result[key]) for key in ("contract", "descriptor_sha256",
			"identity_review", "physical_sha256", "instance_sha256")), "SCOPE_SAPI_BINDING")
	require(result["scope_value"] is False or valid_hex(result["scope_value"]),
		"SCOPE_SAPI_LITERAL")
	require(type(result["scope_enabled"]) is bool and
		result["scope_enabled"] == (result["scope_value"] == result["contract"]) and
		result["clean_fence"] is True and type(result["epoch"]) is int and result["epoch"] > 0 and
		type(result["publication_rows"]) is int and
		result["publication_rows"] in ((0, 1) if result["scope_enabled"] else (0,)),
		"SCOPE_SAPI_FENCE")
	require(type(now) is int and type(result["observed_at"]) is int and
		0 <= now - result["observed_at"] <= MAX_AGE, "SCOPE_SAPI_STALE")


def compare_sapis(cli, fpm, *, lang, expected_descriptor, identity_review, now):
	require(lang in LANGUAGES and valid_hex(expected_descriptor) and valid_hex(identity_review),
		"SCOPE_EXPECTED_BINDING")
	check_sapi(cli, lang, "cli", expected_descriptor, identity_review, now)
	check_sapi(fpm, lang, "fpm-fcgi", expected_descriptor, identity_review, now)
	# Exact physical DB binding, current epoch and actual scope, not just
	# the descriptor's derived digest. Separate observations may differ in
	# time, not in authority or state. Concurrent edits cause a refusal.
	require(all(cli[key] == fpm[key] for key in OBSERVATION_FIELDS - {"sapi", "observed_at"}),
		"SCOPE_SAPI_DIVERGED")
	return ScopeWitness(lang, expected_descriptor, cli["contract"], cli["scope_value"],
		cli["scope_enabled"], cli["epoch"], identity_review, cli["physical_sha256"],
		cli["instance_sha256"], min(cli["observed_at"], fpm["observed_at"]))


def seal_current(status):
	# The V2 operator helper and the native dependency observation use the
	# same fields. This is a check of a fresh native status, not a way to
	# infer the planner seal from the global fence.
	if type(status) is not dict or type(status.get("seal")) is not dict:
		return False
	seal = status["seal"]
	return (status.get("event") == "dependency-observation" and
		status.get("format") == "dependency-observation-v1" and
		status.get("action") == "status" and status.get("authoritative") is False and
		status.get("coverage_certified") is False and status.get("readers_enabled") is False and
		status.get("ready") is True and status.get("generation_matches_observed") is True and
		"build" in status and status["build"] is None and status.get("scope_storage") == "owned" and
		seal.get("storage") == "owned" and seal.get("ready") is True and
		seal.get("conflict") is False and type(seal.get("matched_triggers")) is int and
		seal["matched_triggers"] == 15 and seal.get("planner_current") is True and
		seal.get("audit_parked") is False and seal.get("binding_available") is True)


@dataclass(frozen=True)
class SealWitness:
	witness: ScopeWitness = field(repr=False)
	observed_at: int
	current: bool


def fresh(witness, now):
	return (isinstance(witness, ScopeWitness) and type(now) is int and
		type(witness.observed_at) is int and 0 <= now - witness.observed_at <= MAX_AGE)


def same_witness(first, second):
	return (isinstance(first, ScopeWitness) and isinstance(second, ScopeWitness) and
		replace(first, observed_at=0) == replace(second, observed_at=0))


def bracket_seal(before, status, after, *, observed_at, now):
	"""Bind a native status call between authenticated same-epoch SAPI pairs.

	The native report has no independent epoch or timestamp field. The
	trusted adapter records completion time of the exact status command
	for this language under the same locks, and re-observes both SAPIs.
	No receipt cached from a prior invocation can establish this witness.
	"""
	require(fresh(before, now) and fresh(after, now) and same_witness(before, after) and
		type(observed_at) is int and before.observed_at <= observed_at <= after.observed_at,
		"SCOPE_SEAL_BRACKET")
	return SealWitness(after, observed_at, seal_current(status))


def preserved_opt_in(before, next_derivation, *, lang, previous_review, next_review, now):
	"""Return a classification and the native derived successor contract.

	Disabled stays disabled. A stale literal is not proof of opt-in at
	the predecessor. This checks only observation/derivation; callers
	still verify lineage, exact configuration and review/approval.
	"""
	require(fresh(before, now) and before.language == lang and
		before.descriptor_sha256 == previous_review, "SCOPE_PREDECESSOR")
	contract = derived_contract(next_derivation, lang, next_review)
	if before.scope_value is False and not before.scope_enabled:
		return "disabled", contract
	require(before.scope_enabled is True and before.scope_value == before.contract and
		valid_hex(before.contract), "SCOPE_PREDECESSOR_NOT_ENABLED")
	return ("unchanged" if before.contract == contract else "rotate"), contract


def recovery_observation(*, plan, installed, operation_digest, journal_operation_digest,
		authorized, review_matches, witness, expected_reviews, predecessor_witness,
		seals, live_configuration, now):
	"""Project the verified actual SAPI pair into the existing reducer.

	The adapter supplies freshly bracketed native status for *both* wikis
	under the same locks, authenticated journal and consent, and fresh
	actual review/installation checks. The historic predecessor witness
	must be bound by the approved plan. These are not user inputs.
	"""
	require(type(expected_reviews) is dict and set(expected_reviews) == set(LANGUAGES) and
		all(valid_hex(value) for value in expected_reviews.values()), "SCOPE_EXPECTED_BINDING")
	require(fresh(witness, now) and isinstance(predecessor_witness, ScopeWitness) and
		witness.language == predecessor_witness.language == plan.language and
		witness.descriptor_sha256 == expected_reviews[plan.language] and
		witness.contract == plan.reviewed_contract and
		predecessor_witness.contract == plan.previous_contract and predecessor_witness.scope_enabled is True and
		predecessor_witness.scope_value == plan.previous_contract and
		type(predecessor_witness.observed_at) is int and
		0 < predecessor_witness.observed_at <= witness.observed_at and
		(witness.identity_review, witness.physical_sha256, witness.instance_sha256) ==
		(predecessor_witness.identity_review, predecessor_witness.physical_sha256,
			predecessor_witness.instance_sha256), "SCOPE_RUNTIME_BINDING")
	require(type(seals) is dict and set(seals) == set(LANGUAGES), "SCOPE_NATIVE_STATUS")
	for lang in LANGUAGES:
		seal = seals[lang]
		require(isinstance(seal, SealWitness) and fresh(seal.witness, now) and
			type(seal.observed_at) is int and 0 <= now - seal.observed_at <= MAX_AGE and
			seal.observed_at <= seal.witness.observed_at and
			seal.witness.language == lang and seal.witness.descriptor_sha256 == expected_reviews[lang],
			"SCOPE_NATIVE_STATUS")
	require(same_witness(seals[plan.language].witness, witness), "SCOPE_NATIVE_STATUS")
	return Observation(installed, operation_digest, journal_operation_digest, authorized,
		review_matches, all(seals[lang].current is True for lang in LANGUAGES),
		witness.contract, witness.contract, witness.scope_value, witness.scope_value,
		live_configuration, predecessor_witness)
