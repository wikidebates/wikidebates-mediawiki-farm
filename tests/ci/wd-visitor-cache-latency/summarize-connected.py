"""Descriptive actual session measurements, no shared file admission for users."""
import json
import pathlib
import statistics
import sys
path, language, device = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
lines = path.read_text().splitlines()
assert "WD_CONNECTED_CACHE_LATENCY=PASS" in lines
rows = [json.loads(x.split("=", 1)[1]) for x in lines if x.startswith("WD_CONNECTED_CACHE_SAMPLE=")]
assert len(rows) == 4 * (5 + 16)
assert all(x["language"] == language and x["device"] == device for x in rows)
report = {"language": language, "device": device, "production_authorized": False, "kinds": {}}
def stats(group):
	return {k: statistics.median(x[k] for x in group) for k in ("http_ms", "cpu_us", "sql_attempts", "peak_bytes")}
for kind in ("nested-argument", "parent-argument", "debate", "ordinary"):
	group = [x for x in rows if x["kind"] == kind]
	assert len({x["revision"] for x in group}) == 1
	result = {}
	for role in ("reader", "admin"):
		first = [x for x in group if x["role"] == role and x["phase"] == "registered-first"]
		warm = [x for x in group if x["role"] == role and x["phase"] == "registered-warm"]
		assert len(first) == 1 and len(warm) == 4 and all(x["parser_hit"] and x["renders"] == 1 for x in warm)
		assert all(x["file_state"] not in ("HIT", "MISS") for x in group if x["role"] == role)
		result[role] = {"first": first[0], "warm": stats(warm)}
	hits = [x for x in group if x["phase"] == "anonymous-file"]
	assert len(hits) == 8 and all(x["file_state"] == "HIT" and not x["parser_hit"] and x["renders"] == 0 for x in hits)
	result["anonymous_file"] = stats(hits)
	report["kinds"][kind] = result
print("WD_CONNECTED_CACHE_COMPARISON=" + json.dumps(report, separators=(",", ":")))
print("WD_CONNECTED_CACHE_COMPARISON=PASS")
