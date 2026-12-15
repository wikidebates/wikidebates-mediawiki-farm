"""Crash-window decisions with actual temporary receipt/configuration files.

No production writer or journal is exercised. Phase/authorization/SAPI
observations are synthetic inputs from the future authenticated adapter.
"""
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "maintenance"))
import graphScopeContinuity as scope
import graphScopeEvidence as evidence
import graphScopeRecovery as recovery
from testDeploymentGraphScopeContinuity import A, B, C, CONTRACTS, BASE, receipt
from testDeploymentGraphScopeEvidence import materialize, write_private


class RecoveryTests(unittest.TestCase):
	def setUp(self):
		self.before = BASE + scope.line(CONTRACTS[0])
		self.after = scope.replacement(self.before, CONTRACTS[0], CONTRACTS[1])
		self.plan = scope.Rotation("fr", A, B, CONTRACTS[0], CONTRACTS[1],
			scope.digest(self.before), scope.digest(self.after), 0, self.after)
		self.committed = receipt(self.before, old=CONTRACTS[0], new=CONTRACTS[1], release=B)
		self.prepared = replace(self.committed, committed=None)
		self.observation = recovery.Observation(
			installed=B, operation_digest="f" * 64, journal_operation_digest="f" * 64,
			authorized=True, review_matches=True, both_seals_current=True,
			cli_reader=CONTRACTS[1], fpm_reader=CONTRACTS[1],
			cli_scope=CONTRACTS[0], fpm_scope=CONTRACTS[0],
			live_configuration=self.before)

	def after_observation(self, **overrides):
		return replace(self.observation, **({
			"cli_scope": CONTRACTS[1], "fpm_scope": CONTRACTS[1],
			"live_configuration": self.after,
		} | overrides))

	def decide(self, phase, record, observation=None, plan=None):
		return recovery.recovery_decision(self.plan if plan is None else plan,
			phase, record, self.observation if observation is None else observation)

	def expect(self, phase, record, state, action=None, observation=None):
		self.assertEqual(self.decide(phase, record, observation),
			recovery.RecoveryDecision(state, action))

	def test_new_approved_operation_prepares_receipt(self):
		self.expect("approved", None, "ready", "prepare-receipt")

	def test_crash_after_prepare_before_journal_ack(self):
		self.expect("approved", self.prepared, "ready", "acknowledge-prepared")

	def test_only_prepared_phase_can_begin_single_replacement(self):
		self.expect("prepared", self.prepared, "ready", "begin-replacement")
		self.expect("prepared", None, "reconciliation-required")
		self.expect("prepared", self.committed, "reconciliation-required")

	def test_crash_after_attempt_claim_before_or_after_reverted_write(self):
		# The two situations are indistinguishable by bytes. Never replay.
		self.expect("attempted", self.prepared, "reconciliation-required")
		self.expect("attempted", self.committed, "reconciliation-required")
		self.expect("attempted", None, "reconciliation-required")

	def test_crash_after_replacement_before_commit_receipt(self):
		self.expect("attempted", self.prepared, "ready", "commit-receipt",
			self.after_observation())

	def test_crash_after_receipt_before_journal_ack(self):
		self.expect("attempted", self.committed, "ready", "acknowledge-committed",
			self.after_observation())

	def test_committed_operation_never_replaces_again(self):
		self.expect("committed", self.committed, "complete",
			observation=self.after_observation())
		self.expect("committed", self.prepared, "reconciliation-required",
			observation=self.after_observation())
		self.expect("committed", self.committed, "reconciliation-required")

	def test_unclaimed_after_bytes_and_missing_record_never_adopted(self):
		for phase in ("approved", "prepared"):
			for record in (None, self.prepared, self.committed):
				self.expect(phase, record, "reconciliation-required",
					observation=self.after_observation())
		self.expect("attempted", None, "reconciliation-required",
			observation=self.after_observation())

	def test_exhaustive_stage_receipt_and_byte_combinations(self):
		# For every observed before/after state and receipt, assert the
		# single allowable entry into the write path.
		for phase in recovery.PHASES:
			for record in (None, self.prepared, self.committed):
				for obs in (self.observation, self.after_observation()):
					decision = self.decide(phase, record, obs)
					expected = (phase == "prepared" and record is self.prepared and
						obs is self.observation)
					self.assertEqual(decision.action == "begin-replacement", expected)

	def test_no_overwrite_of_unrelated_config_changes(self):
		for phase in recovery.PHASES:
			obs = replace(self.observation, live_configuration=self.before + b"\n// changed\n")
			self.expect(phase, self.prepared, "configuration-diverged", observation=obs)

	def test_revoked_authority_never_finishes_or_restores(self):
		for phase in ("approved", "prepared"):
			self.expect(phase, self.prepared, "authorization-refused",
				observation=replace(self.observation, authorized=False))
		for phase in ("attempted", "committed"):
			self.expect(phase, self.committed, "reconciliation-required",
				observation=self.after_observation(authorized=False))
		self.expect("attempted", self.prepared, "reconciliation-required",
			observation=replace(self.observation, authorized=False))

	def test_exact_reader_and_review_required(self):
		for key, value in (("review_matches", False), ("cli_reader", CONTRACTS[0]),
				("fpm_reader", CONTRACTS[0])):
			self.expect("prepared", self.prepared, "review-mismatch",
				observation=replace(self.observation, **{key: value}))

	def test_pending_seals_do_not_trigger_writes_or_acks(self):
		self.expect("prepared", self.prepared, "pending-seals",
			observation=replace(self.observation, both_seals_current=False))
		self.expect("attempted", self.prepared, "pending-seals",
			observation=self.after_observation(both_seals_current=False))
		self.expect("committed", self.committed, "pending-seals",
			observation=self.after_observation(both_seals_current=False))

	def test_cli_fpm_disagreement_requires_fresh_observation(self):
		self.expect("prepared", self.prepared, "sapi-mismatch",
			observation=replace(self.observation, fpm_scope=False))
		self.expect("attempted", self.prepared, "sapi-mismatch",
			observation=self.after_observation(fpm_scope=CONTRACTS[0]))
		self.expect("committed", self.committed, "sapi-mismatch",
			observation=self.after_observation(cli_scope=CONTRACTS[0]))

	def test_operation_and_release_binding(self):
		for obs, reason in (
			(replace(self.observation, journal_operation_digest="e" * 64), "RECOVERY_OPERATION_MISMATCH"),
			(replace(self.observation, operation_digest="bad", journal_operation_digest="bad"),
				"RECOVERY_OPERATION_MISMATCH"),
			(replace(self.observation, installed=C), "RECOVERY_RELEASE_CHANGED"),
		):
			with self.assertRaisesRegex(scope.Refused, "^" + reason + "$"):
				self.decide("prepared", self.prepared, obs)
		with self.assertRaisesRegex(scope.Refused, "^RECOVERY_PHASE$"):
			self.decide("unrecognized", None)

	def test_exact_receipt_language_pins_hashes_and_literals(self):
		for key, value in (("language", "en"), ("farm", C[0]), ("core", A[1]),
				("before_sha256", "9" * 64), ("after_sha256", "9" * 64),
				("previous_contract", CONTRACTS[4]), ("reviewed_contract", CONTRACTS[4])):
			with self.subTest(key=key):
				with self.assertRaisesRegex(scope.Refused, "^RECOVERY_RECEIPT$"):
					self.decide("prepared", replace(self.prepared,
						prepared=self.prepared.prepared | {key: value}))
		for record in (replace(self.prepared, restored=True),
				replace(self.prepared, original=self.before + b"tampered"),
				replace(self.prepared, name="other")):
			with self.assertRaisesRegex(scope.Refused, "^RECOVERY_RECEIPT$"):
				self.decide("prepared", record)

	def test_invalid_committed_receipt_does_not_finish(self):
		for key in ("scope_enabled", "cli_fpm", "both_seals_current"):
			bad = replace(self.committed, committed=self.committed.committed | {key: False})
			with self.assertRaisesRegex(scope.Refused, "^RECEIPT_NOT_COMMITTED$"):
				self.decide("attempted", bad, self.after_observation())

	def test_inconsistent_plan_refused_even_without_a_receipt(self):
		for plan in (replace(self.plan, after_sha256="9" * 64),
				replace(self.plan, prior_rebinds=True),
				replace(self.plan, successor=A)):
			with self.assertRaisesRegex(scope.Refused, "^RECOVERY_PLAN$"):
				self.decide("approved", None, plan=plan)

	def test_fr_completed_en_resumes_without_second_fr_write(self):
		complete = self.decide("committed", self.committed, self.after_observation())
		en = recovery.RecoveryDecision("ready", "begin-replacement")
		self.assertEqual(recovery.next_language({"fr": complete, "en": en}), ("en", en))
		self.assertEqual(recovery.next_language({"fr": complete, "en": complete}),
			(None, recovery.RecoveryDecision("complete")))

	def test_unresolved_fr_blocks_en(self):
		en = recovery.RecoveryDecision("ready", "begin-replacement")
		for status in ("pending-seals", "sapi-mismatch", "reconciliation-required"):
			fr = recovery.RecoveryDecision(status)
			self.assertEqual(recovery.next_language({"fr": fr, "en": en}), ("fr", fr))

	def test_disabled_unchanged_are_not_new_scope_activations(self):
		en = recovery.RecoveryDecision("ready", "prepare-receipt")
		for status in ("disabled", "unchanged"):
			self.assertEqual(recovery.next_language(
				{"fr": recovery.RecoveryDecision(status), "en": en}), ("en", en))
		with self.assertRaisesRegex(scope.Refused, "^RECOVERY_LANGUAGES$"):
			recovery.next_language({"fr": en})


class RecoveryFileTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name).resolve()
		self.root.chmod(0o700)
		self.state = self.root / "state"
		self.state.mkdir(mode=0o700)
		self.config = self.root / "config.php"
		self.before = BASE + scope.line(CONTRACTS[0])
		self.after = scope.replacement(self.before, CONTRACTS[0], CONTRACTS[1])
		self.plan = scope.Rotation("fr", A, B, CONTRACTS[0], CONTRACTS[1],
			scope.digest(self.before), scope.digest(self.after), 0, self.after)
		self.record = receipt(self.before, old=CONTRACTS[0], new=CONTRACTS[1], release=B)
		self.activation = materialize(self.state, receipt(BASE, new=CONTRACTS[0]))
		write_private(self.config, self.before)

	def observe(self, scope_value):
		return recovery.Observation(B, "f" * 64, "f" * 64, True, True, True,
			CONTRACTS[1], CONTRACTS[1], scope_value, scope_value,
			self.config.read_bytes())

	def target(self):
		return evidence.load_target_receipt(self.state, "fr", B)

	def decide(self, phase, scope_value):
		return recovery.recovery_decision(self.plan, phase, self.target(), self.observe(scope_value))

	def prepare(self):
		folder = materialize(self.state, self.record)
		(folder / "committed.json").unlink()
		return folder

	def test_actual_absent_prepared_replaced_committed_readback(self):
		self.assertIsNone(self.target())
		self.assertEqual(self.decide("approved", CONTRACTS[0]).action, "prepare-receipt")
		folder = self.prepare()
		self.assertEqual(self.target(), replace(self.record, committed=None))
		self.assertEqual(self.decide("approved", CONTRACTS[0]).action, "acknowledge-prepared")
		self.assertEqual(self.decide("prepared", CONTRACTS[0]).action, "begin-replacement")
		self.assertEqual(self.decide("attempted", CONTRACTS[0]).state, "reconciliation-required")
		# Fixture models the one already claimed atomic write. The
		# recovery code does not perform it.
		candidate = self.root / "candidate.php"
		write_private(candidate, self.after)
		candidate.replace(self.config)
		self.assertEqual(self.decide("attempted", CONTRACTS[1]).action, "commit-receipt")
		write_private(folder / "committed.json", json.dumps(self.record.committed).encode())
		self.assertEqual(self.decide("attempted", CONTRACTS[1]).action, "acknowledge-committed")
		self.assertEqual(self.decide("committed", CONTRACTS[1]).state, "complete")
		self.assertEqual(evidence.load_history(self.state, "fr")[1], (self.record,))
		self.assertEqual(self.config.read_bytes(), self.after)

	def test_pending_target_never_counts_as_verified_history(self):
		self.prepare()
		self.assertIsNone(self.target().committed)
		with self.assertRaisesRegex(scope.Refused, "^RECEIPT_INCOMPLETE_OR_RESTORED$"):
			evidence.load_history(self.state, "fr")

	def test_unknown_candidate_and_restored_remnants_refuse(self):
		folder = self.prepare()
		for name in ("restored.json", "candidate.php", "restore.php"):
			with self.subTest(name=name):
				write_private(folder / name, b"{}")
				with self.assertRaisesRegex(scope.Refused, "^RECEIPT_INCOMPLETE_OR_RESTORED$"):
					self.target()
				(folder / name).unlink()

	def test_partial_original_only_receipt_refused(self):
		folder = self.prepare()
		(folder / "prepared.json").unlink()
		with self.assertRaisesRegex(scope.Refused, "^RECEIPT_INCOMPLETE_OR_RESTORED$"):
			self.target()

	def test_wrong_target_pins_and_tampered_backup_refused(self):
		folder = self.prepare()
		with self.assertRaisesRegex(scope.Refused, "^RECEIPT_TARGET_MISMATCH$"):
			evidence.load_target_receipt(self.state, "fr", (B[0], C[0]))
		write_private(folder / "original.php", self.before + b"changed")
		with self.assertRaisesRegex(scope.Refused, "^RECEIPT_TARGET_MISMATCH$"):
			self.target()

	def test_invalid_committed_file_is_not_prepared_state(self):
		folder = self.prepare()
		write_private(folder / "committed.json", b"null")
		with self.assertRaisesRegex(scope.Refused, "^RECEIPT_JSON$"):
			self.target()


if __name__ == "__main__":
	unittest.main()
