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
# The candidate Core is explicit in this isolated test, never a deployment.
expected_core="56b332d2b1c217124bc7cbc60c9e2bbb818c8d17"
[[ "$expected_core" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C extensions/Wikidebates rev-parse HEAD)" = "$expected_core"
lab="$(mktemp -d /tmp/wikidebates-lab-XXXXXXXX)"
chmod 777 "$lab"
container=''
redis_container=''
cleanup() {
	if [ -n "$redis_container" ]; then docker rm -f "$redis_container" >/dev/null || true; fi
	if [ -n "$container" ]; then docker rm -f "$container" >/dev/null || true; fi
	# MariaDB's image may chown its socket mount. The marked CI-only
	# mktemp directory is the sole cleanup target; never remove a wiki path.
	if [[ "$lab" == /tmp/wikidebates-lab-* ]]; then
		rmdir -- "$lab" 2>/dev/null || sudo rm -rf -- "$lab"
	fi
}
trap cleanup EXIT
container="$(docker run -d --rm --name "wd-reading-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}-${WD_GRAPH_HTTP_LANGUAGE}" --network none -e MARIADB_ALLOW_EMPTY_ROOT_PASSWORD=1 -v "$lab:/run/mysqld" mariadb:11.8 --skip-networking --socket=/run/mysqld/mariadb.sock)"
ready=0
for i in $(seq 1 120); do
	if docker logs "$container" 2>&1 | grep -q 'MariaDB init process done' && [ -S "$lab/mariadb.sock" ] && php -r 'mysqli_report(MYSQLI_REPORT_OFF); $m = @new mysqli("localhost", "root", "", "", 0, $argv[1]); exit($m->connect_errno ? 1 : 0);' "$lab/mariadb.sock"; then
		ready=1
		break
	fi
	sleep 1
done
if [ "$ready" -ne 1 ]; then docker logs "$container"; exit 1; fi
# A separate Redis server with no network access; the only endpoint is
# inside the same throwaway socket directory as the isolated MariaDB.
mkdir "$lab/redis"
chmod 777 "$lab/redis"
redis_container="$(docker run -d --rm --name "wd-vector-redis-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT-$WD_GRAPH_HTTP_LANGUAGE" --network none -v "$lab/redis:/wd" redis:7-alpine redis-server --port 0 --unixsocket /wd/redis.sock --unixsocketperm 777 --save "" --appendonly no)"
redis_ready=0
for i in $(seq 1 60); do
	if [ -S "$lab/redis/redis.sock" ] && php -r '$r = new Redis(); exit($r->connect($argv[1]) && $r->ping() ? 0 : 1);' "$lab/redis/redis.sock"; then
		redis_ready=1
		break
	fi
	sleep 1
done
if [ "$redis_ready" -ne 1 ]; then docker logs "$redis_container"; exit 1; fi
export WD_TEST_REDIS_SOCKET="$lab/redis/redis.sock"
export WD_TEST_NATIVE_VECTOR_REDIS=1
export WD_TEST_MARIADB_SOCKET="$lab/mariadb.sock"
export WD_TEST_DISPOSABLE_MARIADB=1
export WD_TEST_GRAPH_CACHE_REUSE=1
export WD_TEST_GRAPH_HTTP=1
export WD_TEST_SHARED_READING=1
export WD_TEST_NATIVE_VECTOR_BASELINE=1
export WD_TEST_STANDARD_VECTOR_PROFILE=1
export WD_TEST_NATIVE_VECTOR_SQL_ATTRIBUTION=1
export WD_TEST_RETAINED_HTTP=1
export WD_TEST_INDIRECT_FILE_RETENTION=1
python3 tests/ci/wd-native-vector-baseline/instrument.py "$PWD"
python3 tests/ci/wd-native-vector-baseline/attribution.py "$PWD"
python3 tests/ci/wd-native-vector-baseline/redis.py "$PWD"
python3 tests/ci/wd-native-vector-baseline/retained_http.py "$PWD"
php -l extensions/MinervaFileCache/src/Store.php
php -l extensions/Wikidebates/src/Reading/GraphHtmlCache.php
php -l extensions/Wikidebates/src/Reading/FileSecurityFence.php
for file in includes/cache/HTMLFileCache.php includes/page/Article.php includes/parser/ParserCache.php includes/libs/rdbms/database/Database.php extensions/Wikidebates/src/Reading/ReadingHooks.php extensions/Wikidebates/tests/argumentGraphHttpSettings.php; do
	php -l "$file"
done
export MW_INSTALL_PATH="$PWD"
for file in extensions/Wikidebates/tests/argumentGraphHttpLab.php extensions/Wikidebates/tests/argumentGraphHttpRouter.php extensions/Wikidebates/tests/argumentGraphRecentDebates.php; do
	php -l "$file"
done
php extensions/Wikidebates/tests/argumentGraphRecentDebates.php "$WD_GRAPH_HTTP_LANGUAGE" 2>&1 | tee "$RUNNER_TEMP/native-vector-redis-attribution-$WD_GRAPH_HTTP_LANGUAGE.log"
grep -Fxq WD_NATIVE_VECTOR_SQL_ATTRIBUTION=PASS "$RUNNER_TEMP/native-vector-redis-attribution-$WD_GRAPH_HTTP_LANGUAGE.log"
grep -q '^WD_NATIVE_VECTOR_REDIS_BACKENDS=' "$RUNNER_TEMP/native-vector-redis-attribution-$WD_GRAPH_HTTP_LANGUAGE.log"
