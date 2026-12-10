#!/usr/bin/env python3
"""Exercise the actual dispatcher, pinned Core shell and Farm flock in isolation."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

FARM = Path(__file__).resolve().parents[2]
CORE = FARM / "extensions/Wikidebates"
LOCK = FARM / "maintenance/withFarmDeploymentLock.py"
DISPATCH = FARM / "maintenance/runCacheMaintenance.py"
LOCK_API = runpy.run_path(str(LOCK))

# This is a fake MediaWiki entry point in a new private temporary tree. No
# LocalSettings, real database, real wiki PHP bootstrap or network is used.
PHP_FIXTURE = r'''<?php
$root = dirname(__DIR__);
$scenario = json_decode(file_get_contents($root . '/scenario.json'), true, 512, JSON_THROW_ON_ERROR);
$args = array_slice($argv, 1);
if (getenv('WD_FARM_DEPLOY_LOCK_MODE') !== 'shared' ||
	!ctype_digit((string)getenv('WD_FARM_DEPLOY_LOCK_FD')) ||
	!in_array($args[1] ?? null, ['--wiki=fr', '--wiki=en'], true)) {
	exit(91);
}
$wiki = substr($args[1], 7);
file_put_contents($root . '/events.jsonl', json_encode($args, JSON_THROW_ON_ERROR) . "\n",
	FILE_APPEND | LOCK_EX);
if ($args[0] === 'Wikidebates:prepareParallelCaches' && count($args) === 3 && $args[2] === '--status') {
	echo $scenario[$wiki]['body'];
	exit($scenario[$wiki]['exit']);
}
if ($args[0] !== 'Wikidebates:prepareDailyCaches' ||
	!in_array('--execute', $args, true) || !in_array('--json', $args, true)) {
	exit(92);
}
$queue = in_array('--queue-only', $args, true);
echo json_encode([
	'type' => 'wikidebates-daily-cache-preparation',
	'wiki' => $wiki . 'wikidebates', 'mode' => 'execute',
	'limit' => $queue ? 50 : 100,
	'stop_reason' => $queue ? 'queue-only' : 'cycle-complete',
	'queue_processed' => 1, 'queue_acknowledged' => 1,
	'queue_discarded_deleted' => 0, 'scan_processed' => $queue ? 0 : 1,
	'scan_deferred' => 0, 'scan_skipped_queue' => 0,
	'start_after' => 12, 'last_page_id' => $queue ? 12 : 13,
	'pages' => [['title' => 'PRIVATE-FIXTURE-SENTINEL']],
], JSON_THROW_ON_ERROR);
'''

# Real lock implementation, with only its private directory set to the
# disposable test tree. The production helper's CLI and account are untouched.
HELPER = '''import runpy, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
if sys.argv[1:5] != ["--shared", "--wait", "0", "--"]:
	sys.exit(93)
api = runpy.run_path((root / "lock-source.txt").read_text())
try:
	sys.exit(api["run_locked"](root / "deployment", sys.argv[5:], shared=True))
except BlockingIOError:
	print("Farm deployment/maintenance lock busy; no command executed.", file=sys.stderr)
	sys.exit(75)
'''


def status(wiki, state="complete", trial=None, **extra):
	checkpoint = {"state": state}
	if trial is not None:
		checkpoint["trial"] = trial
	return {"type": "wikidebates-parallel-backfill", "mode": "status",
		"wiki": wiki + "wikidebates", "checkpoint": checkpoint} | extra


class Integration(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory(prefix="wd-dispatcher-fixture-")
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name)
		for path in ("maintenance", "extensions/Wikidebates/maintenance", "deployment", "home", "history"):
			(self.root / path).mkdir(parents=True, mode=0o700)
		shutil.copyfile(CORE / "maintenance/scanCacheWindow.sh",
			self.root / "extensions/Wikidebates/maintenance/scanCacheWindow.sh")
		(self.root / "maintenance/run.php").write_text(PHP_FIXTURE)
		(self.root / "maintenance/withFarmDeploymentLock.py").write_text(HELPER)
		(self.root / "lock-source.txt").write_text(str(LOCK))
		self.scenario = {wiki: {"body": json.dumps(status(wiki)), "exit": 0}
			for wiki in ("fr", "en")}
		self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.root / "home"),
			"WD_CACHE_WINDOW_LOCK_DIR": str(self.root / "history"),
			"WD_CACHE_WINDOW_SECONDS": "2700"}

	def call(self, mode, wiki):
		(self.root / "scenario.json").write_text(json.dumps(self.scenario))
		events = self.root / "events.jsonl"
		events.write_text("")
		# Directly exercise the dispatcher function only on the synthetic root;
		# the real CLI still enforces the webmaster account.
		proc = subprocess.run([sys.executable, "-B", "-c",
			"import runpy, sys; from pathlib import Path; "
			"sys.exit(runpy.run_path(sys.argv[1])['dispatch'](Path(sys.argv[2]), sys.argv[3], sys.argv[4]))",
			str(DISPATCH), str(self.root), mode, wiki], cwd=self.root, env=self.env,
			capture_output=True, text=True, timeout=15)
		log = proc.stdout + proc.stderr
		self.assertNotIn("PRIVATE-FIXTURE-SENTINEL", log)
		return proc.returncode, log, [json.loads(line) for line in events.read_text().splitlines()]

	def set_status(self, wiki, value, code=0):
		self.scenario[wiki] = {"body": value if isinstance(value, str) else json.dumps(value),
			"exit": code}

	def test_queue_independent_of_history(self):
		self.set_status("fr", status("fr", "failed"))
		self.set_status("en", status("en", "running"))
		for wiki in ("fr", "en"):
			with self.subTest(wiki=wiki):
				code, log, calls = self.call("queue", wiki)
				self.assertEqual(code, 0, log)
				self.assertIn("acknowledged=1", log)
				self.assertEqual(len(calls), 1)
				self.assertIn("--queue-only", calls[0])
				self.assertIn("--wiki=" + wiki, calls[0])
				self.assertIn("--limit=50", calls[0])

	def test_terminal_both_wikis(self):
		self.set_status("en", status("en", "retired"))
		for wiki in ("fr", "en"):
			with self.subTest(wiki=wiki):
				code, log, calls = self.call("history", wiki)
				self.assertEqual(code, 0, log)
				self.assertIn("reason=cycle-complete", log)
				self.assertEqual(len(calls), 3)
				self.assertEqual(calls[:2], [
					["Wikidebates:prepareParallelCaches", "--wiki=fr", "--status"],
					["Wikidebates:prepareParallelCaches", "--wiki=en", "--status"]])
				self.assertEqual(calls[2][0:2], ["Wikidebates:prepareDailyCaches", "--wiki=" + wiki])
				self.assertNotIn("--queue-only", calls[2])
				fd = LOCK_API["acquire_lock"](self.root / "deployment")
				os.close(fd)

	def test_peer_and_own_nonterminal_block(self):
		for wiki in ("fr", "en"):
			peer = "en" if wiki == "fr" else "fr"
			for blocked in (wiki, peer):
				for state in ("running", "paused", "failed", "trial-ended", "unknown"):
					with self.subTest(wiki=wiki, blocked=blocked, state=state):
						self.set_status(blocked, status(blocked, state, False))
						code, log, calls = self.call("history", wiki)
						self.assertEqual(code, 0, log)
						self.assertIn("reason=initial-backfill-incomplete", log)
						self.assertTrue(calls)
						self.assertTrue(all(call[0] == "Wikidebates:prepareParallelCaches" for call in calls))
						self.set_status(blocked, status(blocked))

	def test_malformed_wrong_wiki_and_failed_status(self):
		for report, exit_code in (("PRIVATE-FIXTURE-SENTINEL", 0), (status("fr"), 0),
				(status("en", mode="preview"), 0), (status("en"), 1)):
			self.set_status("en", report, exit_code)
			code, log, calls = self.call("history", "fr")
			self.assertEqual(code, 1, log)
			self.assertEqual(len(calls), 2)
			self.assertTrue(all(call[-1] == "--status" for call in calls))

	def test_deployment_busy_prevents_both_modes(self):
		fd = LOCK_API["acquire_lock"](self.root / "deployment")
		try:
			for mode in ("queue", "history"):
				for wiki in ("fr", "en"):
					code, log, calls = self.call(mode, wiki)
					self.assertEqual(code, 0, log)
					self.assertIn("reason=deployment-lock-busy", log)
					self.assertEqual(calls, [])
		finally:
			os.close(fd)

	def test_existing_history_lock_prevents_same_wiki_only(self):
		lockfile = self.root / "history/fr.lock"
		import fcntl
		with lockfile.open("w") as stream:
			fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
			code, log, calls = self.call("history", "fr")
			self.assertEqual(code, 0, log)
			self.assertIn("reason=already-running", log)
			self.assertEqual(calls, [])
			code, log, calls = self.call("history", "en")
			self.assertEqual(code, 0, log)
			self.assertEqual(len(calls), 3)


if __name__ == "__main__":
	if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("CI") != "true":
		sys.exit("CI-only disposable dispatcher integration")
	if (FARM / "LocalSettings.php").exists():
		sys.exit("Refusing to run in an installed wiki")
	expected = subprocess.check_output(["git", "ls-tree", "HEAD", "extensions/Wikidebates"],
		cwd=FARM, text=True).split()[2]
	actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=CORE, text=True).strip()
	if actual != expected:
		sys.exit("Core checkout does not match Farm gitlink")
	unittest.main()
