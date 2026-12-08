#!/usr/bin/env bash
# Rehearse a real Composer uninstall. Never run on a live wiki.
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
cp composer.json "$out/before-composer.json"
cp composer.lock "$out/before-composer.lock"
# Install the exact current release first: test removal, not just absence
# in a fresh checkout. The installer and dependency autoload must both adapt.
composer install --no-interaction --prefer-dist --no-progress
test -f extensions/SemanticMediaWiki/extension.json
test -d extensions/Maps
# CirrusSearch's exact current pin requires TextCat independently of SMW.
composer require wikimedia/textcat:2.0.0 --no-update --no-scripts --no-interaction
composer remove mediawiki/semantic-media-wiki mediawiki/semantic-result-formats \
	mediawiki/semantic-extra-special-properties mediawiki/maps \
	--no-install --no-scripts --minimal-changes --no-interaction
composer validate --no-check-all --no-check-publish
php tests/ci/checkSmwRetirementLock.php "$out/before-composer.json" "$out/before-composer.lock" \
	| tee "$out/removal.json"
cp composer.json "$out/composer.json"
cp composer.lock "$out/composer.lock"
# Composer install applies the tested lock to the existing vendor tree.
composer install --no-interaction --prefer-dist --no-progress
php tests/ci/checkSmwRetirementLock.php --installed
git diff --stat HEAD -- composer.json composer.lock
