#!/usr/bin/env python3
"""Exercise the actual neutral release updater against tiny disposable Git trees.

Real subprocesses, Git merges, private evidence and flock; synthetic PHP,
Composer, native maintenance receipts and HTTP canaries. No MediaWiki runtime
or production network is exercised by this orchestration test. All adaptations
are confined to a temporary directory on a disposable Actions runner.
"""
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[2]
CORE = SOURCE / "extensions/Wikidebates"
SCRIPTS = ("updateWikidebates.py", "deployCompatibleGraphRelease.py",
	"GraphReleaseTransition.py", "inspectGraphRelease.py", "ObserveFarmRelease.php",
	"withFarmDeploymentLock.py", "inspectFarmDeployment.sh")
LANGS = ("fr", "en")


def run(args, cwd, env=None, ok=True):
	p = subprocess.run(args, cwd=cwd, env=env, stdout=subprocess.PIPE,
		stderr=subprocess.STDOUT, text=True, timeout=90)
	if ok and p.returncode:
		raise AssertionError("Command failed: " + p.stdout[-12000:])
	return p


def replace_exact(source, old, new):
	if source.count(old) != 1:
		raise AssertionError("Fixture source anchor changed")
	return source.replace(old, new)


def save(path, value):
	path.write_text(json.dumps(value, sort_keys=True) + "\n")
	path.chmod(0o600)


def digest(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True,
		separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()


# This program also supplies the three deliberately synthetic external command
# boundaries. A hard guard rejects invocation outside our marked scratch HOME.
def external():
	home = Path(os.environ["HOME"])
	assert home.name == "home" and home.parent.name.startswith("wd-neutral-release-")
	assert home.resolve() == home and (home / "fixture.json").is_file()
	fixture = json.loads((home / "fixture.json").read_text())
	mw = home.parent / "farm"
	assert Path(fixture["mw"]) == mw and mw.is_dir()
	tool = Path(sys.argv[0]).name
	args = sys.argv[1:]
	with (home / "external-events.jsonl").open("a") as out:
		out.write(json.dumps({"tool": tool, "stage": "WD_RELEASE_STAGE" in os.environ,
			"language": args[args.index("--language") + 1] if "--language" in args else None}) + "\n")
	if tool == "composer":
		assert args == ["check-platform-reqs", "--no-dev"]
		return 0
	if tool == "curl":
		assert "--proto" in args and any(x.startswith("https://") for x in args)
		assert all(x.startswith(("https://fr.wikidebates.org/", "https://en.wikidebates.org/"))
			for x in args if x.startswith("https://"))
		# Never issue a real HTTP request; these are synthetic panel responses.
		if "list=categorymembers" in args:
			print(json.dumps({"query": {"categorymembers": [{"ns": 0, "title": "Fixture debate"}]}}))
		else:
			print(json.dumps({"parse": {"text": '<div class="aucun-contenu">Fixture</div>'}}))
		return 0
	assert tool == "php"
	if "-r" in args:
		code = args[args.index("-r") + 1]
		if "PHP_MAJOR_VERSION" in code:
			print("8.4", end="")
		else:
			assert "vendor/autoload.php" in code
		return 0
	assert args[args.index("--mode") + 1] == "preflight"
	lang = args[args.index("--language") + 1]
	assert lang in LANGS
	path = home / "files/wikidebates-graph-reviews" / (lang + "-review.json")
	review = json.loads(path.read_text())
	stage = "WD_RELEASE_STAGE" in os.environ
	parts = fixture["parts"][lang].copy()
	runtime = review["maintenance_runtime_sha256"]
	mode = (home / "mode").read_text()
	if (mode == "stage-drift" and stage) or (mode == "after-drift" and not stage and
			run(["git", "rev-parse", "HEAD"], mw).stdout.strip() == fixture["target"]):
		parts["wikidebates_source_sha256"] = "9" * 64
		runtime = digest(parts)
	event = {"event": "preflight", "ready": True, "database_sha256": review["database_sha256"],
		"runtime_sha256": runtime, "maintenance_compatibility_sha256": review["maintenance_compatibility_sha256"],
		"runtime_parts": parts, "hook_fingerprint_profile": "wikidebates-graph-hook-descriptions-v2",
		"unavailable_hook_descriptions": 0,
		"configured_review_source_sha256": hashlib.sha256(os.fsencode(str(path))).hexdigest(),
		"configured_review_descriptor_sha256": digest(review),
		"reviewed_installation": {"schema_sha256": review["schema_sha256"],
			"capture_sha256": review["capture_sha256"], "checkpoint_state": "published"}}
	print(json.dumps(event))
	if stage:
		assert str(Path(os.environ["WD_RELEASE_STAGE"]).resolve()) == os.environ["WD_RELEASE_STAGE"]
		print(json.dumps({"event": "release-paths", "runtime_sha256": runtime,
			"staged_closure_paths": 0, "staged_setting_paths": 0}))
	return 0


# The copied native launcher retains its real state and review validation
# functions; only its __main__ entry is replaced by this receipt adapter.
NATIVE_RECEIPTS = '''
def fixture_receipts():
	import time
	home = Path.home()
	assert home.name == "home" and home.parent.name.startswith("wd-neutral-release-")
	assert (home / "fixture.json").is_file()
	args = sys.argv[1:]
	confirm = args[args.index("--confirm") + 1]
	assert confirm in ("maintain-reviewed-graph", "revoke-reviewed-graph")
	assert os.environ.get("WD_FARM_DEPLOY_LOCK_MODE") == "exclusive"
	helper = runpy.run_path(str(home.parent / "farm/maintenance/withFarmDeploymentLock.py"))
	helper["validate_inherited_lock"](helper["LOCK_DIR"], os.environ.get("WD_FARM_DEPLOY_LOCK_FD"), "exclusive")
	with (home / "native-events.log").open("a") as out:
		out.write(confirm + "\\n")
	for lang in ("fr", "en"):
		row = {"event": "maintained", "status": "idle", "pending_count_after_observed": 0}
		if confirm == "revoke-reviewed-graph":
			row.update({"revocation_only": True, "checkpoint_written": False,
				"reviewed_maintenance_checkpoint": {"status": "revoked"}})
		else:
			row["reviewed_maintenance_checkpoint"] = {"status": "checkpoint-written",
				"checkpoint_written": True, "potential_valid_until": int(time.time()) + 300}
		print(json.dumps(row))
	return 0
if __name__ == "__main__":
	sys.exit(fixture_receipts())
'''


class Deployment(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory(prefix="wd-neutral-release-")
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name).resolve()
		self.home = self.root / "home"
		self.mw = self.root / "farm"
		self.bin = self.root / "bin"
		for p in (self.home, self.mw, self.bin):
			p.mkdir(mode=0o700)
		for p in (".cache", ".cache/wikidebates-deploy-staging", "files",
			"files/wikidebates-updates", "files/wikidebates-graph-reviews",
			"wd-graph-experiment-7e7eba0", "wd-graph-experiment-7e7eba0/state"):
			(self.home / p).mkdir(mode=0o700)
		self.state = self.home / "wd-graph-experiment-7e7eba0/state"
		self.reviews = self.home / "files/wikidebates-graph-reviews"
		self.updates = self.home / "files/wikidebates-updates"
		self.pending = self.updates / "pending.json"
		self.env = {"HOME": str(self.home), "PATH": str(self.bin) + ":" + os.defpath,
			"LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
			"GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1"}
		for tool in ("php", "composer", "curl"):
			stub = self.bin / tool
			stub.write_text("#!" + sys.executable + "\nimport runpy,sys\n"
				"sys.exit(runpy.run_path(" + repr(str(Path(__file__).resolve())) + ")['external']())\n")
			stub.chmod(0o700)
		self.git_init(self.mw)
		self.core = self.mw / "extensions/Wikidebates"
		self.core.mkdir(parents=True)
		self.git_init(self.core)
		# Reuse actual review/state checks from the exact pinned Core.
		native = (CORE / "maintenance/runArgumentGraphCampaign.py").read_text()
		anchor = '\nif __name__ == "__main__":'
		assert native.count(anchor) == 1
		self.write("maintenance/runArgumentGraphCampaign.py", native.split(anchor)[0] + NATIVE_RECEIPTS, self.core)
		self.write("maintenance/RunArgumentGraphCampaign.php", "<?php\n", self.core)
		self.write("maintenance/ArgumentGraphSettings.php", "<?php\n", self.core)
		self.write("src/AutoParentLink.php", "<?php\n", self.core)
		self.core_pin = self.commit(self.core)
		for name in SCRIPTS:
			text = (SOURCE / "maintenance" / name).read_text()
			if name == "deployCompatibleGraphRelease.py":
				text = replace_exact(text, 'PRODUCTION = Path("/home/users/webmaster/www/farm.wikidebates.org/w")',
					"PRODUCTION = Path(" + repr(str(self.mw)) + ")")
			if name == "withFarmDeploymentLock.py":
				text = replace_exact(text, 'CACHE = Path("/home/users/webmaster/.cache")',
					"CACHE = Path(" + repr(str(self.home / ".cache")) + ")")
				text = replace_exact(text, 'pwd.getpwuid(os.geteuid()).pw_name != "webmaster"',
					'Path.home() != Path(' + repr(str(self.home)) + ')')
			self.write("maintenance/" + name, text)
		for name in ("Flow", "Interlanguage", "PageFormsWikidebates"):
			self.write("extensions/" + name + "/extension.json", "{}\n")
		self.write("includes/Defines.php", "<?php define( 'MW_VERSION', '1.43.13' );\n")
		self.write("maintenance/run.php", "<?php\n")
		self.write("LocalSettingsHooks.php", "<?php\n")
		self.write("composer.json", "{}\n")
		self.write("composer.local.json", "{}\n")
		self.write("composer.lock", '{"packages":[],"packages-dev":[]}\n')
		self.write(".gitignore", "/vendor/\n/LocalSettings.php\n/LocalSettings_*.php\n")
		# Explicit gitlink registration; the inner repository remains local.
		self.git(self.mw, "add", "extensions/Wikidebates")
		self.old = self.commit(self.mw)
		for name in ("LocalSettings.php", *("LocalSettings_" + l + ".php"
			for l in ("fr", "en", "de", "es", "it", "pt"))):
			self.write(name, "<?php\n// synthetic private configuration\n")
		self.write("vendor/composer/installed.json", '{"packages":[],"dev":false}\n')
		self.write("vendor/autoload.php", "<?php\n")
		# Exact already-reviewed dispatcher addition, not a fictional script.
		dispatcher = SOURCE / "maintenance/runCacheMaintenance.py"
		(self.mw / "maintenance/runCacheMaintenance.py").write_bytes(dispatcher.read_bytes())
		self.target = self.commit(self.mw)
		remote = self.root / "remote.git"
		run(["git", "init", "--bare", str(remote)], self.root, self.env)
		self.git(self.mw, "remote", "add", "origin", str(remote))
		self.git(self.mw, "push", "-u", "origin", "main")
		self.git(self.mw, "reset", "--hard", self.old)
		parts = {}
		tokens = {}
		databases = {}
		config = {}
		for lang in LANGS:
			parts[lang] = {key: digest([lang, key]) for key in
				("settings_sha256", "components_sha256", "hook_descriptions_sha256",
					"wikidebates_source_sha256", "versions_sha256", "native_config_sha256")}
			tokens[lang] = ("a" if lang == "fr" else "b") * 32
			databases[lang] = digest(["database", lang])
			config[lang] = {"base": str(self.mw / "LocalSettings.php"), "server": "https://example.test"}
			review = {"language": lang, "campaign_id": tokens[lang],
				"database_sha256": databases[lang], "capture_sha256": "c" * 64,
				"producer_runtime_sha256": "d" * 64, "maintenance_runtime_sha256": digest(parts[lang]),
				"maintenance_compatibility_sha256": digest(["compatibility", lang]),
				"schema_sha256": {key: digest(key) for key in
					("wk_argument_graph_change", "wk_argument_graph_edge", "wk_argument_graph_page")},
				"review_sha256": "e" * 64, "web_deployment_sha256": "f" * 64,
				"reader_review_sha256": "7" * 64}
			save(self.reviews / (lang + "-review.json"), review)
			save(self.state / (lang + ".json"), review | {"migration": "verified-refresh-v1",
				"scan_complete": True, "after": 1, "through": 1,
				"runtime_sha256": review["producer_runtime_sha256"]})
		save(self.state / "campaign.json", {"binding": {"mediawiki": str(self.mw), "config": config},
			"tokens": tokens, "databases": databases})
		save(self.home / "fixture.json", {"mw": str(self.mw), "parts": parts, "target": self.target})
		self.mode("normal")
		self.original_reviews = self.review_bytes()
		self.updater = self.mw / "maintenance/updateWikidebates.py"
		self.helper = self.mw / "maintenance/withFarmDeploymentLock.py"

	def write(self, name, content, root=None):
		path = (root or self.mw) / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(content)
		return path

	def git(self, root, *args):
		return run(["git", *args], root, self.env).stdout.strip()

	def git_init(self, root):
		self.git(root, "init", "-b", "main")
		self.git(root, "config", "user.name", "Disposable test")
		self.git(root, "config", "user.email", "fixture@example.invalid")

	def commit(self, root):
		self.git(root, "add", "-A")
		self.git(root, "commit", "-m", "fixture")
		return self.git(root, "rev-parse", "HEAD")

	def mode(self, mode):
		(self.home / "mode").write_text(mode)

	def review_bytes(self):
		return {lang: (self.reviews / (lang + "-review.json")).read_bytes() for lang in LANGS}

	def events(self):
		path = self.home / "native-events.log"
		return path.read_text().splitlines() if path.exists() else []

	def prepare(self):
		p = run([sys.executable, str(self.helper), "--shared", "--", sys.executable,
			str(self.updater), "--prepare", "--yes", "--no-cron-check", "--target", self.target],
			self.mw, self.env)
		self.assertIn("PREPARATION=COMPLETE", p.stdout)
		self.assertEqual(self.git(self.mw, "rev-parse", "HEAD"), self.old)
		self.assertEqual(self.review_bytes(), self.original_reviews)
		self.assertEqual(self.events(), [])
		return p.stdout

	def apply(self, ok=True):
		return run([sys.executable, str(self.updater), "--yes", "--no-cron-check",
			"--target", self.target], self.mw, self.env, ok=ok)

	def assert_preserved(self):
		self.assertEqual(self.git(self.mw, "rev-parse", "HEAD"), self.target)
		self.assertEqual(self.git(self.core, "rev-parse", "HEAD"), self.core_pin)
		self.assertEqual(self.review_bytes(), self.original_reviews)
		self.assertFalse(self.pending.exists())
		self.assertEqual(self.git(self.mw, "status", "--porcelain", "--untracked-files=no"), "")

	def test_actual_preparation_and_application(self):
		self.assertIn("PLAN=COMPATIBLE_STATIC_RELEASE", self.prepare())
		pointer = json.loads(self.pending.read_text())
		self.assertEqual(pointer["kind"], "static")
		record = json.loads((self.updates / pointer["folder"] / "neutral-evidence.json").read_text())
		self.assertEqual(digest(record), pointer["neutral"])
		self.assertEqual(record["before"], record["target"])
		self.assertIn("DEPLOYMENT=COMPLETE", self.apply().stdout)
		self.assert_preserved()
		self.assertEqual(self.events(), ["maintain-reviewed-graph"])
		events = [json.loads(l) for l in (self.home / "external-events.jsonl").read_text().splitlines()]
		for lang in LANGS:
			self.assertEqual(sum(e["tool"] == "php" and e["language"] == lang and e["stage"]
				for e in events), 2)
			self.assertEqual(sum(e["tool"] == "php" and e["language"] == lang and not e["stage"]
				for e in events), 4)

	def test_equal_compatibility_is_not_exact_runtime(self):
		self.mode("stage-drift")
		self.assertIn("PLAN=COMPATIBLE_APPLICATION", self.prepare())
		pointer = json.loads(self.pending.read_text())
		self.assertEqual(pointer["kind"], "reviewed")
		folder = self.updates / pointer["folder"]
		for lang in LANGS:
			old = json.loads((folder / (lang + "-previous.json")).read_text())
			new = json.loads((folder / (lang + "-review.json")).read_text())
			self.assertNotEqual(old["reader_review_sha256"], new["reader_review_sha256"])
			self.assertEqual(old["maintenance_compatibility_sha256"], new["maintenance_compatibility_sha256"])

	def test_changed_durable_evidence_stops_before_checkout(self):
		self.prepare()
		pointer = json.loads(self.pending.read_text())
		path = self.updates / pointer["folder"] / "neutral-evidence.json"
		record = json.loads(path.read_text())
		record["target"]["en"]["runtime_sha256"] = "1" * 64
		save(path, record)
		result = self.apply(ok=False)
		self.assertNotEqual(result.returncode, 0)
		self.assertIn("Invalid neutral release evidence", result.stdout)
		self.assertEqual(self.git(self.mw, "rev-parse", "HEAD"), self.old)
		self.assertEqual(self.events(), [])
		self.assertTrue(self.pending.exists())

	def test_configuration_change_stops_before_checkout(self):
		self.prepare()
		self.write("LocalSettings_fr.php", "<?php\n// changed private configuration\n")
		result = self.apply(ok=False)
		self.assertNotEqual(result.returncode, 0)
		self.assertIn("Neutral release configuration differs", result.stdout)
		self.assertEqual(self.git(self.mw, "rev-parse", "HEAD"), self.old)
		self.assertEqual(self.events(), [])
		self.assertTrue(self.pending.exists())

	def test_post_checkout_drift_revokes_and_resume_rechecks(self):
		self.prepare()
		self.mode("after-drift")
		result = self.apply(ok=False)
		self.assertNotEqual(result.returncode, 0)
		self.assertIn("Exact neutral runtime differs", result.stdout)
		self.assertIn("CHECKPOINTS=REVOKED", result.stdout)
		self.assertEqual(self.git(self.mw, "rev-parse", "HEAD"), self.target)
		self.assertEqual(self.review_bytes(), self.original_reviews)
		self.assertEqual(self.events(), ["revoke-reviewed-graph"])
		self.assertTrue(self.pending.exists())
		# Even when the checkout is already at target, do not renew without
		# rechecking the same durable evidence and exact live runtime.
		result = self.apply(ok=False)
		self.assertNotEqual(result.returncode, 0)
		self.assertEqual(self.events(), ["revoke-reviewed-graph", "revoke-reviewed-graph"])
		self.mode("normal")
		self.assertIn("DEPLOYMENT=COMPLETE", self.apply().stdout)
		self.assert_preserved()
		self.assertEqual(self.events(), ["revoke-reviewed-graph", "revoke-reviewed-graph",
			"maintain-reviewed-graph"])

	def test_direct_static_invocation_without_journal_refused(self):
		result = run([sys.executable, str(self.helper), "--", sys.executable,
			str(self.mw / "maintenance/deployCompatibleGraphRelease.py"), "--target", self.target,
			"--static-from", self.old, "--apply-reviewed-compatible-release"],
			self.mw, self.env, ok=False)
		self.assertNotEqual(result.returncode, 0)
		self.assertEqual(self.git(self.mw, "rev-parse", "HEAD"), self.old)
		self.assertEqual(self.events(), [])
		self.assertFalse(self.pending.exists())


if __name__ == "__main__":
	if (os.environ.get("CI") != "true" or os.environ.get("GITHUB_ACTIONS") != "true" or
			not (CORE / "maintenance/runArgumentGraphCampaign.py").is_file()):
		raise RuntimeError("Only run on an isolated CI runner with the pinned Core checkout")
	expected = run(["git", "ls-tree", "HEAD", "extensions/Wikidebates"], SOURCE).stdout.split()[2]
	assert run(["git", "rev-parse", "HEAD"], CORE).stdout.strip() == expected
	unittest.main(verbosity=2)
