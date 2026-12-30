"""Exercise the actual V2 file step and native observer on disposable CLI/FPM.

Only the isolated CI database and private files are used. Synthetic release
pins do not authorize a production transition. The approval file is real
root-owned fixture evidence; no new delivery journal or updater.
"""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "maintenance"))
import graphScopeContinuity as scope
import rebindGraphScope as rebind
from testDeploymentGraphScopeEvidence import write_private


def run(command, env):
	result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL,
		stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, check=True)
	assert len(result.stdout) <= 8192
	return result.stdout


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
		assert not rebind.root_scope_authorized(source, operation, payload)
	finally:
		source.unlink()
	def authorize(op, digest):
		return rebind.root_scope_authorized(authority, op, digest)
	assert authorize(operation, payload)
	assert not authorize("f" * 64, payload)
	assert not authorize(operation, "f" * 64)
	assert not rebind.root_scope_authorized(authority, operation, payload, clock=lambda: expiry)
	def revoke():
		run(remove, env)
		assert not authorize(operation, payload)
	return authorize, revoke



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
	lang, rotation = data["language"], data["rotation"]
	assert lang in scope.LANGUAGES and rotation in (1, 2)
	base = {"PATH": "/usr/bin:/bin", "CI": "true", "GITHUB_ACTIONS": "true",
		"WD_TEST_DISPOSABLE_MARIADB": "1", "WD_SCOPE_NATIVE_LAB": str(state)}
	rebind.IDENTITY[lang] = data["predecessor_cli"]["identity_review"]

	def parsed(raw, sapi, enabled):
		return rebind.parse_probe(b"WD_SCOPE_PROBE " + raw, lang, sapi, enabled)

	def cli(enabled):
		return parsed(run(["/usr/bin/php", "-d", "opcache.enable_cli=0",
			str(probe), "observe"], base), "cli", enabled)

	def web_raw(action):
		raw = run(["/usr/bin/cgi-fcgi", "-bind", "-connect", str(state / "fpm.sock")],
			base | {"SCRIPT_FILENAME": str(probe), "SCRIPT_NAME": "/probe.php",
				"REQUEST_METHOD": "GET", "QUERY_STRING": action,
				"REQUEST_URI": "/probe.php?" + action, "SERVER_PROTOCOL": "HTTP/1.1",
				"SERVER_NAME": "example.test", "SERVER_PORT": "443", "HTTPS": "on",
				"REMOTE_ADDR": "127.0.0.1", "REDIRECT_STATUS": "200"})
		parts = re.split(br"\r?\n\r?\n", raw, maxsplit=1)
		assert len(parts) == 2 and not re.search(br"^Status: [45]", parts[0], re.M | re.I)
		return parts[1]

	def web(enabled):
		return parsed(web_raw("observe"), "fpm-fcgi", enabled)

	before_cli, before_fpm = data["predecessor_cli"], data["predecessor_fpm"]
	old, new = before_cli["contract"], data["next"]["contract"]
	assert old != new and before_cli["scope_enabled"] is True and before_fpm["scope_enabled"] is True
	stale_cli, stale_fpm = cli(False), web(False)
	rebind.compare_scope(stale_cli, stale_fpm)
	assert stale_cli["scope_value"] == old and stale_cli["contract"] == new
	assert stale_cli["descriptor_sha256"] == data["next"]["descriptor_sha256"]
	farm, receipts = state / "farm", state / "receipts"
	target = farm / ("LocalSettings_" + lang + ".php")
	files = {p.name: p.read_bytes() for p in farm.glob("LocalSettings*.php")}
	before, info = files[target.name], target.stat()
	candidate = scope.replacement(before, old, new)
	operation = rebind.scope_digest({"fixture": rotation, "language": lang})
	payload = rebind.scope_digest({"operation": operation, "before": scope.digest(before),
		"after": scope.digest(candidate), "review": stale_cli["descriptor_sha256"]})
	with ExitStack() as stack:
		authorize, revoke = root_fixture_authority(state, operation, payload, stack)
		def allowed():
			rebind.require(authorize(operation, payload), "EXACT_OWNER_APPROVAL_REQUIRED")
		journal = receipts / ("rotation-" + str(rotation))
		allowed()
		journal.mkdir(mode=0o700)
		rebind.durable(journal / "original.php", before)
		rebind.mark(journal, "prepared", {"language":lang, "before_sha256":scope.digest(before),
			"after_sha256":scope.digest(candidate)})
		rebind.install_config(target, journal, candidate, "candidate.php", info, allowed)
		allowed()
		assert json.loads(web_raw("invalidate-scope")) == {"invalidated":True,"sentinel_retained":True}
		after_cli, after_fpm = cli(True), web(True)
		rebind.compare_scope(after_cli, after_fpm)
		rebind.compare(after_cli, stale_cli)
		assert target.read_bytes() == candidate
		assert stat.S_IMODE(target.stat().st_mode) == stat.S_IMODE(info.st_mode)
		assert target.stat().st_gid == info.st_gid
		assert all((farm / name).read_bytes() == raw for name, raw in files.items() if name != target.name)
		allowed()
		rebind.mark(journal, "committed", {"language":lang,"scope_enabled":True,"cli_fpm":True})
		revoke()
		assert not (journal / "candidate.php").exists()
		assert (journal / "original.php").read_bytes() == before
	print("WD_SCOPE_NATIVE_FILE_ROTATION=PASS %s rotation=%d" % (lang, rotation), flush=True)


if __name__ == "__main__":
	exercise(Path(sys.argv[1]))
