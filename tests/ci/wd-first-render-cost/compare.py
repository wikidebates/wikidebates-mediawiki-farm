"""Conservative first-render acceptance report. A successful CI run is not approval."""
import json
import pathlib
import statistics
import sys

root, language = pathlib.Path(sys.argv[1]), sys.argv[2]
phases = ("site_cold", "site_warm_hit", "page_cold_shared_warm", "page_warm_hit")
metrics = ("http_ms", "cpu_us", "wall_ms", "peak_allocated_bytes", "peak_bytes", "sql_attempts")
samples = {}
for pair in range(1, 5):
	for side in ("baseline", "experiment"):
		lines = (root / f"{side}-{pair}.log").read_text().splitlines()
		assert "WD_COLD_RENDER_COST=PASS" in lines
		rows = [json.loads(line.split("WD_COLD_RENDER_SAMPLE=", 1)[1])
			for line in lines if line.startswith("WD_COLD_RENDER_SAMPLE=")]
		assert tuple(r["phase"] for r in rows) == phases
		assert all(r["language"] == language for r in rows)
		assert all(r["target_hit"] == r["phase"].endswith("_hit") for r in rows)
		samples[side, pair] = dict(zip(phases, rows))
report = {"language": language, "pairs": 4, "phases": {}}
holds = []
for phase in phases:
	pairs = []
	for pair in range(1, 5):
		b, e = (samples[side, pair][phase] for side in ("baseline", "experiment"))
		for k in ("title", "revision", "target_hit"):
			assert b[k] == e[k], (pair, phase, k)
		pairs.append({"baseline": {k: b[k] for k in metrics},
			"experiment": {k: e[k] for k in metrics}})
	ratios = {metric: [p["experiment"][metric] / p["baseline"][metric] for p in pairs]
		for metric in metrics if all(p["baseline"][metric] > 0 for p in pairs)}
	medians = {k: statistics.median(v) for k, v in ratios.items()}
	report["phases"][phase] = {"pairs": pairs, "median_paired_ratio": medians}
	if phase in ("site_cold", "page_cold_shared_warm"):
		# No percentage slowdown allowance. Small/noisy or conflicting
		# measurements are not proof of no regression. Hold if either
		# primary median worsens or any paired sample regresses.
		for metric in ("http_ms", "cpu_us"):
			if any(x > 1 for x in ratios[metric]):
				holds.append([phase, metric, "regression-or-noise"])
report["decision"] = "HOLD" if holds else "NO_REGRESSION_OBSERVED_IN_THIS_LAB"
report["hold_reasons"] = holds
report["production_authorized"] = False
(root / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
print("WD_COLD_RENDER_COMPARISON=" + json.dumps(report, separators=(",", ":")))
print("WD_COLD_RENDER_COMPARISON=PASS")
