#!/usr/bin/env bash
# Disposable CI-only native graph HTTP integration. Never use a real wiki.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${CI:-}" == true ]]
case "${WD_GRAPH_HTTP_LANGUAGE:-}" in
	fr|en) ;;
	*) exit 2 ;;
esac
test -n "${RUNNER_TEMP:-}"
test ! -e LocalSettings.php
test -f extensions/Wikidebates/tests/argumentGraphHttpRouter.php
test -f extensions/MinervaFileCache/extension.json
# The exercised Core must be the gitlink in this exact Farm tree.
expected_core="$(git ls-tree HEAD extensions/Wikidebates | awk '{print $3}')"
[[ "$expected_core" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C extensions/Wikidebates rev-parse HEAD)" = "$expected_core"
# Both skins must be the exact gitlinks of this Farm tree, never substitutes.
for skin in skins/Vector skins/MinervaNeue; do
	expected_skin="$(git ls-tree HEAD "$skin" | awk '$1 == "160000" {print $3}')"
	[[ "$expected_skin" =~ ^[0-9a-f]{40}$ ]]
	test "$(git -C "$skin" rev-parse HEAD)" = "$expected_skin"
done
lab="$(mktemp -d /tmp/wikidebates-lab-XXXXXXXX)"
chmod 777 "$lab"
container=''
cleanup() {
	if [ -n "$container" ]; then docker rm -f "$container" >/dev/null || true; fi
	# MariaDB's image may chown its socket mount. The marked CI-only
	# mktemp directory is the sole cleanup target; never remove a wiki path.
	if [[ "$lab" == /tmp/wikidebates-lab-* ]]; then
		rmdir -- "$lab" 2>/dev/null || sudo rm -rf -- "$lab"
	fi
}
trap cleanup EXIT
container="$(docker run -d --rm --name "wd-reviewed-html-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}-${WD_GRAPH_HTTP_LANGUAGE}" --network none -e MARIADB_ALLOW_EMPTY_ROOT_PASSWORD=1 -v "$lab:/run/mysqld" mariadb:11.8 --skip-networking --socket=/run/mysqld/mariadb.sock)"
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
export WD_TEST_GRAPH_CACHE_REUSE=1
export WD_TEST_GRAPH_HTTP=1
export MW_INSTALL_PATH="$PWD"
for file in extensions/Wikidebates/tests/argumentGraphHttpLab.php extensions/Wikidebates/tests/argumentGraphHttpRouter.php extensions/Wikidebates/tests/argumentGraphRecentDebates.php; do
	php -l "$file"
done
# Targeted regression on the exact coordinated Core #445 candidate.
# Separate disposable fixture: do not mix unrelated scenario switches.
WD_TEST_STANDARD_MOBILE_PROFILE=1 WD_TEST_DURABLE_PUBLIC_SCOPE=1 WD_TEST_INDIRECT_FILE_RETENTION=1 WD_TEST_PARENT_FILE_RETENTION=1 WD_TEST_STANDARD_VECTOR_PROFILE=1 WD_TEST_STANDARD_PROFILE_TRANSITION=1 php extensions/Wikidebates/tests/argumentGraphRecentDebates.php "$WD_GRAPH_HTTP_LANGUAGE" 2>&1 | tee "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
grep -Fxq 'WD_SCOPED_PREDECESSOR_COMPATIBILITY=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
grep -Fxq 'WD_STANDARD_PROFILE_TRANSITION=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
