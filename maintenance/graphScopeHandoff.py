"""Read the prepared and completed Farm handoff for a separate scope rotation.

No new journal, approval mechanism, production command or filesystem write.
The trusted existing delivery adapter supplies its exact authenticated roots,
expected reviewed release manifest digest and shared lock ownership. Read as
the campaign owner, not as root executing a writable Git checkout.
"""
from dataclasses import dataclass, field
import GraphReleaseTransition as transition
from graphScopeContinuity import LANGUAGES, Refused, digest, pair, require, valid_hex
from graphScopeEvidence import (
	GitHistory, canonical, directory, git, json_record, names, read_private, MAX_STATE_ENTRIES,
)
from graphScopeRecovery import Observation, checked_plan, recovery_decision
from graphScopeObservation import predecessor_witness_digest, preserved_opt_in

CONFIGS = ("LocalSettings.php", "LocalSettingsHooks.php") + tuple(
	"LocalSettings_" + lang + ".php" for lang in ("fr", "en", "de", "es", "it", "pt"))
MAX_EVIDENCE = 1024 * 1024


@dataclass(frozen=True)
class _ReleaseEvidence:
	predecessor: tuple
	successor: tuple
	approval: str = field(repr=False)
	previous_reviews: tuple = field(repr=False)
	reviewed_reviews: tuple = field(repr=False)
	configuration: tuple = field(repr=False)


@dataclass(frozen=True)
class PreparedHandoff(_ReleaseEvidence):
	"""Exact frozen updater inputs, before hold/revocation/checkout."""


@dataclass(frozen=True)
class CompletedHandoff(_ReleaseEvidence):
	"""Exact accepted updater receipt and active successor."""


# Existing updateWikidebates.py RUNNER_FILES protocol, not an execution list.
RUNNER_FILES = ("updateWikidebates.py", "ObserveFarmRelease.php",
	"deployCompatibleGraphRelease.py", "GraphReleaseTransition.py", "inspectGraphRelease.py")


def endpoints(manifest, key):
	return pair((manifest[key]["farm"], manifest[key]["core"]))


def validate_manifest(manifest, expected_approval):
	try:
		transition.validate_manifest(manifest)
	except (RuntimeError, ValueError, KeyError, TypeError):
		raise Refused("HANDOFF_MANIFEST") from None
	# A revocation-only predecessor is not evidence that an existing
	# reader or scope was enabled. Static/neutral releases need no rotation.
	require(manifest["version"] == 1 and valid_hex(expected_approval) and
		transition.digest(manifest) == expected_approval, "HANDOFF_APPROVAL")
	return manifest


def validate_accepted(receipt, manifest):
	try:
		require(type(receipt) is dict and set(receipt) == {"version", "manifest", "progress"} and
			type(receipt["version"]) is int and receipt["version"] == 1 and
			transition.digest(receipt["manifest"]) == transition.digest(manifest), "HANDOFF_RECEIPT")
		progress = transition.validate_progress(receipt["progress"], manifest)
		require(progress["phase"] == "accepted", "HANDOFF_RECEIPT")
	except Refused:
		raise
	except (RuntimeError, ValueError, KeyError, TypeError):
		raise Refused("HANDOFF_RECEIPT") from None


def checked_configuration(manifest, old, new, active, evidence, *, active_side="next"):
	"""Bind the pre-handoff configuration to the existing review digests.

	The updater has already validated each descriptor's native semantics.
	This consumer checks the immutable evidence chain, not a new review.
	"""
	require(active_side in ("old", "next"), "HANDOFF_REVIEWS")
	try:
		configuration = evidence["configuration"]
		require(type(configuration) is dict and set(configuration) == set(CONFIGS) and
			all(valid_hex(value) for value in configuration.values()), "HANDOFF_CONFIGURATION")
		require(set(old) == set(new) == set(active) == set(LANGUAGES) and
			type(evidence["reviews"]) is dict and set(evidence["reviews"]) == set(LANGUAGES) and
			type(evidence["target"]) is dict and set(evidence["target"]) == set(LANGUAGES),
			"HANDOFF_REVIEWS")
		for lang in LANGUAGES:
			require(all(type(row) is dict and row.get("language") == lang
				for row in (old[lang], new[lang], active[lang])) and
				transition.digest(old[lang]) == manifest["old"][lang] and
				transition.digest(new[lang]) == manifest["next"][lang] and
				transition.digest(active[lang]) == manifest[active_side][lang], "HANDOFF_REVIEWS")
			reviews = evidence["reviews"][lang]
			require(type(reviews) is dict and set(reviews) == {"maintenance", "web", "reader"},
				"HANDOFF_REVIEW_EVIDENCE")
			for kind, key in (("maintenance", "review_sha256"), ("web", "web_deployment_sha256"),
					("reader", "reader_review_sha256")):
				row = reviews[kind]
				require(type(row) is dict and row.get("language") == lang and
					row.get("from") == manifest["from"] and row.get("to") == manifest["to"] and
					row.get("old") == manifest["old"][lang] and
					row.get("configuration") == configuration and
					transition.digest(row.get("candidate")) == transition.digest(evidence["target"][lang]) and
					"prepared_vendor" in row and transition.digest(row["prepared_vendor"]) == transition.digest(evidence["prepared_vendor"]) and
					transition.digest(row) == new[lang][key], "HANDOFF_REVIEW_EVIDENCE")
			require(reviews["web"] == (reviews["maintenance"] | {"kind": "web"}) and
				reviews["reader"] == (reviews["maintenance"] | {"kind": "reader",
					"web_deployment_sha256": new[lang]["web_deployment_sha256"]}),
				"HANDOFF_REVIEW_EVIDENCE")
		return configuration
	except Refused:
		raise
	except (ValueError, KeyError, TypeError, RecursionError):
		raise Refused("HANDOFF_REVIEW_EVIDENCE") from None


def checked_pending(updater, frozen, folder_name, expected_approval):
	# The existing updater has finished preparation, not started the
	# transition. A pointer is never independent approval by itself.
	pointer = json_record(updater, "pending.json")
	require(set(pointer) == {"kind", "folder", "runner", "approval"} and
		pointer["kind"] == "reviewed" and pointer["folder"] == folder_name and
		pointer["approval"] == expected_approval and type(pointer["runner"]) is dict and
		set(pointer["runner"]) == set(RUNNER_FILES) and
		all(valid_hex(value) for value in pointer["runner"].values()), "HANDOFF_PREPARATION")
	with directory("runner", frozen) as runner:
		require(all(digest(read_private(runner, name, MAX_EVIDENCE)) == pointer["runner"][name]
			for name in RUNNER_FILES), "HANDOFF_PREPARATION")


def load_prepared_handoff(*, state, updates, active, farm, predecessor, successor,
		expected_approval):
	"""Read the actual frozen updater inputs while the predecessor is live.

	The existing trusted adapter holds the Farm, updater and campaign
	locks, independently validates the reviewed staged code, and supplies
	the expected approval digest. Never interpret this type as completion.
	"""
	return _load_handoff(state=state, updates=updates, active=active, farm=farm,
		predecessor=predecessor, successor=successor, expected_approval=expected_approval,
		completed=False)


def load_completed_handoff(*, state, updates, active, farm, predecessor, successor,
		expected_approval):
	"""Read the actual accepted updater receipt and its frozen review inputs.

	Roots and expected digest must come from the existing authenticated
	delivery plan, never from arbitrary client paths or a search for a
	convenient successful receipt. Caller holds the exclusive Farm and
	campaign coordination locks. Do not call during a pending handoff.
	"""
	return _load_handoff(state=state, updates=updates, active=active, farm=farm,
		predecessor=predecessor, successor=successor, expected_approval=expected_approval,
		completed=True)


def _load_handoff(*, state, updates, active, farm, predecessor, successor,
		expected_approval, completed):
	pair(predecessor)
	pair(successor)
	require(valid_hex(expected_approval), "HANDOFF_APPROVAL")
	prove = GitHistory(farm)
	require(prove(predecessor, successor) is True, "HANDOFF_RELEASE")
	require(all(git(root, "rev-parse", "HEAD").stdout == sha.encode("ascii") + b"\n"
		for root, sha in zip((prove.farm, prove.core), successor if completed else predecessor)), "HANDOFF_RELEASE")
	try:
		with directory(canonical(state)) as campaign, directory(canonical(updates)) as updater, \
				directory(canonical(active)) as reviews:
			inventory = names(campaign, MAX_STATE_ENTRIES)
			require(not inventory & {transition.HOLD, transition.PROGRESS, "review-handoff.json"} and
				("pending.json" in names(updater, MAX_STATE_ENTRIES)) is (not completed),
				"HANDOFF_PENDING")
			if not completed and "completed-deployment-releases" in inventory:
				with directory("completed-deployment-releases", campaign) as receipts:
					require(expected_approval + ".json" not in names(receipts, MAX_STATE_ENTRIES),
						"HANDOFF_ALREADY_ACCEPTED")
			folder_name = predecessor[0] + "-" + successor[0]
			with directory(folder_name, updater) as frozen:
				manifest = validate_manifest(json_record(frozen, "release.json"), expected_approval)
				require(endpoints(manifest, "from") == predecessor and
					endpoints(manifest, "to") == successor, "HANDOFF_RELEASE")
				old = {lang: json_record(frozen, lang + "-previous.json", 16384)
					for lang in LANGUAGES}
				new = {lang: json_record(frozen, lang + "-review.json", 16384)
					for lang in LANGUAGES}
				evidence = json_record(frozen, "evidence.json", MAX_EVIDENCE)
				if not completed:
					checked_pending(updater, frozen, folder_name, expected_approval)
			if completed:
				with directory("completed-deployment-releases", campaign) as receipts:
					validate_accepted(json_record(receipts, expected_approval + ".json"), manifest)
			actual = {lang: json_record(reviews, lang + "-review.json", 16384)
				for lang in LANGUAGES}
			configuration = checked_configuration(manifest, old, new, actual, evidence,
				active_side="next" if completed else "old")
		return (CompletedHandoff if completed else PreparedHandoff)(predecessor, successor, expected_approval,
			tuple((lang, manifest["old"][lang]) for lang in LANGUAGES),
			tuple((lang, manifest["next"][lang]) for lang in LANGUAGES),
			tuple(sorted(configuration.items())))
	except (OSError, RuntimeError):
		raise Refused("HANDOFF_EVIDENCE_UNAVAILABLE") from None


def rotation_payload_digest(handoff, plan, predecessor_witness):
	"""Digest the finite operation payload, NOT the authority envelope.

	The common approval/journal binds this payload digest together with its
	own principal, policy, expiry, consent and operation identity. Actual
	reader contract values must independently come from the approved
	predecessor and successor SAPI/review observations, not this function.
	No grant is created by calculating the digest.
	"""
	require(type(handoff) is CompletedHandoff, "HANDOFF_BINDING")
	return _rotation_payload_digest(handoff, plan, predecessor_witness)


def prepared_rotation_payload_digest(prepared, plan, predecessor_witness, next_derivation, *, now):
	"""Commit the same payload before checkout; no consent is created.

	Fresh predecessor and independently verified staged PHP derivation
	are supplied by the existing adapter. Recovery recomputes from the
	actual accepted handoff, never from this prepared evidence object.
	"""
	require(type(prepared) is PreparedHandoff, "HANDOFF_PREPARATION")
	checked_plan(plan)
	classification, contract = preserved_opt_in(predecessor_witness, next_derivation,
		lang=plan.language, previous_review=dict(prepared.previous_reviews)[plan.language],
		next_review=dict(prepared.reviewed_reviews)[plan.language], now=now, recover_stale=plan.recover_stale)
	require(classification == ("recover" if plan.recover_stale else "rotate") and contract == plan.reviewed_contract,
		"HANDOFF_PREPARED_CONTRACT")
	return _rotation_payload_digest(prepared, plan, predecessor_witness)


def _rotation_payload_digest(handoff, plan, predecessor_witness):
	checked_plan(plan)
	require((plan.predecessor, plan.successor) == (handoff.predecessor, handoff.successor) and
		dict(handoff.configuration).get("LocalSettings_" + plan.language + ".php") ==
			plan.before_sha256, "HANDOFF_BINDING")
	witness_sha256 = predecessor_witness_digest(plan, predecessor_witness,
		dict(handoff.previous_reviews)[plan.language])
	return transition.digest({
		"type": ("wikidebates-graph-scope-recovery-payload-v1" if plan.recover_stale else
			"wikidebates-graph-scope-continuity-payload-v2"),
		"predecessor_witness_sha256": witness_sha256,
		"handoff": handoff.approval,
		"from": list(plan.predecessor),
		"to": list(plan.successor),
		"language": plan.language,
		"previous_review": dict(handoff.previous_reviews)[plan.language],
		"reviewed_review": dict(handoff.reviewed_reviews)[plan.language],
		"previous_contract": plan.previous_contract,
		"reviewed_contract": plan.reviewed_contract,
		"before_sha256": plan.before_sha256,
		"after_sha256": plan.after_sha256,
		"prior_rebinds": plan.prior_rebinds,
	})


def bound_recovery(handoff, plan, phase, receipt, observation, *,
		approved_payload_sha256, journal_payload_sha256):
	"""Read-only bridge from the accepted handoff to recovery decisions.

	Both payload values are authenticated facts from the same existing
	authority and journal, not caller-provided grants. They must match the
	actual plan, unlike comparing two opaque operation IDs alone.
	"""
	require(isinstance(observation, Observation), "HANDOFF_BINDING")
	expected = rotation_payload_digest(handoff, plan, observation.predecessor_witness)
	require(approved_payload_sha256 == expected == journal_payload_sha256,
		"HANDOFF_PAYLOAD_MISMATCH")
	return recovery_decision(plan, phase, receipt, observation)
