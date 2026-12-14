from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import hashlib
import json
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import deploymentBatching as db
import deploymentScheduling as ds

A, B, C, D = (ch * 40 for ch in "abcd")
NOW = datetime(2026, 12, 14, 17, tzinfo=timezone.utc)


def component(slug, pin, checks=None):
	return SimpleNamespace(slug=slug, repo="wikidebates/" + slug, pin=pin,
		checks={"baseline": "baseline.yml", slug: slug + ".yml"} if checks is None else checks)


def entry(slug, number, age, *, mode="active", ordinary=False, current=None, reserved=None):
	c = component(slug, "extensions/" + slug)
	source = {"number": number, "state": "open", "draft": False, "base": {"ref": "main"},
		"head": {"sha": B, "repo": {"full_name": c.repo}}}
	return ds.QueueEntry(SimpleNamespace(component=c, mode=mode), source, (), current,
		NOW - timedelta(minutes=age), reserved, reserved + timedelta(minutes=45) if reserved else None, ordinary)


class BatchSelectionTests(unittest.TestCase):
	def test_keeps_existing_winner_and_limits_to_three(self):
		rows = [entry(slug, i, 50-i) for i, slug in enumerate(("core", "vector", "seo", "thanks"), 1)]
		eligible = Mock(return_value=True)
		self.assertEqual(db.select_new_batch(list(reversed(rows)), rows[0], NOW, eligible), tuple(rows[:3]))
		self.assertEqual([call.args for call in eligible.call_args_list], [(rows[1], False), (rows[2], False)])

	def test_no_leapfrog_across_ordinary_pilot_duplicate_or_existing_candidate(self):
		owner, later = entry("core", 1, 50), entry("seo", 3, 10)
		for barrier in (entry("farm", 2, 20, ordinary=True), entry("vector", 2, 20, mode="pilot"),
				entry("core", 2, 20), entry("vector", 2, 20, current={"number": 50})):
			with self.subTest(barrier=barrier):
				eligible = Mock(return_value=True)
				self.assertEqual(db.select_new_batch([later, barrier, owner], owner, NOW, eligible), ())
				eligible.assert_not_called()

	def test_no_rebuild_or_extend_an_existing_reservation(self):
		for owner in (entry("core", 1, 60, current={"number": 50}),
				entry("core", 1, 60, reserved=NOW-timedelta(minutes=46)), entry("core", 1, 60, mode="pilot")):
			eligible = Mock(return_value=True)
			self.assertEqual(db.select_new_batch([owner, entry("vector", 2, 30)], owner, NOW, eligible), ())
			eligible.assert_not_called()

	def test_ineligible_next_entry_is_barrier_and_errors_are_not_swallowed(self):
		rows = [entry("core", 1, 30), entry("vector", 2, 20), entry("seo", 3, 10)]
		eligible = Mock(return_value=False)
		self.assertEqual(db.select_new_batch(rows, rows[0], NOW, eligible), ())
		eligible.assert_called_once_with(rows[1], False)
		with self.assertRaises(RuntimeError):
			db.select_new_batch(rows, rows[0], NOW, Mock(side_effect=RuntimeError("read failed")))

	def test_invalid_snapshot_and_duplicate_key_fail_closed(self):
		owner = entry("core", 1, 20)
		with self.assertRaises(ValueError):
			db.select_new_batch([entry("vector", 2, 10)], owner, NOW, Mock())
		with self.assertRaises(ValueError):
			db.select_new_batch([owner, entry("core", 1, 30)], owner, NOW, Mock())
		for changes in ({"draft": True}, {"state": "closed"}, {"base": {"ref": "other"}},
				{"head": {"sha": B, "repo": {"full_name": "other/core"}}}):
			self.assertIsNone(db.new_member(replace(owner, source={**owner.source, **changes})))
		self.assertIsNotNone(db.new_member(replace(owner, source={**owner.source, "state": "closed", "merged": True})))


class BatchPlanTests(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.repo = Path(self.temp.name)
		self.git("init", "-q")
		(self.repo / "README").write_text("unchanged\n")
		self.git("add", ".")
		self.registry = {c.slug: c for c in (component("core", "extensions/Core"),
			component("seo", "extensions/SEO"), component("vector", "skins/Vector"))}
		for c in self.registry.values():
			self.git("update-index", "--add", "--cacheinfo", "160000," + A + "," + c.pin)
		self.base = self.git("write-tree")
		self.reads = []
		self.members = tuple(db.BatchMember(c.slug, c.repo, i, head, c.pin)
			for i, (c, head) in enumerate(zip(self.registry.values(), (B, C, D)), 1))

	def git(self, *args):
		return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

	def tree(self, sha):
		self.reads.append(sha)
		rows = []
		for line in self.git("ls-tree", sha).splitlines():
			meta, path = line.split("\t", 1)
			mode, kind, child = meta.split()
			rows.append(dict(path=path, mode=mode, type=kind, sha=child))
		return {"sha": sha, "tree": rows, "truncated": False}

	def plan(self, members=None, registry=None, active=None, farm_base=A):
		return db.build_plan(farm_base, self.base, self.members if members is None else members,
			self.registry if registry is None else registry, set(self.registry) if active is None else active, self.tree)

	def test_canonical_identity_union_and_real_combined_tree(self):
		plan = self.plan()
		self.assertEqual(len(self.reads), 3)
		self.assertEqual(plan, self.plan(tuple(reversed(self.members))))
		self.assertEqual(plan.branch(), db.BRANCH_PREFIX + A + "-" + plan.digest())
		self.assertEqual(dict(plan.checks), {"baseline": "baseline.yml", "core": "core.yml", "seo": "seo.yml", "vector": "vector.yml"})
		for m in self.members:
			self.git("update-index", "--cacheinfo", "160000," + m.head + "," + m.pin)
		self.assertEqual(plan.tree, self.git("write-tree"))
		self.assertEqual(plan.manifest()["version"], 1)

	def test_identity_changes_on_any_bound_input(self):
		plan = self.plan()
		self.assertNotEqual(plan.digest(), self.plan(farm_base=B).digest())
		self.assertNotEqual(plan.digest(), self.plan(self.members[:2]).digest())
		self.assertNotEqual(plan.digest(), self.plan((replace(self.members[0], number=42), *self.members[1:])).digest())
		self.assertNotEqual(plan.digest(), self.plan((replace(self.members[0], head=C), *self.members[1:])).digest())
		registry = {**self.registry, "seo": component("seo", "extensions/SEO", {"baseline": "baseline.yml", "extra": "extra.yml"})}
		self.assertNotEqual(plan.digest(), self.plan(registry=registry).digest())
		manifest = plan.manifest()
		manifest["members"][0]["head"] = A
		manifest["checks"].clear()
		self.assertEqual(plan, self.plan())

	def test_bad_identity_and_inactive_members_rejected(self):
		for members in ((), self.members[:1], self.members + (self.members[0],),
				(self.members[0], self.members[0]), (replace(self.members[0], number=True), self.members[1]),
				(replace(self.members[0], repo="other/core"), self.members[1]),
				(replace(self.members[0], pin="extensions/Other"), self.members[1]),
				(replace(self.members[0], head=A), self.members[1])):
			with self.subTest(members=members), self.assertRaises(ValueError):
				self.plan(members)
		with self.assertRaises(ValueError):
			self.plan(active={"core", "seo"})

	def test_conflicting_or_missing_check_inventory_rejected(self):
		for checks in ({}, {"baseline": "wrong.yml"}, {"baseline": "../baseline.yml"}, {"": "ci.yml"}):
			registry = {**self.registry, "seo": component("seo", "extensions/SEO", checks)}
			with self.subTest(checks=checks), self.assertRaises(ValueError):
				self.plan(registry=registry)
		self.assertEqual(self.reads, [])

	def test_unverified_tree_is_rejected(self):
		def invalid(sha):
			row = self.tree(sha)
			row["truncated"] = True
			return row
		with self.assertRaises(ValueError):
			db.build_plan(A, self.base, self.members, self.registry, set(self.registry), invalid)

	def test_restore_exact_manifest_and_reject_policy_or_base_drift(self):
		plan = self.plan()
		self.assertEqual(db.restore_plan(plan.canonical_manifest(), plan.branch(), A, self.base,
			self.registry, set(self.registry), self.tree), plan)
		with self.assertRaises(ValueError):
			db.restore_plan(plan.canonical_manifest(), plan.branch(), B, self.base,
				self.registry, set(self.registry), self.tree)
		with self.assertRaises(ValueError):
			db.restore_plan(plan.canonical_manifest(), plan.branch(), A, self.base,
				self.registry, {"core", "seo"}, self.tree)

	def test_restore_rejects_mutation_even_if_branch_digest_is_recomputed(self):
		plan = self.plan()
		for changes in ({"tree": A}, {"checks": {}}, {"version": True}, {"extra": 1},
				{"members": list(reversed(plan.manifest()["members"]))}):
			raw = json.dumps({**plan.manifest(), **changes}, sort_keys=True, separators=(",", ":"))
			branch = db.BRANCH_PREFIX + A + "-" + hashlib.sha256(raw.encode()).hexdigest()
			with self.subTest(changes=changes), self.assertRaises(ValueError):
				db.restore_plan(raw, branch, A, self.base, self.registry, set(self.registry), self.tree)
		for raw in (plan.canonical_manifest() + " ", "x" * (db.MAX_MANIFEST_BYTES + 1), "{", "\u00e9"):
			with self.assertRaises(ValueError):
				db.restore_plan(raw, plan.branch(), A, self.base, self.registry, set(self.registry), self.tree)
