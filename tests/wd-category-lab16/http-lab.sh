#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ "$GITHUB_ACTIONS" = true && "$RUNNER_TEMP" = /* ]]
ROOT=$(cd -- "$(dirname -- "$0")" && pwd -P)
OUT="$RUNNER_TEMP/wd-category-report/http"
mkdir -p "$OUT"
[[ $# = 1 && -d "$1" && ! -L "$1" ]]
LAB=$(realpath "$1")
[[ "$(dirname "$LAB")" = "$RUNNER_TEMP/wd-category-home" && "$(basename "$LAB")" = wd-category-lab15.* ]]
BACKEND=$(cat "$LAB/backend")
[[ "$BACKEND" = "$WD_LAB_BACKEND" && ( "$BACKEND" = sqlite || "$BACKEND" = mariadb ) ]]
[[ -d "$LAB/core" && $(cat "$LAB/lab-marker") = WD-CATEGORY-LAB-15B ]]
if [[ "$BACKEND" = mariadb ]]; then
	[[ -S "$LAB/mysql.sock" && ! -L "$LAB/mysql.sock" && -d "$LAB/mariadb-data" ]]
fi
python3 - "$LAB/report/summary.json" "$BACKEND" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
assert s['completed_roles'] == 8 and s['backend'] == sys.argv[2] and s['safe_to_deploy'] is False
assert all(w['seed']['completed'] for w in s['wikis'].values())
PY
PHP="$LAB/php-lab"
CORE="$LAB/core"
PF="$CORE/extensions/PageFormsWikidebates"
"$PHP" "$ROOT/apply-http-candidate.php" "$LAB" | tee "$OUT/candidate-sha256.txt"
for path in includes/PF_FormField.php includes/forminputs/PF_TokensInput.php includes/forminputs/PF_ComboBoxInput.php; do
	"$PHP" -l "$PF/$path"
done
for path in "$ROOT"/http-assets/*.js; do
	node --check "$path"
done
node "$ROOT/test-draft-field-names.cjs" "$ROOT/http-assets/PF_drafts.js"
server_pid=''
cleanup() {
	if [[ -n "$server_pid" ]]; then
		kill "$server_pid" 2>/dev/null || true
		wait "$server_pid" 2>/dev/null || true
	fi
}
trap cleanup EXIT
rc=0
for lang in fr en; do
	conf="$LAB/$lang/LocalSettings.php"
	[[ -f "$conf" && ! -L "$conf" ]]
	cp -- "$conf" "$LAB/$lang/HttpSettings.php"
	conf="$LAB/$lang/HttpSettings.php"
	cat >> "$conf" <<'PHP'

# HTTP-only configuration in a disposable hosted-runner copy.
$wgServer = 'http://127.0.0.1:8765';
$wgCanonicalServer = $wgServer;
$wgArticlePath = '/index.php?title=$1';
$wgDefaultSkin = 'vector-2022';
$wgPageFormsHeightForMinimizingInstances = -1;
$wgShowExceptionDetails = true;
PHP
	if [[ "$WD_LAB_SKIN" = minerva ]]; then
		[[ "$GITHUB_REPOSITORY" = wikidebates/MinervaNeue ]]
		test -f "$CORE/skins/MinervaNeue/skin.json"
		test -f "$CORE/extensions/MobileFrontend/extension.json"
		cat >> "$conf" <<'PHP'
wfLoadExtension( 'MobileFrontend' );
wfLoadSkin( 'MinervaNeue' );
$wgDefaultSkin = 'minerva';
PHP
	fi
	"$PHP" -l "$conf"
	(
		cd "$CORE"
		exec env -i HOME="$LAB/home" PATH="$PATH" LANG=C.UTF-8 LC_ALL=C.UTF-8 MW_INSTALL_PATH="$CORE" MW_CONFIG_FILE="$conf" "$PHP" -d opcache.enable_cli=0 -d opcache.enable=0 -S 127.0.0.1:8765 -t "$CORE"
	) > "$LAB/$lang/http-server-private.log" 2>&1 &
	server_pid=$!
	ready=0
	for attempt in $(seq 1 30); do
		if curl -fsS 'http://127.0.0.1:8765/api.php?action=query&meta=siteinfo&format=json' > "$LAB/$lang/siteinfo.json"; then
			ready=1
			break
		fi
		kill -0 "$server_pid" || break
		sleep 1
	done
	if [[ "$ready" != 1 ]]; then
		echo "$lang HTTP startup failed" >&2
		exit 1
	fi
	"$RUNNER_TEMP/wd-category-browser/bin/python" "$ROOT/http-browser.py" "$LAB" "$lang" "$OUT" || rc=1
	"$RUNNER_TEMP/wd-category-browser/bin/python" "$ROOT/http-compat.py" "$LAB" "$lang" "$OUT" || rc=1
	cleanup
	server_pid=''
done
exit "$rc"
