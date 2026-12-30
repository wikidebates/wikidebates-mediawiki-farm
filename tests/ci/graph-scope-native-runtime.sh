#!/usr/bin/env bash
# Focused private FPM/MariaDB fixture on the existing CI runner only.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${CI:-}" == true && "$(id -u)" != 0 ]]
test ! -e LocalSettings.php
test -x /usr/sbin/php-fpm8.4
test -x /usr/bin/cgi-fcgi
expected="$(git ls-tree HEAD -- extensions/Wikidebates | awk '{print $3}')"
[[ "$expected" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C extensions/Wikidebates rev-parse HEAD)" = "$expected"
test -f vendor/autoload.php
lab="$(mktemp -d /tmp/wikidebates-lab-XXXXXXXX)"
chmod 777 "$lab"
container=''
owner_dir=''
cleanup() {
	if [[ "$owner_dir" == /run/wd-scope-owner-* ]]; then sudo rm -f -- "$owner_dir/approval.json"; sudo rmdir -- "$owner_dir"; fi
	if [ -n "$container" ]; then docker rm -f "$container" >/dev/null || true; fi
	if [[ "$lab" == /tmp/wikidebates-lab-* ]]; then
		rmdir -- "$lab" 2>/dev/null || sudo rm -rf -- "$lab"
	fi
}
trap cleanup EXIT
container="$(docker run -d --rm --name "wd-scope-native-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}" --network none -e MARIADB_ALLOW_EMPTY_ROOT_PASSWORD=1 -v "$lab:/run/mysqld" mariadb:11.8 --skip-networking --socket=/run/mysqld/mariadb.sock)"
ready=0
for i in $(seq 1 120); do
	if docker logs "$container" 2>&1 | grep -q 'MariaDB init process done' && [ -S "$lab/mariadb.sock" ] && php -r 'mysqli_report(MYSQLI_REPORT_OFF); $m = @new mysqli("localhost", "root", "", "", 0, $argv[1]); exit($m->connect_errno ? 1 : 0);' "$lab/mariadb.sock"; then
		ready=1
		break
	fi
	sleep 1
done
if [ "$ready" -ne 1 ]; then docker logs "$container"; exit 1; fi
export WD_TEST_MARIADB_SOCKET="$lab/mariadb.sock"
export WD_TEST_DISPOSABLE_MARIADB=1
for lang in fr en; do
	php tests/ci/testGraphScopeNativeRuntime.php "$lang" | tee "${RUNNER_TEMP}/scope-native-$lang.log"
	grep -q "^WD_SCOPE_REAL_FPM=PASS $lang " "${RUNNER_TEMP}/scope-native-$lang.log"
done

# Real independent root-owned approval reader, in a disposable CI directory.
owner_dir="$(sudo mktemp -d /run/wd-scope-owner-XXXXXXXX)"
sudo chmod 755 "$owner_dir"
printf '{"version":1,"expires_at":4102444800,"approvals":{"%064d":"%064d"}}\n' 1 2 |
	sudo tee "$owner_dir/approval.json" >/dev/null
sudo chmod 644 "$owner_dir/approval.json"
PYTHONPATH="$PWD/maintenance" python3 -B - "$owner_dir/approval.json" <<'PYOWNER'
import sys
from pathlib import Path
from rebindGraphScope import root_scope_authorized
path = Path(sys.argv[1])
assert root_scope_authorized(path, "1".zfill(64), "2".zfill(64))
assert not root_scope_authorized(path, "1".zfill(64), "3".zfill(64))
assert not root_scope_authorized(path, "3".zfill(64), "2".zfill(64))
assert not root_scope_authorized(path, "1".zfill(64), "2".zfill(64), clock=lambda: 4102444800)
PYOWNER
sudo rm -f -- "$owner_dir/approval.json"
PYTHONPATH="$PWD/maintenance" python3 -B - "$owner_dir/approval.json" <<'PYOWNER'
import sys
from pathlib import Path
from rebindGraphScope import root_scope_authorized
assert not root_scope_authorized(Path(sys.argv[1]), "1".zfill(64), "2".zfill(64))
print("WD_SCOPE_OWNER_AUTHORITY=PASS")
PYOWNER
