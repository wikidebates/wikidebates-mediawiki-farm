#!/usr/bin/env bash
set -euo pipefail
test "${CI:-}" = true
test "${GITHUB_ACTIONS:-}" = true
test ! -e LocalSettings.php
test "$(git -C extensions/Wikidebates rev-parse HEAD)" = "$(git ls-files --stage -- extensions/Wikidebates | awk '$1 == "160000" {print $2}')"
composer install --no-interaction --prefer-dist --no-progress
php -l tests/wd-topic-audit/TopicCatalogueAuditLab.php
php -l tests/wd-topic-audit/NativeTopicCatalogueAudit.php
php -l tests/wd-topic-audit/AuditNativeTopicCatalogue.php
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
for lang in fr en; do
	unset MW_CONFIG_FILE
	config="$work/$lang"
	mkdir -p "$config"
	php maintenance/run.php install \
		--confpath "$config" --dbtype sqlite --dbpath "$config" \
		--dbname "wd_topic_lab_$lang" --server http://example.test \
		--scriptpath /w --lang "$lang" --pass 'Disposable-Topic-Lab-2026' \
		'Topic Lab' Admin
	cat >> "$config/LocalSettings.php" <<'PHP'
$wgMainCacheType = CACHE_NONE;
$wgParserCacheType = CACHE_NONE;
$wgMessageCacheType = CACHE_NONE;
$wgJobRunRate = 0;
wfLoadExtension( 'PageFormsWikidebates' );
wfLoadExtension( 'Wikidebates' );
wfLoadExtension( 'SemanticMediaWiki' );
enableSemantics( 'example.test' );
PHP
	export MW_CONFIG_FILE="$config/LocalSettings.php"
	php maintenance/run.php update --quick
	php maintenance/run.php "$PWD/tests/wd-topic-audit/TopicCatalogueAuditLab.php"
done
