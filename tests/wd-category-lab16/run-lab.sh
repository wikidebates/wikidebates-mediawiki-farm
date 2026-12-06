#!/usr/bin/env bash
set -Eeuo pipefail
trap 'rc=$?; printf "Lab launcher failed at line %s (exit %s)\n" "$LINENO" "$rc" >&2' ERR
umask 077
ROOT=$(cd -- "$(dirname -- "$0")" && pwd -P)
FARM=${MW_INSTALL_PATH:-/home/users/webmaster/www/farm.wikidebates.org/w}
FARM=$(cd -- "$FARM" && pwd -P)
cd "$ROOT"
sha256sum -c SHA256SUMS
source "$ROOT/select-php.sh"
BACKEND=${WD_LAB_BACKEND:-sqlite}
if [[ "$BACKEND" = sqlite ]]; then
	if ! wd_select_php sqlite3; then
		echo 'No compatible PHP 8.4 CLI with SQLite found (including installed but unloaded sqlite3.so).' >&2
		if wd_select_php mysqli; then
			source "$ROOT/private-mariadb.sh"
			if wd_maria_preflight; then
				echo 'Private MariaDB available; opt in with WD_LAB_BACKEND=mariadb bash run-lab.sh.' >&2
			else
				echo 'Private MariaDB server/installer/client not all available.' >&2
			fi
		else
			echo 'No compatible PHP 8.4 CLI with mysqli and required modules found.' >&2
		fi
		exit 2
	fi
elif [[ "$BACKEND" = mariadb ]]; then
	wd_select_php mysqli || { echo 'Missing compatible PHP 8.4 CLI with mysqli.' >&2; exit 2; }
	source "$ROOT/private-mariadb.sh"
	wd_maria_preflight || { echo 'Missing private MariaDB prerequisites.' >&2; exit 2; }
else
	echo 'WD_LAB_BACKEND must be sqlite or mariadb.' >&2; exit 2
fi
LAB=$(mktemp -d "$HOME/wd-category-lab15.XXXXXXXX")
CORE="$LAB/core"
REPORT="$LAB/report"
mkdir -m 700 "$CORE" "$REPORT" "$LAB/home"
printf '%s\n' "$BACKEND" > "$LAB/backend"
cp "$LAB/backend" "$REPORT/backend.txt"
# Use a private executable wrapper to preserve any per-process -d flag.
PHP_BIN="$LAB/php-lab"
{
	printf '#!/usr/bin/env bash\nexec %q' "$WD_PHP_REAL"
	if ((${#WD_PHP_FLAGS[@]})); then printf ' %q' "${WD_PHP_FLAGS[@]}"; fi
	printf ' "$@"\n'
} > "$PHP_BIN"
chmod 700 "$PHP_BIN"
"$PHP_BIN" -v > "$REPORT/php-version.txt"
export WD_LAB_PHP="$PHP_BIN"
printf 'WD-CATEGORY-LAB-15B\n' > "$LAB/lab-marker"
printf 'DOSSIER=%s\n' "$LAB"
if [[ ${GITHUB_ACTIONS:-} = true && -n ${WD_LAB_CI_POINTER:-} ]]; then
	printf '%s\n' "$LAB" > "$WD_LAB_CI_POINTER"
fi
# Archive tracked core from the deployed checkout. No production config is read
# or sourced; no git pull, database copy, symlink to runtime, or service restart.
GIT_OPTIONAL_LOCKS=0 git -C "$FARM" rev-parse HEAD > "$REPORT/core-sha.txt"
GIT_OPTIONAL_LOCKS=0 git -C "$FARM" archive HEAD | tar -xf - -C "$CORE"
test ! -e "$CORE/LocalSettings.php" && test ! -L "$CORE/LocalSettings.php" || { echo 'Refusing lab: archived LocalSettings.php exists.' >&2; exit 1; }
# git archive materializes a tracked vendor gitlink as an empty directory.
# Only remove that empty directory; reject all files, symlinks or contents.
if [[ -e "$CORE/vendor" || -L "$CORE/vendor" ]]; then
	if [[ ! -d "$CORE/vendor" || -L "$CORE/vendor" ]] || ! rmdir -- "$CORE/vendor"; then
		echo 'Refusing lab: archived vendor is not an empty directory.' >&2
		exit 1
	fi
fi
test -f "$FARM/vendor/autoload.php" || { echo 'Missing source vendor/autoload.php.' >&2; exit 1; }
cp -a -- "$FARM/vendor" "$CORE/vendor"
test -f "$CORE/vendor/autoload.php"
echo 'Core archive and isolated vendor copy ready.'
mkdir -p "$CORE/skins" "$CORE/extensions"
# Copy the installed skin into the disposable directory, not into production.
test -f "$FARM/skins/Vector/skin.json"
mkdir -p "$CORE/skins/Vector"
cp -a -- "$FARM/skins/Vector/." "$CORE/skins/Vector/"
if [[ -e "$CORE/skins/Vector/.git" ]]; then
	rm -rf -- "$CORE/skins/Vector/.git"
fi
# Load the exact private skin only inside its own private hosted CI repository.
if [[ ${WD_LAB_SKIN:-vector-2022} = minerva ]]; then
	[[ ${GITHUB_ACTIONS:-} = true && ${GITHUB_REPOSITORY:-} = wikidebates/MinervaNeue ]] || exit 2
	for path in skins/MinervaNeue extensions/MobileFrontend; do
		mkdir -p "$CORE/$path"
		git -C "$FARM/$path" archive HEAD | tar -xf - -C "$CORE/$path"
		git -C "$FARM/$path" rev-parse HEAD >> "$REPORT/mobile-source-shas.txt"
	done
	test -f "$CORE/skins/MinervaNeue/skin.json"
	test -f "$CORE/extensions/MobileFrontend/extension.json"
fi
# No symlink that could allow the laboratory to reach the original checkout.
if find "$CORE" -type l -print -quit | grep -q .; then
	echo 'Refusing lab: symlinks present in copied core/vendor/skin.' >&2
	exit 1
fi
python3 "$ROOT/prepare.py" "$LAB/prepared" | tee "$REPORT/prepare.txt"
if [[ -n ${WD_LAB_PUBLIC_PF_TREE:-} ]]; then
	[[ ${GITHUB_ACTIONS:-} = true && ${RUNNER_TEMP:-} = /* ]] || { echo 'Full public tree mode is CI-only.' >&2; exit 1; }
	# Recheck every captured byte immediately before copying the complete public tree.
	python3 "$ROOT/rebuild-capture.py" "$WD_LAB_PUBLIC_PF_TREE" "$LAB/public-recheck.zip"
	mkdir -p "$CORE/extensions/PageFormsWikidebates"
	cp -a -- "$WD_LAB_PUBLIC_PF_TREE/." "$CORE/extensions/PageFormsWikidebates/"
	if find "$CORE/extensions/PageFormsWikidebates" -type l -print -quit | grep -q .; then
		echo 'Refusing lab: symlinks in public extension.' >&2
		exit 1
	fi
else
	cp -a -- "$LAB/prepared/PageFormsWikidebates" "$CORE/extensions/"
fi
# This stage is CLI-only: even with the complete public tree, it does not
# claim a browser or ResourceLoader integration test.
"$PHP_BIN" "$ROOT/test-exact-wire.php" "$LAB/prepared" > "$REPORT/exact-wire.txt"
# All maintenance commands run from the new root, with a cleared environment
# and fresh HOME. No production --wiki, LocalSettings or database credentials.
labphp() {
	(cd "$CORE"; env -i HOME="$LAB/home" PATH="$PATH" LANG=C.UTF-8 LC_ALL=C.UTF-8 MW_INSTALL_PATH="$CORE" "$PHP_BIN" "$@")
}
if [[ "$BACKEND" = mariadb ]]; then
	wd_maria_start || { echo "Private MariaDB setup failed; see $LAB/mariadb-*-private.log" >&2; exit 1; }
fi
run_lang() {
	local lang=$1 role rc=0 conf
	local -a dbargs=()
	mkdir -m 700 "$LAB/$lang" "$LAB/$lang/db" "$LAB/$lang/tmp" || return 1
	conf="$LAB/$lang/LocalSettings.php"
	printf '=== %s : installation %s privee ===\n' "$lang" "$BACKEND"
	# Random password for the lab only; no web listener is opened.
	"$PHP_BIN" -r 'echo bin2hex(random_bytes(24)), "\n";' > "$LAB/$lang/pass.txt" || return 1
	if [[ "$BACKEND" = sqlite ]]; then
		dbargs=(--dbtype=sqlite --dbpath="$LAB/$lang/db")
	else
		wd_maria_seed_database "$lang" || return 1
		dbargs=(--dbtype=mysql --dbserver="localhost:$LAB/mysql.sock" --dbuser="wd_pf_lab_$lang" --dbpassfile="$LAB/$lang/dbpass.txt")
	fi
	labphp maintenance/run.php install "${dbargs[@]}" \
		--dbname="wd_pf_lab_$lang" --confpath="$LAB/$lang" --lang="$lang" \
		--server=http://127.0.0.1 --scriptpath='' --skins=Vector \
		--passfile="$LAB/$lang/pass.txt" "WD category lab $lang" WDLabAdmin \
		> "$LAB/$lang/install.log" 2>&1 || { echo "Installation failed: $LAB/$lang/install.log" >&2; return 1; }
	test -f "$conf" && test ! -L "$conf" || return 1
	cat >> "$conf" <<'PHP' || return 1

# Disposable laboratory only.
$wgMainCacheType = CACHE_NONE;
$wgParserCacheType = CACHE_NONE;
$wgMessageCacheType = CACHE_NONE;
$wgUseFileCache = false;
$wgEnableEmail = false;
$wgEnableUserEmail = false;
$wgRestrictDisplayTitle = false;
$wgAllowDisplayTitle = true;
$wgJobRunRate = 0;
$wgPageFormsUseDisplayTitle = true;
$wgPageFormsCacheAutocompleteValues = false;
$wgPageFormsMaxLocalAutocompleteValues = 20;
$wgPageFormsDisableOutsideServices = true;
$wgTmpDirectory = __DIR__ . '/tmp';
$wgUploadDirectory = __DIR__ . '/tmp';
$wgCacheDirectory = false;
wfLoadExtension( 'PageFormsWikidebates' );
PHP
	"$PHP_BIN" -l "$conf" || return 1
	# Explicit path to this language's isolated configuration on every run.
	for role in seed 0 1 2 3 labels; do
		printf '=== %s : %s ===\n' "$lang" "$role"
		rc=0
		labphp maintenance/run.php "$ROOT/LabCategoryForms.php" --conf="$conf" \
			--lab-root="$LAB" --language="$lang" --fixtures="$LAB/prepared/$lang.json" --role="$role" \
			> "$REPORT/$lang-$role.jsonl" 2> "$LAB/$lang/$role-stderr.txt" || rc=$?
		printf '%s\n' "$rc" > "$REPORT/$lang-$role.exit" || return 1
		cat "$REPORT/$lang-$role.jsonl"
		if [ "$rc" -ne 0 ]; then
			echo "Failed; details in $LAB/$lang/$role-stderr.txt" >&2
			# Stop after failed seed; other roles still independent.
			if [ "$role" = seed ] || [ "$role" = labels ]; then return 1; fi
		fi
	done
}
for lang in fr en; do
	if run_lang "$lang"; then :; else echo "$lang setup or seed failed; other language may continue." >&2; fi
done
# Explicitly gate the added label experiment before running any HTTP tests.
python3 - "$REPORT" <<'PY'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
for lang in ('fr', 'en'):
	data = [json.loads(line) for line in (root / f'{lang}-labels.jsonl').read_text().splitlines() if line.strip()]
	assert (root / f'{lang}-labels.exit').read_text().strip() == '0', lang
	assert len([r for r in data if r.get('type') == 'label-case' and r.get('equal')]) == 15, lang
	assert len([r for r in data if r.get('type') == 'label-benchmark' and r.get('equal')]) == 4, lang
	assert data[-1].get('completed') is True, lang
PY
# Only the generated diagnostic reports; never DBs, passwords or configs.
python3 "$ROOT/summarize-lab.py" "$REPORT" "$LAB.zip"
chmod 600 "$LAB.zip"
sha256sum "$LAB.zip"
printf 'ARCHIVE=%s\n' "$LAB.zip"

# Keep a private MariaDB child alive throughout HTTP tests. The EXIT trap in
# private-mariadb.sh stops only our child after both languages have completed.
if [[ ${WD_LAB_CI_HTTP:-0} = 1 ]]; then
	[[ ${GITHUB_ACTIONS:-} = true && ${RUNNER_TEMP:-} = /* && "$HOME" = "$RUNNER_TEMP/wd-category-home" ]] || exit 2
	if [[ "$BACKEND" = mariadb ]]; then
		identity=$(wd_maria_client -e 'SELECT @@datadir, @@socket, @@skip_networking')
		[[ "$identity" = "$(printf '%s/\t%s/mysql.sock\t1' "$LAB/mariadb-data" "$LAB")" ]]
		wd_maria_client -e 'SELECT VERSION()' | tee "$REPORT/mariadb-version.txt"
	fi
	bash "$ROOT/http-lab.sh" "$LAB"
fi
