"""Same-page paired descriptive HTTP measurements; no production extrapolation."""
import json
import math
import pathlib
import statistics
import sys

path, language, device = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
lines = path.read_text().splitlines()
assert "WD_VISITOR_CACHE_LATENCY=PASS" in lines
rows = [json.loads(x.split("=", 1)[1]) for x in lines if x.startswith("WD_VISITOR_CACHE_SAMPLE=")]
assert len(rows) == 4 * (3 + 16)
assert all(x["language"] == language and x["device"] == device for x in rows)
metrics = ("http_ms", "php_wall_ms", "cpu_us", "sql_attempts", "peak_bytes")
def stats(items):
	return {key: {"median": statistics.median(x[key] for x in items),
		"p95": sorted(x[key] for x in items)[math.ceil(len(items)*.95)-1]}
		for key in metrics}
report = {"language": language, "device": device, "production_authorized": False, "kinds": {}}
for kind in ("nested-argument", "parent-argument", "debate", "ordinary"):
	group = [x for x in rows if x["kind"] == kind]
	assert len({x["revision"] for x in group}) == 1
	cold = [x for x in group if x["phase"] == "parser-miss"]
	fill = [x for x in group if x["phase"] == "file-fill"]
	pairs = []
	for n in range(1, 9):
		p = [x for x in group if x["phase"] == "parser-hit" and x["round"] == n]
		f = [x for x in group if x["phase"] == "file-hit" and x["round"] == n]
		assert len(p) == len(f) == 1
		assert p[0]["target_parser_hit"] is True and p[0]["renders"] == 1
		assert f[0]["file_state"] == "HIT" and f[0]["renders"] == 0 and not f[0]["target_parser_hit"]
		pairs.append((p[0], f[0]))
	assert len(cold) == len(fill) == 1 and not cold[0]["target_parser_hit"]
	assert fill[0]["file_state"] == "MISS" and fill[0]["target_parser_hit"]
	report["kinds"][kind] = {
		"parser_miss": cold[0], "file_fill": fill[0],
		"parser_hit": stats([p for p, f in pairs]), "file_hit": stats([f for p, f in pairs]),
		"median_ratio": {k: statistics.median(f[k]/p[k] for p, f in pairs)
			for k in metrics if all(p[k] > 0 for p, f in pairs)}
	}
report["reading"] = [json.loads(x.split("=", 1)[1]) for x in lines if x.startswith("WD_VISITOR_READING_SAMPLE=")]
print("WD_VISITOR_CACHE_COMPARISON=" + json.dumps(report, separators=(",", ":")))
print("WD_VISITOR_CACHE_COMPARISON=PASS")
