"""Offline contracts for the paired release summary."""
import copy
import unittest

from summarizeSeoReleaseBenchmark import CASES, VERSIONS, summarize


def fixture(mediawiki="1.43.12"):
	return [
		{"case": case, "version": version, "round": rnd, "mediawiki": mediawiki,
			"database": "sqlite", "php": "8.4.28", "seo_sha256": version,
			"cpu_us_samples": [100 if version == "baseline" else 90],
			"wall_us_samples": [100], "peak_increment_bytes_samples": [1024],
			"first_sql": {"total": 2}, "warm_sql_iterations": 20,
			"warm_sql": {"total": 20, "page_props": 0, "file_catalog": 0}}
		for case in CASES for version in VERSIONS for rnd in (1, 2)
	]


class SummaryTest(unittest.TestCase):
	def test_expected_difference_is_reported(self):
		report = summarize(fixture(), "1.43.12")
		self.assertEqual(len(report), len(CASES))
		self.assertAlmostEqual(report[0]["cpu_change_percent"], -10)
		self.assertFalse(report[0]["same_output"])
		self.assertFalse(report[0]["warm_sql_increased"])

	def test_exact_stable_candidate_not_frozen_patch_version(self):
		for candidate in ("1.43.12", "1.43.13", "1.43.100"):
			report = summarize(fixture(candidate), candidate)
			self.assertTrue(all(row["mediawiki"] == candidate for row in report))
		with self.assertRaises(ValueError):
			summarize(fixture("1.43.12"), "1.43.13")
		for invalid in ("1.44.0", "1.43.13-rc.1", "1.43.01", "1.47.0", ""):
			with self.assertRaises(ValueError):
				summarize(fixture(invalid), invalid)
		rows = fixture("1.43.13")
		rows[0]["mediawiki"] = "1.43.12"
		with self.assertRaises(ValueError):
			summarize(rows, "1.43.13")

	def test_increased_sql_is_reported(self):
		rows = fixture()
		for row in rows:
			if row["case"] == CASES[0] and row["version"] == "optimized":
				row["warm_sql"]["total"] = 40
		self.assertTrue(summarize(rows, "1.43.12")[0]["warm_sql_increased"])

	def test_incomplete_duplicate_wrong_version_and_unstable_rejected(self):
		rows = fixture()
		with self.assertRaises(ValueError):
			summarize(rows[:-1], "1.43.12")
		with self.assertRaises(ValueError):
			summarize(rows[:-1] + [copy.deepcopy(rows[0])], "1.43.12")
		for key, value in (("mediawiki", "1.43.11"), ("php", "8.3.0"), ("seo_sha256", "unstable")):
			mutated = copy.deepcopy(rows)
			mutated[0][key] = value
			with self.assertRaises(ValueError):
				summarize(mutated, "1.43.12")


if __name__ == "__main__":
	unittest.main()
