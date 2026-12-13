"""Report diagnostic SQL attribution separately from the timing baseline."""
import collections
import json
import pathlib
import statistics
import sys
log, lang = pathlib.Path(sys.argv[1]), sys.argv[2]
lines = log.read_text().splitlines()
assert "WD_NATIVE_VECTOR_SQL_ATTRIBUTION=PASS" in lines
proofs = [json.loads(x.split("=", 1)[1]) for x in lines if x.startswith("WD_NATIVE_VECTOR_REDIS_BACKENDS=")]
assert len(proofs) == 1
assert set(proofs[0]) == {"MainCacheType", "ParserCacheType", "MessageCacheType", "SessionCacheType", "MainStash"}
assert all(v.endswith("RedisBagOStuff") for k, v in proofs[0].items() if k != "MainStash")
assert proofs[0]["MainStash"].endswith("SqlBagOStuff")
rows = [json.loads(x.split("=", 1)[1]) for x in lines if x.startswith("WD_NATIVE_VECTOR_SAMPLE=")]
assert all(x["language"] == lang for x in rows)
kinds = ["nested-argument", "parent-argument", "debate", "ordinary"]
modes = ["native", "reviewed", "reviewed-shared", "durable", "durable-deferred", "parser"]
report = {"language": lang, "production_authorized": False,
	"scope": "Small instrumented diagnostic, not final latency baseline. Durable and deferred are test-only.",
	"effective_backends": proofs[0], "runtime": "PHP CLI HTTP server, isolated Redis socket plus MariaDB SQL stash",
	"kinds": {}}
for kind in kinds:
	group = [x for x in rows if x["kind"] == kind and x["round"] >= 0]
	assert len(group) == 72 and len({x["revision"] for x in group}) == 1
	by = {m: {x["round"]: x for x in group if x["mode"] == m} for m in modes}
	assert all(sorted(v) == list(range(12)) for v in by.values())
	assert all(sum(x["sql_callers"].values()) == x["sql_attempts"] for x in group)
	assert all(x["native_loads"] == 1 and x["renders"] == 0 for x in by["native"].values())
	assert all(x["file_state"] == "HIT" and x["native_loads"] == 0 and x["renders"] == 0
		for m in ("reviewed", "reviewed-shared", "durable", "durable-deferred") for x in by[m].values())
	assert all(x["parser_hit"] and x["renders"] == 1 for x in by["parser"].values())
	facts = {}
	for m, samples in by.items():
		callers = set().union(*(x["sql_callers"] for x in samples.values()))
		facts[m] = {"sql": statistics.median(x["sql_attempts"] for x in samples.values()),
			"http_ms": statistics.median(x["http_ms"] for x in samples.values()),
			"cpu_us": statistics.median(x["cpu_us"] for x in samples.values()),
			"callers": {k: statistics.median(x["sql_callers"].get(k, 0) for x in samples.values()) for k in sorted(callers)}}
	# Compare count deltas by real method, not a guessed mapping from table names.
	deltas = {}
	for m, b in [("reviewed", "native"), ("durable", "reviewed-shared"), ("durable-deferred", "durable")]:
		callers = facts[m]["callers"].keys() | facts[b]["callers"].keys()
		delta = {k: facts[m]["callers"].get(k, 0) - facts[b]["callers"].get(k, 0) for k in sorted(callers)}
		deltas[m + "_minus_" + b] = {k: v for k, v in delta.items() if v}
	report["kinds"][kind] = {"paths": facts, "caller_deltas": deltas}
print("WD_NATIVE_VECTOR_SQL_COMPARISON=" + json.dumps(report, separators=(",", ":")))
print("WD_NATIVE_VECTOR_SQL_COMPARISON=PASS")
