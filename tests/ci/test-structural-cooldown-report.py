"""Disposable tests of the queue report projection; no production commands."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess

path = Path(__file__).resolve().parents[2] / "maintenance/runCacheMaintenance.py"
spec = importlib.util.spec_from_file_location("dispatcher", path)
dispatcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dispatcher)


def sample(**changes):
	data = {
		"type": "wikidebates-daily-cache-preparation",
		"wiki": "enwikidebates", "mode": "execute",
		"stop_reason": "queue-only", "limit": 50,
		"queue_processed": 50, "queue_acknowledged": 50,
		"queue_discarded_deleted": 0, "queue_deferred": 0,
		"scan_processed": 0, "scan_deferred": 0, "scan_skipped_queue": 0,
		"start_after": 73, "last_page_id": 73,
	}
	data.update(changes)
	return json.dumps(data).encode()


class QueueCooldownProjection(unittest.TestCase):
	def test_backward_compatible(self):
		self.assertEqual(dispatcher.queue_report(sample(), "en"), {
			"reason": "queue-only", "processed": 50, "acknowledged": 50,
			"discarded": 0, "deferred": 0
		})

	def test_new_counts(self):
		for held in (0, 21, 30):
			report = dispatcher.queue_report(sample(queue_cooldown=held,
				queue_cooldown_skip_budget_reached=held == 30), "en")
			self.assertEqual(report["cooldown"], held)
			self.assertEqual(report["cooldown_budget_reached"], int(held == 30))
			self.assertEqual(report["processed"], 50)
			self.assertEqual(report["acknowledged"], 50)

	def test_invalid_optional_counts(self):
		for fields in (
				{"queue_cooldown": 21},
				{"queue_cooldown_skip_budget_reached": False},
				{"queue_cooldown": True, "queue_cooldown_skip_budget_reached": False},
				{"queue_cooldown": -1, "queue_cooldown_skip_budget_reached": False},
				{"queue_cooldown": 31, "queue_cooldown_skip_budget_reached": True},
				{"queue_cooldown": 30, "queue_cooldown_skip_budget_reached": False},
				{"queue_cooldown": 21, "queue_cooldown_skip_budget_reached": True},
				{"queue_cooldown": 21, "queue_cooldown_skip_budget_reached": 0},
		):
			with self.subTest(fields=fields):
				self.assertIsNone(dispatcher.queue_report(sample(**fields), "en"))

	def test_existing_guards(self):
		for fields in (
				{"queue_processed": 51}, {"queue_acknowledged": 51},
				{"last_page_id": 74}, {"scan_processed": 1},
				{"wiki": "frwikidebates"}, {"mode": "preview"},
		):
			with self.subTest(fields=fields):
				self.assertIsNone(dispatcher.queue_report(sample(queue_cooldown=21,
					queue_cooldown_skip_budget_reached=False, **fields), "en"))

	def test_dispatch_separate_marker(self):
		with tempfile.TemporaryDirectory() as directory:
			root = Path(directory)
			(root / "maintenance").mkdir()
			for name in ("run.php", "withFarmDeploymentLock.py"):
				(root / "maintenance" / name).touch()
			for fields in ({}, {"queue_cooldown": 21, "queue_cooldown_skip_budget_reached": False}):
				output = io.StringIO()
				with patch.object(dispatcher.subprocess, "run",
						return_value=subprocess.CompletedProcess([], 0, sample(**fields))), \
						contextlib.redirect_stdout(output):
					self.assertEqual(dispatcher.dispatch(root, "queue", "en"), 0)
				expected = ["CACHE_QUEUE_END wiki=en reason=queue-only processed=50 acknowledged=50 discarded=0 deferred=0"]
				if fields:
					expected.insert(0, "CACHE_QUEUE_COOLDOWN wiki=en held=21 budget_reached=0")
				self.assertEqual(output.getvalue().splitlines(), expected)


if __name__ == "__main__":
	unittest.main(verbosity=2)
