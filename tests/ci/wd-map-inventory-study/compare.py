"""TEST ONLY: measure native page scan and map overhead, paired FR/EN."""
import json
import pathlib
import statistics
import sys

def replace_once(path, old, new):
	text = path.read_text()
	assert text.count(old) == 1, (path, old)
	path.write_text(text.replace(old, new))

if sys.argv[1] == "instrument":
	root = pathlib.Path(sys.argv[2])
	marker = "\t\t$status = $this->doSingleStatementQuery( $cStatement );"
	replace_once(root / "includes/libs/rdbms/database/Database.php", marker,
		"\t\tif ( isset( $GLOBALS['wdBenchQueries'] ) ) {\n"
		"\t\t\t$GLOBALS['wdBenchQueries']++;\n\t\t}\n" + marker)
	path = root / "includes/language/MessageCache.php"
	for kind, anchor in (
		("big", '->caller( __METHOD__ . "($code)-big" )->fetchResultSet();'),
		("small", '->caller( __METHOD__ . "($code)-small" )\n\t\t\t->straightJoinOption()\n\t\t\t->fetchResultSet();'),
	):
		replace_once(path, anchor, anchor + "\n\t\tif ( isset( $GLOBALS['wdMapRows'] ) ) {\n"
			+ f"\t\t\t$GLOBALS['wdMapRows']['{kind}'] += $res->numRows();\n\t\t}}")
	sys.exit(0)

root = pathlib.Path(sys.argv[2])
def read(side, pair):
	rows = [json.loads(line) for line in (root / f"{side}-{pair}.jsonl").read_text().splitlines()]
	assert len(rows) == 2 and {r["language"] for r in rows} == {"fr", "en"}
	return {r["language"]: r for r in rows}

def median(phase):
	return {metric: statistics.median(s[metric] for s in phase["samples"])
		for metric in ("wall_us_per_op", "cpu_us_per_op", "sql_attempts",
			"big_scan_rows", "small_scan_rows", "peak_delta_bytes")}

report = {}
for lang in ("fr", "en"):
	report[lang] = {}
	for size in ("32", "128"):
		out = []
		for pair in (1, 2):
			b, e = (read(side, pair)[lang] for side in ("baseline", "experiment"))
			assert b["php"] == e["php"] and b["selected"] == e["selected"]
			b, e = b["sizes"][size], e["sizes"][size]
			assert b["map_content_digest"] == e["map_content_digest"], (lang, size, "map content")
			assert b["inventory_count"] == 0 and e["inventory_count"] >= int(size)
			for key, before in b["observations"].items():
				after = e["observations"][key]
				for field in ("value_digest", "sources", "overflow", "group"):
					assert before[field] == after[field], (lang, size, key, field)
				if before["group"] != "absent":
					assert before["unresolved"] == after["unresolved"], (lang, size, key, "unexpected classification")
				else:
					assert before["unresolved"] and not after["unresolved"], (lang, size, key, "absence coverage")
					assert "message-main-map-no-page-observed" in after["reasons"]
			groups = {}
			for group in ("small", "large", "redirect", "absent"):
				groups[group] = {
					side: {"total": len(rows), "without_observed_gap": sum(not r["unresolved"] for r in rows)}
					for side, entry in (("baseline", b), ("experiment", e))
					for rows in [[r for r in entry["observations"].values() if r["group"] == group]]
				}
			phases = {}
			for phase, before in b["phases"].items():
				after = e["phases"][phase]
				assert before["digest"] == after["digest"] and before["iterations"] == after["iterations"]
				bm, em = median(before), median(after)
				assert bm["sql_attempts"] == em["sql_attempts"], (lang, size, phase, "extra SQL")
				phases[phase] = {"baseline": bm, "experiment": em, "iterations": before["iterations"]}
			out.append({
				"pair": pair, "groups": groups, "phases": phases,
				"payload": {side: {k: entry[k] for k in ("map_bytes", "map_gzip_bytes", "inventory_count", "inventory_bytes")}
					for side, entry in (("baseline", b), ("experiment", e))},
			})
		report[lang][size] = out
(root / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
print("WD_MAP_INVENTORY_COMPARISON=" + json.dumps(report, separators=(",", ":")))
print("WD_MAP_INVENTORY_COMPARISON=PASS")
