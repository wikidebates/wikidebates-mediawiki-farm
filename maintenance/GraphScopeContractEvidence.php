<?php

use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphChangeJournal;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphDependencyMutationGuard;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphScopedNavigationProof;
use MediaWiki\MediaWikiServices;
use Wikimedia\Rdbms\IDatabase;
use Wikimedia\Rdbms\ILoadBalancer;

/**
 * Private, read-only scope evidence for the existing authorized delivery
 * adapter. This file is a library, not an HTTP endpoint or maintenance
 * command. Never emit its return values to an unauthenticated request.
 */
final class GraphScopeContractEvidence {
	private static function require( bool $condition ): void {
		if ( !$condition ) {
			throw new RuntimeException( 'SCOPE_OBSERVATION_REFUSED' );
		}
	}

	private static function digestValue( mixed $value, int $depth = 0 ): mixed {
		self::require( $depth <= 4 );
		if ( is_array( $value ) ) {
			self::require( !array_is_list( $value ) && count( $value ) <= 16 );
			ksort( $value, SORT_STRING );
			foreach ( $value as $key => $entry ) {
				self::require( is_string( $key ) && preg_match( '/^[a-zA-Z0-9_]+$/D', $key ) === 1 );
				$value[$key] = self::digestValue( $entry, $depth + 1 );
			}
			return $value;
		}
		self::require( is_string( $value ) && strlen( $value ) <= 128 &&
			preg_match( '/^[a-zA-Z0-9_]+$/D', $value ) === 1 );
		return $value;
	}

	/** Same canonical ASCII descriptor digest as GraphReleaseTransition. */
	private static function descriptorDigest( array $review ): string {
		return hash( 'sha256', json_encode( self::digestValue( $review ), JSON_THROW_ON_ERROR ) );
	}

	private static function isDigest( mixed $value ): bool {
		return is_string( $value ) && preg_match( '/^[0-9a-f]{64}$/D', $value ) === 1;
	}

	/**
	 * Use the actual independently reviewed candidate Core implementation,
	 * not a Python reimplementation of PHP serialization. No MW/SQL state
	 * is changed. The caller must attest the loaded source and descriptor.
	 */
	public static function derive( array $review, string $language ): array {
		self::require( PHP_SAPI === 'cli' && in_array( $language, [ 'fr', 'en' ], true ) );
		$contract = GraphReadReview::readerContract( $review, $language );
		self::require( self::isDigest( $contract ) );
		return [
			'format' => 'graph-scope-derived-v1',
			'language' => $language,
			'descriptor_sha256' => self::descriptorDigest( $review ),
			'contract' => $contract,
		];
	}

	private static function configured(): array {
		$services = MediaWikiServices::getInstance();
		$lang = $services->getContentLanguage()->getCode();
		$config = $services->getMainConfig();
		$review = $config->get( GraphReadReview::CONFIG );
		$contract = GraphReadReview::configuredContract( $lang );
		self::require( in_array( $lang, [ 'fr', 'en' ], true ) && is_array( $review ) &&
			self::isDigest( $contract ) && GraphReadReview::readerContract( $review, $lang ) === $contract );
		$scope = $config->get( GraphScopedNavigationProof::CONFIG );
		self::require( $scope === false || self::isDigest( $scope ) );
		$enabled = GraphScopedNavigationProof::enabledForContract( $contract );
		self::require( $enabled === ( $scope === $contract ) );
		return [
			'language' => $lang,
			'descriptor_sha256' => self::descriptorDigest( $review ),
			'contract' => $contract,
			'scope_value' => $scope,
			'scope_enabled' => $enabled,
		];
	}

	/**
	 * Observe the configured literal via this actual SAPI and the restricted
	 * identity provider on an autocommit primary. Never repair, publish a
	 * checkpoint, invalidate OPcache, or accept request-supplied SQL.
	 * The caller separately obtains the native dependency-observation
	 * status for both wikis, verifies the expected identity review, and
	 * authenticates CLI/FPM transport and installed source.
	 */
	public static function observe(): array {
		self::require( in_array( PHP_SAPI, [ 'cli', 'fpm-fcgi' ], true ) );
		$first = self::configured();
		$services = MediaWikiServices::getInstance();
		$db = $services->getDBLoadBalancer()->getConnection(
			ILoadBalancer::DB_PRIMARY, [], false, ILoadBalancer::CONN_TRX_AUTOCOMMIT );
		self::require( $db->getType() === 'mysql' && $db->getReferenceRole() === ILoadBalancer::DB_PRIMARY &&
			!$db->trxLevel() && !$db->getFlag( IDatabase::DBO_TRX ) );
		$identity = GraphDependencyMutationGuard::identitySource( $db );
		self::require( is_array( $identity ) && self::isDigest( $identity['review'] ?? null ) );
		$epoch = GraphChangeJournal::epoch( $db );
		$contract = $first['contract'];
		self::require( $epoch > 0 && !GraphChangeJournal::pending( $db, 1 ) &&
			GraphChangeJournal::matchesFence( $db, $contract, time() + 10 ) );
		$names = [];
		foreach ( GraphDependencyMutationGuard::WATCHED as $table ) {
			$names[] = $db->getDBname() . '/' . $table;
		}
		sort( $names, SORT_STRING );
		self::require( count( $names ) === 5 && count( array_unique( $names ) ) === 5 );
		$quoted = array_map( static fn ( string $name ): string => $db->addQuotes( $name ), $names );
		// relation and predicate come exclusively from the native, fixed
		// restricted provider. The names are native table constants.
		$sql = 'SELECT NAME,TABLE_ID,SPACE FROM ' . $identity['relation'] .
			' WHERE BINARY NAME IN (' . implode( ',', $quoted ) . ') AND ' .
			$identity['predicate'] . ' ORDER BY BINARY NAME LIMIT 6';
		$rows = [];
		foreach ( $db->query( $sql, __METHOD__ ) as $row ) {
			self::require( count( $rows ) < 5 && isset( $row->NAME, $row->TABLE_ID, $row->SPACE ) &&
				(string)$row->NAME === $names[count( $rows )] &&
				preg_match( '/^[0-9]+$/D', (string)$row->TABLE_ID ) === 1 &&
				preg_match( '/^[0-9]+$/D', (string)$row->SPACE ) === 1 );
			$rows[] = [ (string)$row->NAME, (string)$row->TABLE_ID, (string)$row->SPACE ];
		}
		self::require( count( $rows ) === 5 );
		$instance = $db->query( 'SELECT DATABASE() AS db,CURRENT_USER() AS account,@@hostname AS host,' .
			'@@port AS port,@@socket AS socket,@@server_id AS server_id', __METHOD__ )->fetchObject();
		self::require( is_object( $instance ) || is_array( $instance ) );
		$instance = (array)$instance;
		self::require( array_keys( $instance ) === [ 'db', 'account', 'host', 'port', 'socket', 'server_id' ] &&
			(string)$instance['db'] === $db->getDBname() );
		$publication = $db->newSelectQueryBuilder()->select( 'COUNT(*)' )
			->from( GraphScopedNavigationProof::TABLE )->caller( __METHOD__ )->fetchField();
		self::require( is_numeric( $publication ) && in_array( (string)$publication,
			$first['scope_enabled'] ? [ '0', '1' ] : [ '0' ], true ) );
		self::require( self::configured() === $first &&
			GraphDependencyMutationGuard::identitySource( $db ) === $identity &&
			GraphChangeJournal::epoch( $db ) === $epoch && !GraphChangeJournal::pending( $db, 1 ) &&
			GraphChangeJournal::matchesFence( $db, $contract, time() + 10 ) &&
			GraphReadReview::currentEpochMatches( $contract, $epoch, time() + 10 ) && !$db->trxLevel() );
		return $first + [
			'format' => 'graph-scope-observation-v1',
			'sapi' => PHP_SAPI,
			'epoch' => $epoch,
			'observed_at' => time(),
			'identity_review' => $identity['review'],
			'physical_sha256' => hash( 'sha256', serialize( $rows ) ),
			'instance_sha256' => hash( 'sha256', serialize( array_map( 'strval', $instance ) ) ),
			'publication_rows' => (int)$publication,
			'clean_fence' => true,
		];
	}
}
