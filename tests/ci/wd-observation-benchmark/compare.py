"""TEST ONLY. Apply the same counter and compare paired raw reports."""
import json
import pathlib
import statistics
import sys

MARKER = "\t\t$status = $this->doSingleStatementQuery( $cStatement );"
COUNTER = "\t\tif ( isset( $GLOBALS['wdBenchQueries'] ) ) {\n\t\t\t$GLOBALS['wdBenchQueries']++;\n\t\t}\n"

if sys.argv[1] == "instrument":
	path = pathlib.Path(sys.argv[2]) / "includes/libs/rdbms/database/Database.php"
	text = path.read_text()
	if text.count(MARKER) != 1 or COUNTER in text:
		raise SystemExit("SQL instrumentation guard failed")
	path.write_text(text.replace(MARKER, COUNTER + MARKER))
	sys.exit(0)

root = pathlib.Path(sys.argv[2])
def read(side, pair):
	rows = [json.loads(line) for line in (root / f"{side}-{pair}.jsonl").read_text().splitlines()]
	assert len(rows) == 2 and {r["language"] for r in rows} == {"fr", "en"}
	return {r["language"]: r for r in rows}

def median(row, phase, metric):
	return statistics.median(s[metric] for s in row["phases"][phase]["samples"])

def compare(reference, candidate):
	pairs = [(read(reference, p), read(candidate, p)) for p in (1, 2)]
	report = {"pairs": 2, "languages": {}}
	for language in ("fr", "en"):
		lang = {"phases": {}}
		# Between two observed implementations, the original-source set
		# (identities, count, reason flags) must also be identical.
		# Native revision IDs are independently tested in PHPUnit, not
		# assumed to match across separate disposable databases.
		for baseline, candidate in pairs:
			b, c = baseline[language], candidate[language]
			if b["diagnostics"] is not None:
				assert b["diagnostics"] == c["diagnostics"], (language, "diagnostic mismatch")
		for phase in pairs[0][0][language]["phases"]:
			phase_result = {"pairs": []}
			for baseline, candidate in pairs:
				b, c = baseline[language], candidate[language]
				assert b["php"] == c["php"]
				assert b["phases"][phase]["iterations"] == c["phases"][phase]["iterations"]
				assert b["phases"][phase]["digest"] == c["phases"][phase]["digest"], (language, phase, "content mismatch")
				row = {}
				for metric in ("wall_us_per_op", "cpu_us_per_op", "sql_attempts", "peak_delta_bytes"):
					bv, cv = median(b, phase, metric), median(c, phase, metric)
					row[metric] = {"baseline": bv, "experiment": cv, "delta": cv - bv}
				phase_result["pairs"].append(row)
			lang["phases"][phase] = phase_result
		lang["parser_output_json_bytes"] = [
			{"baseline": b[language]["parser_output_json_bytes"], "experiment": c[language]["parser_output_json_bytes"]}
			for b, c in pairs
		]
		lang["diagnostics"] = [c[language]["diagnostics"] for _, c in pairs]
		report["languages"][language] = lang
	return report

report = {
	'baseline_to_experiment': compare('baseline', 'experiment'),
	'baseline_to_optimized': compare('baseline', 'optimized'),
	'experiment_to_optimized': compare('experiment', 'optimized'),
}
(root / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
for comparison, data in report.items():
	print("WD_BENCH_COMPARISON_" + comparison + "=" + json.dumps(data, separators=(",", ":")))
print("WD_BENCH_PAIRED_CONTENT_MATCH=PASS")
