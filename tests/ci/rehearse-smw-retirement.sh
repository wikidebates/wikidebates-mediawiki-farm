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
# Keep the original, exact removal proof separate from subsequent patch releases.
previous=d6063de9690fab451526c6c4fbef45c98d0d2c5a
retired=b5552bc5f6370a85f0cadd91b37d59ca32ad94bf
git fetch --no-tags --depth=1 origin "$previous" "$retired"
git show "$previous:composer.json" > "$out/before-composer.json"
git show "$previous:composer.lock" > "$out/before-composer.lock"
test "$(git hash-object "$out/before-composer.json")" = 509ad0188abb43b36d5bbd9ff8a1c0b893f18397
test "$(git hash-object "$out/before-composer.lock")" = 2c5d55a9c2018de570ec8554f63196f375c20ba5
git show "$retired:composer.json" > "$out/retired-composer.json"
git show "$retired:composer.lock" > "$out/retired-composer.lock"
test "$(git hash-object "$out/retired-composer.json")" = 5b51066fc8fb4a9ff9227d43eed772e271346d0e
test "$(git hash-object "$out/retired-composer.lock")" = d2702e829320f6afeb8afb34f2d2da21046496b0
php tests/ci/checkSmwRetirementLock.php --historical \
	"$out/before-composer.json" "$out/before-composer.lock" \
	"$out/retired-composer.json" "$out/retired-composer.lock" | tee "$out/removal.json"
# Check today's exact candidate before any install, without pinning unrelated packages
# to their December 2026 versions. The actual install/HTTP tests still use today's lock.
php tests/ci/checkSmwRetirementLock.php --locked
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
