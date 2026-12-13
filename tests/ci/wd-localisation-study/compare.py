"""TEST ONLY: CDB read counts, selected software keys, and cross-version reports."""
import json
import pathlib
import statistics
import sys

def replace_once(path, old, new):
	text = path.read_text()
	assert text.count(old) == 1, path
	path.write_text(text.replace(old, new))

if sys.argv[1] == "instrument":
	root = pathlib.Path(sys.argv[2])
	replace_once(root / "includes/language/LCStoreCDB.php",
		"\tpublic function get( $code, $key ) {\n",
		"\tpublic function get( $code, $key ) {\n"
		"\t\tif ( isset( $GLOBALS['wdL10nReads'] ) ) {\n"
		"\t\t\t$GLOBALS['wdL10nReads']++;\n\t\t}\n")
	if sys.argv[3] in ("baseline", "experiment"):
		replace_once(root / "includes/language/MessageCache.php",
			"\t\tself::recordObservationReason(\n"
			"\t\t\t$this->localisationCache->getObservedJsonMessageOrigin( $code, $key, $message )\n"
			"\t\t\t\t?? 'localisation-origin-unproved'\n\t\t);",
			"\t\t$reason = $this->localisationCache->getObservedJsonMessageOrigin( $code, $key, $message )\n"
			"\t\t\t?? 'localisation-origin-unproved';\n"
			"\t\tif ( isset( $GLOBALS['wdL10nSelected'] ) ) {\n"
			"\t\t\t$identity = $code . ':' . $key;\n"
			"\t\t\t$GLOBALS['wdL10nSelected'][$identity][$reason] =\n"
			"\t\t\t\t( $GLOBALS['wdL10nSelected'][$identity][$reason] ?? 0 ) + 1;\n"
			"\t\t}\n\t\tself::recordObservationReason( $reason );")
	sys.exit(0)

root = pathlib.Path(sys.argv[2])
def read(name):
	rows = [json.loads(line) for line in (root / f"{name}.jsonl").read_text().splitlines()]
	assert len(rows) == 2 and {r["language"] for r in rows} == {"fr", "en"}, name
	return {r["language"]: r for r in rows}

def summarize(phase):
	return {metric: statistics.median(sample[metric] for sample in phase["samples"])
		for metric in ("wall_us_per_op", "cpu_us_per_op", "peak_delta_bytes", "cdb_reads")}

producers = {side: read(f"produce-{side}") for side in ("baseline", "experiment")}
readers = {(reader, writer): read(f"read-{reader}-{writer}")
	for reader in ("baseline", "experiment") for writer in ("baseline", "experiment")}
report = {}
for lang in ("fr", "en"):
	b, e = (producers[side][lang] for side in ("baseline", "experiment"))
	assert b["recache"]["digest"] == e["recache"]["digest"]
	assert b["origin_digest"] == e["origin_digest"], (lang, "storage format changed")
	expected = readers["baseline", "baseline"][lang]["all_messages"]
	out = {"messages": expected["count"], "producers": {}, "readers": {}}
	for name, row in (("baseline", b), ("experiment", e)):
		out["producers"][name] = {k: row[k] for k in (
			"cdb_bytes", "preload_bytes", "preloaded_keys", "bound_keys", "origin_map_bytes")}
		out["producers"][name]["recache"] = summarize(row["recache"])
	for (reader, writer), rows in readers.items():
		row = rows[lang]
		assert row["php"] == b["php"] == e["php"]
		assert row["all_messages"] == expected, (lang, reader, writer, "message/source mismatch")
		assert row["render_digest"] == readers[reader, "baseline"][lang]["render_digest"], (lang, reader, writer, "render mismatch")
		for key in ("selected", "origin_reasons", "parser_reasons"):
			assert row[key] == readers["baseline", "baseline"][lang][key], (lang, reader, writer, key)
		for phase in ("cold_preload", "cold_preload_plus_subitem", "cold_selected_origins"):
			assert row[phase]["digest"] == readers["baseline", "baseline"][lang][phase]["digest"], (lang, reader, writer, phase)
			assert summarize(row[phase])["cdb_reads"] == summarize(readers["baseline", "baseline"][lang][phase])["cdb_reads"], (lang, reader, writer, phase, "extra reads")
		label = f"{reader}-reads-{writer}"
		out["readers"][label] = {phase: summarize(row[phase]) for phase in (
			"cold_preload", "cold_preload_plus_subitem", "cold_selected_origins")}
		if reader in ("baseline", "experiment"):
			selected = row["selected"]
			reasons = {}
			for values in selected.values():
				for reason, count in values.items():
					reasons[reason] = reasons.get(reason, 0) + count
			out["readers"][label].update({
				"selected_unique_keys": len(selected),
				"selected_events": sum(reasons.values()),
				"origins": reasons,
				"bound_unique_keys": sum("localisation-json-persisted-preload" in values for values in selected.values()),
				"origin_reasons": row["origin_reasons"],
				"parser_reasons": row["parser_reasons"],
			})
	report[lang] = out
(root / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
print("WD_L10N_LAZY_COMPARISON=" + json.dumps(report, separators=(",", ":")))
print("WD_L10N_LAZY_COMPARISON=PASS")
