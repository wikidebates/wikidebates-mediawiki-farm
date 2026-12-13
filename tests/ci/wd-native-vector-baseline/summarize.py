"""Descriptive paired full-page baselines; not a production approval."""
import json
import math
import pathlib
import statistics
import sys

log, lang = pathlib.Path(sys.argv[1]), sys.argv[2]
lines = log.read_text().splitlines()
assert "WD_NATIVE_VECTOR_BASELINE=PASS" in lines
rows = [json.loads(x.split("=", 1)[1]) for x in lines if x.startswith("WD_NATIVE_VECTOR_SAMPLE=")]
assert all(x["language"] == lang for x in rows)
modes = ["native", "reviewed", "reviewed-shared", "parser"]
kinds = ["nested-argument", "parent-argument", "debate", "ordinary"]
measures = ["ttfb_ms", "http_ms", "php_wall_ms", "cpu_us", "sql_attempts", "peak_bytes", "response_bytes"]
def dist(values):
	v = sorted(values)
	return {"n": len(v), "p50": statistics.median(v), "p95": v[math.ceil(.95 * len(v))-1],
		"p99": v[math.ceil(.99 * len(v))-1], "min": v[0], "max": v[-1]}
report = {"language": lang, "production_authorized": False, "runtime": "PHP CLI HTTP server, MariaDB database caches",
	"mode_notes": {"native": "actual native early or Article file read, test-only activation",
		"reviewed": "candidate shared Reading off", "reviewed-shared": "same existing reviewed file, feature on",
		"parser": "actual warm native ParserCache, anonymous normal Vector render"},
	"scope": "Full-page baseline only; not a connected hybrid measurement or production acceptance",
	"kinds": {}}
for kind in kinds:
	group = [x for x in rows if x["kind"] == kind and x["round"] >= 0]
	assert len(group) == 400 and len({x["revision"] for x in group}) == 1
	by = {m: {x["round"]: x for x in group if x["mode"] == m} for m in modes}
	assert all(sorted(v) == list(range(100)) for v in by.values())
	assert all(x["native_loads"] == 1 and x["renders"] == 0 for x in by["native"].values())
	assert all(x["file_state"] == "HIT" and x["native_loads"] == 0 and x["renders"] == 0
		for m in ("reviewed", "reviewed-shared") for x in by[m].values())
	assert all(x["parser_hit"] and x["renders"] == 1 for x in by["parser"].values())
	r = {"paths": {m: {k: dist([x[k] for x in by[m].values()]) for k in measures} for m in modes},
		"paired_deltas": {}}
	for m, b in [("reviewed", "native"), ("reviewed-shared", "reviewed"), ("parser", "native")]:
		r["paired_deltas"][m + "_minus_" + b] = {k: dist([by[m][i][k] - by[b][i][k] for i in range(100)])
			for k in measures}
	report["kinds"][kind] = r
print("WD_NATIVE_VECTOR_COMPARISON=" + json.dumps(report, separators=(",", ":")))
print("WD_NATIVE_VECTOR_COMPARISON=PASS")
