<?php

/** CI-only historical removal proof and current no-SMW dependency invariants. */
if ( PHP_SAPI !== 'cli' || getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ) {
	throw new RuntimeException( 'Only run in a disposable GitHub Actions checkout' );
}
$root = dirname( __DIR__, 2 );
$read = static function ( string $path ): array {
	return json_decode( file_get_contents( $path ), true, 512, JSON_THROW_ON_ERROR );
};
$check = static function ( bool $condition, string $message ): void {
	if ( !$condition ) {
		throw new RuntimeException( $message );
	}
};
$packages = [
	'SemanticMediaWiki' => 'mediawiki/semantic-media-wiki',
	'SemanticResultFormats' => 'mediawiki/semantic-result-formats',
	'SemanticExtraSpecialProperties' => 'mediawiki/semantic-extra-special-properties',
	'Maps' => 'mediawiki/maps'
];
$expectedRemoved = array_merge( array_values( $packages ), [
	'composer/installers',
	'data-values/common', 'data-values/data-values', 'data-values/geo',
	'data-values/interfaces', 'data-values/validators',
	'jeroen/file-fetcher', 'jeroen/file-fetcher-cache', 'jeroen/message-reporter',
	'jeroen/simple-cache', 'jeroen/simple-geocoder', 'jmikola/geojson',
	'mediawiki/parser-hooks', 'nicmart/tree', 'param-processor/param-processor',
	'psr/simple-cache', 'serialization/serialization', 'willdurand/geocoder'
] );
sort( $expectedRemoved, SORT_STRING );
$historical = $argc === 6 && $argv[1] === '--historical';
$check( $historical || ( $argc === 2 && in_array( $argv[1], [ '--locked', '--installed' ], true ) ),
	'Expected --locked, --installed, or --historical BEFORE_MANIFEST BEFORE_LOCK AFTER_MANIFEST AFTER_LOCK' );
$manifest = $read( $historical ? $argv[4] : $root . '/composer.json' );
$lockPath = $historical ? $argv[5] : $root . '/composer.lock';
$lock = $read( $lockPath );
$locked = array_column( $lock['packages'], null, 'name' );
$check( ( $manifest['require']['wikimedia/textcat'] ?? null ) === '2.0.0' &&
	( $locked['wikimedia/textcat']['version'] ?? null ) === '2.0.0',
	'CirrusSearch must retain the exact locked TextCat dependency' );
foreach ( $expectedRemoved as $name ) {
	$check( !isset( $manifest['require'][$name] ) && !isset( $manifest['require-dev'][$name] ) &&
		!isset( $locked[$name] ) && !in_array( $name, array_column( $lock['packages-dev'], 'name' ), true ),
		'Retired package is still required or locked: ' . $name );
}
$check( isset( $locked['wikimedia/equivset'], $locked['wikimedia/parsoid'],
	$locked['pimple/pimple'], $locked['wikimedia/composer-merge-plugin'] ), 'Unrelated shared packages must remain' );

if ( !$historical && $argv[1] === '--locked' ) {
	echo "SMW_RETIREMENT_LOCKED PASS\n";
	return;
}
if ( !$historical && $argv[1] === '--installed' ) {
	require $root . '/vendor/autoload.php';
	foreach ( $expectedRemoved as $name ) {
		$check( !\Composer\InstalledVersions::isInstalled( $name ), 'Retired package is installed: ' . $name );
	}
	foreach ( $packages as $directory => $name ) {
		$path = $root . '/extensions/' . $directory;
		$check( !file_exists( $path ) && !is_link( $path ), 'Retired extension directory remains: ' . $directory );
	}
	foreach ( [ 'wikimedia/textcat', 'wikimedia/equivset', 'wikimedia/parsoid', 'pimple/pimple' ] as $name ) {
		$check( \Composer\InstalledVersions::isInstalled( $name ), 'Shared package is missing: ' . $name );
	}
	$check( !class_exists( \SMW\Services\ServicesFactory::class ), 'SMW still autoloads' );
	echo "SMW_RETIREMENT_INSTALLED PASS\n";
	return;
}
// Historical proof stays strict but compares the original transition, not today's lock.
$check( $historical, 'Expected historical proof' );
$beforeManifest = $read( $argv[2] );
$beforeLock = $read( $argv[3] );
$expected = $beforeManifest;
foreach ( $packages as $name ) {
	$check( isset( $expected['require'][$name] ), 'Unexpected original root manifest' );
	unset( $expected['require'][$name] );
}
$expected['require']['wikimedia/textcat'] = '2.0.0';
$check( $manifest == $expected, 'Unrelated Composer root settings changed' );
$before = array_column( $beforeLock['packages'], null, 'name' );
$removed = array_keys( array_diff_key( $before, $locked ) );
sort( $removed, SORT_STRING );
$check( $removed === $expectedRemoved, 'Unexpected removal set: ' . implode( ', ', $removed ) );
$check( array_diff_key( $locked, $before ) === [], 'Unexpected new package' );
foreach ( $locked as $name => $package ) {
	$check( $package == $before[$name], 'Retained lock record changed: ' . $name );
}
$check( $lock['packages-dev'] == $beforeLock['packages-dev'], 'Development packages changed' );
$oldMetadata = $beforeLock;
$newMetadata = $lock;
foreach ( [ '_readme', 'content-hash', 'packages', 'packages-dev', 'plugin-api-version' ] as $key ) {
	unset( $oldMetadata[$key], $newMetadata[$key] );
}
$check( $oldMetadata == $newMetadata, 'Unrelated Composer lock settings changed' );
echo json_encode( [
	'status' => 'pass', 'removed' => $removed, 'retained' => count( $locked ),
	'content_hash' => $lock['content-hash'],
	'lock_sha256' => hash_file( 'sha256', $lockPath )
], JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES ) . "\n";
