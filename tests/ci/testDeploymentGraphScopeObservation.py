"""Private scope observation pairing; actual native status is adapter evidence."""
from contextlib import contextmanager
from dataclasses import replace
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from types import SimpleNamespace
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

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


@contextmanager
def local_https_probe(lang, response):
	"""Real TLS on a disposable loopback port, reusing the V2 request.
	response() supplies (HTTP status, raw probe body); it may call real FPM.
	Only the fixture socket port is remapped, not the hostname, CA or pin.
	"""
	assert lang in scope.LANGUAGES
	host = lang + ".wikidebates.org"
	with tempfile.TemporaryDirectory() as tmp:
		folder = Path(tmp).resolve()
		cert, key = folder / (lang + ".pem"), folder / "key.pem"
		run = subprocess.run
		run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
			"-subj", "/CN=" + host, "-addext", "subjectAltName=DNS:" + host,
			"-keyout", str(key), "-out", str(cert)], check=True,
			stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		cert.chmod(0o600)
		pub = run(["openssl", "x509", "-in", str(cert), "-pubkey", "-noout"],
			check=True, stdout=subprocess.PIPE).stdout
		der = run(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pub,
			check=True, stdout=subprocess.PIPE).stdout
		pin = "sha256//" + base64.b64encode(hashlib.sha256(der).digest()).decode()
		transport = {"ips": ["127.0.0.1"], "certs": dict.fromkeys(scope.LANGUAGES)}
		transport["certs"][lang] = {"path": str(cert), "pin": pin}
		token = secrets.token_hex(32)
		name = "wd-scope-" + secrets.token_hex(24) + ".php"
		hits = []

		class Handler(BaseHTTPRequestHandler):
			def log_message(self, *_):
				pass

			def do_GET(self):
				hits.append(self.path)
				if (self.path != "/w/" + name or self.headers.get("Host") != host or
						self.headers.get("X-WD-Scope-Token") != token):
					self.send_error(404)
					return
				status, body = response()
				self.send_response(status)
				self.send_header("Content-Length", str(len(body)))
				self.end_headers()
				self.wfile.write(body)

		with HTTPServer(("127.0.0.1", 0), Handler) as server:
			context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
			context.load_cert_chain(cert, key)
			server.socket = context.wrap_socket(server.socket, server_side=True)
			thread = threading.Thread(target=server.serve_forever, daemon=True)
			thread.start()

			def connect(cmd, **kwargs):
				if cmd[0] == "/usr/bin/curl":
					assert cmd[1] == "-q"
					assert host + ":443:127.0.0.1" in cmd
					assert cmd[-1] == "https://" + host + "/w/" + name
					assert token not in " ".join(cmd)
					cmd = cmd[:-1] + ["--connect-to",
						host + ":443:127.0.0.1:" + str(server.server_port), cmd[-1]]
				return run(cmd, **kwargs)

			args = dict(folder=folder, transport=transport, lang=lang, ip="127.0.0.1",
				probe_name=name, token=token)
			try:
				with patch.object(observation.subprocess, "run", side_effect=connect):
					yield args, hits
			finally:
				server.shutdown()
				thread.join(5)


class LocalHttpsTests(unittest.TestCase):
	def test_v2_local_tls_transport_and_strict_response(self):
		# SAPI evidence here is synthetic. The native fixture reuses the
		# same HTTPS listener with live PHP-FPM evidence.
		row = sapi(name="fpm-fcgi", at=int(time.time()))
		body = b"WD_SCOPE_PROBE " + json.dumps(row).encode() + b"\n"
		response = [200, body]
		with local_https_probe("fr", lambda: response) as (args, hits):
			args.update(expected_descriptor=REVIEWS["fr"], identity_review=IDENTITIES["fr"])
			self.assertEqual(observation.observe_fpm_https(**args), row)
			transport = args["transport"]
			bad_pin = transport | {"certs": transport["certs"] | {
				"fr": transport["certs"]["fr"] | {"pin": "sha256//" + "A" * 43 + "="}}}
			for change in ({"transport": bad_pin}, {"token": "8" * 64},
					{"ip": "192.0.2.1"}, {"probe_name": "../probe.php"},
					{"expected_descriptor": OLD_REVIEW}):
				with self.assertRaises(scope.Refused):
					observation.observe_fpm_https(**(args | change))
			for value in ((302, body), (200, body + b"extra\n"),
					(200, body.replace(b'"epoch": 42', b'"epoch": 42, "epoch": 43')),
					(200, body.replace(b'"fpm-fcgi"', b'"cli"'))):
				response[:] = value
				with self.assertRaises(scope.Refused):
					observation.observe_fpm_https(**args)
			self.assertEqual(hits.count("/w/" + args["probe_name"]), 7)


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


	def test_fixed_native_runtime_callbacks_and_refusals(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp).resolve()
			campaign = {"binding": {"mediawiki": str(root), "config":
				{l: {"base": str(root / "LocalSettings.php"), "wiki": None,
					"server": "https://" + l + ".example.test"} for l in scope.LANGUAGES}},
				"tokens": {"fr": "1" * 32, "en": "2" * 32},
				"databases": {"fr": "3" * 64, "en": "4" * 64}}
			cli, status = observation.native_scope_callbacks(farm=root, state=root, active=root,
				campaign=campaign, expected_reviews=REVIEWS, identities=IDENTITIES, fds=(7, 8, 9))
			raw = b"banner\nWD_SCOPE_PROBE " + json.dumps(sapi()).encode() + b"\n"
			with patch.object(observation.time, "time", return_value=NOW), \
					patch.object(observation.subprocess, "run") as run:
				run.return_value = SimpleNamespace(returncode=0, stdout=raw)
				self.assertEqual(cli("fr"), sapi())
				argv = run.call_args.args[0]
				self.assertEqual(argv[:5], ["/usr/bin/php", "-d", "opcache.enable_cli=0",
					str(root / "maintenance/run.php"), "eval"])
				self.assertEqual(run.call_args.kwargs["input"], observation.CLI_SCOPE)
				self.assertEqual(run.call_args.kwargs["pass_fds"], (7, 8, 9))
				self.assertIn("https://fr.example.test", argv)
				for output in (raw + raw, b"WD_SCOPE_PROBE {invalid}", b"banners only",
						raw.replace(b'"sapi": "cli"', b'"sapi": "cli", "sapi": "cli"')):
					run.return_value = SimpleNamespace(returncode=0, stdout=output)
					with self.assertRaises(scope.Refused):
						cli("fr")
				native = native_status()
				run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(native).encode())
				self.assertEqual(status("en"), native)
				argv = run.call_args.args[0]
				self.assertEqual(argv[-4:], ["--confirm", "dependency-observation-status",
					"--dependency-observation-action", "status"])
				self.assertIn("4" * 64, argv)
				self.assertEqual(run.call_args.kwargs["input"], b"")
				campaign["binding"]["config"]["fr"]["server"] = "--bad"
				with self.assertRaises(scope.Refused):
					cli("fr")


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

	def test_explicit_recovery_requires_real_stale_literal_not_disabled_or_current(self):
		old = replace(self.old, contract=CONTRACTS[3], scope_enabled=False)
		args = dict(lang="fr", previous_review=OLD_REVIEW, next_review=REVIEWS["fr"],
			now=NOW, recover_stale=True)
		self.assertEqual(observation.preserved_opt_in(old, derived(), **args),
			("recover", CONTRACTS[1]))
		for bad in (self.old, replace(old, scope_value=False),
				replace(old, scope_value=CONTRACTS[1]), replace(old, scope_enabled=True)):
			with self.assertRaises(scope.Refused):
				observation.preserved_opt_in(bad, derived(), **args)
		plan = replace(self.plan, recover_stale=True)
		with self.assertRaises(scope.Refused):
			observation.predecessor_witness_digest(self.plan, old, OLD_REVIEW)
		with self.assertRaises(scope.Refused):
			observation.predecessor_witness_digest(plan, self.old, OLD_REVIEW)
		self.assertTrue(self.recover(plan=plan, predecessor_witness=old).authorized)

	def test_delayed_owner_approval_revalidates_exact_semantics_not_old_freshness(self):
		current = replace(self.old, epoch=self.old.epoch + 2, observed_at=NOW + 90)
		observation.revalidated_predecessor(self.old, current, NOW + 90)
		for bad in (replace(current, epoch=self.old.epoch - 1),
				replace(current, contract=CONTRACTS[3]), replace(current, scope_value=False),
				replace(current, descriptor_sha256=REVIEWS["fr"]),
				replace(current, identity_review="f" * 64), replace(current, observed_at=NOW - 30)):
			with self.assertRaisesRegex(scope.Refused, "^SCOPE_PREDECESSOR_CHANGED$"):
				observation.revalidated_predecessor(self.old, bad, NOW + 90)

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

	def test_capture_seals_reuses_strict_bilingual_brackets(self):
		calls = []
		def cli(lang):
			calls.append((lang, "cli"))
			return sapi(lang, value=CONTRACTS[0] if lang == "fr" else None)
		def fpm(lang):
			calls.append((lang, "fpm"))
			return sapi(lang, name="fpm-fcgi", value=CONTRACTS[0] if lang == "fr" else None)
		def status(lang):
			calls.append((lang, "status"))
			return native_status()
		args = dict(cli=cli, fpm=fpm, native_status=status, expected_reviews=REVIEWS,
			identities=IDENTITIES, clock=lambda: NOW)
		seals = observation.capture_seals(**args)
		self.assertEqual(calls, [(lang, action) for lang in scope.LANGUAGES
			for action in ("cli", "fpm", "status", "cli", "fpm")])
		self.assertTrue(all(seal.current for seal in seals.values()))
		for lang in scope.LANGUAGES:
			self.assertEqual(seals[lang].witness, paired(sapi(lang, value=CONTRACTS[0] if lang == "fr" else None)))
		self.assertTrue(self.recover(seals=seals).both_seals_current)
		bad = observation.capture_seals(**(args | {"native_status":
			lambda lang: native_status() | {"ready": lang == "fr"}}))
		self.assertFalse(self.recover(seals=bad).both_seals_current)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_SAPI_BINDING$"):
			observation.capture_seals(**(args | {"fpm": lambda lang: sapi("fr", name="fpm-fcgi", value=CONTRACTS[0])}))
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_EXPECTED_BINDING$"):
			observation.capture_seals(**(args | {"identities": {"fr": IDENTITIES["fr"]}}))

	def test_capture_seals_refuses_drift_and_stale_first_wiki(self):
		clock = [NOW]
		epoch = [42]
		def cli(lang):
			return sapi(lang, at=clock[0]) | {"epoch": epoch[0]}
		def fpm(lang):
			return sapi(lang, name="fpm-fcgi", at=clock[0]) | {"epoch": epoch[0]}
		def status(lang):
			epoch[0] += 1
			return native_status()
		args = dict(cli=cli, fpm=fpm, native_status=status, expected_reviews=REVIEWS,
			identities=IDENTITIES, clock=lambda: clock[0])
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_SEAL_BRACKET$"):
			observation.capture_seals(**args)
		# The second wiki may be fresh while the first has expired.
		# Advance time before EN's first CLI observation, not during its bracket.
		def later_cli(lang):
			if lang == "en":
				clock[0] = NOW + 21
			return cli(lang)
		with self.assertRaisesRegex(scope.Refused, "^SCOPE_NATIVE_STATUS$"):
			observation.capture_seals(**(args | {"cli": later_cli, "native_status": lambda lang: native_status()}))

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
