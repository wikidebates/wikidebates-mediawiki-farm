"""Paired warm preparation costs, no inference about production performance."""
import json
import pathlib
import statistics
import sys

lines = pathlib.Path(sys.argv[1]).read_text().splitlines()
assert "WD_MOBILE_PAIR=PASS" in lines
rows = [json.loads(line.split("WD_MOBILE_PAIR_SAMPLE=", 1)[1])
	for line in lines if line.startswith("WD_MOBILE_PAIR_SAMPLE=")]
assert [r["pair"] for r in rows] == list(range(1, 7))
metrics = ("parent_ms", "bootstrap_ms", "wall_ms", "cpu_us", "peak_bytes")
report = {
	"language": rows[0]["language"], "pairs": rows,
	"medians": {side: {key: statistics.median(r["measures"][side][key] for r in rows)
		for key in metrics} for side in ("separate", "grouped")},
	"median_paired_ratio": {key: statistics.median(r["measures"]["grouped"][key] /
		r["measures"]["separate"][key] for r in rows) for key in metrics},
	"production_authorized": False,
}
print("WD_MOBILE_PAIR_COMPARISON=" + json.dumps(report, separators=(",", ":")))
