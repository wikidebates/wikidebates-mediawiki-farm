#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ "$GITHUB_ACTIONS" = true && "$RUNNER_TEMP" = /* ]]
ROOT=$(cd -- "$(dirname -- "$0")" && pwd -P)
OUT="$RUNNER_TEMP/wd-category-report/http"
mkdir -p "$OUT"
shopt -s nullglob
roots=("$RUNNER_TEMP"/wd-category-home/wd-category-lab15.*/)
if (( ${#roots[@]} != 1 )); then
	echo 'Expected exactly one private lab directory.' >&2
	exit 1
fi
LAB=$(realpath "${roots[0]}")
python3 - "$RUNNER_TEMP/wd-category-report/summary.json" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
assert s['completed_roles'] == 8 and s['backend'] == 'sqlite' and s['safe_to_deploy'] is False
PY
[[ -d "$LAB/core" && $(cat "$LAB/lab-marker") = WD-CATEGORY-LAB-15B && $(cat "$LAB/backend") = sqlite ]]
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
