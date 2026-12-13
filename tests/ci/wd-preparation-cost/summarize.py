"""Summarize measured CLI costs; no estimated speedup is presented as an observation."""
import json
import pathlib
import statistics
import sys

lines = pathlib.Path(sys.argv[1]).read_text().splitlines()
assert "WD_PREPARATION_COST=PASS" in lines
rows = [json.loads(line.split("WD_PREPARATION_COST_SAMPLE=", 1)[1])
	for line in lines if line.startswith("WD_PREPARATION_COST_SAMPLE=")]
groups = {}
for phase in ("vector", "android", "iphone", "reading"):
	samples = [r for r in rows if r["phase"] == phase]
	if not samples:
		assert phase == "reading"
		continue
	assert [r["round"] for r in samples] == list(range(6))
	cold, warm = samples[0], samples[1:]
	groups[phase] = {
		"cold": cold,
		"warm_samples": len(warm),
		"warm_medians": {key: statistics.median(r[key] for r in warm)
			for key in ("parent_ms", "bootstrap_ms", "execute_to_shutdown_ms", "wall_ms", "cpu_us", "peak_bytes")},
	}
assert {"vector", "android", "iphone"} <= groups.keys()
print("WD_PREPARATION_COST_SUMMARY=" + json.dumps({
	"language": rows[0]["language"], "phases": groups,
	"reading_eligible": "reading" in groups,
	"mobile_warm_bootstrap_sum_ms": sum(groups[p]["warm_medians"]["bootstrap_ms"] for p in ("android", "iphone")),
	"production_authorized": False,
}, separators=(",", ":")))
