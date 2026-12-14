"""Report only the additional retained HTTP comparison, not old baseline data."""
import collections
import json
import math
import pathlib
import statistics
import sys

log, lang = pathlib.Path(sys.argv[1]), sys.argv[2]
lines = log.read_text().splitlines()
assert "WD_RETAINED_HTTP_SINGLE_DECODE=PASS" in lines
assert any(x.startswith("WD_NATIVE_VECTOR_REDIS_BACKENDS=") for x in lines)
rows = [json.loads(x.split("=", 1)[1]) for x in lines if x.startswith("WD_NATIVE_VECTOR_SAMPLE=")]
groups = collections.defaultdict(list)
for row in rows:
	if row["round"] < 0:
		continue
	assert row["language"] == lang and row["mode"] == "durable"
	assert row["file_state"] == "HIT" and row["renders"] == 0 and not row["parser_hit"] and row["native_loads"] == 0
	assert row["guard_checks"] == 1
	assert row["store_decodes"] == (1 if row["single_decode"] or row["retained_phase"] == "exact" else 2)
	groups[(row["kind"],row["retained_phase"])].append(row)
kinds = ["nested-argument", "parent-argument", "debate", "ordinary"]
assert set(groups) == {(k,p) for k in kinds for p in ["exact","epoch","indirect"]} | {("nested-argument","native-purge")}
def stats(v):
	v=sorted(v)
	return {"p50":statistics.median(v),"p95":v[math.ceil(len(v)*0.95)-1],"max":v[-1]}
for (kind,phase), samples in sorted(groups.items()):
	assert len(samples) == 80 and len({s["revision"] for s in samples}) == 1
	by = {m:{s["round"]:s for s in samples if s["single_decode"] == m} for m in [False, True]}
	assert all(sorted(v)==list(range(40)) for v in by.values())
	# Keep all measurements. Only the exact native read-only server probe
	# may differ; never ignore an authorization or source-observation query.
	probe = "Wikimedia\\Rdbms\\DatabaseMySQL::serverIsReadOnly|SELECT"
	def attributed(sample):
		callers = dict(sample["sql_callers"])
		assert sum(callers.values()) == sample["sql_attempts"]
		count = callers.pop(probe, 0)
		assert count in (0, 1)
		return callers, count
	matched = []
	probes = {"old": 0, "single": 0}
	for r in range(40):
		old, n_old = attributed(by[False][r])
		single, n_single = attributed(by[True][r])
		assert old == single, (kind, phase, r, old, single)
		probes["old"] += n_old
		probes["single"] += n_single
		if n_old == n_single:
			matched.append(r)
	# A large imbalance is a failed experiment, not a pass.
	assert len(matched) >= 36, (kind, phase, probes, matched)
	def compare(key, rounds):
		return {"old":stats([by[False][r][key] for r in rounds]),
			"single":stats([by[True][r][key] for r in rounds]),
			"paired_saving":stats([by[False][r][key]-by[True][r][key] for r in rounds])}
	report={"language":lang,"kind":kind,"phase":phase,"pairs":40,
		"matched_sql_pairs":len(matched),"native_readonly_probes":probes,
		"production_authorized":False,"matched_sql":{}}
	for key in ["http_ms","ttfb_ms","cpu_us"]:
		report[key]=compare(key, range(40))
		report["matched_sql"][key]=compare(key, matched)
	print("WD_RETAINED_HTTP_COMPARISON="+json.dumps(report,separators=(",",":")))
print("WD_RETAINED_HTTP_COMPARISON=PASS")
