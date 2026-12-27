"""Fixture-only tests of the exact scope transition and V1/V2 receipt shapes."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "maintenance"))
import graphScopeContinuity as scope

A = ("1" * 40, "a" * 40)
B = ("2" * 40, "b" * 40)
C = ("3" * 40, "b" * 40)  # Farm-only successor
D = ("4" * 40, "c" * 40)
CONTRACTS = tuple(x * 64 for x in "01234")
BASE = b"<?php\n$wgExample = 'unchanged';\n"
LANG = "fr"


def receipt(original, *, old=None, new, release=None, lang=LANG):
	p = {
		"language": lang, "before_sha256": scope.digest(original),
		"mtime_ns": 10, "atime_ns": 20, "mode": 0o644, "gid": 1000,
	}
	if old is None:
		name = "scope-activation-v1-" + lang
		candidate = original + scope.line(new)
	else:
		name = "scope-rebind-v1-" + release[0] + "-" + lang
		candidate = scope.replacement(original, old, new)
		p.update(previous_contract=old, reviewed_contract=new,
			farm=release[0], core=release[1])
	p["after_sha256"] = scope.digest(candidate)
	return scope.Receipt(name, original, p, {
		"language": lang, "scope_enabled": True, "cli_fpm": True,
		"both_seals_current": True,
	}, False)


def verified_successor(before, after):
	# Deliberately model the interface, not Git ancestry verification.
	# The real adapter must independently verify pins, ancestry and gitlink.
	ordered = (A, B, C, D)
	return ordered.index(before) < ordered.index(after)


class ScopeContinuityTests(unittest.TestCase):
	def setUp(self):
		self.activation = receipt(BASE, new=CONTRACTS[0])
		self.first = receipt(BASE + scope.line(CONTRACTS[0]),
			old=CONTRACTS[0], new=CONTRACTS[1], release=B)
		self.second = receipt(BASE + scope.line(CONTRACTS[1]),
			old=CONTRACTS[1], new=CONTRACTS[2], release=C)
		self.configuration = BASE + scope.line(CONTRACTS[2])
		self.args = dict(lang=LANG, activation=self.activation, activation_pair=A,
			receipts=[self.first, self.second], predecessor=C, next_release=D,
			reader_contract=CONTRACTS[2], scope_value=CONTRACTS[2],
			next_contract=CONTRACTS[3], configuration=self.configuration,
			expected_before_sha256=scope.digest(self.configuration),
			verify_successor=verified_successor)

	def plan(self, **changes):
		return scope.plan_rotation(**(self.args | changes))

	def reject(self, reason, **changes):
		with self.assertRaisesRegex(scope.Refused, "^" + reason + "$"):
			self.plan(**changes)

	def test_successive_legacy_receipts_in_either_order(self):
		for history in ([self.first, self.second], [self.second, self.first]):
			r = self.plan(receipts=history)
			self.assertEqual(r.prior_rebinds, 2)
			self.assertEqual(r.candidate, BASE + scope.line(CONTRACTS[3]))
			self.assertEqual(r.before_sha256, scope.digest(self.configuration))
			self.assertEqual(r.after_sha256, scope.digest(r.candidate))
			self.assertEqual((r.predecessor, r.successor), (C, D))
			self.assertNotIn("wgExample", repr(r))

	def test_first_rotation_and_unchanged_core_release(self):
		config = BASE + scope.line(CONTRACTS[0])
		r = self.plan(receipts=[], predecessor=A, next_release=B,
			reader_contract=CONTRACTS[0], scope_value=CONTRACTS[0],
			configuration=config, expected_before_sha256=scope.digest(config))
		self.assertEqual(r.prior_rebinds, 0)
		config = BASE + scope.line(CONTRACTS[1])
		r = self.plan(receipts=[self.first], predecessor=B, next_release=C,
			reader_contract=CONTRACTS[1], scope_value=CONTRACTS[1],
			configuration=config, expected_before_sha256=scope.digest(config))
		self.assertEqual(r.successor[1], r.predecessor[1])

	def test_runtime_neutral_successor_between_rotations(self):
		config = BASE + scope.line(CONTRACTS[1])
		r = self.plan(receipts=[self.first], predecessor=C,
			reader_contract=CONTRACTS[1], scope_value=CONTRACTS[1],
			configuration=config, expected_before_sha256=scope.digest(config))
		self.assertEqual(r.prior_rebinds, 1)
		self.assertEqual(r.predecessor, C)

	def test_no_new_opt_in_or_scope_reuse(self):
		for value in (False, True, None, "*", CONTRACTS[0]):
			with self.subTest(value=value):
				self.reject("SCOPE_NOT_ROTATABLE", scope_value=value)
		self.reject("SCOPE_NOT_ROTATABLE", next_contract=CONTRACTS[2])
		self.reject("CONTRACT_REUSE", next_contract=CONTRACTS[0])

	def test_stale_recovery_requires_explicit_mode_and_earlier_committed_lineage(self):
		config = BASE + scope.line(CONTRACTS[1]) + b"// independently reviewed edit\n"
		args = dict(receipts=[self.first], predecessor=C, reader_contract=CONTRACTS[2],
			scope_value=CONTRACTS[1], configuration=config,
			expected_before_sha256=scope.digest(config))
		self.reject("SCOPE_NOT_ROTATABLE", **args)
		plan = self.plan(**args, recover_stale=True)
		self.assertTrue(plan.recover_stale)
		self.assertEqual(plan.candidate, BASE + scope.line(CONTRACTS[3]) +
			b"// independently reviewed edit\n")
		self.reject("SCOPE_RECOVERY_LINEAGE", **(args | {"predecessor": B}), recover_stale=True)
		self.reject("SCOPE_NOT_ROTATABLE", **(args | {"scope_value": False}), recover_stale=True)
		self.reject("SCOPE_NOT_ROTATABLE", **(args | {"reader_contract": CONTRACTS[1]}), recover_stale=True)
		self.reject("HISTORY_DISCONNECTED", **(args | {"receipts": [self.first, self.second]}),
			recover_stale=True)

	def test_unrelated_current_config_edit_requires_new_plan(self):
		changed = self.configuration + b"\n$wgExample2 = true;\n"
		self.reject("CONFIG_CHANGED", configuration=changed)
		# A separately reviewed new byte hash can preserve that edit.
		r = self.plan(configuration=changed, expected_before_sha256=scope.digest(changed))
		self.assertEqual(r.candidate,
			BASE + scope.line(CONTRACTS[3]) + b"\n$wgExample2 = true;\n")

	def test_duplicate_or_nonliteral_assignment_refused(self):
		for config in (self.configuration + scope.line(CONTRACTS[2]),
				self.configuration + b"// wgWikidebatesNativeGraphScopedReadContract\n",
				BASE + b"$wgWikidebatesNativeGraphScopedReadContract = true;\n"):
			self.reject("SCOPE_ASSIGNMENT_NOT_UNIQUE",
				configuration=config, expected_before_sha256=scope.digest(config))

	def test_legacy_activation_hash_and_language_required(self):
		bad = replace(self.activation, prepared=self.activation.prepared |
			{"after_sha256": CONTRACTS[4]})
		self.reject("ACTIVATION_NOT_PROVEN", activation=bad)
		self.reject("INVALID_ACTIVATION", activation=replace(self.activation,
			name="scope-activation-v1-en"))
		bad = replace(self.first, committed=self.first.committed | {"language": "en"})
		self.reject("RECEIPT_NOT_COMMITTED", receipts=[bad, self.second])

	def test_missing_uncommitted_restored_or_tampered_receipt_refused(self):
		self.reject("ACTIVATION_NOT_PROVEN", receipts=[self.second])
		self.reject("HISTORY_DISCONNECTED", receipts=[self.first])
		for bad in (replace(self.first, restored=True), replace(self.first, committed={}),
				replace(self.first, original=self.first.original + b"tampered")):
			self.reject("RECEIPT_NOT_COMMITTED", receipts=[bad, self.second])
		bad = replace(self.first, prepared=self.first.prepared |
			{"after_sha256": CONTRACTS[4]})
		self.reject("HISTORY_NOT_PROVEN", receipts=[bad, self.second])

	def test_fork_duplicate_and_disconnected_history_refused(self):
		self.reject("HISTORY_NAME", receipts=[self.first, self.first, self.second])
		fork = receipt(BASE + scope.line(CONTRACTS[0]),
			old=CONTRACTS[0], new=CONTRACTS[4], release=D)
		self.reject("HISTORY_NOT_PROVEN", receipts=[self.first, self.second, fork])
		isolated = receipt(BASE + scope.line(CONTRACTS[3]),
			old=CONTRACTS[3], new=CONTRACTS[4], release=D)
		self.reject("HISTORY_DISCONNECTED", receipts=[self.first, self.second, isolated])

	def test_cycle_refused(self):
		cycle = receipt(BASE + scope.line(CONTRACTS[1]),
			old=CONTRACTS[1], new=CONTRACTS[0], release=C)
		self.reject("HISTORY_CYCLE", receipts=[self.first, cycle])

	def test_release_requires_ancestry_and_gitlink_verifier(self):
		self.reject("RELEASE_NOT_DESCENDANT", predecessor=B)
		self.reject("RELEASE_NOT_DESCENDANT", next_release=C)
		self.reject("RELEASE_NOT_DESCENDANT",
			verify_successor=lambda before, after: False)
		self.reject("RELEASE_NOT_DESCENDANT",
			verify_successor=lambda before, after: 1)
		bad = replace(self.second, prepared=self.second.prepared | {"farm": D[0]})
		self.reject("HISTORY_NOT_PROVEN", receipts=[self.first, bad])

	def test_bounded_input_and_hashes(self):
		self.reject("HISTORY_LIMIT", receipts=[self.first] * 129)
		self.reject("CONFIG_SIZE_OR_TYPE", configuration=b"x" * (scope.MAX_CONFIG + 1))
		self.reject("INVALID_RELEASE_PAIR", next_release=("bad", D[1]))
		self.reject("CONFIG_CHANGED", expected_before_sha256="bad")

	def test_separate_language_lineage(self):
		activation = receipt(BASE, new=CONTRACTS[0], lang="en")
		first = receipt(BASE + scope.line(CONTRACTS[0]),
			old=CONTRACTS[0], new=CONTRACTS[1], release=B, lang="en")
		second = receipt(BASE + scope.line(CONTRACTS[1]),
			old=CONTRACTS[1], new=CONTRACTS[2], release=C, lang="en")
		self.assertEqual(self.plan(lang="en", activation=activation,
			receipts=[first, second]).language, "en")
		self.reject("RECEIPT_NOT_COMMITTED", receipts=[first, second])
		self.reject("INVALID_ACTIVATION", lang="en")


if __name__ == "__main__":
	unittest.main()
