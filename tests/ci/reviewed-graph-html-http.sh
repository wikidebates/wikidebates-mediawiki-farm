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
# TEST ONLY: isolated negative-cache fixture on this exact experiment branch.
# The normal integration campaign below is unchanged for every other branch.
if [[ "${GITHUB_HEAD_REF:-}" == "test/398-native-rejection-recovery-fr-en" ]]; then
	test "$expected_core" = "007a59550ea75a0436b3c1a47358fa365388da94"
	log="$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	WD_TEST_STANDARD_MOBILE_PROFILE=1 php extensions/Wikidebates/tests/argumentGraphRecentDebates.php "$WD_GRAPH_HTTP_LANGUAGE" 2>&1 | tee "$log"
	for mode in seed-revision seed-missing; do
		grep -Fxq "WD_NATIVE_PARSER_REJECTION_RECOVERY {\"language\":\"$WD_GRAPH_HTTP_LANGUAGE\",\"case\":\"$mode\",\"native_rejected\":true,\"mobile_miss\":true,\"mobile_replay\":true,\"canonical_recovered\":true}" "$log"
	done
	grep -Fxq 'WD_STANDARD_MOBILE_GRAPH_HTTP=PASS' "$log"
	exit 0
fi

php extensions/Wikidebates/tests/argumentGraphRecentDebates.php "$WD_GRAPH_HTTP_LANGUAGE" 2>&1 | tee "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"

# An older Core pin does not yet provide this independent fixture. Once the
# coordinated Core change is present, keep the chronology regression mandatory.
chronology=extensions/Wikidebates/tests/argumentGraphChronology.php
if [[ -f "$chronology" ]]; then
	php -l "$chronology"
	php "$chronology" "$WD_GRAPH_HTTP_LANGUAGE" 2>&1 | tee -a "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
fi

# The bridge Core intentionally lacks the new retained-file fixtures.
# Once the exact Core feature is pinned, require all original HTTP witnesses.
if [[ -f extensions/Wikidebates/tests/argumentGraphHttpParserConfig.php ]]; then
	# Mandatory retained-file transition and render-configuration regression.
	WD_TEST_RENDER_CONFIG_FRESHNESS=1 WD_TEST_NATIVE_SUBJECT_LIFECYCLE=1 WD_TEST_INDIRECT_FILE_RETENTION=1 WD_TEST_FILE_SOURCE_PUBLICATION=1 WD_TEST_FILE_REPLAY_CHECKOUT=1 WD_TEST_TARGETED_REPLAY=1 WD_TEST_PARENT_FILE_RETENTION=1 php extensions/Wikidebates/tests/argumentGraphRecentDebates.php "$WD_GRAPH_HTTP_LANGUAGE" 2>&1 | tee -a "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -q 'WD_FILE_CROSS_CONTRACT_REPLAY .*"passive_coverage_admits":true.*"actual_software_checkout":true,"actual_fast_forwards":2' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"

	grep -q '^WD_FILE_TRANSCLUSION_WITNESS=PASS$' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -q '^WD_FILE_SOURCE_PUBLICATION=PASS$' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"

	grep -q 'WD_NATIVE_INDIRECT_FILE_RETENTION .*"native_purge":true.*"own_save_rebuilds":true.*"original_hash_inode_mtime_preserved":true' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"

	# Exact complete-line witnesses; no multiline patterns.
	grep -Fxq 'WD_RETAINED_TEMPLATE_HTTP=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_RETAINED_SUBJECT_REVDEL=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -q 'WD_NEUTRAL_FILE_REPLAY .*"original_files":3,"actual_software_checkout":true,"http_cli_hits":true,"unchanged_files":true,"security_revocation":true' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_RETAINED_SUBJECT_LIFECYCLE=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_RETAINED_REFUSAL_WITHOUT_FILL_LOCK=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_NEUTRAL_READING_REPLAY=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_CREATED_PORTAL_SOURCE_WITNESS=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_RANKING_HISTORICAL_SOURCE_WITNESS=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_DYNAMIC_PORTAL_FILE_REPLAY=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_UNIFIED_FILE_VALIDATION=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_DURABLE_SHARED_PROFILE_REPLAY=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_DYNAMIC_PORTAL_HISTORICAL_VISIBILITY=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_DYNAMIC_PORTAL_HISTORICAL_REPLAY=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
	grep -Fxq 'WD_PARSER_RENDER_CONFIG_SEPARATION=PASS' "$RUNNER_TEMP/reviewed-graph-http-$WD_GRAPH_HTTP_LANGUAGE.log"
fi
