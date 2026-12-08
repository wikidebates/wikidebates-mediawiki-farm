#!/usr/bin/env bash
# Verify physical uninstall on a disposable checkout, never production.
set -euo pipefail
umask 077
[[ "${CI:-}" == true && "${GITHUB_ACTIONS:-}" == true ]]
test -n "${RUNNER_TEMP:-}"
test "$(pwd -P)" = "$(git rev-parse --show-toplevel)"
test ! -e LocalSettings.php
test ! -e vendor/autoload.php
git diff --exit-code HEAD -- composer.json composer.local.json composer.lock

out="$RUNNER_TEMP/smw-retirement"
mkdir -m 700 "$out"
cp composer.json "$out/composer.json"
cp composer.lock "$out/composer.lock"
# Exact predecessor from the already successful retirement rehearsal.
previous=d6063de9690fab451526c6c4fbef45c98d0d2c5a
git fetch --no-tags --depth=1 origin "$previous"
git show "$previous:composer.json" > "$out/before-composer.json"
git show "$previous:composer.lock" > "$out/before-composer.lock"
test "$(git hash-object "$out/before-composer.json")" = 509ad0188abb43b36d5bbd9ff8a1c0b893f18397
test "$(git hash-object "$out/before-composer.lock")" = 2c5d55a9c2018de570ec8554f63196f375c20ba5
php tests/ci/checkSmwRetirementLock.php "$out/before-composer.json" "$out/before-composer.lock" | tee "$out/removal.json"
restore_manifests() {
	cp "$out/composer.json" composer.json
	cp "$out/composer.lock" composer.lock
}
trap restore_manifests EXIT
cp "$out/before-composer.json" composer.json
cp "$out/before-composer.lock" composer.lock
composer install --no-interaction --prefer-dist --no-progress
test -f extensions/SemanticMediaWiki/extension.json
test -d extensions/Maps
restore_manifests
composer validate --no-check-all --no-check-publish
composer install --no-interaction --prefer-dist --no-progress
php tests/ci/checkSmwRetirementLock.php --installed
git diff --exit-code HEAD -- composer.json composer.local.json composer.lock
