<?php

/**
 * Disposable CI-only private FastCGI/CLI observation fixture.
 * The driver copies this file outside the checkout into its 0700 lab.
 * It cannot be used from a webroot or with request-supplied paths.
 */
$state = getenv( 'WD_SCOPE_NATIVE_LAB', true );
if ( getenv( 'CI', true ) !== 'true' || getenv( 'GITHUB_ACTIONS', true ) !== 'true' ||
	getenv( 'WD_TEST_DISPOSABLE_MARIADB', true ) !== '1' ||
	!in_array( PHP_SAPI, [ 'cli', 'fpm-fcgi' ], true ) ) {
	throw new RuntimeException( 'SCOPE_FIXTURE_ENVIRONMENT' );
}
if ( !is_string( $state ) || !preg_match( '~^/tmp/wikidebates-[0-9a-f]{16}/scope-native$~D', $state ) ||
	realpath( $state ) !== $state || __DIR__ !== $state ||
	(fileperms( $state ) & 0777) !== 0700 || (fileperms( dirname( $state ) ) & 0777) !== 0700 ) {
	throw new RuntimeException( 'SCOPE_FIXTURE_PRIVATE_DIRECTORY' );
}
$cfg = json_decode( file_get_contents( $state . '/fixture.json' ), true, 16, JSON_THROW_ON_ERROR );
if ( !is_array( $cfg ) || !preg_match( '/^wd_isolated_[0-9a-f]{16}$/D', $cfg['database'] ?? '' ) ||
	!in_array( $cfg['language'] ?? null, [ 'fr', 'en' ], true ) ||
	($cfg['user'] ?? null) !== 'wd_graph_' . substr( $cfg['database'], -16 ) ||
	!is_string( $cfg['socket'] ?? null ) ||
	!preg_match( '~^/tmp/wikidebates-lab-[A-Za-z0-9]{8}/mariadb\.sock$~D', $cfg['socket'] ) ||
	is_link( $cfg['socket'] ) || filetype( $cfg['socket'] ) !== 'socket' ||
	realpath( $cfg['install'] ?? '' ) !== $cfg['install'] ||
	is_file( $cfg['install'] . '/LocalSettings.php' ) ) {
	throw new RuntimeException( 'Invalid isolated scope fixture' );
}
$scopePath = $state . '/farm/LocalSettings_' . $cfg['language'] . '.php';
if ( realpath( $scopePath ) !== $scopePath || (fileperms( dirname( $scopePath ) ) & 0777) !== 0700 ||
	(fileperms( $scopePath ) & 0777) !== 0600 || filetype( $scopePath ) !== 'file' ) {
	throw new RuntimeException( 'Invalid private scope fixture file' );
}
$action = PHP_SAPI === 'cli' ? ( $argv[1] ?? '' ) : ( $_SERVER['QUERY_STRING'] ?? '' );
if ( !in_array( $action, [ 'observe', 'invalidate-review', 'invalidate-scope' ], true ) ||
	($action !== 'observe' && PHP_SAPI !== 'fpm-fcgi') ) {
	throw new RuntimeException( 'Fixed fixture action required' );
}
// Exercise targeted invalidation of the exact private fixture file.
// No arbitrary path, no opcache_reset(), no production probe or socket.
if ( $action !== 'observe' ) {
	$target = $action === 'invalidate-review' ? $state . '/review.php' : $scopePath;
	if ( !function_exists( 'opcache_invalidate' ) || !opcache_is_script_cached( $target ) ||
		!opcache_is_script_cached( $state . '/sentinel.php' ) ||
		!opcache_invalidate( $target, true ) ||
		!opcache_is_script_cached( $state . '/sentinel.php' ) ) {
		throw new RuntimeException( 'Narrow fixture OPcache invalidation refused' );
	}
	header( 'Content-Type: application/json' );
	echo json_encode( [ 'invalidated' => true, 'sentinel_retained' => true ], JSON_THROW_ON_ERROR );
	return;
}
$review = require $state . '/review.php';
require $scopePath;
$scope = $wgWikidebatesNativeGraphScopedReadContract;
$sentinel = require $state . '/sentinel.php';
if ( $sentinel !== 'scope-fixture-sentinel' ) {
	throw new RuntimeException( 'Missing fixture sentinel' );
}
define( 'MEDIAWIKI', true );
define( 'MW_ENTRY_POINT', PHP_SAPI === 'cli' ? 'cli' : 'index' );
define( 'MW_NO_SESSION', true );
define( 'MW_INSTALL_PATH', $cfg['install'] );
define( 'MW_CONFIG_CALLBACK', 'wdScopeNativeFixtureSettings' );
function wdScopeNativeFixtureSettings( $settings ): void {
	global $cfg, $state, $review, $scope;
	$settings->overrideConfigValues( [
		'Server' => 'https://example.test', 'ScriptPath' => '/w',
		'ArticlePath' => '/wiki/$1', 'Sitename' => 'Wikidebates scope fixture',
		'LanguageCode' => $cfg['language'], 'DBtype' => 'mysql',
		'DBserver' => 'localhost:' . $cfg['socket'], 'DBname' => $cfg['database'],
		'DBuser' => $cfg['user'], 'DBpassword' => '',
		'SecretKey' => 'isolated-scope-native-fixture-key',
		'CacheDirectory' => $state . '/cache', 'MainCacheType' => CACHE_NONE,
		'MessageCacheType' => CACHE_NONE, 'ParserCacheType' => CACHE_NONE,
		'UseDatabaseMessages' => false, 'JobRunRate' => 0,
		'WikidebatesNativeGraphReadReview' => $review,
		'WikidebatesNativeGraphScopedReadContract' => $scope,
		'WikidebatesNativeGraphDependencyIdentityReview' => $cfg['identity_review'],
		'ShowExceptionDetails' => true,
	] );
	wfLoadExtension( 'Wikidebates', MW_INSTALL_PATH . '/extensions/Wikidebates/extension.json' );
}
require MW_INSTALL_PATH . '/includes/BootstrapHelperFunctions.php';
require MW_INSTALL_PATH . '/includes/Setup.php';
require MW_INSTALL_PATH . '/maintenance/GraphScopeContractEvidence.php';
header( 'Content-Type: application/json' );
echo json_encode( GraphScopeContractEvidence::observe(), JSON_THROW_ON_ERROR ) . "\n";
