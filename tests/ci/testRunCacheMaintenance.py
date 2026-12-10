#!/usr/bin/env python3
"""Offline dispatcher tests: never start real MediaWiki or access production."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[2] / "maintenance/runCacheMaintenance.py"
spec = importlib.util.spec_from_file_location("dispatcher", SOURCE)
dispatcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dispatcher)


def fixture(wiki="fr"):
	return {
		"type": "wikidebates-daily-cache-preparation",
		"wiki": wiki + "wikidebates", "mode": "execute",
		"stop_reason": "queue-only", "limit": 50,
		"queue_processed": 3, "queue_acknowledged": 2,
		"queue_discarded_deleted": 0, "queue_deferred": 1,
		"scan_processed": 0, "scan_deferred": 0, "scan_skipped_queue": 0,
		"start_after": 123, "last_page_id": 123,
		"pages": [{"title": "PRIVATE-SENTINEL"}],
	}


class DispatcherTest(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.root = Path(self.temp.name)
		for name in ("maintenance/withFarmDeploymentLock.py", "maintenance/run.php",
				"extensions/Wikidebates/maintenance/scanCacheWindow.sh"):
			path = self.root / name
			path.parent.mkdir(parents=True, exist_ok=True)
			path.touch()
		env = patch.dict(os.environ, {}, clear=True)
		env.start()
		self.addCleanup(env.stop)
		self.stdout = io.StringIO()
		self.stderr = io.StringIO()
		for manager in (contextlib.redirect_stdout(self.stdout),
				contextlib.redirect_stderr(self.stderr)):
			manager.__enter__()
			self.addCleanup(manager.__exit__, None, None, None)
		self.run = patch.object(dispatcher.subprocess, "run")
		self.child = self.run.start()
		self.addCleanup(self.run.stop)
		self.exec = patch.object(dispatcher.os, "execve")
		self.history = self.exec.start()
		self.addCleanup(self.exec.stop)

	def call(self, mode="queue", wiki="fr"):
		return dispatcher.dispatch(self.root, mode, wiki)

	def response(self, data, status=0):
		body = data if isinstance(data, bytes) else json.dumps(data).encode()
		self.child.return_value = subprocess.CompletedProcess([], status, stdout=body)

	def test_both_queues_use_only_locked_direct_edits(self):
		for wiki in ("fr", "en"):
			with self.subTest(wiki=wiki):
				self.response(fixture(wiki))
				self.assertEqual(self.call(wiki=wiki), 0)
				args, kwargs = self.child.call_args
				self.assertEqual(args[0], [
					"/usr/bin/python3", "-B",
					str(self.root / "maintenance/withFarmDeploymentLock.py"),
					"--shared", "--wait", "0", "--", "/usr/bin/php",
					"maintenance/run.php", "Wikidebates:prepareDailyCaches",
					"--wiki=" + wiki, "--execute", "--queue-only", "--limit=50",
					"--queue-limit=50", "--max-seconds=840", "--max-load=6",
					"--minerva-devices=android,iphone", "--minerva-delay-ms=1500",
					"--delay-ms=1000", "--json",
				])
				self.assertEqual(kwargs["cwd"], self.root)
		self.assertIn("acknowledged=2", self.stdout.getvalue())
		self.assertNotIn("PRIVATE-SENTINEL", self.stdout.getvalue() + self.stderr.getvalue())
		self.history.assert_not_called()

	def test_history_delegates_without_outer_lock_or_activation(self):
		for wiki in ("fr", "en"):
			with self.subTest(wiki=wiki):
				self.history.return_value = 0
				self.assertEqual(self.call("history", wiki), 0)
				args = self.history.call_args.args
				self.assertEqual(args[:2], ("/bin/sh", ["/bin/sh",
					str(self.root / "extensions/Wikidebates/maintenance/scanCacheWindow.sh"), wiki]))
				self.assertEqual(args[2], {
					"WD_CACHE_WINDOW_DEPLOYMENT_LOCK": "1",
					"WD_CACHE_WINDOW_PHP": "/usr/bin/php",
				})
		self.child.assert_not_called()

	def test_invalid_arguments_never_launch(self):
		for mode, wiki in (("other", "fr"), ("queue", "de"), ("history", "fr;echo")):
			self.assertEqual(self.call(mode, wiki), 2)
		self.child.assert_not_called()
		self.history.assert_not_called()

	def test_inherited_lock_never_launches(self):
		for marker in dispatcher.LOCK_MARKERS:
			with patch.dict(os.environ, {marker: "9"}):
				self.assertEqual(self.call(), 2)
				self.assertEqual(self.call("history"), 2)
		self.child.assert_not_called()
		self.history.assert_not_called()

	def test_missing_or_symlink_entrypoint(self):
		script = self.root / "extensions/Wikidebates/maintenance/scanCacheWindow.sh"
		script.unlink()
		self.assertEqual(self.call("history"), 2)
		script.symlink_to(self.root / "maintenance/run.php")
		self.assertEqual(self.call("history"), 2)
		(self.root / "maintenance/withFarmDeploymentLock.py").unlink()
		self.assertEqual(self.call(), 2)
		self.history.assert_not_called()
		self.child.assert_not_called()

	def test_only_exact_deployment_busy_is_normal(self):
		self.response(dispatcher.LOCK_BUSY + b"\n", 75)
		self.assertEqual(self.call(), 0)
		self.assertIn("deployment-lock-busy", self.stdout.getvalue())
		self.response(b"PRIVATE-SENTINEL", 75)
		self.assertEqual(self.call(), 1)
		self.response(fixture(), 1)
		self.assertEqual(self.call(), 1)
		self.assertNotIn("PRIVATE-SENTINEL", self.stdout.getvalue() + self.stderr.getvalue())

	def test_normal_pause_reasons(self):
		for reason in ("graph-deferred", "time-budget", "system-load", "queue-only"):
			self.response(fixture() | {"stop_reason": reason})
			self.assertEqual(self.call(), 0)

	def test_rejects_bad_reports(self):
		for changes in (
			{"wiki": "enwikidebates"}, {"type": "other"}, {"mode": "preview"},
			{"stop_reason": "PRIVATE-SENTINEL"}, {"queue_processed": True},
			{"queue_processed": 51}, {"queue_acknowledged": 4},
			{"queue_deferred": -1}, {"scan_processed": 1}, {"scan_deferred": 1},
			{"scan_skipped_queue": 1}, {"last_page_id": 124}, {"limit": 100},
			{"start_after": None},
		):
			with self.subTest(changes=changes):
				self.response(fixture() | changes)
				self.assertEqual(self.call(), 1)
		for raw in (b"[]", b"null", b"PRIVATE-SENTINEL", b"\xff", b"{}"):
			self.response(raw)
			self.assertEqual(self.call(), 1)
		self.assertNotIn("PRIVATE-SENTINEL", self.stdout.getvalue() + self.stderr.getvalue())

	def test_launch_failure(self):
		self.child.side_effect = OSError("PRIVATE-SENTINEL")
		self.assertEqual(self.call(), 2)
		self.history.side_effect = OSError("PRIVATE-SENTINEL")
		self.assertEqual(self.call("history"), 2)
		self.assertNotIn("PRIVATE-SENTINEL", self.stdout.getvalue() + self.stderr.getvalue())


if __name__ == "__main__":
	unittest.main()
