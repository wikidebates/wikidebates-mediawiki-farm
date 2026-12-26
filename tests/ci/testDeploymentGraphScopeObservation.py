"""Private scope observation pairing; actual native status is adapter evidence."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "maintenance"))
import graphScopeContinuity as scope
import graphScopeObservation as observation
from testDeploymentGraphScopeContinuity import A, B, BASE, CONTRACTS


NOW = 1000
REVIEWS = {"fr": "a" * 64, "en": "b" * 64}
OLD_REVIEW = "c" * 64
IDENTITIES = {"fr": "d" * 64, "en": "e" * 64}


def sapi(lang="fr", *, name="cli", descriptor=None, contract=None, value=None, at=NOW):
	contract = CONTRACTS[1] if contract is None else contract
	value = contract if value is None else value
	return {
		"format": "graph-scope-observation-v1", "language": lang, "sapi": name,
		"descriptor_sha256": REVIEWS[lang] if descriptor is None else descriptor,
		"contract": contract, "scope_value": value, "scope_enabled": value == contract,
		"epoch": 42, "observed_at": at, "identity_review": IDENTITIES[lang],
		"physical_sha256": "1" * 64, "instance_sha256": "2" * 64,
		"publication_rows": 0, "clean_fence": True,
	}


def paired(row=None, *, fpm=None, now=NOW):
	row = sapi() if row is None else row
	peer = row | {"sapi": "fpm-fcgi"} if fpm is None else fpm
	return observation.compare_sapis(row, peer, lang=row["language"],
		expected_descriptor=row["descriptor_sha256"], identity_review=IDENTITIES[row["language"]], now=now)


def derived(lang="fr", contract=CONTRACTS[1]):
	return {"format": "graph-scope-derived-v1", "language": lang,
		"descriptor_sha256": REVIEWS[lang], "contract": contract}


def native_status():
	return {
		"event": "dependency-observation", "format": "dependency-observation-v1",
		"action": "status", "authoritative": False, "coverage_certified": False,
		"readers_enabled": False, "ready": True, "generation_matches_observed": True,
		"build": None, "scope_storage": "owned", "seal": {
			"storage": "owned", "ready": True, "conflict": False, "matched_triggers": 15,
			"planner_current": True, "audit_parked": False, "binding_available": True,
		},
	}


def bracket(row, status=None):
	before = paired(row | {"observed_at": NOW - 2})
	after = paired(row | {"observed_at": NOW})
	return observation.bracket_seal(before, native_status() if status is None else status,
		after, observed_at=NOW - 1, now=NOW)


class ObservationTests(unittest.TestCase):
	def setUp(self):
		self.before = BASE + scope.line(CONTRACTS[0])
		self.after = BASE + scope.line(CONTRACTS[1])
		self.plan = scope.Rotation("fr", A, B, CONTRACTS[0], CONTRACTS[1],
			scope.digest(self.before), scope.digest(self.after), 0, self.after)
		self.old = paired(sapi(descriptor=OLD_REVIEW, contract=CONTRACTS[0]))
		self.witness = paired(sapi(value=CONTRACTS[0]))
		self.seals = {"fr": bracket(sapi(value=CONTRACTS[0])), "en": bracket(sapi("en"))}

	def recover(self, **overrides):
		args = dict(plan=self.plan, installed=B, operation_digest="f" * 64,
			journal_operation_digest="f" * 64, authorized=True, review_matches=True,
			witness=self.witness, expected_reviews=REVIEWS, predecessor_witness=self.old,
			seals=self.seals, live_configuration=self.before, now=NOW)
		return observation.recovery_observation(**(args | overrides))

	def test_native_derived_contract_binds_exact_descriptor_and_language(self):
		self.assertEqual(observation.derived_contract(derived(), "fr", REVIEWS["fr"]), CONTRACTS[1])
		for changed in ({"language": "en"}, {"descriptor_sha256": "0" * 64}, {"contract": True},
				{"format": "other"}, {"extra": "unexpected"}):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_DERIVATION$"):
				observation.derived_contract(derived() | changed, "fr", REVIEWS["fr"])

	def test_actual_prior_opt_in_and_disabled_unchanged(self):
		for old, expected in ((self.old, "rotate"),
				(replace(self.old, scope_value=False, scope_enabled=False), "disabled"),
				(replace(self.old, contract=CONTRACTS[1], scope_value=CONTRACTS[1]), "unchanged")):
			self.assertEqual(observation.preserved_opt_in(old, derived(), lang="fr",
				previous_review=OLD_REVIEW, next_review=REVIEWS["fr"], now=NOW),
				(expected, CONTRACTS[1]))

	def test_stale_literal_is_not_a_prior_activation(self):
		old = replace(self.old, scope_value=CONTRACTS[3], scope_enabled=False)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_PREDECESSOR_NOT_ENABLED$"):
			observation.preserved_opt_in(old, derived(), lang="fr", previous_review=OLD_REVIEW,
				next_review=REVIEWS["fr"], now=NOW)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_PREDECESSOR$"):
			observation.preserved_opt_in(self.old, derived(), lang="fr", previous_review=OLD_REVIEW,
				next_review=REVIEWS["fr"], now=NOW + 21)

	def test_cli_fpm_actual_scope_pair(self):
		self.assertEqual(self.witness.scope_value, CONTRACTS[0])
		self.assertFalse(self.witness.scope_enabled)
		self.assertEqual(self.witness.contract, CONTRACTS[1])
		self.assertEqual(paired(sapi(value=False)).scope_value, False)
		self.assertNotIn(CONTRACTS[1], repr(self.witness))

	def test_wrong_sapi_language_descriptor_or_identity_refused(self):
		row = sapi()
		for changed in ({"sapi": "cli"}, {"language": "en"}, {"descriptor_sha256": OLD_REVIEW},
				{"identity_review": IDENTITIES["en"]}, {"extra": True}, {"physical_sha256": "bad"}):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_SAPI_BINDING$"):
				paired(row, fpm=row | {"sapi": "fpm-fcgi"} | changed)

	def test_scope_physical_instance_and_epoch_divergence(self):
		row = sapi()
		for changed in ({"scope_value": False, "scope_enabled": False}, {"epoch": 43},
				{"physical_sha256": "3" * 64}, {"instance_sha256": "3" * 64},
				{"contract": CONTRACTS[3], "scope_value": CONTRACTS[3]}):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_SAPI_DIVERGED$"):
				paired(row, fpm=row | {"sapi": "fpm-fcgi"} | changed)

	def test_reject_malformed_literal(self):
		for value in (True, None, "*", 1, "bad"):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_SAPI_LITERAL$"):
				paired(sapi() | {"scope_value": value})

	def test_reject_dirty_fence_mismatched_flag_and_publication(self):
		for changed in ({"clean_fence": False}, {"scope_enabled": False}, {"epoch": 0},
				{"epoch": True}, {"publication_rows": 2}, {"publication_rows": True}):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_SAPI_FENCE$"):
				paired(sapi() | changed)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_SAPI_FENCE$"):
			paired(sapi(value=False) | {"publication_rows": 1})

	def test_freshness_boundary_and_future_refusal(self):
		self.assertEqual(paired(sapi(at=NOW - 20)).observed_at, NOW - 20)
		for time in (NOW - 21, NOW + 1, True):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_SAPI_STALE$"):
				paired(sapi(at=time))

	def test_seal_requires_native_status_and_all_predicates(self):
		self.assertTrue(observation.seal_current(native_status()))
		for changed in ({"event": "maintained"}, {"authoritative": True}, {"ready": False},
				{"generation_matches_observed": False}, {"build": {}}, {"scope_storage": "other"}):
			self.assertFalse(observation.seal_current(native_status() | changed))
		for key, value in (("ready", False), ("storage", "conflict"), ("matched_triggers", "15"),
				("planner_current", False), ("audit_parked", True), ("binding_available", False)):
			status = native_status()
			status["seal"][key] = value
			self.assertFalse(observation.seal_current(status))

	def test_seal_bracket_refuses_changing_epoch_or_binding_and_stale_call(self):
		before = paired(sapi(at=NOW - 2))
		after = paired(sapi())
		for changed in (replace(after, epoch=43), replace(after, physical_sha256="3" * 64),
				replace(after, observed_at=NOW - 3)):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_SEAL_BRACKET$"):
				observation.bracket_seal(before, native_status(), changed, observed_at=NOW - 1, now=NOW)
		for at in (NOW - 3, NOW + 1):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_SEAL_BRACKET$"):
				observation.bracket_seal(before, native_status(), after, observed_at=at, now=NOW)

	def test_recovery_projection_requires_both_fresh_seals(self):
		result = self.recover()
		self.assertTrue(result.both_seals_current)
		self.assertEqual(result.cli_scope, CONTRACTS[0])
		self.assertEqual(result.fpm_reader, CONTRACTS[1])
		self.assertEqual(result.predecessor_witness, self.old)
		bad = dict(self.seals)
		bad["en"] = bracket(sapi("en"), native_status() | {"ready": False})
		self.assertFalse(self.recover(seals=bad).both_seals_current)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_NATIVE_STATUS$"):
			self.recover(seals={"fr": self.seals["fr"]})

	def test_recovery_refuses_stale_or_wrong_language_seal(self):
		for bad in (replace(self.seals["en"], observed_at=NOW - 21), self.seals["fr"],
				replace(self.seals["en"], witness=replace(self.seals["en"].witness,
					descriptor_sha256=OLD_REVIEW))):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_NATIVE_STATUS$"):
				self.recover(seals=self.seals | {"en": bad})
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_NATIVE_STATUS$"):
			self.recover(seals=self.seals | {"fr": bracket(sapi(value=CONTRACTS[1]))})

	def test_recovery_refuses_changed_database_or_predecessor_opt_in(self):
		for old in (replace(self.old, physical_sha256="3" * 64),
				replace(self.old, instance_sha256="3" * 64),
				replace(self.old, scope_enabled=False),
				replace(self.old, scope_value=False), replace(self.old, observed_at=NOW + 1)):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_RUNTIME_BINDING$"):
				self.recover(predecessor_witness=old)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_RUNTIME_BINDING$"):
			self.recover(now=NOW + 21)


if __name__ == "__main__":
	unittest.main()
