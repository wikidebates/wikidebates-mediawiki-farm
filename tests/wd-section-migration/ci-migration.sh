#!/usr/bin/env bash
# Run only in GitHub Actions on a disposable checkout and temporary databases.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${CI:-}" = true
test "${GITHUB_REPOSITORY:-}" = wikidebates/wikidebates-mediawiki-farm
test -n "${RUNNER_TEMP:-}"
test "$(pwd -P)" = "$(cd "$GITHUB_WORKSPACE" && pwd -P)"
test ! -e LocalSettings.php

lab="$(mktemp -d "$RUNNER_TEMP/wd-form-migration.XXXXXXXX")"
trap 'rm -rf -- "$lab"' EXIT
pkg="$PWD/tests/wd-section-migration"
php -l "$pkg/SectionFormMigrationPlan.php"
php -l "$pkg/MigrateSectionForms.php"
php "$pkg/test-plan.php"
composer install --no-interaction --prefer-dist --no-progress

for lang in fr en; do
	unset MW_CONFIG_FILE
	config="$lab/$lang"
	mkdir -p "$config/cache"
	php maintenance/run.php install \
		--confpath "$config" --dbtype sqlite --dbpath "$config" \
		--dbname "wd_migration_$lang" --server http://example.test \
		--scriptpath /w --lang "$lang" --pass 'Disposable-Migration-CI-2026' \
		'Migration CI' Admin
	cat >> "$config/LocalSettings.php" <<'PHP'
$wgMainCacheType = CACHE_NONE;
$wgParserCacheType = CACHE_NONE;
$wgMessageCacheType = CACHE_NONE;
$wgJobRunRate = 0;
wfLoadExtension( 'PageFormsWikidebates' );
wfLoadExtension( 'SemanticMediaWiki' );
enableSemantics( 'example.test' );
PHP
	export MW_CONFIG_FILE="$config/LocalSettings.php"
	php maintenance/run.php update --quick
	python3 - "$pkg" "$config" "$lang" <<'PY'
import json
import sys
from pathlib import Path
pkg, config = map(Path, sys.argv[1:3])
lang = sys.argv[3]
data = json.loads((pkg / "manifest.json").read_text())["wikis"][lang]
for i, (name, expected) in enumerate(data.items()):
	source = "<includeonly>\n" + expected["old_field"] + "\n</includeonly>"
	(config / ("source-" + str(i))).write_bytes(source.encode())
	(config / ("title-" + str(i))).write_text(("Formulaire:" if lang == "fr" else "Form:") + name)
PY
	for source in "$config"/source-*; do
		i="${source##*-}"
		php maintenance/run.php edit --user Admin --createonly "$(cat "$config/title-$i")" < "$config/source-$i"
	done
	run_migration() {
		php maintenance/run.php "$pkg/MigrateSectionForms.php" "$@"
	}
	plan="$config/plan.json"
	journal="$config/journal.jsonl"
	run_migration --preview "$plan"
	hash="$(sha256sum "$plan" | cut -d ' ' -f1)"
	python3 - "$plan" <<'PY'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text())
assert len(data["pages"]) == (10 if data["language"] == "fr" else 7)
assert all(v["status"] == "ready" for v in data["pages"].values())
PY
	# A wrong approval must be refused without creating a journal.
	if run_migration --apply "$plan" --approve "$(printf '%064d' 0)" --actor Admin --write --journal "$journal"; then
		echo "Accepted invalid approval" >&2
		exit 1
	fi
	test ! -e "$journal"
	run_migration --apply "$plan" --approve "$hash" --actor Admin --write --journal "$journal"
	run_migration --preview "$config/applied.json"
	python3 - "$plan" "$config/applied.json" "$journal" <<'PY'
import json, sys
from pathlib import Path
p, a = [json.loads(Path(x).read_text()) for x in sys.argv[1:3]]
j = [json.loads(x) for x in Path(sys.argv[3]).read_text().splitlines()]
assert len(j) == len(p["pages"]) + 1 and j[0]["wiki"] == p["wiki"]
ids = {r["name"]: r["revision_id"] for r in j[1:]}
for name, old in p["pages"].items():
	new = a["pages"][name]
	assert new["status"] == "already" and new["old_source"] == old["new_source"]
	assert new["page_id"] == old["page_id"] and new["revision_id"] == ids[name]
PY
	jhash="$(sha256sum "$journal" | cut -d ' ' -f1)"
	run_migration --restore "$plan" --approve "$hash" --actor Admin --write \
		--journal "$journal" --journal-approve "$jhash"
	run_migration --preview "$config/restored.json"
	python3 - "$plan" "$config/restored.json" <<'PY'
import json, sys
from pathlib import Path
p, r = [json.loads(Path(x).read_text()) for x in sys.argv[1:]]
for name, old in p["pages"].items():
	new = r["pages"][name]
	assert new["status"] == "ready" and new["old_source"] == old["old_source"]
	assert new["page_id"] == old["page_id"] and new["revision_id"] != old["revision_id"]
PY
	# The original reviewed revision IDs are now stale even though bytes match.
	if run_migration --apply "$plan" --approve "$hash" --actor Admin --write --journal "$config/retry.jsonl"; then
		echo "Accepted a stale reviewed plan" >&2
		exit 1
	fi
	test ! -e "$config/retry.jsonl"
	echo "MIGRATION_AND_RESTORE_OK $lang"
done
