"""Compose the finite file step with actual private CI CLI/FPM observations.

No production entry point. The PHP lab holds the disposable SQL fixture.
Handoff IDs, operator choice and peer seal are explicitly synthetic.
The disposable root-owned approval exercises the actual authority reader.
The local approval journal, claim, receipt and configuration are real.
Do not infer an installed adapter or independently authorized rotation.
"""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "maintenance"))
import GraphReleaseTransition as transition
import graphScopeContinuity as scope
import graphScopeEvidence as evidence
import graphScopeFiles as files
import graphScopeHandoff as handoff
import graphScopeObservation as observation
import graphScopeRecovery as recovery
from testDeploymentGraphScopeObservation import local_https_probe
from testDeploymentGraphScopeEvidence import write_private
from testGraphReleaseTransition import private


def run(command, env):
	result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL,
		stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, check=True)
	assert len(result.stdout) <= 8192
	return result.stdout


def exercise(state):
	assert os.geteuid() != 0 and os.environ.get("CI") == os.environ.get("GITHUB_ACTIONS") == "true"
	assert os.environ.get("WD_TEST_DISPOSABLE_MARIADB") == "1"
	assert re.fullmatch(r"/tmp/wikidebates-[0-9a-f]{16}/scope-native", str(state))
	assert state.resolve(strict=True) == state
	for path in (state.parent, state, state / "farm", state / "receipts"):
		info = path.lstat()
		assert stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
		assert stat.S_IMODE(info.st_mode) == 0o700 and path.resolve(strict=True) == path
	assert not (Path(__file__).resolve().parents[2] / "LocalSettings.php").exists()
	probe = state / "probe.php"
	assert probe.is_file() and not probe.is_symlink()
	assert stat.S_ISSOCK((state / "fpm.sock").lstat().st_mode)
	source = state / "rotation.json"
	assert stat.S_IMODE(source.lstat().st_mode) == 0o600 and not source.is_symlink()
	assert source.stat().st_size <= 8192
	data = json.loads(source.read_text())
	lang = data["language"]
	rotation = data["rotation"]
	assert lang in scope.LANGUAGES and rotation in (1, 2)
	base = {"PATH": "/usr/bin:/bin", "CI": "true", "GITHUB_ACTIONS": "true",
		"WD_TEST_DISPOSABLE_MARIADB": "1", "WD_SCOPE_NATIVE_LAB": str(state)}

	def cli():
		return json.loads(run(["/usr/bin/php", "-d", "opcache.enable_cli=0",
			str(probe), "observe"], base))

	def web_raw(script, token, **overrides):
		return run(["/usr/bin/cgi-fcgi", "-bind", "-connect", str(state / "fpm.sock")],
			base | {"SCRIPT_FILENAME": str(script), "SCRIPT_NAME": "/" + script.name,
				"REQUEST_METHOD": "GET", "QUERY_STRING": "observe",
				"REQUEST_URI": "/" + script.name, "SERVER_PROTOCOL": "HTTP/1.1",
				"SERVER_NAME": lang + ".wikidebates.org", "HTTP_HOST": lang + ".wikidebates.org",
				"SERVER_PORT": "443", "HTTPS": "on", "HTTP_X_WD_SCOPE_TOKEN": token,
				"REMOTE_ADDR": "127.0.0.1", "REDIRECT_STATUS": "200"} | overrides)

	def web_direct(script, token):
		raw = web_raw(script, token)
		parts = re.split(br"\r?\n\r?\n", raw, maxsplit=1)
		assert len(parts) == 2 and not re.search(br"^Status: [45]", parts[0], re.M | re.I)
		return json.loads(parts[1])

	# Execute the actual V2 guard within the private FPM worker. The test
	# body's bootstrap remains the isolated PHP fixture, never WebStart.
	# The real TLS listener relays the guarded native SAPI result.
	def response():
		return 200, b"WD_SCOPE_PROBE " + json.dumps(web_direct(guarded, args["token"])).encode() + b"\n"

	with local_https_probe(lang, response) as (args, hits):
		farm = state / "farm"
		guarded = farm / args["probe_name"]
		invalidation = farm / ("wd-scope-" + secrets.token_hex(24) + ".php")
		expired = farm / ("wd-scope-" + secrets.token_hex(24) + ".php")
		token = args["token"]
		test_body = "require dirname(__DIR__) . '/probe.php';\n"
		for path, expiry, invalidate in ((guarded, int(time.time()) + 90, False),
				(invalidation, int(time.time()) + 90, True), (expired, int(time.time()) - 1, False)):
			prefix = observation.guarded_probe_prefix(lang, ["127.0.0.1"], token, expiry,
				invalidate=invalidate)
			body = ("if (!opcache_is_script_cached(dirname(__DIR__) . '/sentinel.php')) "
				"{ http_response_code(500); exit; }\n" if invalidate else "") + test_body
			write_private(path, (prefix + body).encode())
		try:
			for change in ({"HTTP_X_WD_SCOPE_TOKEN": "0" * 64}, {"HTTP_HOST": "wrong.example"},
					{"REQUEST_METHOD": "POST"}, {"HTTPS": "off"}, {"REMOTE_ADDR": "192.0.2.1"}):
				assert re.search(br"^Status: 404", web_raw(guarded, token, **change), re.M)
			assert re.search(br"^Status: 404", web_raw(expired, token), re.M)
			def web(action="observe"):
				if action != "observe":
					assert action == "invalidate-scope"
					return web_direct(invalidation, token)
				return observation.observe_fpm_https(**args,
					expected_descriptor=data["next"]["descriptor_sha256"],
					identity_review=data["predecessor_cli"]["identity_review"])
			with ExitStack() as stack:
				exercise_rotation(state, data, cli, web, stack)
			assert hits and all(hit == "/w/" + args["probe_name"] for hit in hits)
			print("WD_SCOPE_NATIVE_HTTPS=PASS %s rotation=%d" % (lang, rotation), flush=True)
		finally:
			for path in (guarded, invalidation, expired):
				path.unlink()


def root_fixture_authority(state, operation, payload, stack):
	# A root-owned, disposable fixture; no production authorization.
	env = {"PATH": "/usr/bin:/bin"}
	sudo = ["/usr/bin/sudo", "-n"]
	root = Path(run(sudo + ["/usr/bin/mktemp", "-d", "/run/wd-scope-ci-XXXXXXXX"], env).decode().strip())
	assert re.fullmatch(r"/run/wd-scope-ci-[A-Za-z0-9]{8}", str(root))
	stack.callback(run, sudo + ["/usr/bin/rmdir", str(root)], env)
	run(sudo + ["/usr/bin/chmod", "0755", str(root)], env)
	authority = root / "approval.json"
	remove = sudo + ["/usr/bin/rm", "-f", "--", str(authority)]
	stack.callback(run, remove, env)
	source = state / "fixture-approval.json"
	expiry = int(time.time()) + 600
	write_private(source, json.dumps({"version": 1, "expires_at": expiry,
		"approvals": {operation: payload}}).encode())
	try:
		run(sudo + ["/usr/bin/install", "-o", "root", "-g", "root", "-m", "0644",
			str(source), str(authority)], env)
		assert not files.root_scope_authorized(source, operation, payload)
	finally:
		source.unlink()
	def authorize(op, digest):
		return files.root_scope_authorized(authority, op, digest)
	assert authorize(operation, payload)
	assert not authorize("f" * 64, payload)
	assert not authorize(operation, "f" * 64)
	assert not files.root_scope_authorized(authority, operation, payload, clock=lambda: expiry)
	def revoke():
		run(remove, env)
		assert not authorize(operation, payload)
	return authorize, revoke


def exercise_rotation(state, data, cli, web, stack):
	lang, rotation = data["language"], data["rotation"]

	before_cli, before_fpm = data["predecessor_cli"], data["predecessor_fpm"]
	old = observation.compare_sapis(before_cli, before_fpm, lang=lang,
		expected_descriptor=before_cli["descriptor_sha256"],
		identity_review=before_cli["identity_review"], now=int(time.time()))
	derived = data["next"]
	next_descriptor = derived["descriptor_sha256"]
	classification, new = observation.preserved_opt_in(old, derived, lang=lang,
		previous_review=old.descriptor_sha256, next_review=next_descriptor, now=int(time.time()))
	assert classification == "rotate"
	farm, receipts = state / "farm", state / "receipts"
	if rotation == 1:
		run(["/usr/bin/git", "init", "-q", str(farm)], {"PATH": "/usr/bin:/bin", "HOME": str(state)})
	assert evidence.git(farm, "rev-parse", "--show-toplevel").stdout == os.fsencode(farm) + b"\n"
	target = farm / ("LocalSettings_" + lang + ".php")
	originals = {name: (farm / name).read_bytes() for name in handoff.CONFIGS}
	before = originals[target.name]
	candidate = scope.replacement(before, old.contract, new)
	# Synthetic release identities only; there is no real deployment or
	# historical approval in this disposable lab. Use distinct receipts
	# for both successive rotations on the same real configuration file.
	a = (str(rotation) * 40, "a" * 40)
	b = (str(rotation + 1) * 40, "b" * 40)
	other = "en" if lang == "fr" else "fr"
	manifest = {"version": 1, "from": dict(zip(("farm", "core"), a)),
		"to": dict(zip(("farm", "core"), b)),
		"old": {lang: old.descriptor_sha256, other: "b" * 64},
		"next": {lang: next_descriptor, other: "c" * 64}}
	configuration = {name: scope.digest(value) for name, value in originals.items()}
	approval = transition.digest(manifest)
	binding_fields = (a, b, approval, tuple(sorted(manifest["old"].items())),
		tuple(sorted(manifest["next"].items())), tuple(sorted(configuration.items())))
	prepared = handoff.PreparedHandoff(*binding_fields)
	accepted = handoff.CompletedHandoff(*binding_fields)
	plan = scope.Rotation(lang, a, b, old.contract, new, scope.digest(before),
		scope.digest(candidate), rotation - 1, candidate)
	payload = handoff.prepared_rotation_payload_digest(prepared, plan, old, derived,
		now=int(time.time()))
	operation = scope.digest(("fixture-" + lang + str(rotation)).encode())

	# Exercise the exact existing local journal protocol. The frozen
	# handoff and independent consent are modeled, as in the other tests;
	# PHP observations and the subsequent file/journal writes are real.
	updates = private(state / ("updates-" + lang))
	folder = private(updates / (a[0] + "-" + b[0]))
	def record(path, value):
		write_private(path, json.dumps(value).encode())
	record(folder / "release.json", manifest)
	record(folder / "evidence.json", {"configuration": configuration})
	runner = private(folder / "runner")
	hashes = {}
	for name in handoff.RUNNER_FILES:
		raw = ("Fixture " + name).encode()
		write_private(runner / name, raw)
		hashes[name] = scope.digest(raw)
	record(updates / "pending.json", {"kind": "reviewed", "folder": folder.name,
		"runner": hashes, "approval": approval})
	authorize, revoke = root_fixture_authority(state, operation, payload, stack)
	files.record_local_scope_approval(updates=updates, farm=farm, state=receipts,
		prepared=prepared, plan=plan, witness=old, next_derivation=derived,
		operation=operation, approved_payload=payload, authorize=authorize)
	(updates / "pending.json").unlink()  # model completed handoff

	def recover():
		return files.recover_local_scope_plan(updates=updates, farm=farm, state=receipts,
			completed=accepted, lang=lang, operation=operation,
			approved_payload=payload, authorize=authorize)

	def observe(recovered_plan, witness, phase):
		assert (recovered_plan, witness) == (plan, old)
		current = observation.compare_sapis(cli(), web(), lang=lang,
			expected_descriptor=next_descriptor, identity_review=old.identity_review,
			now=int(time.time()))
		assert current.contract == new
		assert (current.physical_sha256, current.instance_sha256, current.epoch) == (
			old.physical_sha256, old.instance_sha256, old.epoch)
		# The PHP driver independently checks this wiki's native seal
		# before and after the operation. The other wiki and common
		# approval is a fixture, not proof of actual authority.
		live = recovery.Observation(b, operation, operation, True, True, True,
			current.contract, current.contract, current.scope_value, current.scope_value,
			target.read_bytes(), old)
		return files.Binding(accepted, plan, phase, live, payload, payload)

	def step():
		return files.apply_local_scope_step(updates=updates, farm=farm, state=receipts,
			completed=accepted, lang=lang, operation=operation, approved_payload=payload,
			authorize=authorize, observe=observe)

	def receipt():
		return evidence.load_target_receipt(receipts, lang, b)

	info = target.stat()
	assert recover() == (plan, old, "approved")
	assert step().state == "receipt-prepared"
	assert step().state == "journal-prepared"
	assert receipt().original == before and receipt().committed is None
	assert recover()[2] == "prepared"
	assert step().state == "replacement-written"
	written = target.stat()
	assert target.read_bytes() == candidate and written.st_ino != info.st_ino
	assert (written.st_uid, written.st_gid, written.st_mode) == (info.st_uid, info.st_gid, info.st_mode)
	assert receipt().committed is None and recover()[2] == "attempted"

	# A real stale FPM worker refuses a completion attempt. Pretend that
	# the replacement response was lost: the attempted phase is retained.
	actual_cli, actual_fpm = cli(), web()
	assert actual_cli["scope_enabled"] is True and actual_cli["scope_value"] == new
	assert actual_fpm["scope_enabled"] is False and actual_fpm["scope_value"] == old.contract
	try:
		step()
	except scope.Refused as error:
		assert str(error) == "SCOPE_SAPI_DIVERGED"
	else:
		raise AssertionError("Divergent native SAPI accepted")
	assert receipt().committed is None and target.stat().st_ino == written.st_ino
	invalidations = []
	def invalidate(l):
		assert l == lang
		invalidations.append(l)
		return web("invalidate-scope")
	for _ in range(2):
		files.refresh_attempted_scope(farm=farm, state=receipts, updates=updates,
			completed=accepted, lang=lang, operation=operation, approved_payload=payload,
			authorize=authorize, cli=lambda l: cli(), fpm=lambda l: web(), invalidate=invalidate)
	assert invalidations == [lang]
	readback = web()
	assert readback["scope_enabled"] is True and readback["scope_value"] == new
	assert readback["sapi"] == "fpm-fcgi"
	assert step().state == "receipt-committed"
	assert step().state == "journal-committed"
	assert recover() == (plan, old, "committed")
	assert step().state == "complete"
	assert receipt().committed == {"language": lang, "scope_enabled": True,
		"cli_fpm": True, "both_seals_current": True}
	assert target.stat().st_ino == written.st_ino
	for phase in recovery.PHASES:
		assert stat.S_IMODE((folder / files.local_phase_name(lang, phase)).stat().st_mode) == 0o600
	assert target.read_bytes() == candidate
	assert all((farm / name).read_bytes() == value for name, value in originals.items() if name != target.name)
	revoke()
	try:
		recover()
	except scope.Refused as error:
		assert str(error) == "SCOPE_LOCAL_AUTHORIZATION"
	else:
		raise AssertionError("Revoked authority accepted")
	assert target.stat().st_ino == written.st_ino
	print("WD_SCOPE_NATIVE_FILE_ROTATION=PASS %s rotation=%d" % (lang, rotation), flush=True)


if __name__ == "__main__":
	assert len(sys.argv) == 2
	exercise(Path(sys.argv[1]))
