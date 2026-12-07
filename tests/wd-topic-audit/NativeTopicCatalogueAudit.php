<?php

declare( strict_types=1 );

use MediaWiki\Extension\Wikidebates\DebatePortal;
use MediaWiki\Extension\Wikidebates\PortalPages;
use MediaWiki\MediaWikiServices;
use MediaWiki\Request\FauxRequest;
use MediaWiki\Revision\RevisionRecord;
use MediaWiki\Title\Title;

/** Deployment diagnostic; no edits, purges or secondary-data updates. */
final class NativeTopicCatalogueAudit {
	private const PROPERTY = 'wikidebates-debate-topic';
	private const MAX_PAGES = 10000;
	private const LEGACY_LIMIT = 100001;
	// The uncached private PageForms query is intentional here: it is the
	// same SQL path used by the legacy autocomplete, not an SMW printout.
	// Refuse any implementation not explicitly reviewed.
	private const API_BLOBS = [
		'f2392e2f87dcf39486459ae11aa66da26ef76208',
		'28c62dbb57098f717d296b3165a228af6889d7c9',
	];

	private static function distinct( array $values ): array {
		foreach ( $values as $value ) {
			if ( !is_string( $value ) || !mb_check_encoding( $value, 'UTF-8' ) ) {
				throw new RuntimeException( 'Unexpected topic representation' );
			}
		}
		$values = array_values( array_unique( $values ) );
		sort( $values, SORT_STRING );
		return $values;
	}

	private static function coverage( MediaWikiServices $services, string $category, int $examples ): array {
		$db = $services->getConnectionProvider()->getPrimaryDatabase();
		$permissions = $services->getPermissionManager();
		$anon = $services->getUserFactory()->newAnonymous();
		$rows = $db->newSelectQueryBuilder()
			->select( [ 'p.page_id', 'p.page_namespace', 'p.page_title', 'p.page_latest',
				'p.page_touched', 'p.page_links_updated', 'p.page_is_redirect', 'topic.pp_value' ] )
			->from( 'page', 'p' )
			->join( 'revision', 'r', 'r.rev_id = p.page_latest AND r.rev_page = p.page_id' )
			->join( 'categorylinks', 'cl', 'cl.cl_from = p.page_id' )
			->leftJoin( 'page_props', 'topic', 'topic.pp_page = p.page_id AND topic.pp_propname = ' .
				$db->addQuotes( self::PROPERTY ) )
			->where( [ 'p.page_namespace' => NS_MAIN, 'p.page_is_redirect' => 0,
				'cl.cl_to' => PortalPages::categoryKey( $category ) ] )
			->andWhere( '(r.rev_deleted & ' . RevisionRecord::DELETED_TEXT . ') = 0' )
			->orderBy( 'p.page_id' )->limit( self::MAX_PAGES + 1 )->caller( __METHOD__ )->fetchResultSet();
		if ( $rows->numRows() > self::MAX_PAGES ) {
			throw new RuntimeException( 'Native topic coverage exceeds reviewed bound' );
		}
		$counts = [ 'public' => 0, 'complete' => 0, 'empty_topic' => 0,
			'unindexed' => 0, 'ambiguous' => 0, 'unsupported' => 0, 'invalid' => 0,
			'links_update_may_be_pending' => 0 ];
		$sample = $values = [];
		foreach ( $rows as $row ) {
			$title = Title::newFromRow( $row );
			if ( !$title || !$permissions->userCan( 'read', $anon, $title ) ) {
				continue;
			}
			$counts['public']++;
			if ( $row->page_links_updated === null || $row->page_links_updated < $row->page_touched ) {
				$counts['links_update_may_be_pending']++;
			}
			$data = is_string( $row->pp_value ) ? json_decode( $row->pp_value, true, 16 ) : null;
			if ( is_array( $data ) && array_keys( $data ) === [ 'topic' ] && is_string( $data['topic'] ) ) {
				$counts['complete']++;
				$value = trim( $data['topic'] );
				if ( $value === '' ) {
					$counts['empty_topic']++;
				} else {
					$values[] = $value;
				}
				continue;
			}
			$reason = $row->pp_value === null ? 'unindexed' :
				( $data === [ 'ambiguous' => true ] ? 'ambiguous' :
					( $data === [ 'unsupported' => true ] ? 'unsupported' : 'invalid' ) );
			$counts[$reason]++;
			if ( count( $sample[$reason] ?? [] ) < $examples ) {
				$sample[$reason][] = [ 'id' => (int)$row->page_id, 'revision' => (int)$row->page_latest ];
			}
		}
		return [ $counts, $sample, self::distinct( $values ) ];
	}

	private static function legacyQuery(): Closure {
		$method = new ReflectionMethod( PFAutocompleteAPI::class, 'computeAllValuesForProperty' );
		$source = file_get_contents( $method->getFileName() );
		$blob = sha1( 'blob ' . strlen( $source ) . "\0" . $source );
		if ( !in_array( $blob, self::API_BLOBS, true ) || $method->getNumberOfParameters() !== 4 ) {
			throw new RuntimeException( 'PageForms autocomplete implementation differs from reviewed files' );
		}
		$api = new ApiMain( new FauxRequest( [ 'action' => 'pfautocomplete', 'format' => 'json' ] ), false );
		$module = new PFAutocompleteAPI( $api, 'pfautocomplete' );
		return static fn ( string $property, ?string $prefix ): array =>
			$method->invoke( $module, str_replace( ' ', '_', $property ), $prefix, null, null );
	}

	public static function inspect( int $examples = 10, int $bench = 0 ): array {
		if ( $examples < 0 || $examples > 100 || $bench < 0 || $bench > 30 ) {
			throw new InvalidArgumentException( 'Invalid diagnostic bounds' );
		}
		$services = MediaWikiServices::getInstance();
		$language = $services->getContentLanguage()->getCode();
		if ( !in_array( $language, [ 'fr', 'en' ], true ) ) {
			throw new RuntimeException( 'Unsupported content language' );
		}
		$filters = DebatePortal::filters( [], $language );
		[ $counts, $sample, $native ] = self::coverage( $services, $filters['categories'][0], $examples );
		$out = [
			'language' => $language, 'category' => $filters['categories'][0], 'property' => $filters['property'],
			'coverage' => $counts, 'sample_page_ids' => $sample,
			'native_provider_loaded' => is_callable( [ DebatePortal::class, 'nativeTopicValues' ] ),
			'projected_distinct_topics' => count( $native ),
			'coverage_complete' => $counts['public'] === $counts['complete'],
			'catalogue_parity' => false,
		];
		if ( !class_exists( \SMW\DataValueFactory::class ) || !class_exists( PFAutocompleteAPI::class ) ) {
			return $out + [ 'legacy_unavailable' => true ];
		}
		$legacyQuery = self::legacyQuery();
		$originalLimit = $GLOBALS['wgPageFormsMaxAutocompleteValues'] ?? null;
		try {
			// Only the isolated CLI process sees this bound. No configuration
			// file, cache, stored value or HTTP worker is changed.
			$GLOBALS['wgPageFormsMaxAutocompleteValues'] = self::LEGACY_LIMIT;
			$start = hrtime( true );
			$raw = $legacyQuery( $filters['property'], null );
			$out['legacy_catalogue_ms'] = round( ( hrtime( true ) - $start ) / 1e6, 3 );
		} finally {
			if ( $originalLimit === null ) {
				unset( $GLOBALS['wgPageFormsMaxAutocompleteValues'] );
			} else {
				$GLOBALS['wgPageFormsMaxAutocompleteValues'] = $originalLimit;
			}
		}
		if ( count( $raw ) >= self::LEGACY_LIMIT ) {
			throw new RuntimeException( 'Legacy catalogue reached audit bound' );
		}
		$legacy = self::distinct( $raw );
		$propertyValue = \SMW\DataValueFactory::getInstance()->newPropertyValueByLabel(
			str_replace( ' ', '_', $filters['property'] ) );
		$type = $propertyValue->getPropertyTypeID();
		$out['legacy_property_type'] = $type;
		// KeywordValue stores original text in o_blob, but its o_hash is
		// Blob::normalize(text). Page Forms returns o_hash with underscores
		// replaced by spaces. Compare that exact representation separately,
		// without ever treating it as the correct display text.
		if ( $type === '_keyw' ) {
			$normalized = self::distinct( array_map( static fn ( string $value ): string =>
				str_replace( '_', ' ', \SMW\DataItems\Blob::normalize(
					htmlspecialchars_decode( trim( $value ), ENT_QUOTES ) ) ), $native ) );
			$out['keyword_index_comparison'] = [
				'normalized_native_count' => count( $normalized ),
				'legacy_only' => count( array_diff( $legacy, $normalized ) ),
				'native_only' => count( array_diff( $normalized, $legacy ) ),
				'equal' => $legacy === $normalized,
			];
		}
		$out['legacy_distinct_topics'] = count( $legacy );
		$out['legacy_only'] = count( array_diff( $legacy, $native ) );
		$out['native_only'] = count( array_diff( $native, $legacy ) );
		if ( !$out['coverage_complete'] || !$out['native_provider_loaded'] ) {
			return $out + [ 'benchmark_skipped' => 'Native projection incomplete or provider not deployed' ];
		}
		$out['catalogue_parity'] = $legacy === $native &&
			self::distinct( DebatePortal::nativeTopicValues() ) === $native;
		if ( !$bench ) {
			return $out;
		}
		// Representative literal prefixes, never export any topic text from
		// the legacy SQL path (it can include stale/non-public subjects).
		$prefixes = [ '0', '%', '_' ];
		$step = max( 1, (int)ceil( count( $native ) / max( 1, $bench ) ) );
		foreach ( $native as $index => $topic ) {
			if ( $index % $step === 0 ) {
				$prefixes[] = mb_substr( $topic, 0, 1 );
				$prefixes[] = mb_strtolower( mb_substr( $topic, 0, 3 ) );
			}
		}
		$results = [];
		foreach ( array_slice( array_values( array_unique( $prefixes ) ), 0, $bench ) as $index => $prefix ) {
			if ( trim( $prefix ) === '' ) {
				continue;
			}
			$old = $new = [];
			$oldMs = $newMs = [];
			for ( $repeat = 0; $repeat < 3; $repeat++ ) {
				$operations = [
					'old' => static fn () => PFAutocompleteSearch::rank( $legacyQuery( $filters['property'], $prefix ), $prefix ),
					'new' => static fn () => PFAutocompleteSearch::rank( DebatePortal::nativeTopicSuggestions( $prefix ), $prefix ),
				];
				if ( ( $repeat + $index ) % 2 ) {
					$operations = array_reverse( $operations, true );
				}
				foreach ( $operations as $kind => $operation ) {
					$start = hrtime( true );
					$values = array_values( $operation() );
					$ms = ( hrtime( true ) - $start ) / 1e6;
					if ( $kind === 'old' ) {
						$old = $values;
						$oldMs[] = $ms;
					} else {
						$new = $values;
						$newMs[] = $ms;
					}
				}
			}
			sort( $oldMs );
			sort( $newMs );
			$oldTop = array_slice( $old, 0, 10 );
			$newTop = array_slice( $new, 0, 10 );
			$results[] = [
				'prefix_sample' => $index, 'prefix_length' => mb_strlen( $prefix ),
				'legacy_ms' => round( $oldMs[1], 3 ), 'native_ms' => round( $newMs[1], 3 ),
				'legacy_top_count' => count( $oldTop ), 'native_top_count' => count( $newTop ),
				'top_set_equal' => self::distinct( $oldTop ) === self::distinct( $newTop ),
				'ordered_top_equal' => $oldTop === $newTop,
				'more_equal' => ( count( $old ) > 10 ) === ( count( $new ) > 10 ),
			];
		}
		return $out + [ 'prefix_benchmark' => $results,
			'benchmark_scope' => 'uncached provider plus PageForms ranking; not HTTP or a consistent concurrent snapshot' ];
	}
}
