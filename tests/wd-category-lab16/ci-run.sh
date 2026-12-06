#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT=$(cd -- "$(dirname -- "$0")" && pwd -P)
[[ ${GITHUB_ACTIONS:-} = true && ${RUNNER_TEMP:-} = /* && ${GITHUB_WORKSPACE:-} = /* ]]
cd "$ROOT"
sha256sum -c SHA256SUMS
OUT="$RUNNER_TEMP/wd-category-report"
mkdir -m 700 "$OUT"
CORE="$GITHUB_WORKSPACE/.wd-category-source/mediawiki"
FORK="$GITHUB_WORKSPACE/.wd-category-source/farm/extensions/PageFormsWikidebates"
[[ "$(git -C "$GITHUB_WORKSPACE/.wd-category-source/farm" rev-parse HEAD)" = 814eeb54872bdf5a0175f57a90d9ebf7ea5a455f ]]
[[ "$(git -C "$CORE/skins/Vector" rev-parse HEAD)" = b3abe7e8786656bfb1b90ee2040465fbc7912996 ]]
python3 "$ROOT/rebuild-capture.py" "$FORK" "$ROOT/capture.zip" | tee "$OUT/public-source-verification.txt"
export MW_INSTALL_PATH="$CORE" WD_LAB_PUBLIC_PF_TREE="$FORK" WD_LAB_CI_POINTER="$OUT/lab-path.txt"
export WD_LAB_BACKEND="${WD_LAB_BACKEND:-sqlite}"
export WD_LAB_SKIN="${WD_LAB_SKIN:-vector-2022}"
[[ "$WD_LAB_BACKEND" = sqlite || "$WD_LAB_BACKEND" = mariadb ]]
case "$WD_LAB_SKIN" in
	vector-2022) ;;
	minerva)
		[[ "$GITHUB_REPOSITORY" = wikidebates/MinervaNeue ]]
		[[ "$(git -C "$CORE/skins/MinervaNeue" rev-parse HEAD)" = 16bba70ec4c868f98bb55f9e6c3c8e1603848f30 ]]
		[[ "$(git -C "$CORE/extensions/MobileFrontend" rev-parse HEAD)" = 94c64a5191a02c72674688ea862331309cd3fe7d ]]
		;;
	*) exit 2 ;;
esac
export WD_LAB_CI_HTTP=1
printf '%s\n' "$WD_LAB_SKIN" > "$OUT/skin.txt"
[[ -x "$RUNNER_TEMP/wd-category-browser/bin/python" ]]
# All HOME-dependent lab paths now live on the hosted runner, never on a production server.
export HOME="$RUNNER_TEMP/wd-category-home"
mkdir -m 700 "$HOME"
rc=0
bash "$ROOT/run-lab.sh" 2>&1 | tee "$OUT/lab.log" || rc=$?
# Keep a failed lab observable. Upload only the explicit report whitelist;
# no LocalSettings, passwords, databases, installation logs or PHP stderr.
if [[ -f "$OUT/lab-path.txt" ]]; then
	LAB=$(cat "$OUT/lab-path.txt")
	[[ "$LAB" = "$HOME"/wd-category-lab15.* && -d "$LAB" && ! -L "$LAB" ]]
	for f in "$LAB/report/"*.jsonl "$LAB/report/"*.exit "$LAB/report/"*.txt "$LAB/report/summary.json" "$LAB.zip"; do
		[[ -f "$f" ]] && cp -- "$f" "$OUT/" || true
	done
	# These are errors from entirely synthetic wikis on GitHub Actions.
	# Retain a bounded tail, with any generated lab password removed.
	python3 - "$LAB" "$OUT" <<'PYDIAG'
import sys
from pathlib import Path
lab, out = map(Path, sys.argv[1:])
for lang in ('fr', 'en'):
	root = lab / lang
	passwords = [(root / f).read_text().strip() for f in ('pass.txt', 'dbpass.txt') if (root / f).is_file()]
	for name in ['install.log', 'seed-stderr.txt', 'http-server-private.log', *[f'{i}-stderr.txt' for i in range(4)]]:
		path = root / name
		if path.is_file() and path.stat().st_size:
			data = path.read_bytes()[-20000:].decode('utf-8', 'replace')
			for password in passwords:
				if password:
					data = data.replace(password, '[disposable password redacted]')
			(out / f'{lang}-{name}.tail').write_text('\n'.join(data.splitlines()[-60:]) + '\n')
PYDIAG
fi
rm -f -- "$OUT/lab-path.txt"
((rc == 0)) || exit "$rc"
python3 - "$OUT/summary.json" "$WD_LAB_BACKEND" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
	summary = json.load(f)
assert summary['backend'] == sys.argv[2]
assert summary['safe_to_deploy'] is False
assert summary['completed_roles'] == 8, summary
assert all(w['seed']['completed'] for w in summary['wikis'].values()), summary
print('All eight printer and disposable revision scenarios passed; HTTP suite exited successfully. No deployment.')
PY
