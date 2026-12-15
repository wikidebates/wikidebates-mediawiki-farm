<?php
/**
 * Test only, independent native MariaDB sessions in the FR fixture.
 * The primary transaction can retain an old repeatable-read snapshot.
 * An autocommit observation must not inherit that snapshot or commit it.
 */
use MediaWiki\MediaWikiServices;
use MediaWiki\WikiMap\WikiMap;
use Wikimedia\Rdbms\IDatabase;
use Wikimedia\Rdbms\ILoadBalancer;

if ( PHP_SAPI !== 'cli' || getenv( 'CI' ) !== 'true' ||
	getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
	WikiMap::getCurrentWikiId() !== 'ill_ci_fr' ) {
	throw new RuntimeException( 'Wrong disposable register transaction context' );
}
$services = MediaWikiServices::getInstance();
$writer = $services->getConnectionProvider()->getPrimaryDatabase();
$observer = InterlanguageNativeMappingWitness::observationDatabase();
$id = (int)getenv( 'WD_CI_REGISTER_PAGE' );
$identity = static function ( IDatabase $db ): int {
	return (int)$db->query( 'SELECT CONNECTION_ID()', __METHOD__ )->fetchRow()[0];
};
$condition = static function ( bool $ok, string $reason ): void {
	if ( !$ok ) {
		throw new RuntimeException( 'Register transaction fixture: ' . $reason );
	}
};
$lookup = static function ( IDatabase $db ) use ( $id ): array {
	$row = $db->selectRow( 'interlanguage_native_witness',
		[ 'inw_state', 'inw_generation' ], [ 'inw_page' => $id ], __METHOD__ );
	if ( !$row ) {
		throw new RuntimeException( 'Missing register row' );
	}
	return [ (int)$row->inw_state, (string)$row->inw_generation ];
};
$condition( $id > 0 && $writer->getDomainID() === 'ill_ci_fr' &&
	$writer->getReferenceRole() === ILoadBalancer::DB_PRIMARY &&
	$writer->getType() === 'mysql' && !$writer->trxLevel() &&
	!$observer->trxLevel() && !$observer->getFlag( IDatabase::DBO_TRX ),
	'initial connection contract' );
$condition( $identity( $writer ) !== $identity( $observer ), 'separate MariaDB sessions' );

// Set isolation only on the ordinary session of this disposable process.
// If MediaWiki enables implicit transactions here, suspend that flag
// for the explicitly controlled fixture transaction and restore it.
$implicit = $writer->getFlag( IDatabase::DBO_TRX );
if ( $implicit ) {
	$writer->clearFlag( IDatabase::DBO_TRX );
}
try {
	$writer->query( 'SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ', __METHOD__ );
	$original = $lookup( $observer );
	$witness = InterlanguageNativeWitnessStore::readObserved( $id );
	$condition( $original[0] === 1 && $witness !== null, 'initial committed witness' );

	// An uncommitted pending row must not become visible through the
	// observation connection. In particular complete() may not publish
	// it, or commit the caller transaction.
	$writer->begin( __METHOD__ );
	try {
		$pending = InterlanguageNativeWitnessStore::begin( $id, $witness );
		$condition( $lookup( $writer ) === [ 0, $pending ], 'writer sees uncommitted begin' );
		$condition( $lookup( $observer ) === $original, 'observer sees old committed row' );
		$condition( !InterlanguageNativeWitnessStore::complete( $id, $pending ),
			'completion cannot publish an uncommitted generation' );
		$condition( $writer->trxLevel() > 0, 'writer still inside transaction' );
	} finally {
		$writer->rollback( __METHOD__ );
	}
	$condition( $lookup( $observer ) === $original &&
		InterlanguageNativeWitnessStore::readObserved( $id ) === $witness,
		'rollback retained original' );

	// Establish a true repeatable-read snapshot on the writer. Commit
	// a pending generation in a DIFFERENT MariaDB session. The SQL
	// update below is strictly fixture-only: the earlier tests cover
	// actual begin/complete through native LinksUpdate callbacks.
	$writer->begin( __METHOD__ );
	try {
		$condition( $lookup( $writer ) === $original, 'establish old snapshot' );
		$newGeneration = bin2hex( random_bytes( 16 ) );
		$observer->update( 'interlanguage_native_witness', [
			'inw_state' => 0, 'inw_generation' => $newGeneration,
		], [
			'inw_page' => $id, 'inw_state' => 1,
			'inw_generation' => $original[1],
		], __METHOD__ );
		$condition( $observer->affectedRows() === 1, 'independent committed invalidation' );
		$condition( $lookup( $writer ) === $original, 'old repeatable-read snapshot actually stale' );
		$condition( $lookup( $observer ) === [ 0, $newGeneration ], 'observer sees current pending row' );
		$condition( InterlanguageNativeWitnessStore::readObserved( $id ) === null,
			'read refuses stale committed snapshot' );
		$condition( !InterlanguageNativeWitnessStore::complete( $id, $original[1] ),
			'old generation refused on independent primary' );
		$condition( $writer->trxLevel() > 0 && !$observer->trxLevel(),
			'no implicit commit or observation transaction' );
	} finally {
		$writer->rollback( __METHOD__ );
	}
	$condition( $lookup( $observer ) === [ 0, $newGeneration ] &&
		InterlanguageNativeWitnessStore::readObserved( $id ) === null,
		'rollback does not undo committed other-session invalidation' );
} finally {
	if ( $implicit ) {
		$writer->setFlag( IDatabase::DBO_TRX );
	}
}
echo "WD_INTERLANGUAGE_NATIVE_REGISTER_AUTOCOMMIT=PASS\n";
