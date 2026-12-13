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
lab="$(mktemp -d /tmp/wikidebates-lab-XXXXXXXX)"
chmod 777 "$lab"
container=''
redis_container=''
redis_lab=''
cleanup() {
	if [ -n "$redis_container" ]; then docker rm -f "$redis_container" >/dev/null || true; fi
	if [[ "$redis_lab" == /tmp/wikidebates-lab-* ]]; then
		rm -f -- "$redis_lab/redis.sock"
		rmdir -- "$redis_lab"
	fi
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
# Real Redis over a private disposable Unix socket; no network or data persistence.
# Separate mount: MariaDB may change ownership of its own socket directory.
redis_lab="$(mktemp -d /tmp/wikidebates-lab-XXXXXXXX)"
chmod 700 "$redis_lab"
redis_container="$(docker run -d --rm --name "wd-source-redis-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}-${WD_GRAPH_HTTP_LANGUAGE}" --network none --user "$(id -u):$(id -g)" -v "$redis_lab:/run/wd" redis:7.4-alpine redis-server --port 0 --unixsocket /run/wd/redis.sock --unixsocketperm 600 --save "" --appendonly no)"
redis_ready=0
for i in $(seq 1 30); do
	if [ -S "$redis_lab/redis.sock" ] && php -r '$r = new Redis(); exit($r->connect($argv[1]) && $r->ping() ? 0 : 1);' "$redis_lab/redis.sock"; then
		redis_ready=1
		break
	fi
	sleep 1
done
if [ "$redis_ready" -ne 1 ]; then docker logs "$redis_container"; exit 1; fi
export WD_TEST_NATIVE_SOURCE_REDIS="$redis_lab/redis.sock"
export WD_TEST_MARIADB_SOCKET="$lab/mariadb.sock"
export WD_TEST_DISPOSABLE_MARIADB=1
export WD_TEST_GRAPH_CACHE_REUSE=1
export WD_TEST_GRAPH_HTTP=1
export WD_TEST_STANDARD_MOBILE_PROFILE=1
export WD_TEST_DURABLE_PUBLIC_SCOPE=1
export WD_TEST_STANDARD_VECTOR_PROFILE=1
export WD_TEST_STANDARD_PROFILE_TRANSITION=1
export WD_TEST_INDEPENDENT_FILE_DEADLINE=1
export WD_TEST_PARENT_FILE_RETENTION=1
export WD_TEST_INDIRECT_FILE_RETENTION=1
export MW_INSTALL_PATH="$PWD"
for file in extensions/Wikidebates/tests/argumentGraphHttpLab.php extensions/Wikidebates/tests/argumentGraphHttpRouter.php extensions/Wikidebates/tests/argumentGraphRecentDebates.php; do
	php -l "$file"
done
php -l extensions/Wikidebates/tests/argumentGraphHttpSettings.php
php -l extensions/Wikidebates/tests/argumentGraphHttpSourceCache.php
php extensions/MinervaFileCache/tests/unit.php
php extensions/Wikidebates/tests/argumentGraphFragmentReplayCandidate.php
php extensions/Wikidebates/tests/argumentGraphRecentDebates.php "$WD_GRAPH_HTTP_LANGUAGE" 2>&1 | tee "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
