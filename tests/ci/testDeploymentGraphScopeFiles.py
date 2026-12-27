"""Real non-root file operations with temporary receipts and Git.

The journal, independent authority, seals and SAPI observations are fixtures.
No production path, privilege escalation, or real configuration execution.
"""
from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "maintenance"))
import graphScopeContinuity as scope
import graphScopeEvidence as evidence
import graphScopeFiles as files
import graphScopeHandoff as handoff
from graphScopeObservation import ScopeWitness
import graphScopeRecovery as recovery
from testDeploymentGraphScopeContinuity import A, B, CONTRACTS, BASE
from testDeploymentGraphScopeEvidence import git, write_private


class FileStepTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name).resolve()
		self.farm = self.root / "farm"
		self.state = self.root / "state"
		self.farm.mkdir(mode=0o700)
		self.state.mkdir(mode=0o700)
		git(self.farm, "init", "-q", "--initial-branch=main")
		self.plans = {}
		for name in handoff.CONFIGS:
			data = BASE + b"// " + name.encode() + b"\n"
			if name in ("LocalSettings_fr.php", "LocalSettings_en.php"):
				lang = name[14:16]
				old, new = CONTRACTS[:2] if lang == "fr" else CONTRACTS[2:4]
				data += scope.line(old)
				candidate = scope.replacement(data, old, new)
				self.plans[lang] = scope.Rotation(lang, A, B, old, new,
					scope.digest(data), scope.digest(candidate), 0, candidate)
			write_private(self.farm / name, data)
			(self.farm / name).chmod(0o644 if name.endswith("_fr.php") else 0o640)
		self.original = {name: (self.farm / name).read_bytes() for name in handoff.CONFIGS}
		self.handoff = handoff.CompletedHandoff(A, B, "a" * 64,
			(("fr", "b" * 64), ("en", "c" * 64)),
			(("fr", "d" * 64), ("en", "e" * 64)),
			tuple((k, scope.digest(v)) for k, v in sorted(self.original.items())))
		self.witnesses = {lang: ScopeWitness(lang, dict(self.handoff.previous_reviews)[lang],
			plan.previous_contract, plan.previous_contract, True, 42,
			"a" * 64, "b" * 64, "c" * 64, 1000) for lang, plan in self.plans.items()}
		self.phases = {lang: "approved" for lang in scope.LANGUAGES}
		self.sapi = {lang: plan.previous_contract for lang, plan in self.plans.items()}
		self.authorized = True
		self.sealed = True
		self.claims = []
		self.php = patch.object(files, "validate_php")
		self.php.start()
		self.addCleanup(self.php.stop)

	def target(self, lang="fr"):
		return self.farm / files.config_name(self.plans[lang])

	def receipt_folder(self, lang="fr"):
		return self.state / files.receipt_name(self.plans[lang])

	def receipt(self, lang="fr"):
		return evidence.load_target_receipt(self.state, lang, B)

	def observe(self, lang="fr", *, peer=True):
		plan = self.plans[lang]
		value = self.sapi[lang]
		observation = recovery.Observation(B, ("1" if lang == "fr" else "2") * 64,
			("1" if lang == "fr" else "2") * 64, self.authorized, True, self.sealed,
			plan.reviewed_contract, plan.reviewed_contract, value, value,
			self.target(lang).read_bytes(), self.witnesses[lang])
		payload = handoff.rotation_payload_digest(self.handoff, plan, self.witnesses[lang])
		fr = self.observe("fr") if lang == "en" and peer and self.phases["fr"] == "committed" else None
		return files.Binding(self.handoff, plan, self.phases[lang], observation, payload, payload, fr)

	def claim(self, binding):
		lang = binding.plan.language
		self.assertEqual(self.phases[lang], "prepared")
		self.claims.append(lang)
		self.phases[lang] = "attempted"
		return self.observe(lang)

	def step(self, lang="fr", *, observe=None, claim=None):
		return files.apply_file_step(farm=self.farm, state=self.state,
			observe=observe or (lambda: self.observe(lang)), claim_attempt=claim or self.claim)

	def reject(self, reason, **kwargs):
		with self.assertRaisesRegex(scope.Refused, "^" + reason + "$"):
			self.step(**kwargs)

	def prepare(self, lang="fr"):
		self.assertEqual(self.step(lang).state, "receipt-prepared")
		self.assertEqual(self.step(lang).action, "acknowledge-prepared")
		self.phases[lang] = "prepared"

	def finish(self, lang="fr"):
		self.sapi[lang] = self.plans[lang].reviewed_contract
		self.assertEqual(self.step(lang).state, "receipt-committed")
		self.assertEqual(self.step(lang).action, "acknowledge-committed")
		self.phases[lang] = "committed"
		self.assertEqual(self.step(lang).state, "complete")

	def rotate(self, lang="fr"):
		self.prepare(lang)
		self.assertEqual(self.step(lang).state, "replacement-written")
		self.finish(lang)

	def test_actual_prepared_atomic_replace_and_commit(self):
		before = self.target().stat()
		self.prepare()
		self.assertEqual(self.receipt().original, self.original[self.target().name])
		self.assertEqual(self.receipt_folder().stat().st_mode & 0o777, 0o700)
		for name in ("original.php", "prepared.json"):
			self.assertEqual((self.receipt_folder() / name).stat().st_mode & 0o777, 0o600)
		self.assertIsNone(self.receipt().committed)
		self.assertEqual(self.step().state, "replacement-written")
		after = self.target().stat()
		self.assertEqual(self.target().read_bytes(), self.plans["fr"].candidate)
		self.assertNotEqual(before.st_ino, after.st_ino)
		self.assertEqual((before.st_uid, before.st_gid, before.st_mode),
			(after.st_uid, after.st_gid, after.st_mode))
		self.assertIsNone(self.receipt().committed)
		self.assertEqual(self.step().state, "sapi-mismatch")
		self.finish()
		self.assertEqual(self.claims, ["fr"])
		self.assertEqual(self.target().stat().st_ino, after.st_ino)
		self.assertEqual(self.receipt().committed["scope_enabled"], True)
		self.assertEqual(self.target("en").read_bytes(), self.original[self.target("en").name])

	def test_preparation_does_not_repeat_existing_receipt(self):
		self.assertEqual(self.step().state, "receipt-prepared")
		before = (self.receipt_folder() / "prepared.json").stat().st_ino
		self.assertEqual(self.step().action, "acknowledge-prepared")
		self.assertEqual((self.receipt_folder() / "prepared.json").stat().st_ino, before)

	def test_lost_claim_never_replays_even_with_original_bytes(self):
		self.prepare()
		def lost(binding):
			self.claim(binding)
			raise OSError("lost response")
		self.reject("SCOPE_FILE_OPERATION_UNCERTAIN", claim=lost)
		self.assertEqual(self.target().read_bytes(), self.original[self.target().name])
		self.assertEqual(self.step().state, "reconciliation-required")
		self.assertEqual(self.claims, ["fr"])

	def test_lost_response_after_actual_rename_recovers_without_second_write(self):
		self.prepare()
		rename = os.replace
		def lost(*args, **kwargs):
			rename(*args, **kwargs)
			raise OSError("interrupted after rename")
		with patch.object(files.os, "replace", side_effect=lost):
			self.reject("SCOPE_FILE_OPERATION_UNCERTAIN")
		after = self.target().stat().st_ino
		self.assertEqual(self.target().read_bytes(), self.plans["fr"].candidate)
		self.finish()
		self.assertEqual(self.claims, ["fr"])
		self.assertEqual(self.target().stat().st_ino, after)

	def test_failed_rename_retains_candidate_and_refuses_retry(self):
		self.prepare()
		with patch.object(files.os, "replace", side_effect=OSError("interrupted")):
			self.reject("SCOPE_FILE_OPERATION_UNCERTAIN")
		self.assertEqual(self.target().read_bytes(), self.original[self.target().name])
		self.assertEqual((self.receipt_folder() / "candidate.php").read_bytes(),
			self.plans["fr"].candidate)
		self.reject("RECEIPT_INCOMPLETE_OR_RESTORED")
		self.assertEqual(self.claims, ["fr"])

	def test_claim_must_be_exact_and_durable_phase(self):
		self.prepare()
		def wrong(binding):
			claimed = self.claim(binding)
			return replace(claimed, journal_payload_sha256="9" * 64)
		self.reject("SCOPE_CLAIM_MISMATCH", claim=wrong)
		self.assertEqual(self.target().read_bytes(), self.original[self.target().name])

	def test_authority_revoked_after_claim_refuses_write(self):
		self.prepare()
		def revoked(binding):
			self.claim(binding)
			self.authorized = False
			return self.observe()
		self.reject("SCOPE_CLAIM_RECHECK", claim=revoked)
		self.assertEqual(self.target().read_bytes(), self.original[self.target().name])

	def test_unrelated_config_drift_during_claim_refuses_write(self):
		self.prepare()
		def changed(binding):
			self.claim(binding)
			(self.farm / "LocalSettings_de.php").write_bytes(b"changed")
			return self.observe()
		self.reject("SCOPE_OTHER_CONFIG_CHANGED", claim=changed)
		self.assertEqual(self.target().read_bytes(), self.original[self.target().name])

	def test_config_identity_drift_even_with_same_bytes(self):
		self.prepare()
		def changed(binding):
			self.claim(binding)
			other = self.farm / "new"
			write_private(other, self.target().read_bytes())
			other.chmod(0o644)
			info = self.target().stat()
			os.utime(other, ns=(info.st_atime_ns, info.st_mtime_ns))
			other.replace(self.target())
			return self.observe()
		self.reject("SCOPE_CLAIM_RECHECK", claim=changed)
		self.assertEqual(self.target().read_bytes(), self.original[self.target().name])

	def test_unrelated_configuration_change_before_preparation(self):
		(self.farm / "LocalSettings_de.php").write_bytes(b"changed")
		self.reject("SCOPE_OTHER_CONFIG_CHANGED")
		self.assertFalse(self.receipt_folder().exists())

	def test_tracked_target_never_modified(self):
		git(self.farm, "add", self.target().name)
		self.reject("SCOPE_CONFIG_TRACKED")
		self.assertFalse(self.receipt_folder().exists())

	def test_unsafe_metadata_and_hardlinks_refused(self):
		self.target().chmod(0o664)
		self.reject("SCOPE_CONFIG_METADATA")
		self.target().chmod(0o644)
		os.link(self.target(), self.root / "hardlink")
		self.reject("SCOPE_CONFIG_METADATA")

	def test_extended_metadata_refused(self):
		os.setxattr(self.target(), "user.scope-fixture", b"fixture")
		self.reject("SCOPE_CONFIG_METADATA")

	def test_symlink_refused_without_reading_or_replacing_target(self):
		outside = self.root / "outside.php"
		self.target().rename(outside)
		self.target().symlink_to(outside)
		self.reject("SCOPE_FILE_OPERATION_UNCERTAIN")
		self.assertEqual(outside.read_bytes(), self.original[self.target().name])

	def test_root_and_webroot_staging_refused(self):
		with patch.object(files.os, "geteuid", return_value=0):
			self.reject("SCOPE_NONROOT_REQUIRED")
		inside = self.farm / "state"
		inside.mkdir(mode=0o700)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_PRIVATE_STAGE$"):
			files.apply_file_step(farm=self.farm, state=inside,
				observe=self.observe, claim_attempt=self.claim)

	def test_php_refusal_before_any_receipt_or_replacement(self):
		with patch.object(files, "validate_php", side_effect=scope.Refused("SCOPE_PHP_CHECK")):
			self.reject("SCOPE_PHP_CHECK")
		self.assertFalse(self.receipt_folder().exists())
		self.assertEqual(self.claims, [])

	def test_authorization_and_seal_rechecked_before_preparation(self):
		def revoke(_):
			self.authorized = False
		with patch.object(files, "validate_php", side_effect=revoke):
			self.reject("SCOPE_OBSERVATION_CHANGED")
		self.assertFalse(self.receipt_folder().exists())

	def test_postcheck_required_before_committed_receipt(self):
		self.prepare()
		self.assertEqual(self.step().state, "replacement-written")
		self.sapi["fr"] = self.plans["fr"].reviewed_contract
		self.sealed = False
		self.assertEqual(self.step().state, "pending-seals")
		self.assertIsNone(self.receipt().committed)
		self.sealed = True
		self.authorized = False
		self.assertEqual(self.step().state, "reconciliation-required")
		self.assertIsNone(self.receipt().committed)

	def test_post_rename_sync_failure_cannot_create_committed_receipt(self):
		self.prepare()
		self.assertEqual(self.step().state, "replacement-written")
		self.sapi["fr"] = self.plans["fr"].reviewed_contract
		with patch.object(files, "sync_live", side_effect=OSError("directory sync failed")):
			self.reject("SCOPE_FILE_OPERATION_UNCERTAIN")
		self.assertIsNone(self.receipt().committed)
		self.finish()
		self.assertEqual(self.claims, ["fr"])

	def test_recovered_rename_is_synced_before_receipt_publication(self):
		self.prepare()
		rename = os.replace
		def interrupted(*args, **kwargs):
			rename(*args, **kwargs)
			raise OSError("lost response")
		with patch.object(files.os, "replace", side_effect=interrupted):
			self.reject("SCOPE_FILE_OPERATION_UNCERTAIN")
		self.sapi["fr"] = self.plans["fr"].reviewed_contract
		events = []
		sync = files.sync_live
		create = files.create_file
		def sync_checked(*args, **kwargs):
			result = sync(*args, **kwargs)
			events.append("live-synced")
			return result
		def create_checked(fd, name, data, **kwargs):
			if name == "committed.json":
				self.assertEqual(events, ["live-synced"])
				events.append("receipt")
			return create(fd, name, data, **kwargs)
		with patch.object(files, "sync_live", side_effect=sync_checked), \
				patch.object(files, "create_file", side_effect=create_checked):
			self.assertEqual(self.step().state, "receipt-committed")
		self.assertEqual(events, ["live-synced", "receipt"])
		self.assertEqual(self.claims, ["fr"])

	def test_prepared_ack_requires_receipt_durability(self):
		self.assertEqual(self.step().state, "receipt-prepared")
		with patch.object(files, "sync_existing", side_effect=OSError("receipt sync failed")):
			self.reject("SCOPE_FILE_OPERATION_UNCERTAIN")
		self.assertEqual(self.step().action, "acknowledge-prepared")
		self.assertEqual(self.claims, [])

	def test_substituted_historical_witness_blocks_actual_file_step(self):
		self.prepare()
		original = self.target().read_bytes()
		def substituted():
			binding = self.observe()
			witness = replace(binding.observation.predecessor_witness, epoch=43)
			return replace(binding, observation=replace(binding.observation,
				predecessor_witness=witness))
		self.reject("HANDOFF_PAYLOAD_MISMATCH", observe=substituted)
		self.assertEqual(self.target().read_bytes(), original)
		self.assertEqual(self.claims, [])

	def test_en_after_fr_uses_exact_committed_peer_and_preserves_fr_inode(self):
		self.rotate()
		info = self.target().stat()
		self.rotate("en")
		self.assertEqual(self.claims, ["fr", "en"])
		self.assertEqual(self.target().stat().st_ino, info.st_ino)
		self.assertEqual(self.target("en").read_bytes(), self.plans["en"].candidate)

	def test_en_cannot_adopt_unproved_changed_fr(self):
		self.rotate()
		self.reject("SCOPE_OTHER_CONFIG_CHANGED", lang="en",
			observe=lambda: self.observe("en", peer=False))
		self.assertFalse(self.receipt_folder("en").exists())

	def test_en_refuses_drift_after_fr_committed(self):
		self.rotate()
		self.target().write_bytes(self.plans["fr"].candidate + b"changed")
		self.reject("SCOPE_PEER_NOT_COMPLETE", lang="en")
		self.assertFalse(self.receipt_folder("en").exists())


class ProbeLifecycleTests(unittest.TestCase):
	def test_temporary_v2_probe_is_exact_and_removed_on_success_or_refusal(self):
		with tempfile.TemporaryDirectory() as tmp:
			farm = Path(tmp).resolve()
			transport = {"ips": ["127.0.0.1"]}
			args = dict(farm=farm, folder=farm, transport=transport, lang="fr", ip="127.0.0.1",
				expected_descriptor="a" * 64, identity_review="b" * 64)
			for invalidate in (False, True):
				def observe(**probe):
					path = farm / probe["probe_name"]
					self.assertEqual(path.stat().st_mode & 0o777, 0o600)
					data = path.read_text()
					self.assertNotIn(probe["token"], data)
					self.assertIn(scope.digest(probe["token"].encode()), data)
					self.assertEqual("opcache_invalidate" in data, invalidate)
					self.assertNotIn("LocalSettings_en.php", data)
					self.assertIn("GraphScopeContractEvidence::observe()", data)
					if invalidate:
						raise scope.Refused("TEST_REFUSAL")
					return {"observed": True}
				with patch.object(files.subprocess, "run",
						return_value=subprocess.CompletedProcess([], 0)), \
						patch.object(files, "observe_fpm_https", side_effect=observe):
					if invalidate:
						with self.assertRaisesRegex(scope.Refused, "^TEST_REFUSAL$"):
							files.guarded_fpm_observation(**args, invalidate=True)
					else:
						self.assertEqual(files.guarded_fpm_observation(**args), {"observed": True})
				self.assertEqual(list(farm.iterdir()), [])
			with patch.object(files.subprocess, "run",
					return_value=subprocess.CompletedProcess([], 1)):
				with self.assertRaisesRegex(scope.Refused, "^SCOPE_PROBE_SYNTAX$"):
					files.guarded_fpm_observation(**args)
			self.assertEqual(list(farm.iterdir()), [])


class PhpInvocationTests(unittest.TestCase):
	def test_checks_use_fixed_php_stdin_without_running_configuration(self):
		with patch.object(files.subprocess, "run",
				return_value=subprocess.CompletedProcess([], 0)) as run:
			files.validate_php(BASE)
		self.assertEqual(run.call_count, 2)
		self.assertEqual(run.call_args_list[0].args[0][:5],
			["/usr/bin/php", "-n", "-d", "extension=tokenizer", "-r"])
		self.assertEqual(run.call_args_list[1].args[0], ["/usr/bin/php", "-n", "-l"])
		for call in run.call_args_list:
			self.assertEqual(call.kwargs["input"], BASE)
			self.assertEqual(call.kwargs["timeout"], 5)

	def test_failed_tokenizer_or_lint_is_a_refusal(self):
		for codes in ([1], [0, 1]):
			with patch.object(files.subprocess, "run", side_effect=[
					subprocess.CompletedProcess([], code) for code in codes]):
				with self.assertRaisesRegex(scope.Refused, "^SCOPE_PHP_CHECK$"):
					files.validate_php(BASE)


if __name__ == "__main__":
	unittest.main()
