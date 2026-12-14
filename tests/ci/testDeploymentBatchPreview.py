import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import deploymentCoordinator as dc
import deploymentScheduling as ds
import testDeploymentScheduling as fixtures

A, NOW = fixtures.A, fixtures.NOW


class BatchPreviewTests(unittest.TestCase):
	def test_read_only_api_blocks_mutations_before_transport(self):
		api = dc.Api("core", "farm", read_only=True)
		with patch.object(ds, "request_json", return_value={"ok": True}) as request:
			for method, data in (("POST", {}), ("PUT", {}), ("PATCH", {}), ("DELETE", None), ("GET", {})):
				with self.subTest(method=method), self.assertRaises(RuntimeError):
					api.request(dc.FARM, "/anything", method, data)
			request.assert_not_called()
			self.assertEqual(api.requests, 0)
			self.assertEqual(api.write_requests, 0)
			self.assertEqual(api.request(dc.FARM, "/anything"), {"ok": True})

	def test_preview_returns_before_holds_closes_reservations_or_reconciliation(self):
		f = fixtures.ReconcileQueueTests()
		source = f.source(456, 30)
		core = f.coordinator("core", [source])
		preview = Mock()
		self.assertTrue(ds.reconcile_active((core,), {"core": {}}, A,
			lambda row, slug: row["identity"], NOW, f.Blocked, f.Superseded, preview=preview))
		entries, owner, now, eligible = preview.call_args.args
		self.assertEqual(owner.source, source)
		self.assertEqual(entries, (owner,))
		self.assertEqual(now, NOW)
		self.assertTrue(callable(eligible))
		for name in ("close", "defer_queue", "renew_queue", "reconcile_core", "defer_ordinary",
				"reserve_ordinary", "reconcile_ordinary_slot", "write", "gate"):
			getattr(core, name).assert_not_called()

	def test_preview_rejects_writable_or_pilot_coordinator(self):
		for mode, readonly in (("active", False), ("pilot", True)):
			coordinator = dc.Coordinator(dc.Api("core", "farm", read_only=readonly), "bot", mode, 42)
			with self.subTest(mode=mode), patch.object(coordinator, "get") as get, self.assertRaises(RuntimeError):
				coordinator.run(preview_batch=True)
			get.assert_not_called()

	def test_preview_mode_uses_read_only_scheduler_callback(self):
		c = dc.Coordinator(dc.Api("core", "farm", read_only=True), "bot", "active", 42)
		with patch.object(c, "verify_rules"), patch.object(c, "get", return_value={}), \
				patch.object(dc, "valid_rules", return_value=True), patch.object(c, "open_prs", return_value=[]), \
				patch.object(c, "main", return_value=A), patch.object(ds, "reconcile_active") as queue:
			self.assertEqual(c.run(preview_batch=True), 0)
			self.assertTrue(callable(queue.call_args.kwargs["preview"]))

	def test_manual_preview_downgrades_all_write_permissions_and_keeps_default(self):
		root = Path(__file__).resolve().parents[2]
		w = json.loads((root / ".github" / "workflows" / "deployment-coordinator.yml").read_text())
		option = w["on"]["workflow_dispatch"]["inputs"]["batch_preview"]
		self.assertIs(option["default"], False)
		self.assertEqual(option["type"], "boolean")
		steps = w["jobs"]["reconcile"]["steps"]
		permissions = [value for step in steps for key, value in step.get("with", {}).items()
			if key.startswith("permission-") and ("write" in value)]
		self.assertEqual(len(permissions), 5)
		for value in permissions:
			self.assertIn("github.event_name == 'workflow_dispatch' && inputs.batch_preview == true && 'read' || 'write'", value)
		run = next(step for step in steps if step.get("name") == "Reconcile using only trusted API state")
		self.assertIn("inputs.batch_preview == true", run["env"]["BATCH_PREVIEW"])
		self.assertIn("--preview-batch", run["run"])
		self.assertIn("else\n\tpython3 tests/ci/deploymentCoordinator.py\nfi", run["run"])
