"""Read the actual Farm receipt format with real temporary Git and files.

Native reviews, CLI/FPM observations and independent approval are fixtures.
No production command, journal mutation or configuration replacement.
"""
from dataclasses import replace
import json
import fcntl
from pathlib import Path
import os
import runpy
import subprocess
from types import SimpleNamespace
import time
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "maintenance"))
import GraphReleaseTransition as transition
import graphScopeContinuity as scope
import graphScopeHandoff as handoff
import graphScopeFiles as files
import graphScopeDelivery as driver
from graphScopeObservation import ScopeWitness
import graphScopeRecovery as recovery
from testDeploymentGraphScopeContinuity import BASE, CONTRACTS, receipt
from testDeploymentGraphScopeObservation import sapi, native_status
from testDeploymentGraphScopeEvidence import git, write_private
from testGraphReleaseTransition import load, private, save


def record(path, value):
	write_private(path, json.dumps(value).encode())


def read(path):
	return json.loads(path.read_text())


class HandoffTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name).resolve()
		self.farm = self.root / "farm"
		self.core = self.farm / "extensions/Wikidebates"
		self.core.mkdir(parents=True)
		for root in (self.farm, self.core):
			git(root, "init", "-q", "--initial-branch=main")
		self.activation_pair = self.advance("activation")
		self.a = self.advance("predecessor")
		# Only the fixed derivation source set is needed in this Git fixture.
		self.staged_sources = {files.SCOPE_HELPER: b"<?php\n// fixture helper\n"}
		self.staged_sources.update({"extensions/Wikidebates/" + path:
			b"<?php\n// fixture " + path.encode() + b"\n" for path in files.CORE_DERIVATION})
		source_root = Path(__file__).resolve().parents[2]
		self.native_derivation = Path("/usr/bin/php").is_file() and all(
			(source_root / path).is_file() for path in self.staged_sources)
		if self.native_derivation:
			self.staged_sources = {path: (source_root / path).read_bytes() for path in self.staged_sources}
		for path, content in self.staged_sources.items():
			file = self.farm / path
			file.parent.mkdir(parents=True, exist_ok=True)
			write_private(file, content)
			git(self.core if path.startswith("extensions/") else self.farm, "add", str(file))
		self.b = self.advance("successor")
		self.state = private(self.root / "state")
		self.updates = private(self.root / "updates")
		self.active = private(self.root / "active")
		self.folder = private(self.updates / (self.a[0] + "-" + self.b[0]))
		self.before = BASE + scope.line(CONTRACTS[0])
		self.after = scope.replacement(self.before, CONTRACTS[0], CONTRACTS[1])
		self.plan = scope.Rotation("fr", self.a, self.b, CONTRACTS[0], CONTRACTS[1],
			scope.digest(self.before), scope.digest(self.after), 0, self.after)
		self.old = {lang: {"language": lang, "review_sha256": "1" * 64,
			"campaign_id": "a" * 32, "schema_sha256": {name: "1" * 64 for name in
				("wk_argument_graph_change", "wk_argument_graph_edge", "wk_argument_graph_page")},
			**{key: "b" * 64 for key in ("database_sha256", "capture_sha256",
				"producer_runtime_sha256", "maintenance_runtime_sha256",
				"maintenance_compatibility_sha256")}} for lang in scope.LANGUAGES}
		self.config_bytes = {name: BASE + b"// " + name.encode() + b"\n" for name in handoff.CONFIGS}
		self.config_bytes["LocalSettings_fr.php"] = self.before
		self.config_bytes["LocalSettings_en.php"] = BASE + scope.line(CONTRACTS[2])
		for name, data in self.config_bytes.items():
			write_private(self.farm / name, data)
		self.configuration = {name: scope.digest(data) for name, data in self.config_bytes.items()}
		self.manifest = {"version": 1, "from": dict(zip(("farm", "core"), self.a)),
			"to": dict(zip(("farm", "core"), self.b)),
			"old": {lang: transition.digest(self.old[lang]) for lang in scope.LANGUAGES}}
		targets = {lang: {"ready": True, "runtime_sha256": "2" * 64} for lang in scope.LANGUAGES}
		rows, self.new = {}, {}
		for lang in scope.LANGUAGES:
			maintenance = {"language": lang, "from": self.manifest["from"],
				"to": self.manifest["to"], "old": self.manifest["old"][lang],
				"configuration": self.configuration, "pins": {}, "candidate": targets[lang],
				"prepared_vendor": None, "operator": "fixture",
				"scope": "exact merged release with explicit command or interactive approval"}
			web = maintenance | {"kind": "web"}
			reader = maintenance | {"kind": "reader", "web_deployment_sha256": transition.digest(web)}
			rows[lang] = {"maintenance": maintenance, "web": web, "reader": reader}
			self.new[lang] = self.old[lang] | {"review_sha256": transition.digest(maintenance),
				"web_deployment_sha256": transition.digest(web),
				"reader_review_sha256": transition.digest(reader)}
			record(self.folder / (lang + "-previous.json"), self.old[lang])
			record(self.folder / (lang + "-review.json"), self.new[lang])
			record(self.active / (lang + "-review.json"), self.new[lang])
		self.manifest["next"] = {lang: transition.digest(self.new[lang]) for lang in scope.LANGUAGES}
		self.evidence = {"configuration": self.configuration, "dev": False, "prepared_vendor": None,
			"before": {}, "target": targets, "reviews": rows}
		self.evidence_file = self.folder / "evidence.json"
		record(self.evidence_file, self.evidence)
		record(self.folder / "release.json", self.manifest)
		self.approval = transition.digest(self.manifest)
		self.witness = ScopeWitness("fr", self.manifest["old"]["fr"], CONTRACTS[0],
			CONTRACTS[0], True, 42, "a" * 64, "b" * 64, "c" * 64, 1000)
		progress = {"version": 1, "approval": self.approval, "hold_id": "3" * 32, "phase": "accepted"}
		save(self.state / transition.PROGRESS, progress)
		save(self.state / transition.HOLD, {"version": 1, "id": progress["hold_id"]})
		# Exercise the shipped receipt publication/removal protocol. The
		# accepted phase itself models a completed native handoff.
		transition.finish(self.state, self.manifest, progress, load, save, private)
		self.completed = self.state / "completed-deployment-releases" / (self.approval + ".json")

	def advance(self, message):
		git(self.core, "commit", "-q", "--allow-empty", "-m", message)
		core = git(self.core, "rev-parse", "HEAD").stdout.decode().strip()
		git(self.farm, "update-index", "--add", "--cacheinfo", "160000," + core + ",extensions/Wikidebates")
		git(self.farm, "commit", "-q", "--allow-empty", "-m", message)
		return git(self.farm, "rev-parse", "HEAD").stdout.decode().strip(), core

	def observed(self, **overrides):
		args = dict(state=self.state, updates=self.updates, active=self.active, farm=self.farm,
			predecessor=self.a, successor=self.b, expected_approval=self.approval)
		return handoff.load_completed_handoff(**(args | overrides))

	def reject(self, reason, **overrides):
		with self.assertRaisesRegex(scope.Refused, "^" + reason + "$"):
			self.observed(**overrides)

	def before_handoff(self):
		# Model the actual --prepare boundary using real frozen records,
		# real local Git predecessor and the existing pointer protocol.
		self.accepted_bytes = self.completed.read_bytes()
		self.completed.unlink()
		git(self.farm, "checkout", "-q", "--detach", self.a[0])
		git(self.core, "checkout", "-q", "--detach", self.a[1])
		for lang in scope.LANGUAGES:
			record(self.active / (lang + "-review.json"), self.old[lang])
		runner = private(self.folder / "runner")
		hashes = {}
		for name in handoff.RUNNER_FILES:
			data = ("Fixture " + name).encode()
			write_private(runner / name, data)
			hashes[name] = scope.digest(data)
		self.pointer = {"kind": "reviewed", "folder": self.folder.name,
			"runner": hashes, "approval": self.approval}
		record(self.updates / "pending.json", self.pointer)
		self.derivation = {"format": "graph-scope-derived-v1", "language": "fr",
			"descriptor_sha256": self.manifest["next"]["fr"], "contract": CONTRACTS[1]}

	def prepared(self):
		return handoff.load_prepared_handoff(state=self.state, updates=self.updates,
			active=self.active, farm=self.farm, predecessor=self.a, successor=self.b,
			expected_approval=self.approval)

	def after_handoff(self):
		git(self.farm, "checkout", "-q", "--detach", self.b[0])
		git(self.core, "checkout", "-q", "--detach", self.b[1])
		for lang in scope.LANGUAGES:
			record(self.active / (lang + "-review.json"), self.new[lang])
		write_private(self.completed, self.accepted_bytes)
		(self.updates / "pending.json").unlink()


	def local_approve(self):
		self.before_handoff()
		prepared = self.prepared()
		self.payload = handoff.prepared_rotation_payload_digest(prepared, self.plan, self.witness,
			self.derivation, now=1000)
		self.operation = "7" * 64
		self.authorized = True
		self.sapi = self.plan.previous_contract
		files.record_local_scope_approval(updates=self.updates, farm=self.farm, state=self.state,
			prepared=prepared, plan=self.plan, witness=self.witness, next_derivation=self.derivation,
			operation=self.operation, approved_payload=self.payload, authorize=self.authorize_local,
			clock=lambda: 1000)
		self.after_handoff()

	def authorize_local(self, operation, payload):
		return self.authorized and operation == self.operation and payload == self.payload

	def local_recover(self):
		return files.recover_local_scope_plan(updates=self.updates, farm=self.farm, state=self.state,
			completed=self.observed(), lang="fr", operation=self.operation,
			approved_payload=self.payload, authorize=self.authorize_local)

	def local_step(self):
		completed = self.observed()
		def observe(plan, witness, phase):
			# Actual Git/receipt/config I/O; independent authority/SAPI and
			# seals are fixture observations, not live permissions.
			self.assertEqual(plan, self.plan)
			self.assertEqual(witness, self.witness)
			observation = recovery.Observation(self.b, self.operation, self.operation,
				self.authorized, True, True, plan.reviewed_contract, plan.reviewed_contract,
				self.sapi, self.sapi, (self.farm / "LocalSettings_fr.php").read_bytes(), witness)
			return files.Binding(self.observed(), plan, phase, observation, self.payload, self.payload)
		with patch.object(files, "validate_php"):
			return files.apply_local_scope_step(updates=self.updates, farm=self.farm, state=self.state,
				completed=completed, lang="fr", operation=self.operation, approved_payload=self.payload,
				authorize=self.authorize_local, observe=observe)



	def observed_step(self, **overrides):
		def cli(lang):
			contract = CONTRACTS[1] if lang == "fr" else CONTRACTS[3]
			value = self.sapi if lang == "fr" else CONTRACTS[2]
			return sapi(lang, descriptor=self.manifest["next"][lang],
				contract=contract, value=value) | {"identity_review": self.witness.identity_review,
				"physical_sha256": self.witness.physical_sha256,
				"instance_sha256": self.witness.instance_sha256}
		args = dict(updates=self.updates, farm=self.farm, state=self.state, active=self.active,
			predecessor=self.a, successor=self.b, expected_approval=self.approval,
			lang="fr", operation=self.operation, approved_payload=self.payload,
			authorize=self.authorize_local, cli=cli, fpm=lambda lang: cli(lang) | {"sapi": "fpm-fcgi"},
			native_status=lambda lang: native_status(), identities={l: self.witness.identity_review
				for l in scope.LANGUAGES}, clock=lambda: 1000)
		with patch.object(files, "validate_php"):
			return files.apply_observed_scope_step(**(args | overrides))

	def test_observed_step_reuses_actual_handoff_and_both_seals(self):
		self.local_approve()
		for expected in ("receipt-prepared", "journal-prepared", "replacement-written"):
			self.assertEqual(self.observed_step().state, expected)
		target = self.farm / "LocalSettings_fr.php"
		inode = target.stat().st_ino
		self.assertEqual(self.observed_step().state, "sapi-mismatch")
		self.sapi = CONTRACTS[1]
		for expected in ("receipt-committed", "journal-committed", "complete"):
			self.assertEqual(self.observed_step().state, expected)
		self.assertEqual(target.stat().st_ino, inode)
		self.assertEqual(target.read_bytes(), self.after)

	def test_observed_step_refuses_peer_seal_and_handoff_drift(self):
		self.local_approve()
		def stale_en(lang):
			status = native_status()
			if lang == "en":
				status["seal"]["planner_current"] = False
			return status
		self.assertEqual(self.observed_step(native_status=stale_en).state, "pending-seals")
		self.assertIsNone(files.load_target_receipt(self.state, "fr", self.b))
		def changed_review(lang):
			if lang == "en":
				record(self.active / "fr-review.json", self.old["fr"])
			return native_status()
		with self.assertRaises(scope.Refused):
			self.observed_step(native_status=changed_review)
		self.assertIsNone(files.load_target_receipt(self.state, "fr", self.b))



	def test_locked_runtime_step_recovers_lost_invalidation_without_second_write(self):
		self.local_approve()
		# Exercise the exact existing lock helper against disposable inodes.
		helper = runpy.run_path(str(Path(__file__).resolve().parents[2] /
			"maintenance/withFarmDeploymentLock.py"))
		lockdir = private(self.root / "locks")
		helper["LOCK_DIR"] = lockdir
		farm_fd = helper["acquire_lock"](lockdir)
		self.addCleanup(os.close, farm_fd)
		record(self.state / "campaign.json", {"fixture": True})
		fpm_value = self.plan.previous_contract
		invalidations = 0

		def cli(l):
			value = (self.plan.reviewed_contract if
				(self.farm / "LocalSettings_fr.php").read_bytes() == self.after
				else self.plan.previous_contract) if l == "fr" else CONTRACTS[2]
			return sapi(l, descriptor=self.manifest["next"][l],
				contract=CONTRACTS[1] if l == "fr" else CONTRACTS[3],
				value=value, at=int(time.time())) | {
				"identity_review": self.witness.identity_review,
				"physical_sha256": self.witness.physical_sha256,
				"instance_sha256": self.witness.instance_sha256}

		def callbacks(**kwargs):
			self.assertEqual(kwargs["campaign"], {"fixture": True})
			self.assertEqual(kwargs["fds"][0], farm_fd)
			for path in (self.updates / "updater.lock", self.state / "launcher.lock"):
				with path.open("rb") as competing:
					with self.assertRaises(BlockingIOError):
						fcntl.flock(competing.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
			return cli, lambda l: native_status()

		def fpm(**kwargs):
			nonlocal fpm_value, invalidations
			l = kwargs["lang"]
			if kwargs["invalidate"]:
				self.assertEqual(l, "fr")
				invalidations += 1
				if invalidations == 1:
					raise scope.Refused("LOST_INVALIDATION")
				fpm_value = self.plan.reviewed_contract
			row = cli(l)
			value = fpm_value if l == "fr" else row["scope_value"]
			return row | {"sapi": "fpm-fcgi", "scope_value": value,
				"scope_enabled": value == row["contract"]}

		def step():
			return files.apply_locked_scope_step(updates=self.updates, farm=self.farm,
				state=self.state, active=self.active, predecessor=self.a, successor=self.b,
				expected_approval=self.approval, lang="fr", operation=self.operation,
				approved_payload=self.payload, authorize=self.authorize_local,
				transport_folder=self.root, transport={}, selected_ips={"fr": "127.0.0.1",
					"en": "127.0.0.1"}, identities={l: self.witness.identity_review for l in scope.LANGUAGES})

		target = self.farm / "LocalSettings_fr.php"
		with patch.object(files, "__file__", str(self.farm / "maintenance/graphScopeFiles.py")), \
				patch.object(files.runpy, "run_path", return_value=helper), \
				patch.dict(os.environ, {"WD_FARM_DEPLOY_LOCK_MODE": "exclusive",
					"WD_FARM_DEPLOY_LOCK_FD": str(farm_fd)}), \
				patch.object(files, "native_scope_callbacks", side_effect=callbacks), \
				patch.object(files, "guarded_fpm_observation", side_effect=fpm), \
				patch.object(files, "validate_php"):
			self.assertEqual(step().state, "receipt-prepared")
			self.assertEqual(step().state, "journal-prepared")
			with self.assertRaisesRegex(scope.Refused, "^LOST_INVALIDATION$"):
				step()
			inode = target.stat().st_ino
			self.assertEqual(target.read_bytes(), self.after)
			self.assertEqual(self.local_recover()[2], "attempted")
			self.authorized = False
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_AUTHORIZATION$"):
				step()
			self.authorized = True
			other = self.farm / "LocalSettings_en.php"
			original = other.read_bytes()
			other.write_bytes(original + b"// drift\n")
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_OTHER_CONFIG_CHANGED$"):
				step()
			other.write_bytes(original)
			self.assertEqual(invalidations, 1)
			self.assertEqual(step().state, "receipt-committed")
			self.assertEqual(step().state, "journal-committed")
			self.assertEqual(step().state, "complete")
			self.assertEqual(invalidations, 2)
			self.assertEqual(target.stat().st_ino, inode)
			# A competing actual updater lock refuses, rather than waiting
			# or creating an independent lock or proceeding to native calls.
			with (self.updates / "updater.lock").open("rb") as lock:
				fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
				with self.assertRaisesRegex(scope.Refused, "^SCOPE_DELIVERY_LOCK$"):
					step()


	def test_local_approval_is_exact_fresh_and_not_recreated(self):
		self.before_handoff()
		prepared = self.prepared()
		payload = handoff.prepared_rotation_payload_digest(prepared, self.plan, self.witness,
			self.derivation, now=1000)
		args = dict(updates=self.updates, farm=self.farm, state=self.state,
			prepared=prepared, plan=self.plan, witness=self.witness, next_derivation=self.derivation,
			operation="7" * 64, approved_payload=payload, authorize=lambda o, p: True, clock=lambda: 1000)
		path = self.folder / files.local_phase_name("fr", "approved")
		for change in ({"approved_payload": "8" * 64}, {"authorize": lambda o, p: False},
				{"clock": lambda: 1021}):
			with self.assertRaises(scope.Refused):
				files.record_local_scope_approval(**(args | change))
			self.assertFalse(path.exists())
		ticks = iter((1000, 1021))
		with self.assertRaises(scope.Refused):
			files.record_local_scope_approval(**(args | {"clock": lambda: next(ticks)}))
		self.assertFalse(path.exists())
		files.record_local_scope_approval(**args)
		before = path.read_bytes()
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_ALREADY_RECORDED$"):
			files.record_local_scope_approval(**args)
		self.assertEqual(path.read_bytes(), before)

	def test_local_journal_recovers_plan_and_durable_file_steps(self):
		self.local_approve()
		self.assertEqual(self.local_recover(), (self.plan, self.witness, "approved"))
		self.assertEqual(self.local_step().state, "receipt-prepared")
		self.assertEqual(self.local_step().state, "journal-prepared")
		self.assertEqual(self.local_recover()[2], "prepared")
		self.assertEqual(self.local_step().state, "replacement-written")
		self.assertEqual(self.local_recover()[2], "attempted")
		target = self.farm / "LocalSettings_fr.php"
		inode = target.stat().st_ino
		self.assertEqual(self.local_step().state, "sapi-mismatch")
		self.sapi = self.plan.reviewed_contract
		self.assertEqual(self.local_step().state, "receipt-committed")
		self.assertEqual(self.local_step().state, "journal-committed")
		self.assertEqual(self.local_recover(), (self.plan, self.witness, "committed"))
		self.assertEqual(self.local_step().state, "complete")
		self.assertEqual(target.read_bytes(), self.after)
		self.assertEqual(target.stat().st_ino, inode)
		for phase in recovery.PHASES:
			path = self.folder / files.local_phase_name("fr", phase)
			self.assertEqual(path.stat().st_mode & 0o777, 0o600)
		for name in handoff.CONFIGS:
			if name != target.name:
				self.assertEqual((self.farm / name).read_bytes(), self.config_bytes[name])

	def test_local_bilingual_sequence_requires_durable_authorized_fr(self):
		self.before_handoff()
		prepared = self.prepared()
		self.payload = handoff.prepared_rotation_payload_digest(prepared, self.plan, self.witness,
			self.derivation, now=1000)
		self.operation, self.authorized, self.sapi = "7" * 64, True, CONTRACTS[0]
		en_before = self.config_bytes["LocalSettings_en.php"]
		en_after = scope.replacement(en_before, CONTRACTS[2], CONTRACTS[3])
		en_plan = scope.Rotation("en", self.a, self.b, CONTRACTS[2], CONTRACTS[3],
			scope.digest(en_before), scope.digest(en_after), 0, en_after)
		en_witness = ScopeWitness("en", self.manifest["old"]["en"], CONTRACTS[2],
			CONTRACTS[2], True, 42, "d" * 64, "e" * 64, "f" * 64, 1000)
		en_derivation = {"format": "graph-scope-derived-v1", "language": "en",
			"descriptor_sha256": self.manifest["next"]["en"], "contract": CONTRACTS[3]}
		en_operation = "8" * 64
		en_payload = handoff.prepared_rotation_payload_digest(prepared, en_plan, en_witness,
			en_derivation, now=1000)
		for plan, witness, derivation, operation, payload in (
			(self.plan, self.witness, self.derivation, self.operation, self.payload),
			(en_plan, en_witness, en_derivation, en_operation, en_payload)):
			files.record_local_scope_approval(updates=self.updates, farm=self.farm, state=self.state,
				prepared=prepared, plan=plan, witness=witness, next_derivation=derivation,
				operation=operation, approved_payload=payload, authorize=lambda o, p: True,
				clock=lambda: 1000)
		self.after_handoff()
		en_target = self.farm / "LocalSettings_en.php"
		fr_target = self.farm / "LocalSettings_fr.php"
		en_sapi = CONTRACTS[2]
		peer = None
		def authorize(o, p):
			return self.authorize_local(o, p) or (o == en_operation and p == en_payload)
		def observe(plan, witness, phase):
			observation = recovery.Observation(self.b, en_operation, en_operation,
				True, True, True, plan.reviewed_contract, plan.reviewed_contract,
				en_sapi, en_sapi, en_target.read_bytes(), witness)
			return files.Binding(self.observed(), plan, phase, observation, en_payload, en_payload, peer)
		def en_step():
			with patch.object(files, "validate_php"):
				return files.apply_local_scope_step(updates=self.updates, farm=self.farm, state=self.state,
					completed=self.observed(), lang="en", operation=en_operation,
					approved_payload=en_payload, authorize=authorize, observe=observe)
		def observed_en():
			def cli(lang):
				w = self.witness if lang == "fr" else en_witness
				contract = CONTRACTS[1] if lang == "fr" else CONTRACTS[3]
				value = self.sapi if lang == "fr" else en_sapi
				return sapi(lang, descriptor=self.manifest["next"][lang],
					contract=contract, value=value) | {"identity_review": w.identity_review,
					"physical_sha256": w.physical_sha256, "instance_sha256": w.instance_sha256}
			with patch.object(files, "validate_php"):
				return files.apply_observed_scope_step(updates=self.updates, farm=self.farm,
					state=self.state, active=self.active, predecessor=self.a, successor=self.b,
					expected_approval=self.approval, lang="en", operation=en_operation,
					approved_payload=en_payload, authorize=authorize, cli=cli,
					fpm=lambda lang: cli(lang) | {"sapi": "fpm-fcgi"},
					native_status=lambda lang: native_status(), identities={"fr": self.witness.identity_review,
						"en": en_witness.identity_review}, clock=lambda: 1000)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_PEER_PENDING$"):
			en_step()
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_PEER_PENDING$"):
			observed_en()
		self.assertIsNone(files.load_target_receipt(self.state, "en", self.b))
		for expected in ("receipt-prepared", "journal-prepared", "replacement-written"):
			self.assertEqual(self.local_step().state, expected)
		self.sapi = CONTRACTS[1]
		for expected in ("receipt-committed", "journal-committed", "complete"):
			self.assertEqual(self.local_step().state, expected)
		fr_inode = fr_target.stat().st_ino
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_PEER_PENDING$"):
			en_step()
		fr_observation = recovery.Observation(self.b, self.operation, self.operation,
			True, True, True, CONTRACTS[1], CONTRACTS[1], CONTRACTS[1], CONTRACTS[1],
			fr_target.read_bytes(), self.witness)
		peer = files.Binding(self.observed(), self.plan, "committed", fr_observation,
			self.payload, self.payload)
		self.authorized = False
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_AUTHORIZATION$"):
			en_step()
		self.authorized = True
		for expected in ("receipt-prepared", "journal-prepared", "replacement-written"):
			self.assertEqual(en_step().state, expected)
		en_sapi = CONTRACTS[3]
		for expected in ("receipt-committed", "journal-committed", "complete"):
			self.assertEqual(en_step().state, expected)
		self.assertEqual(observed_en().state, "complete")
		self.assertEqual(fr_target.stat().st_ino, fr_inode)
		self.assertEqual(fr_target.read_bytes(), self.after)
		self.assertEqual(en_target.read_bytes(), en_after)
		self.authorized = False
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_AUTHORIZATION$"):
			observed_en()

	def test_local_lost_claim_refuses_replacement_after_restart(self):
		self.local_approve()
		self.local_step()
		self.local_step()
		create = files.create_file
		def lose(fd, name, data, **kwargs):
			result = create(fd, name, data, **kwargs)
			if name == files.local_phase_name("fr", "attempted"):
				raise OSError("lost durable claim response")
			return result
		with patch.object(files, "create_file", side_effect=lose):
			with self.assertRaises(scope.Refused):
				self.local_step()
		self.assertEqual(self.local_recover()[2], "attempted")
		self.assertEqual(self.local_step().state, "reconciliation-required")
		self.assertEqual((self.farm / "LocalSettings_fr.php").read_bytes(), self.before)

	def test_local_revoked_approval_and_corrupt_markers_refuse(self):
		self.local_approve()
		self.authorized = False
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_AUTHORIZATION$"):
			self.local_step()
		self.authorized = True
		path = self.folder / files.local_phase_name("fr", "attempted")
		record(path, {"version": 1})
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_HISTORY$"):
			self.local_step()
		path.unlink()
		approved = self.folder / files.local_phase_name("fr", "approved")
		row = read(approved)
		record(approved, row | {"witness": row["witness"] | {"epoch": 43}})
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_PLAN$"):
			self.local_step()
		self.assertEqual((self.farm / "LocalSettings_fr.php").read_bytes(), self.before)

	def test_local_lost_response_after_rename_does_not_repeat_write(self):
		self.local_approve()
		self.local_step()
		self.local_step()
		rename = os.replace
		def lost(*args, **kwargs):
			rename(*args, **kwargs)
			raise OSError("lost replacement response")
		with patch.object(files.os, "replace", side_effect=lost):
			with self.assertRaises(scope.Refused):
				self.local_step()
		target = self.farm / "LocalSettings_fr.php"
		inode = target.stat().st_ino
		self.assertEqual(self.local_recover()[2], "attempted")
		self.sapi = self.plan.reviewed_contract
		self.assertEqual(self.local_step().state, "receipt-committed")
		self.assertEqual(self.local_step().state, "journal-committed")
		self.assertEqual(self.local_step().state, "complete")
		self.assertEqual(target.stat().st_ino, inode)
		self.assertEqual(target.read_bytes(), self.after)

	def test_prepared_payload_matches_actual_accepted_handoff(self):
		self.before_handoff()
		prepared = self.prepared()
		self.assertIs(type(prepared), handoff.PreparedHandoff)
		payload = handoff.prepared_rotation_payload_digest(prepared, self.plan, self.witness,
			self.derivation, now=1000)
		with self.assertRaisesRegex(scope.Refused, "^HANDOFF_BINDING$"):
			handoff.rotation_payload_digest(prepared, self.plan, self.witness)
		self.reject("HANDOFF_RELEASE")
		self.after_handoff()
		self.assertEqual(payload, handoff.rotation_payload_digest(self.observed(), self.plan, self.witness))
		with self.assertRaisesRegex(scope.Refused, "^HANDOFF_RELEASE$"):
			self.prepared()

	def test_preparation_refuses_pointer_drift_started_transition_or_active_review_change(self):
		self.before_handoff()
		for altered in (self.pointer | {"approval": "7" * 64},
				self.pointer | {"folder": "other"}, self.pointer | {"runner": {}},
				self.pointer | {"kind": "static"}):
			record(self.updates / "pending.json", altered)
			with self.assertRaisesRegex(scope.Refused, "^HANDOFF_PREPARATION$"):
				self.prepared()
		record(self.updates / "pending.json", self.pointer)
		runner_file = self.folder / "runner" / handoff.RUNNER_FILES[0]
		original = runner_file.read_bytes()
		write_private(runner_file, b"changed")
		with self.assertRaisesRegex(scope.Refused, "^HANDOFF_PREPARATION$"):
			self.prepared()
		write_private(runner_file, original)
		for name in (transition.HOLD, transition.PROGRESS, "review-handoff.json"):
			path = self.state / name
			path.symlink_to(self.root / "missing")
			with self.assertRaisesRegex(scope.Refused, "^HANDOFF_PENDING$"):
				self.prepared()
			path.unlink()
		record(self.active / "en-review.json", self.new["en"])
		with self.assertRaisesRegex(scope.Refused, "^HANDOFF_REVIEWS$"):
			self.prepared()
		record(self.active / "en-review.json", self.old["en"])
		write_private(self.completed, self.accepted_bytes)
		with self.assertRaisesRegex(scope.Refused, "^HANDOFF_ALREADY_ACCEPTED$"):
			self.prepared()

	def test_prepared_payload_requires_fresh_actual_opt_in_and_reviewed_derivation(self):
		self.before_handoff()
		prepared = self.prepared()
		def compute(witness=self.witness, derivation=self.derivation, now=1000):
			return handoff.prepared_rotation_payload_digest(prepared, self.plan, witness,
				derivation, now=now)
		for witness, derivation, now in (
				(self.witness, self.derivation, 1021),
				(replace(self.witness, scope_value=False, scope_enabled=False), self.derivation, 1000),
				(self.witness, self.derivation | {"descriptor_sha256": self.manifest["old"]["fr"]}, 1000),
				(self.witness, self.derivation | {"contract": CONTRACTS[2]}, 1000)):
			with self.assertRaises(scope.Refused):
				compute(witness, derivation, now)

	def test_read_only_preparation_builds_plan_from_actual_bytes_and_lineage(self):
		self.before_handoff()
		activation = receipt(BASE, new=CONTRACTS[0])
		folder = private(self.state / activation.name)
		write_private(folder / "original.php", activation.original)
		record(folder / "prepared.json", activation.prepared)
		record(folder / "committed.json", activation.committed)
		args = dict(farm=self.farm, state=self.state, updates=self.updates, active=self.active,
			predecessor=self.a, successor=self.b, expected_approval=self.approval,
			lang="fr", activation_pair=self.a, witness=self.witness,
			next_derivation=self.derivation, now=1000)
		before = {name: (self.farm / name).read_bytes() for name in handoff.CONFIGS}
		plan, payload = files.prepare_rotation(**args)
		self.assertEqual(plan, self.plan)
		self.assertEqual(payload, handoff.prepared_rotation_payload_digest(self.prepared(), plan,
			self.witness, self.derivation, now=1000))
		self.assertEqual(before, {name: (self.farm / name).read_bytes() for name in handoff.CONFIGS})
		self.assertFalse((self.state / ("scope-rebind-v1-" + self.b[0] + "-fr")).exists())
		path = self.farm / "LocalSettings_en.php"
		write_private(path, b"<?php\n// Changed peer\n")
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_CONFIG_CHANGED$"):
			files.prepare_rotation(**args)
		write_private(path, before[path.name])
		self.after_handoff()
		self.assertEqual(payload, handoff.rotation_payload_digest(self.observed(), plan, self.witness))

	def test_driver_checks_exact_git_sources_before_using_inherited_lock(self):
		source_root = Path(__file__).resolve().parents[2]
		paths = (driver.SCRIPT, "maintenance/graphScopeFiles.py", "maintenance/graphScopeContinuity.py",
			"maintenance/graphScopeEvidence.py", "maintenance/graphScopeHandoff.py",
			"maintenance/graphScopeObservation.py", "maintenance/graphScopeRecovery.py",
			"maintenance/GraphReleaseTransition.py")
		for path in paths:
			file = self.farm / path
			file.parent.mkdir(parents=True, exist_ok=True)
			write_private(file, (source_root / path).read_bytes())
			git(self.farm, "add", path)
		target = self.advance("driver")
		stage = private(private(self.updates / (self.a[0] + "-" + target[0])) / "candidate")
		for path in paths:
			file = stage / path
			file.parent.mkdir(parents=True, exist_ok=True)
			write_private(file, (source_root / path).read_bytes())
		helper = runpy.run_path(str(source_root / "maintenance/withFarmDeploymentLock.py"))
		lockdir = private(self.root / "driver-locks")
		helper["LOCK_DIR"] = lockdir
		fd = helper["acquire_lock"](lockdir)
		self.addCleanup(os.close, fd)
		args = {"farm": self.farm, "updates": self.updates, "predecessor": self.a, "successor": target}
		with patch.object(driver, "__file__", str(stage / driver.SCRIPT)), \
				patch.object(driver.runpy, "run_path", return_value=helper), \
				patch.dict(os.environ, {"WD_FARM_DEPLOY_LOCK_MODE": "exclusive", "WD_FARM_DEPLOY_LOCK_FD": str(fd)}):
			self.assertEqual(driver.source_and_fd(args, "propose"), (stage, fd))
			(stage / paths[1]).write_bytes(b"tampered")
			with self.assertRaisesRegex(scope.Refused, "SCOPE_DRIVER_SOURCE"):
				driver.source_and_fd(args, "propose")

	def test_locked_prepared_entry_uses_exact_candidate_and_independent_consent(self):
		self.before_handoff()
		stage = private(self.folder / "candidate")
		for path, content in self.staged_sources.items():
			file = stage / path
			file.parent.mkdir(parents=True, exist_ok=True)
			write_private(file, content)
		if self.native_derivation:
			# Actual shipped PHP and exact Git fixture blobs in CI, no MW boot.
			native = files.derive_staged_scope(self.farm, self.updates, self.prepared(), "fr")
			self.assertTrue(scope.valid_hex(native["contract"]))
			self.assertEqual(native["descriptor_sha256"], self.manifest["next"]["fr"])
			probe = files.guarded_probe_source("fr", ["127.0.0.1"], "a" * 64,
				int(time.time()) + 90, staged_evidence=stage / files.SCOPE_HELPER)
			lint = subprocess.run(["/usr/bin/php", "-n", "-l"], input=probe,
				stdout=subprocess.PIPE, stderr=subprocess.PIPE)
			self.assertEqual(lint.returncode, 0)
		activation = receipt(BASE, new=CONTRACTS[0])
		anchor = private(self.state / activation.name)
		write_private(anchor / "original.php", activation.original)
		record(anchor / "prepared.json", activation.prepared)
		record(anchor / "committed.json", activation.committed)
		record(self.state / "campaign.json", {"fixture": True})
		helper = runpy.run_path(str(Path(__file__).resolve().parents[2] /
			"maintenance/withFarmDeploymentLock.py"))
		lockdir = private(self.root / "locks")
		helper["LOCK_DIR"] = lockdir
		farm_fd = helper["acquire_lock"](lockdir)
		self.addCleanup(os.close, farm_fd)
		wall = int(time.time())
		epoch = 42
		def cli(l):
			value = CONTRACTS[0] if l == "fr" else CONTRACTS[2]
			return sapi(l, descriptor=self.manifest["old"][l],
				contract=CONTRACTS[2] if l == "fr" else CONTRACTS[3],
				value=value, at=int(time.time())) | {
				"epoch": epoch,
				"identity_review": self.witness.identity_review,
				"physical_sha256": self.witness.physical_sha256,
				"instance_sha256": self.witness.instance_sha256}
		def callbacks(**kwargs):
			self.assertEqual(kwargs["staged_evidence"], stage / files.SCOPE_HELPER)
			self.assertEqual(kwargs["fds"][0], farm_fd)
			for path in (self.updates / "updater.lock", self.state / "launcher.lock"):
				with path.open("rb") as competing:
					with self.assertRaises(BlockingIOError):
						fcntl.flock(competing.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
			return cli, lambda l: native_status()
		def web(**kwargs):
			self.assertEqual(kwargs["staged_evidence"], stage / files.SCOPE_HELPER)
			self.assertFalse(kwargs.get("invalidate", False))
			return cli(kwargs["lang"]) | {"sapi": "fpm-fcgi"}
		real_run = subprocess.run
		def run(argv, **kwargs):
			if argv[0] != "/usr/bin/php":
				return real_run(argv, **kwargs)
			self.assertEqual(argv, ["/usr/bin/php", "-n", "-r", files.STAGED_DERIVE])
			self.assertEqual(kwargs["cwd"], stage)
			self.assertEqual(json.loads(kwargs["input"]), {"language": "fr", "review": self.new["fr"]})
			return SimpleNamespace(returncode=0, stdout=json.dumps(self.derivation).encode())
		calls, approved_payload = [], None
		def consent(op, payload):
			calls.append((op, payload))
			return self.authorized and op == "7" * 64 and payload == approved_payload
		args = dict(updates=self.updates, farm=self.farm, state=self.state, active=self.active,
			predecessor=self.a, successor=self.b, expected_approval=self.approval, lang="fr",
			activation_pair=self.activation_pair, operation="7" * 64, authorize=consent,
			transport_folder=self.root, transport={}, selected_ips={l: "127.0.0.1" for l in scope.LANGUAGES},
			identities={l: self.witness.identity_review for l in scope.LANGUAGES}, recover_stale=True)
		target = self.farm / "LocalSettings_fr.php"
		with patch.object(files, "__file__", str(stage / "maintenance/graphScopeFiles.py")), \
				patch.object(files.runpy, "run_path", return_value=helper), \
				patch.dict(os.environ, {"WD_FARM_DEPLOY_LOCK_MODE": "exclusive",
					"WD_FARM_DEPLOY_LOCK_FD": str(farm_fd)}), \
				patch.object(files, "native_scope_callbacks", side_effect=callbacks), \
				patch.object(files, "guarded_fpm_observation", side_effect=web), \
				patch.object(files.subprocess, "run", side_effect=run), \
				patch.object(files.time, "time", side_effect=lambda: wall):
			self.authorized = False
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_LOCAL_AUTHORIZATION$"):
				files.prepare_locked_scope_step(**args)
			self.assertFalse((self.folder / "scope-fr-approved.json").exists())
			proposal = files.prepare_locked_scope_step(**(args | {"authorize": None}))
			self.assertTrue(proposal["plan"]["recover_stale"])
			self.assertFalse((self.folder / "scope-fr-approved.json").exists())
			approved_payload = proposal["payload"]
			# Actual owner consent can arrive later. The same historical
			# exact proposal is committed only after a new clean bracket.
			wall += 90
			epoch += 2
			self.authorized = True
			source = stage / files.SCOPE_HELPER
			source.write_bytes(source.read_bytes() + b"// tampered\n")
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_STAGED_SOURCE$"):
				files.prepare_locked_scope_step(**args, proposal=proposal)
			source.write_bytes(self.staged_sources[files.SCOPE_HELPER])
			with self.assertRaises(scope.Refused):
				files.prepare_locked_scope_step(**args, proposal=proposal | {"payload": "9" * 64})
			self.assertEqual(files.prepare_locked_scope_step(**args, proposal=proposal), "approved")
			approved = read(self.folder / "scope-fr-approved.json")
			self.assertTrue(approved["plan"]["recover_stale"])
			self.assertTrue(all(op == "7" * 64 for op, _ in calls))
			self.assertEqual(approved["payload"], calls[-1][1])
			self.assertEqual(files.json_bytes(approved), files.json_bytes(proposal))
			before_marker = (self.folder / "scope-fr-approved.json").stat()
			self.assertEqual(files.prepare_locked_scope_step(**args, proposal=proposal, reuse_approved=True), "approved")
			after_marker = (self.folder / "scope-fr-approved.json").stat()
			self.assertEqual((before_marker.st_ino, before_marker.st_mtime_ns),
				(after_marker.st_ino, after_marker.st_mtime_ns))
			self.assertEqual(target.read_bytes(), self.before)

	def test_stale_recovery_full_handoff_reuses_one_writer_and_exact_independent_payload(self):
		self.before_handoff()
		activation = receipt(BASE, new=CONTRACTS[0])
		folder = private(self.state / activation.name)
		write_private(folder / "original.php", activation.original)
		record(folder / "prepared.json", activation.prepared)
		record(folder / "committed.json", activation.committed)
		self.witness = replace(self.witness, contract=CONTRACTS[2], scope_enabled=False)
		args = dict(farm=self.farm, state=self.state, updates=self.updates, active=self.active,
			predecessor=self.a, successor=self.b, expected_approval=self.approval,
			lang="fr", activation_pair=self.activation_pair, witness=self.witness,
			next_derivation=self.derivation, now=1000)
		with self.assertRaises(scope.Refused):
			files.prepare_rotation(**args)
		self.plan, self.payload = files.prepare_rotation(**args, recover_stale=True)
		self.assertTrue(self.plan.recover_stale)
		self.operation, self.authorized, self.sapi = "7" * 64, False, self.plan.previous_contract
		prepared = self.prepared()
		approval = dict(updates=self.updates, farm=self.farm, state=self.state, prepared=prepared,
			plan=self.plan, witness=self.witness, next_derivation=self.derivation,
			operation=self.operation, approved_payload=self.payload, authorize=self.authorize_local,
			clock=lambda: 1000)
		with self.assertRaises(scope.Refused):
			files.record_local_scope_approval(**approval)
		self.authorized = True
		files.record_local_scope_approval(**approval)
		self.after_handoff()
		self.assertEqual(handoff.rotation_payload_digest(self.observed(), self.plan, self.witness),
			self.payload)
		for expected in ("receipt-prepared", "journal-prepared", "replacement-written"):
			self.assertEqual(self.observed_step().state, expected)
		target = self.farm / "LocalSettings_fr.php"
		inode = target.stat().st_ino
		self.assertEqual(self.observed_step().state, "sapi-mismatch")
		self.sapi = CONTRACTS[1]
		for expected in ("receipt-committed", "journal-committed", "complete"):
			self.assertEqual(self.observed_step().state, expected)
		self.assertEqual(target.stat().st_ino, inode)
		self.assertEqual(target.read_bytes(), self.after)

	def test_actual_completed_receipt_and_frozen_manifest(self):
		result = self.observed()
		self.assertEqual((result.predecessor, result.successor), (self.a, self.b))
		self.assertEqual(result.approval, self.approval)
		self.assertEqual(dict(result.reviewed_reviews), self.manifest["next"])
		self.assertEqual(dict(result.configuration), self.configuration)
		self.assertNotIn(self.approval, repr(result))
		self.assertFalse((self.state / transition.HOLD).exists())

	def test_reject_unapproved_manifest_and_wrong_release(self):
		self.reject("HANDOFF_APPROVAL", expected_approval="4" * 64)
		self.reject("HANDOFF_APPROVAL", expected_approval="not-a-digest")
		self.reject("HANDOFF_RELEASE", predecessor=self.b)
		self.reject("GITLINK_MISMATCH", successor=(self.b[0], self.a[1]))

	def test_installed_head_must_match_accepted_pair(self):
		git(self.core, "checkout", "-q", "--detach", self.a[1])
		self.reject("HANDOFF_RELEASE")

	def test_hold_native_intent_progress_or_updater_pending_blocks(self):
		for path in (self.state / transition.HOLD, self.state / transition.PROGRESS,
				self.state / "review-handoff.json", self.updates / "pending.json"):
			with self.subTest(path=path.name):
				# Even an unreadable or malformed pending marker blocks.
				path.symlink_to(self.root / "missing")
				self.reject("HANDOFF_PENDING")
				path.unlink()

	def test_missing_completed_receipt_never_inferred_from_head(self):
		self.completed.unlink()
		self.reject("HANDOFF_EVIDENCE_UNAVAILABLE")

	def test_completed_receipt_must_be_accepted_and_exact(self):
		original = read(self.completed)
		for changed in (original | {"version": True},
				original | {"manifest": self.manifest | {"version": True}},
				original | {"progress": original["progress"] | {"phase": "selected"}},
				original | {"progress": original["progress"] | {"approval": "5" * 64}}):
			record(self.completed, changed)
			self.reject("HANDOFF_RECEIPT")

	def test_revocation_only_predecessor_cannot_prove_scope_opt_in(self):
		manifest = self.manifest | {"version": 2, "predecessor": "revocation-only"}
		record(self.folder / "release.json", manifest)
		self.reject("HANDOFF_APPROVAL", expected_approval=transition.digest(manifest))

	def test_active_both_languages_must_match(self):
		for lang in scope.LANGUAGES:
			path = self.active / (lang + "-review.json")
			record(path, self.old[lang])
			self.reject("HANDOFF_REVIEWS")
			record(path, self.new[lang])

	def test_changed_frozen_predecessor_and_successor_refuse(self):
		for suffix, value in (("-previous.json", self.old["en"]), ("-review.json", self.new["en"])):
			path = self.folder / ("fr" + suffix)
			original = read(path)
			record(path, value)
			self.reject("HANDOFF_REVIEWS")
			record(path, original)

	def test_configuration_hashes_bound_by_existing_review(self):
		original = read(self.evidence_file)
		changed = read(self.evidence_file)
		changed["configuration"]["LocalSettings_fr.php"] = "6" * 64
		record(self.evidence_file, changed)
		self.reject("HANDOFF_REVIEW_EVIDENCE")
		for lang in scope.LANGUAGES:
			for row in changed["reviews"][lang].values():
				row["configuration"] = changed["configuration"]
		record(self.evidence_file, changed)
		self.reject("HANDOFF_REVIEW_EVIDENCE")
		record(self.evidence_file, original | {"configuration": {}})
		self.reject("HANDOFF_CONFIGURATION")

	def test_review_evidence_mutations_refuse(self):
		original = read(self.evidence_file)
		for kind in ("maintenance", "web", "reader"):
			changed = read_from(original)
			changed["reviews"]["fr"][kind]["operator"] = "other"
			record(self.evidence_file, changed)
			self.reject("HANDOFF_REVIEW_EVIDENCE")
		changed = read_from(original)
		changed["target"]["fr"]["ready"] = 1  # bool != int in canonical JSON
		record(self.evidence_file, changed)
		self.reject("HANDOFF_REVIEW_EVIDENCE")

	def test_private_file_and_directory_fail_closed(self):
		self.evidence_file.chmod(0o644)
		self.reject("PRIVATE_FILE")
		self.evidence_file.chmod(0o600)
		self.active.chmod(0o755)
		self.reject("PRIVATE_DIRECTORY")

	def test_operation_payload_binds_exact_configuration_and_release(self):
		result = self.observed()
		payload = handoff.rotation_payload_digest(result, self.plan, self.witness)
		self.assertTrue(scope.valid_hex(payload))
		self.assertEqual(payload, handoff.rotation_payload_digest(self.observed(), self.plan, self.witness))
		changed_after = scope.replacement(self.before, CONTRACTS[0], CONTRACTS[2])
		changed = replace(self.plan, reviewed_contract=CONTRACTS[2], candidate=changed_after,
			after_sha256=scope.digest(changed_after))
		self.assertNotEqual(payload, handoff.rotation_payload_digest(result, changed, self.witness))
		with self.assertRaisesRegex(scope.Refused, "^HANDOFF_BINDING$"):
			handoff.rotation_payload_digest(result, replace(self.plan, language="en"), self.witness)
		with self.assertRaisesRegex(scope.Refused, "^HANDOFF_BINDING$"):
			handoff.rotation_payload_digest(result, replace(self.plan, predecessor=("7" * 40, self.a[1])), self.witness)

	def test_recovery_requires_payload_not_merely_matching_outer_ids(self):
		result = self.observed()
		payload = handoff.rotation_payload_digest(result, self.plan, self.witness)
		observation = recovery.Observation(self.b, "f" * 64, "f" * 64, True, True, True,
			CONTRACTS[1], CONTRACTS[1], CONTRACTS[0], CONTRACTS[0], self.before, self.witness)
		prepared = replace(receipt(self.before, old=CONTRACTS[0], new=CONTRACTS[1],
			release=self.b), committed=None)
		def run(plan=self.plan, approved=payload, journal=payload, obs=observation):
			return handoff.bound_recovery(result, plan, "prepared", prepared, obs,
				approved_payload_sha256=approved, journal_payload_sha256=journal)
		self.assertEqual(run().action, "begin-replacement")
		for approved, journal in (("9" * 64, payload), (payload, "9" * 64), ("9" * 64, "9" * 64)):
			with self.assertRaisesRegex(scope.Refused, "^HANDOFF_PAYLOAD_MISMATCH$"):
				run(approved=approved, journal=journal)
		with self.assertRaisesRegex(scope.Refused, "^HANDOFF_PAYLOAD_MISMATCH$"):
			run(plan=replace(self.plan, prior_rebinds=1))
		self.assertEqual(run(obs=replace(observation, authorized=False)).state, "authorization-refused")


	def test_payload_requires_enabled_predecessor_of_exact_review_and_language(self):
		result = self.observed()
		for bad in (None, replace(self.witness, language="en"),
				replace(self.witness, descriptor_sha256=self.manifest["next"]["fr"]),
				replace(self.witness, scope_enabled=False),
				replace(self.witness, scope_value=False),
				replace(self.witness, epoch=True), replace(self.witness, observed_at=0)):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_PREDECESSOR_BINDING$"):
				handoff.rotation_payload_digest(result, self.plan, bad)

	def test_recovery_rejects_substituted_historical_witness_even_with_matching_ids(self):
		result = self.observed()
		payload = handoff.rotation_payload_digest(result, self.plan, self.witness)
		obs = recovery.Observation(self.b, "f" * 64, "f" * 64, True, True, True,
			CONTRACTS[1], CONTRACTS[1], CONTRACTS[0], CONTRACTS[0], self.before, self.witness)
		prepared = replace(receipt(self.before, old=CONTRACTS[0], new=CONTRACTS[1],
			release=self.b), committed=None)
		for bad in (replace(self.witness, epoch=43),
				replace(self.witness, observed_at=1001),
				replace(self.witness, identity_review="d" * 64),
				replace(self.witness, physical_sha256="e" * 64),
				replace(self.witness, instance_sha256="f" * 64)):
			self.assertNotEqual(payload, handoff.rotation_payload_digest(result, self.plan, bad))
			with self.assertRaisesRegex(scope.Refused, "^HANDOFF_PAYLOAD_MISMATCH$"):
				handoff.bound_recovery(result, self.plan, "prepared", prepared,
					replace(obs, predecessor_witness=bad), approved_payload_sha256=payload,
					journal_payload_sha256=payload)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_PREDECESSOR_BINDING$"):
			handoff.bound_recovery(result, self.plan, "prepared", prepared,
				replace(obs, predecessor_witness=None), approved_payload_sha256=payload,
				journal_payload_sha256=payload)


class DeliveryDriverTests(unittest.TestCase):
	def setUp(self):
		self.root = Path(tempfile.mkdtemp()).resolve()
		self.addCleanup(__import__("shutil").rmtree, self.root)
		self.context = {k: str(self.root) for k in ("farm", "updates", "state", "active", "transport_folder")}
		self.context.update(predecessor=["1" * 40, "2" * 40], successor=["3" * 40, "4" * 40],
			expected_approval="5" * 64, transport={}, selected_ips={l: "127.0.0.1" for l in scope.LANGUAGES},
			identities={l: "6" * 64 for l in scope.LANGUAGES}, approval_file=str(self.root / "approval.json"),
			operations={l: {"activation_pair": ["a" * 40, "b" * 40], "operation": str(i+7) * 64,
				"recover_stale": True} for i, l in enumerate(scope.LANGUAGES)})
		self.proposal = {"operation": "7" * 64, "payload": "9" * 64, "handoff": "5" * 64}
		self.proposals = {"fr": self.proposal, "en": "disabled"}
		self.events = []
		self.allowed = True
		self.patch(driver, "source_and_fd", return_value=(self.root, 42))
		self.patch(files, "root_scope_authorized", side_effect=lambda path, op, payload:
			self.allowed and path == self.root / "approval.json" and op == "7" * 64 and payload == "9" * 64)
		self.patch(driver, "check_journal", side_effect=lambda *a, **k: self.events.append("journal:" + str(k["completed"])))

	def patch(self, obj, name, **kwargs):
		p = patch.object(obj, name, **kwargs)
		self.addCleanup(p.stop)
		return p.start()

	def test_propose_never_calls_updater_and_denies_unapproved_delivery(self):
		prepare = self.patch(files, "prepare_locked_scope_step", side_effect=[self.proposal, "disabled"])
		run = self.patch(driver.subprocess, "run")
		self.assertEqual(driver.dispatch("propose", self.context), self.proposals)
		self.assertTrue(all(c.kwargs["authorize"] is None for c in prepare.call_args_list))
		self.allowed = False
		with self.assertRaisesRegex(scope.Refused, "SCOPE_LOCAL_AUTHORIZATION"):
			driver.dispatch("deliver", self.context, self.proposals)
		self.assertEqual(prepare.call_count, 2)
		run.assert_not_called()

	def test_delivery_reuses_same_lock_and_calls_installed_finish_only_after_success(self):
		def prepare(**kwargs):
			self.events.append(kwargs["lang"])
			if kwargs["lang"] == "fr":
				self.assertEqual(kwargs["proposal"], self.proposal)
				self.assertTrue(kwargs["authorize"]("7" * 64, "9" * 64))
				self.assertTrue(kwargs["reuse_approved"])
				return "approved"
			return "disabled"
		self.patch(files, "prepare_locked_scope_step", side_effect=prepare)
		def run(argv, **kwargs):
			self.assertEqual(kwargs["pass_fds"], (42,))
			self.assertEqual(kwargs["cwd"], self.root)
			if argv[4].endswith("updateWikidebates.py"):
				self.events.append("updater")
				self.assertEqual(argv[5:], ["--yes", "--target", "3" * 40])
			else:
				self.events.append("finish")
				self.assertEqual(argv[4:], [str(self.root / driver.SCRIPT), "finish"])
				self.assertEqual(json.loads(kwargs["input"]), {"binding": self.context, "proposals": self.proposals})
			return SimpleNamespace(returncode=0)
		proc = self.patch(driver.subprocess, "run", side_effect=run)
		self.assertEqual(driver.dispatch("deliver", self.context, self.proposals), "complete")
		self.assertEqual(self.events, ["fr", "en", "journal:False", "updater", "finish"])
		proc.side_effect = None
		proc.return_value = SimpleNamespace(returncode=1)
		proc.reset_mock()
		with self.assertRaisesRegex(scope.Refused, "SCOPE_DRIVER_HANDOFF_INCOMPLETE"):
			driver.dispatch("deliver", self.context, self.proposals)
		self.assertEqual(proc.call_count, 1)

	def test_finish_is_bounded_and_stops_on_ambiguous_or_repeated_step(self):
		apply = self.patch(files, "apply_locked_scope_step",
			side_effect=[recovery.RecoveryDecision(s) for s in driver.STEPS])
		self.assertEqual(driver.dispatch("finish", self.context, self.proposals), "complete")
		self.assertEqual(apply.call_count, len(driver.STEPS))
		self.assertTrue(all(c.kwargs["lang"] == "fr" for c in apply.call_args_list))
		for states in (["replacement-written", "sapi-mismatch"],
				["receipt-prepared", "receipt-prepared"], ["reconciliation-required"]):
			apply.reset_mock()
			apply.side_effect = [recovery.RecoveryDecision(s) for s in states]
			with self.assertRaisesRegex(scope.Refused, "SCOPE_DRIVER_RECONCILIATION_REQUIRED"):
				driver.dispatch("finish", self.context, self.proposals)
			self.assertEqual(apply.call_count, len(states))


def read_from(value):
	return json.loads(json.dumps(value))


if __name__ == "__main__":
	unittest.main()
