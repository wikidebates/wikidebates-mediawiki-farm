#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "$0")" && pwd -P)
T=$(mktemp -d /tmp/wd-lab-runtime-test.XXXXXXXX)
trap 'rm -rf -- "$T"' EXIT
source "$ROOT/select-php.sh"
# Mock only the PHP CLI's probe behavior, no SQL or MediaWiki execution.
mkdir "$T/modules"
cat > "$T/fake-php" <<EOF
#!/usr/bin/env bash
root=$(printf '%q' "$T")
mode=\$(cat "\$root/mode")
case "\$*" in
	*extension_dir*) printf '%s/modules' "\$root" ;;
	*'exit(extension_loaded'*) [[ "\$mode" = loaded ]] ;;
	*PHP_VERSION_ID*)
		[[ "\$mode" = loaded || ( "\$mode" = unloaded && "\$*" = *"extension=\$root/modules/sqlite3.so"* ) ]] ;;
	*) exit 7 ;;
esac
EOF
chmod 700 "$T/fake-php"
PHP_BIN="$T/fake-php"
printf loaded > "$T/mode"
wd_select_php sqlite3
[[ "$WD_PHP_REAL" = "$PHP_BIN" && ${#WD_PHP_FLAGS[@]} = 0 ]]
echo 'PASS existing module'
printf unloaded > "$T/mode"
touch "$T/modules/sqlite3.so"
wd_select_php sqlite3
[[ "${WD_PHP_FLAGS[*]}" = "-d extension=$T/modules/sqlite3.so" ]]
echo 'PASS existing but unloaded module'
rm "$T/modules/sqlite3.so"
if wd_select_php sqlite3; then exit 1; fi
echo 'PASS absent module fails closed'
touch "$T/modules/sqlite3.so"
printf incompatible > "$T/mode"
if wd_select_php sqlite3; then exit 1; fi
echo 'PASS incompatible module fails closed'
