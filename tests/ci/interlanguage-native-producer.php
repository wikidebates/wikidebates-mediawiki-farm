<?php
/**
 * Observe actual RevisionDataUpdates producer inputs in a disposable FR
 * runtime. The held-update control deliberately omits one synthetic
 * LinksUpdate from the deferred list, to create a real DB mismatch
 * between page_latest and langlinks. Never use outside this CI fixture.
 */
use MediaWiki\Deferred\LinksUpdate\LinksDeletionUpdate;
use MediaWiki\Deferred\LinksUpdate\LinksUpdate;
use MediaWiki\WikiMap\WikiMap;

if ( getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
	!in_array( PHP_SAPI, [ 'cli', 'cli-server' ], true ) ||
	$wgDBname !== 'ill_ci_fr' ) {
	throw new RuntimeException( 'Wrong disposable native producer context' );
}

// Only this synthetic source participates in the private SQL register.
$candidates = new WeakMap();
$generations = new WeakMap();

$wgHooks['RevisionDataUpdates'][] = static function ( $title, $rendered, &$updates ) use ( $candidates ) {
	if ( $title->getNamespace() !== NS_MAIN ||
		$title->getDBkey() !== 'WD_cache_boundary_producer_central' ) {
		return true;
	}
	$root = getenv( 'WD_BOUNDARY_CONFIG' );
	if ( PHP_SAPI !== 'cli' || WikiMap::getCurrentWikiId() !== 'ill_ci_fr' ||
		!is_string( $root ) || $root === '' || !is_dir( $root . '/fr' ) ) {
		throw new RuntimeException( 'Wrong disposable deferred producer context' );
	}
	// In the exact 1.43 DerivedPageDataUpdater path this output has
	// already been materialized before RevisionDataUpdates. It must
	// be the actual object supplied to the native LinksUpdate.
	$materialized = $rendered->getRevisionParserOutput( [ 'generate-html' => false ] );
	$matching = [];
	foreach ( $updates as $key => $update ) {
		if ( $update instanceof LinksUpdate && !$update instanceof LinksDeletionUpdate ) {
			$matching[$key] = $update;
		}
	}
	$witness = InterlanguageNativeMappingWitness::capture( $title, $rendered, $materialized, $updates );
	$hold = is_file( $root . '/fr/boundary-hold-native-links' );
	$record = [
		'pageid' => $rendered->getRevision()->getPageId(),
		'revision' => $rendered->getRevision()->getId(),
		'cache_revision' => $materialized->getCacheRevisionId(),
		'render_id' => $materialized->getRenderId(),
		'cacheable' => $materialized->isCacheable(),
		'native_updates' => count( $matching ),
		'output_same_object' => count( $matching ) === 1 &&
			reset( $matching )->getParserOutput() === $materialized,
		'held' => $hold,
		'witness' => $witness,
	];
	if ( file_put_contents( $root . '/fr/boundary-native-producer.log',
		json_encode( $record, JSON_THROW_ON_ERROR ) . "\n", FILE_APPEND | LOCK_EX ) === false ) {
		throw new RuntimeException( 'Could not record disposable native producer' );
	}
	if ( $hold ) {
		if ( $witness === null || count( $matching ) !== 1 || !$record['output_same_object'] ) {
			throw new RuntimeException( 'Refuse ambiguous disposable held update' );
		}
		unset( $updates[array_key_first( $matching )] );
		$updates = array_values( $updates );
	}
	if ( !$hold && $witness !== null && count( $matching ) === 1 &&
		!is_file( $root . '/fr/boundary-unwitnessed-native-update' ) ) {
		$candidates[reset( $matching )] = $witness;
	}
	return true;
};

$wgHooks['LinksUpdate'][] = static function ( $update ) use ( $candidates, $generations ) {
	$title = $update->getTitle();
	if ( $title->getNamespace() !== NS_MAIN ||
		$title->getDBkey() !== 'WD_cache_boundary_producer_central' ) {
		return true;
	}
	if ( PHP_SAPI !== 'cli' || WikiMap::getCurrentWikiId() !== 'ill_ci_fr' ) {
		throw new RuntimeException( 'Wrong disposable register writer' );
	}
	$id = (int)$update->getPageId();
	$witness = $candidates[$update] ?? null;
	unset( $candidates[$update] );
	$generation = InterlanguageNativeWitnessStore::begin( $id, $witness );
	$generations[$update] = [ 'pageid' => $id, 'generation' => $generation ];
	return true;
};

$wgHooks['LinksUpdateComplete'][] = static function ( $update, $ticket ) use ( $generations ) {
	$record = $generations[$update] ?? null;
	if ( $record === null ) {
		return true;
	}
	unset( $generations[$update] );
	$root = getenv( 'WD_BOUNDARY_CONFIG' );
	$held = is_file( $root . '/fr/boundary-hold-native-completion' );
	$record['held'] = $held;
	$record['completed'] = !$held && InterlanguageNativeWitnessStore::complete(
		$record['pageid'], $record['generation']
	);
	if ( file_put_contents( $root . '/fr/boundary-native-register.log',
		json_encode( $record, JSON_THROW_ON_ERROR ) . "\n", FILE_APPEND | LOCK_EX ) === false ) {
		throw new RuntimeException( 'Could not record disposable native completion' );
	}
	return true;
};
