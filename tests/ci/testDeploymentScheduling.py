import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.client import RemoteDisconnected, IncompleteRead
from unittest.mock import Mock, patch

import deploymentScheduling as ds

A, B, C = "a" * 40, "b" * 40, "c" * 40
NOW = datetime(2026, 12, 14, 16, tzinfo=timezone.utc)


def response(value):
	obj = Mock()
	obj.__enter__ = Mock(return_value=obj)
	obj.__exit__ = Mock(return_value=False)
	obj.read.return_value = json.dumps(value).encode()
	return obj


class TransportTests(unittest.TestCase):
	def invoke(self, method, effects):
		attempt, retry = Mock(), Mock()
		req = urllib.request.Request("https://api.github.com/repos/example/test/compare/a...b",
			method=method, data=b"{}" if method != "GET" else None)
		with patch("urllib.request.urlopen", side_effect=effects), patch("time.sleep") as sleep:
			result = ds.request_json(req, attempt, retry)
		return result, attempt.call_count, retry.call_count, [c.args[0] for c in sleep.call_args_list]

	def test_remote_disconnect_and_truncated_body_recovered(self):
		self.assertEqual(self.invoke("GET", [RemoteDisconnected(), IncompleteRead(b"x", 5), response({"ok": True})]),
			({"ok": True}, 3, 2, [1, 2]))

	def test_read_retry_limit_and_no_secret_in_error(self):
		attempt, retry = Mock(), Mock()
		with patch("urllib.request.urlopen", side_effect=RemoteDisconnected("private body")) as call, patch("time.sleep"):
			with self.assertRaises(RuntimeError) as error:
				ds.request_json(urllib.request.Request("https://api.github.com"), attempt, retry)
			self.assertNotIn("private body", str(error.exception))
			self.assertEqual((call.call_count, attempt.call_count, retry.call_count), (3, 3, 2))

	def test_transient_http_retry_and_bounded_retry_after(self):
		error = urllib.error.HTTPError("https://api.github.com", 503, "temporary", {"retry-after": "4"}, io.BytesIO(b""))
		self.assertEqual(self.invoke("GET", [error, response(7)]), (7, 2, 1, [4]))
		for code, headers in ((403, {}), (429, {"retry-after": "1"}), (404, {}), (503, {"retry-after": "120"})):
			with self.subTest(code=code, headers=headers), patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError(
					"https://api.github.com", code, "error", headers, io.BytesIO(b""))) as call, patch("time.sleep") as sleep:
				with self.assertRaises(urllib.error.HTTPError):
					ds.request_json(urllib.request.Request("https://api.github.com"), Mock(), Mock())
				call.assert_called_once()
				sleep.assert_not_called()

	def test_mutations_never_retry_and_ambiguous_result_is_not_runtime_error(self):
		for method in ("POST", "PATCH", "PUT", "DELETE"):
			for error in (RemoteDisconnected(), TimeoutError(), urllib.error.HTTPError("https://api.github.com", 502,
					"error", {}, io.BytesIO(b"")), response(None)):
				with self.subTest(method=method, error=type(error).__name__), patch("urllib.request.urlopen", side_effect=[error]) as call, patch("time.sleep") as sleep:
					if not isinstance(error, Exception):
						error.read.return_value = b"{"
					with self.assertRaises(ds.AmbiguousWrite) as caught:
						ds.request_json(urllib.request.Request("https://api.github.com", method=method, data=b"{}"), Mock(), Mock())
					self.assertNotIsInstance(caught.exception, RuntimeError)
					call.assert_called_once()
					sleep.assert_not_called()

	def test_non_object_or_empty_mutation_response_is_ambiguous(self):
		for value in (None, {}, [], "OK", False, 42):
			with self.subTest(value=value), patch("urllib.request.urlopen", return_value=response(value)) as call, \
					patch("time.sleep") as sleep:
				with self.assertRaises(ds.AmbiguousWrite):
					ds.request_json(urllib.request.Request("https://api.github.com", method="POST", data=b"{}"),
						Mock(), Mock())
				call.assert_called_once()
				sleep.assert_not_called()


class GitTreeTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.repo = Path(self.temp.name)
		self.git("init", "-q")
		self.git("config", "user.name", "Fixture")
		self.git("config", "user.email", "fixture@example.invalid")
		(self.repo / "extensions").mkdir()
		(self.repo / "extensions" / "file").write_text("base\n")
		(self.repo / "extensions.txt").write_text("sibling\n")
		(self.repo / "executable").write_text("#!/bin/sh\n")
		(self.repo / "executable").chmod(0o755)
		(self.repo / "lien").symlink_to("executable")
		(self.repo / "café").write_text("UTF-8\n")
		self.git("add", ".")
		self.git("update-index", "--add", "--cacheinfo", "160000," + A + ",extensions/Wikidebates")
		self.git("update-index", "--add", "--cacheinfo", "160000," + A + ",extensions/Other")
		self.base = self.git("write-tree")
		self.reads = []

	def git(self, *args):
		return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

	def tree(self, sha):
		self.reads.append(sha)
		raw = subprocess.check_output(["git", "-C", str(self.repo), "ls-tree", "-z", sha])
		rows = []
		for record in raw.split(b"\0"):
			if not record:
				continue
			meta, name = record.split(b"\t", 1)
			mode, kind, pin = meta.decode().split()
			rows.append(dict(path=name.decode(), mode=mode, type=kind, sha=pin))
		return {"sha": sha, "truncated": False, "tree": rows}

	def test_exact_tree_matches_real_git_and_needs_only_two_tree_reads(self):
		predicted = ds.expected_gitlink_tree(self.tree, self.base, "extensions/Wikidebates", B)
		self.git("update-index", "--cacheinfo", "160000," + B + ",extensions/Wikidebates")
		self.assertEqual(predicted, self.git("write-tree"))
		self.assertEqual(len(self.reads), 2)
		# Another gitlink or file changes the whole-tree proof.
		self.git("update-index", "--cacheinfo", "160000," + C + ",extensions/Other")
		self.assertNotEqual(predicted, self.git("write-tree"))
		self.git("update-index", "--cacheinfo", "160000," + A + ",extensions/Other")
		self.git("update-index", "--chmod=-x", "executable")
		self.assertNotEqual(predicted, self.git("write-tree"))

	def test_incomplete_or_substituted_nested_tree_refused(self):
		for modification in ("truncated", "duplicate", "removed", "mode", "sha"):
			def changed(sha):
				row = self.tree(sha)
				if sha == self.base:
					return row
				if modification == "truncated": row["truncated"] = True
				if modification == "duplicate": row["tree"].append(dict(row["tree"][0]))
				if modification == "removed": row["tree"].pop()
				if modification == "mode": row["tree"][0]["mode"] = "100755"
				if modification == "sha": row["tree"][0]["sha"] = C
				return row
			with self.subTest(modification=modification), self.assertRaises(ValueError):
				ds.expected_gitlink_tree(changed, self.base, "extensions/Wikidebates", B)

	def test_missing_or_non_gitlink_refused(self):
		for path in ("extensions/file", "extensions/absent", "extensions", "extensions/../executable"):
			with self.subTest(path=path), self.assertRaises(ValueError):
				ds.expected_gitlink_tree(self.tree, self.base, path, B)

	def test_root_and_deep_gitlinks_match_real_git(self):
		for path in ("RootPin", "extensions/deep/Other"):
			self.git("update-index", "--add", "--cacheinfo", "160000," + A + "," + path)
		base = self.git("write-tree")
		for path, depth in (("RootPin", 1), ("extensions/deep/Other", 3)):
			self.reads.clear()
			predicted = ds.expected_gitlink_tree(self.tree, base, path, B)
			self.assertEqual(len(self.reads), depth)
			self.git("update-index", "--cacheinfo", "160000," + B + "," + path)
			self.assertEqual(predicted, self.git("write-tree"))
			self.git("update-index", "--cacheinfo", "160000," + A + "," + path)

	def test_invalid_single_pin_inputs_refused_before_read(self):
		for base, path, head in ((None, "extensions/Other", B), ("invalid", "extensions/Other", B),
				(self.base, None, B), (self.base, "extensions/Other", "invalid"),
				(self.base, "", B), (self.base, "/extensions/Other", B),
				(self.base, "extensions//Other", B), (self.base, "extensions/./Other", B),
				(self.base, "extensions/Other/", B), (self.base, "extensions/Other\0", B)):
			with self.subTest(base=base, path=path, head=head), self.assertRaises(ValueError):
				ds.expected_gitlink_tree(self.tree, base, path, head)
		self.assertEqual(self.reads, [])

	def test_non_directory_and_wrong_tree_identity_refused(self):
		with self.assertRaises(ValueError):
			ds.expected_gitlink_tree(self.tree, self.base, "extensions/Other/child", B)
		def wrong_identity(sha):
			return dict(self.tree(sha), sha=C)
		with self.assertRaises(ValueError):
			ds.expected_gitlink_tree(wrong_identity, self.base, "extensions/Other", B)

	def test_single_pin_api_keeps_noop_semantics(self):
		self.assertEqual(ds.expected_gitlink_tree(self.tree, self.base, "extensions/Other", A), self.base)


class QueueTests(unittest.TestCase):
	def entry(self, slug, number, minutes, candidates=(), head=B, base=A, merged=False, marker=None):
		coordinator = SimpleNamespace(component=SimpleNamespace(slug=slug))
		source = {"number": number, "created_at": (NOW - timedelta(minutes=minutes)).isoformat(), "head": {"sha": head},
			"state": "closed" if merged else "open", "merged": merged}
		rows = [{"number": i + 100, "identity": (number, pin, farm), "state": "open",
			"created_at": (NOW - timedelta(minutes=age)).isoformat()}
			for i, (pin, farm, age) in enumerate(candidates)]
		return ds.queue_entry(coordinator, source, rows, base, lambda row, slug: row["identity"], NOW, marker)

	def test_existing_reservation_not_preempted_by_new_work(self):
		core = self.entry("core", 456, 50, [(B, A, 10)])
		other = self.entry("hitcounters", 4, 90)
		self.assertIs(ds.choose_entry([other, core], NOW, lambda e, expired: True), core)

	def test_expired_reservation_yields_and_can_be_reconsidered_when_ready(self):
		core = self.entry("core", 456, 80, [(B, A, 46)])
		other = self.entry("replacetext", 4, 60)
		self.assertIs(ds.choose_entry([core, other], NOW, lambda e, expired: True), other)
		self.assertIsNone(ds.choose_entry([core], NOW, lambda e, expired: not expired))
		self.assertIs(ds.choose_entry([core], NOW, lambda e, expired: True), core)

	def test_expired_merged_candidate_is_not_permanently_behind_new_arrivals(self):
		core = self.entry("core", 456, 80, [(B, A, 46)], merged=True)
		for age in (1, 5, 15, 30, 45):
			with self.subTest(age=age):
				other = self.entry("hitcounters", 4, age)
				self.assertIs(ds.choose_entry([other, core], NOW, lambda e, expired: True), core)
				self.assertIs(ds.choose_entry([other, core], NOW, lambda e, expired: not expired), other)
		older = self.entry("replacetext", 4, 60)
		self.assertIs(ds.choose_entry([older, core], NOW, lambda e, expired: True), older)

	def test_expired_open_candidate_rotates_even_with_continuous_new_arrivals(self):
		core = self.entry("core", 456, 80, [(B, A, 46)])
		other = self.entry("hitcounters", 4, 30)
		self.assertIs(ds.choose_entry([core, other], NOW, lambda e, expired: True), core)
		self.assertIs(ds.choose_entry([core, other], NOW, lambda e, expired: not expired), other)
		# Reconstruct the renewed turn on the next pass, without mutable local state.
		mark = NOW - timedelta(minutes=1)
		core = self.entry("core", 456, 140, [(B, A, 90)], marker=lambda pr: mark)
		self.assertEqual(core.reserved_since, mark)
		self.assertFalse(core.expired(NOW))
		self.assertIs(ds.choose_entry([core, other], NOW, lambda e, expired: True), core)
		# A later observation with a second expired turn places older waiting work first.
		later = NOW + timedelta(minutes=45)
		self.assertTrue(core.expired(later))
		self.assertIs(ds.choose_entry([core, other], later, lambda e, expired: True), other)

	def test_marker_is_bound_to_exact_candidate_and_bot_but_not_a_success(self):
		pr = {"html_url": "https://github.com/example/farm/pull/42"}
		marker = dict(ds.reservation_status(pr), creator={"login": "app[bot]"}, created_at=NOW.isoformat())
		self.assertEqual(marker["state"], "pending")
		self.assertEqual(ds.reservation_timestamp(pr, [dict(marker, creator={"login": "other"}), marker], "app[bot]"), NOW)
		self.assertIsNone(ds.reservation_timestamp(pr, [dict(marker, creator=None)], "app[bot]"))
		for change in ({"state": "success"}, {"target_url": "https://wrong.invalid"},
				{"description": "valid"}, {"created_at": "invalid"}):
			with self.subTest(change=change), self.assertRaises(ValueError):
				ds.reservation_timestamp(pr, [dict(marker, **change)], "app[bot]")

	def test_marker_keeps_waiting_age_after_base_drift_and_reads_bounded_history(self):
		mark = NOW - timedelta(minutes=10)
		lookup = Mock(return_value=mark)
		core = self.entry("core", 456, 140, [(B, C, 100), (B, C, 80), (B, C, 70)], marker=lookup)
		self.assertIsNone(core.current)
		self.assertEqual(core.waiting_since, mark)
		lookup.assert_called_once()
		self.assertEqual(lookup.call_args.args[0]["number"], 102)
		lookup.reset_mock()
		core = self.entry("core", 456, 140, [(B, C, 100), (B, A, 80), (B, C, 70)], marker=lookup)
		self.assertEqual(lookup.call_count, 2)
		lookup.reset_mock()
		self.entry("core", 456, 140, [(B, A, 2)], marker=lookup)
		lookup.assert_not_called()
		for mark in (NOW + timedelta(seconds=1), NOW - timedelta(minutes=80), NOW.replace(tzinfo=None), "wrong"):
			with self.subTest(mark=mark), self.assertRaises(ValueError):
				self.entry("core", 456, 140, [(B, A, 90)], marker=lambda pr: mark)

	def test_base_drift_retains_waiting_order_without_reusing_old_candidate(self):
		first = self.entry("core", 456, 80, [(B, C, 20)])
		second = self.entry("core", 457, 75, [(B, C, 40)])
		self.assertIsNone(first.current)
		self.assertIsNone(second.current)
		self.assertIs(ds.choose_entry([first, second], NOW, lambda e, expired: True), second)
		# Recreating only the selected source moves its ticket to the tail if
		# it later loses the base; the other source keeps its original age.
		second = self.entry("core", 457, 75, [(B, A, 1)], base=C)
		self.assertIs(ds.choose_entry([first, second], NOW, lambda e, expired: True), first)

	def test_stale_source_head_and_duplicate_current_candidates(self):
		changed = self.entry("core", 456, 80, [(B, A, 3)], head=C)
		self.assertIsNone(changed.current)
		with self.assertRaisesRegex(ValueError, "Ambiguous"):
			self.entry("core", 456, 80, [(B, A, 3), (B, A, 4)])

	def test_blocked_oldest_does_not_hold_peers_and_unexpected_failure_stops(self):
		a, b = self.entry("core", 456, 60), self.entry("core", 457, 50)
		seen = []
		def eligible(entry, expired):
			seen.append(entry.source["number"])
			return entry is b
		self.assertIs(ds.choose_entry([b, a], NOW, eligible), b)
		self.assertEqual(seen, [456, 457])
		with self.assertRaises(RuntimeError):
			ds.choose_entry([a, b], NOW, Mock(side_effect=RuntimeError("API error")))

	def test_invalid_or_future_timestamp_blocks(self):
		with self.assertRaises(ValueError):
			self.entry("core", 456, -1)
		with self.assertRaises(ValueError):
			ds.timestamp("2026-12-14T16:00:00")


class ReconcileQueueTests(unittest.TestCase):
	class Blocked(RuntimeError):
		pass

	class Superseded(Blocked):
		pass

	def source(self, number, minutes, head=B, state="open", merged=False):
		return {"number": number, "created_at": (NOW - timedelta(minutes=minutes)).isoformat(),
			"head": {"sha": head}, "state": state, "merged": merged}

	def candidate(self, source, number, minutes, base=A):
		return {"number": number, "state": "open", "created_at": (NOW - timedelta(minutes=minutes)).isoformat(),
			"identity": (source["number"], source["head"]["sha"], base),
			"head": {"sha": f"{number:040x}"}}

	def coordinator(self, slug, sources, old=()):
		c = Mock()
		c.component.slug = slug
		c.repo = "fixture/" + slug
		c.open_prs.return_value = sources
		c.pr.side_effect = lambda repo, number: next(row for row in old if row["number"] == number)
		c.source_allowed.side_effect = lambda row: row["state"] == "open" or row["merged"]
		c.queue_reservation.return_value = None
		return c

	def run_queue(self, coordinators, managed):
		return ds.reconcile_active(coordinators, managed, A, lambda row, slug: row["identity"], NOW,
			self.Blocked, self.Superseded, ordinary=(), farm_coordinator=coordinators[0])

	def test_one_owner_revocation_before_new_candidate_across_components(self):
		a, b, d = self.source(456, 80), self.source(457, 75, head=C), self.source(4, 90)
		ca, cb = self.candidate(a, 822, 5), self.candidate(b, 823, 4)
		cd = self.candidate(d, 824, 10, C)
		core, hit = self.coordinator("core", [a, b]), self.coordinator("hitcounters", [d])
		calls = []
		core.defer_queue.side_effect = lambda *args: calls.append(("hold", args[0].source["number"]))
		hit.defer_queue.side_effect = lambda *args: calls.append(("hold", args[0].source["number"]))
		core.reconcile_core.side_effect = lambda *args, **kw: calls.append(("admit", args[0]))
		self.assertTrue(self.run_queue((core, hit), {"core": {456: [ca], 457: [cb]}, "hitcounters": {4: [cd]}}))
		self.assertEqual(calls, [("hold", 457), ("hold", 4), ("admit", 456)])
		core.reconcile_core.assert_called_once_with(456, (ca,), expected_head=B, expected_farm_base=A)
		hit.reconcile_core.assert_not_called()
		core.close.assert_not_called()
		hit.close.assert_not_called()

	def test_waiting_source_without_candidate_gets_pending_reason_before_admission(self):
		a, b = self.source(456, 80), self.source(457, 75, head=C)
		core = self.coordinator("core", [a, b])
		calls = []
		core.defer_queue.side_effect = lambda entry, base, reason: calls.append((entry.source["number"], reason))
		core.reconcile_core.side_effect = lambda *args, **kw: calls.append(("admit", args[0]))
		self.assertTrue(self.run_queue((core,), {"core": {}}))
		self.assertEqual(calls, [(457, "Waiting for the shared delivery slot: core #456"), ("admit", 456)])
		calls.clear()
		core.queue_eligible.side_effect = self.Blocked("Waiting for the current PR merge reference")
		self.assertFalse(self.run_queue((core,), {"core": {}}))
		self.assertEqual(calls, [(456, "Waiting for the current PR merge reference"),
			(457, "Waiting for the current PR merge reference")])

	def test_source_commit_alias_or_duplicate_stops_all_admission(self):
		a = self.source(456, 80)
		for b in (self.source(457, 75), dict(self.source(457, 75, head=C), merge_commit_sha=B),
				dict(self.source(456, 75, head=C))):
			with self.subTest(b=b):
				core = self.coordinator("core", [a, b])
				hit = self.coordinator("hitcounters", [self.source(4, 90)])
				with self.assertRaises(ValueError):
					self.run_queue((hit, core), {"core": {}, "hitcounters": {}})
				for c in (core, hit):
					c.queue_eligible.assert_not_called()
					c.defer_queue.assert_not_called()
					c.reconcile_core.assert_not_called()
					c.close.assert_not_called()
					c.open_prs.assert_called_once_with(c.repo)

	def test_revocation_failure_prevents_all_admissions(self):
		a, b = self.source(456, 80), self.source(4, 90)
		core, hit = self.coordinator("core", [a]), self.coordinator("hitcounters", [b])
		hit.defer_queue.side_effect = ds.AmbiguousWrite("fixture lost response")
		with self.assertRaises(ds.AmbiguousWrite):
			self.run_queue((core, hit), {"core": {456: [self.candidate(a, 822, 5)]},
				"hitcounters": {4: [self.candidate(b, 824, 4)]}})
		core.reconcile_core.assert_not_called()
		hit.reconcile_core.assert_not_called()

	def test_expired_or_blocked_owner_yields_no_recreation_of_deferred_candidate(self):
		a, b = self.source(456, 80), self.source(457, 75, head=C)
		ca = self.candidate(a, 822, 46)
		core = self.coordinator("core", [a, b])
		self.assertTrue(self.run_queue((core,), {"core": {456: [ca]}}))
		core.reconcile_core.assert_called_once_with(457, (), expected_head=C, expected_farm_base=A)
		core.defer_queue.assert_called_once()
		core.close.assert_not_called()
		core.reconcile_core.reset_mock()
		core.queue_eligible.side_effect = self.Blocked("waiting for exact source or Farm checks")
		self.assertFalse(self.run_queue((core,), {"core": {456: [ca]}}))
		core.reconcile_core.assert_not_called()
		self.assertTrue(any(call.args[2] is True for call in core.queue_eligible.call_args_list))

	def test_expired_ready_open_candidate_renews_only_after_competing_gates_held(self):
		a, b = self.source(456, 80), self.source(4, 5)
		ca, cb = self.candidate(a, 822, 46), self.candidate(b, 823, 2, C)
		core, hit = self.coordinator("core", [a]), self.coordinator("hitcounters", [b])
		managed = {"core": {456: [ca]}, "hitcounters": {4: [cb]}}
		calls = []
		core.queue_eligible.side_effect = lambda *args: calls.append(("eligible", args[2]))
		hit.defer_queue.side_effect = lambda *args: calls.append("hold")
		core.renew_queue.side_effect = lambda *args: calls.append("renew")
		core.reconcile_core.side_effect = lambda *args, **kw: calls.append("reconcile")
		self.assertTrue(self.run_queue((core, hit), managed))
		self.assertEqual(calls, [("eligible", True), "hold", "renew", "reconcile"])
		core.renew_queue.side_effect = ds.AmbiguousWrite("fixture lost marker response")
		core.reconcile_core.reset_mock()
		with self.assertRaises(ds.AmbiguousWrite):
			self.run_queue((core, hit), managed)
		core.reconcile_core.assert_not_called()
		hit.reconcile_core.assert_not_called()
		# The next run reconstructs a successfully persisted marker, not a replay.
		core.queue_reservation.return_value = NOW - timedelta(seconds=1)
		core.queue_eligible.reset_mock()
		core.renew_queue.reset_mock()
		self.assertTrue(self.run_queue((core, hit), managed))
		self.assertIs(core.queue_eligible.call_args.args[2], False)
		core.renew_queue.assert_not_called()
		core.reconcile_core.assert_called_once()

	def test_ready_merged_release_keeps_its_ticket_after_reservation_expiry(self):
		a = self.source(456, 80, state="closed", merged=True)
		b = self.source(4, 5)
		ca = self.candidate(a, 822, 46)
		core, hit = self.coordinator("core", [], [a]), self.coordinator("hitcounters", [b])
		managed = {"core": {456: [ca]}, "hitcounters": {}}
		self.assertTrue(self.run_queue((core, hit), managed))
		core.queue_eligible.assert_called_once()
		self.assertIs(core.queue_eligible.call_args.args[2], True)
		core.reconcile_core.assert_called_once_with(456, (ca,), expected_head=B, expected_farm_base=A)
		hit.reconcile_core.assert_not_called()
		core.close.assert_not_called()
		core.reconcile_core.reset_mock()
		core.queue_eligible.side_effect = self.Blocked("Waiting for exact Farm checks")
		self.assertTrue(self.run_queue((core, hit), managed))
		core.reconcile_core.assert_not_called()
		hit.reconcile_core.assert_called_once_with(4, (), expected_head=B, expected_farm_base=A)

	def test_merged_sources_and_superseded_candidates_are_reconciled_without_replay(self):
		a, b = self.source(456, 80, state="closed", merged=True), self.source(457, 75, state="closed")
		ca, cb = self.candidate(a, 822, 5), self.candidate(b, 823, 4)
		core = self.coordinator("core", [], [a, b])
		core.queue_eligible.side_effect = self.Superseded("new source tree")
		self.assertFalse(self.run_queue((core,), {"core": {456: [ca], 457: [cb]}}))
		self.assertEqual({call.args[0]["number"] for call in core.close.call_args_list}, {822, 823})
		core.reconcile_core.assert_not_called()


if __name__ == "__main__":
	unittest.main(verbosity=2)
