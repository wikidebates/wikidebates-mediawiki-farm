<?php

use MediaWiki\MainConfigNames;
use MediaWiki\Message\Message;
use MediaWiki\Parser\ParserOptions;
use MediaWiki\Title\Title;
use Wikimedia\TestingAccessWrapper;

/**
 * TEST ONLY: same saved-page fixtures and native map producer on both
 * variants; compare bounded historical inventory cost and observed gaps.
 *
 * @group Database
 * @coversNothing
 */
class WdMessageMapInventoryBenchmarkTest extends MediaWikiIntegrationTestCase {
	private const WITNESS = "\0wd-message-revision-witness-v1";
	private const INVENTORY = "\0wd-main-map-inventory-v1";

	private static function cpuMicros(): int {
		$r = getrusage();
		return ( $r['ru_utime.tv_sec'] + $r['ru_stime.tv_sec'] ) * 1000000
			+ $r['ru_utime.tv_usec'] + $r['ru_stime.tv_usec'];
	}

	private function measure( string $name, int $iterations, callable $operation ): array {
		$warm = $operation();
		$samples = [];
		// Check the returned content outside the timed interval.
		$digest = hash( 'sha256', serialize( $warm ) );
		for ( $sample = 0; $sample < 5; $sample++ ) {
			gc_collect_cycles();
			memory_reset_peak_usage();
			$memory = memory_get_usage();
			$GLOBALS['wdBenchQueries'] = 0;
			$GLOBALS['wdMapRows'] = [ 'big' => 0, 'small' => 0 ];
			$cpu = self::cpuMicros();
			$start = hrtime( true );
			try {
				for ( $i = 0; $i < $iterations; $i++ ) {
					$value = $operation();
				}
				$wall = hrtime( true ) - $start;
				$cpu = self::cpuMicros() - $cpu;
				$queries = $GLOBALS['wdBenchQueries'];
				$rows = $GLOBALS['wdMapRows'];
				$peak = max( 0, memory_get_peak_usage() - $memory );
			} finally {
				unset( $GLOBALS['wdBenchQueries'], $GLOBALS['wdMapRows'] );
			}
			$this->assertSame( $digest, hash( 'sha256', serialize( $value ) ), $name );
			$samples[] = [
				'wall_us_per_op' => $wall / 1000 / $iterations,
				'cpu_us_per_op' => $cpu / $iterations,
				'sql_attempts' => $queries,
				'big_scan_rows' => $rows['big'],
				'small_scan_rows' => $rows['small'],
				'peak_delta_bytes' => $peak,
			];
			unset( $value );
		}
		return [ 'iterations' => $iterations, 'digest' => $digest, 'samples' => $samples ];
	}


	public static function provideLanguages(): array {
		return [ 'fr' => [ 'fr' ], 'en' => [ 'en' ] ];
	}

	private function mapText( array $map ): array {
		unset( $map['HASH'], $map['EXPIRY'], $map['LATEST'], $map[self::WITNESS] );
		ksort( $map, SORT_STRING );
		return $map;
	}

	private function summarizeLookup( array $result ): array {
		$observations = $result['observations'];
		$sources = array_map( static fn ( array $source ) =>
			[ $source['namespace'], $source['title'] ], $observations['sources'] );
		sort( $sources );
		return [
			'value_digest' => hash( 'sha256', serialize( $result['value'] ) ),
			'sources' => $sources,
			'unresolved' => $observations['unresolved'],
			'overflow' => $observations['overflow'],
			'reasons' => $observations['reasons'] ?? [],
		];
	}

	/** @dataProvider provideLanguages */
	public function testInventoryCost( string $code ): void {
		$conf = $this->getConfVar( MainConfigNames::LocalisationCacheConf );
		$conf['class'] = LocalisationCache::class;
		$this->overrideConfigValues( [
			MainConfigNames::LanguageCode => $code,
			MainConfigNames::LocalisationCacheConf => $conf,
			MainConfigNames::UseDatabaseMessages => true,
			MainConfigNames::AdaptiveMessageCache => false,
			MainConfigNames::MaxMsgCacheEntrySize => 128,
		] );
		foreach ( [ 'LocalisationCacheRecacheFallback', 'LocalisationCacheRecache',
			'MessageCacheFetchOverrides', 'MessageCache__get', 'MessagesPreLoad' ] as $hook ) {
			$this->clearHook( $hook );
		}
		$this->setUserLang( $code );
		$s = $this->getServiceContainer();
		$lang = $s->getLanguageFactory()->getLanguage( $code );
		$this->assertSame( $code, $s->getContentLanguage()->getCode() );
		$cache = $s->getMessageCache();
		$cache->enable();
		$wrapped = TestingAccessWrapper::newFromObject( $cache );
		$lc = $s->getLocalisationCache();
		$lc->recache( $code );
		$keys = $lc->getSubitemList( $code, 'messages' );
		sort( $keys, SORT_STRING );
		$selected = [];
		$initial = $wrapped->loadFromDB( $code );
		foreach ( $keys as $key ) {
			if ( !preg_match( '/^[a-z][a-z0-9-]*$/D', $key ) ) {
				continue;
			}
			[ $raw, $sourceCode ] = $lc->getSubitemWithSource( $code, 'messages', $key );
			$title = $lang->ucfirst( $key );
			if ( $sourceCode !== $code || !is_string( $raw ) || $raw === '' ||
				$lc->getObservedJsonMessageOrigin( $code, $key, $raw ) !== 'localisation-json-current-generation' ||
				array_key_exists( $title, $initial ) ) {
				continue;
			}
			$selected[] = $key;
			if ( count( $selected ) === 48 ) {
				break;
			}
		}
		$this->assertCount( 48, $selected );
		// 8 small overrides, 8 large overrides, 8 redirects (excluded
		// by native main-map text selection), 24 untouched software keys.
		foreach ( array_slice( $selected, 0, 24 ) as $i => $key ) {
			$text = $i < 8 ? "Small override $i" :
				( $i < 16 ? str_repeat( "Long override $i. ", 24 ) : '#REDIRECT [[Main Page]]' );
			$this->assertStatusGood( $this->editPage(
				Title::makeTitle( NS_MEDIAWIKI, $lang->ucfirst( $key ) ), $text
			) );
		}
		$report = [ 'language' => $code, 'php' => PHP_VERSION, 'selected' => $selected, 'sizes' => [] ];
		$GLOBALS['wdBenchQueries'] = 0;
		try {
			$s->getConnectionProvider()->getReplicaDatabase()->query( 'SELECT 1', __METHOD__ );
			$this->assertGreaterThan( 0, $GLOBALS['wdBenchQueries'] );
		} finally {
			unset( $GLOBALS['wdBenchQueries'] );
		}
		$customCreated = 0;
		foreach ( [ 32, 128 ] as $size ) {
			// Saved real custom pages, not fabricated page-table rows.
			while ( $customCreated < $size - 24 ) {
				$title = Title::makeTitle( NS_MEDIAWIKI, 'Wd-map-lab-' . $customCreated );
				$this->assertStatusGood( $this->editPage( $title, "Custom message $customCreated" ) );
				$customCreated++;
			}
			$generate = static fn () => $wrapped->loadFromDB( $code );
			$map = $generate();
			$inventory = $map[self::WITNESS][self::INVENTORY] ?? null;
			$payload = serialize( $map );
			$entry = [
				'map_bytes' => strlen( $payload ),
				'map_gzip_bytes' => strlen( gzencode( $payload, 6 ) ),
				'inventory_count' => count( $inventory['titles'] ?? [] ),
				'inventory_bytes' => $inventory === null ? 0 : strlen( serialize( $inventory ) ),
				'map_content_digest' => hash( 'sha256', serialize( $this->mapText( $map ) ) ),
				'phases' => [],
			];
			if ( $inventory !== null ) {
				$this->assertGreaterThanOrEqual( $size, $entry['inventory_count'] );
				foreach ( array_slice( $selected, 0, 24 ) as $key ) {
					$this->assertArrayHasKey( $lang->ucfirst( $key ), $inventory['titles'] );
				}
			}
			$entry['phases']['generate'] = $this->measure( 'generate', 10,
				fn () => $this->mapText( $generate() ) );
			$wrapped->cacheVolatile = [ $code => false ];
			$wrapped->cache->set( $code, $map );
			$read = static fn ( string $key ) => MessageCache::captureRevisionObservations(
				static fn () => $cache->get( $key, true, $lang )
			);
			$entry['observations'] = [];
			foreach ( $selected as $i => $key ) {
				$result = $read( $key );
				$summary = $this->summarizeLookup( $result );
				$summary['group'] = $i < 8 ? 'small' : ( $i < 16 ? 'large' : ( $i < 24 ? 'redirect' : 'absent' ) );
				if ( $summary['group'] === 'redirect' ) {
					$this->assertTrue( $summary['unresolved'] );
				}
				$this->assertSame( $summary['value_digest'], $this->summarizeLookup( $read( $key ) )['value_digest'] );
				$entry['observations'][$key] = $summary;
			}
			$absent = array_slice( $selected, 24 );
			$warmRead = static function () use ( $absent, $cache, $lang ) {
				return MessageCache::captureRevisionObservations( static function () use ( $absent, $cache, $lang ) {
					$values = [];
					foreach ( $absent as $key ) {
						$values[] = $cache->get( $key, true, $lang );
					}
					return $values;
				} )['value'];
			};
			$entry['phases']['warm_absent_batch'] = $this->measure( 'warm_absent_batch', 100, $warmRead );
			// Restart the native process map for every measured batch.
			// The stores/fixture stay warm. Includes first inventory check.
			$coldRead = static function () use ( $wrapped, $code, $map, $warmRead ) {
				$wrapped->cache->set( $code, $map );
				return $warmRead();
			};
			$entry['phases']['fresh_map_absent_batch'] = $this->measure( 'fresh_map_absent_batch', 50, $coldRead );
			$report['sizes'][(string)$size] = $entry;
		}
		$path = getenv( 'WD_MAP_REPORT' );
		$this->assertNotFalse( $path );
		$this->assertNotFalse( file_put_contents( $path, json_encode( $report, JSON_THROW_ON_ERROR ) . "\n", FILE_APPEND ) );
	}
}
