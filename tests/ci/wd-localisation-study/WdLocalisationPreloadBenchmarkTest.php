<?php

use MediaWiki\Config\ServiceOptions;
use MediaWiki\Context\RequestContext;
use MediaWiki\MainConfigNames;
use MediaWiki\Message\Message;
use MediaWiki\Parser\ParserOptions;
use MediaWiki\Title\Title;
use Psr\Log\NullLogger;

/**
 * TEST ONLY: native localisation CDB cross-version and cold-object study.
 * No production access or cache writes outside the disposable CI runner.
 *
 * @group Database
 * @coversNothing
 */
class WdLocalisationPreloadBenchmarkTest extends MediaWikiIntegrationTestCase {
	private const ORIGIN_KEY = 'wd-json-origin-preload-v1';

	private function makeLocalisation( string $class, string $directory ): LocalisationCache {
		$s = $this->getServiceContainer();
		return new $class(
			new ServiceOptions( LocalisationCache::CONSTRUCTOR_OPTIONS, [
				'forceRecache' => false, 'manualRecache' => true,
			], $s->getMainConfig() ),
			new LCStoreCDB( [ 'directory' => $directory ] ),
			new NullLogger(), [], $s->getLanguageNameUtils(), $s->getHookContainer()
		);
	}

	private static function cpuMicros(): int {
		$r = getrusage();
		return ( $r['ru_utime.tv_sec'] + $r['ru_stime.tv_sec'] ) * 1000000
			+ $r['ru_utime.tv_usec'] + $r['ru_stime.tv_usec'];
	}

	private function measure( int $iterations, callable $operation ): array {
		$warm = $operation();
		$samples = [];
		$digest = hash( 'sha256', serialize( $warm ) );
		for ( $sample = 0; $sample < 5; $sample++ ) {
			gc_collect_cycles();
			memory_reset_peak_usage();
			$memory = memory_get_usage();
			$GLOBALS['wdL10nReads'] = 0;
			$cpu = self::cpuMicros();
			$start = hrtime( true );
			try {
				for ( $i = 0; $i < $iterations; $i++ ) {
					$value = $operation();
				}
				$wall = hrtime( true ) - $start;
				$cpu = self::cpuMicros() - $cpu;
				$reads = $GLOBALS['wdL10nReads'];
				$peak = max( 0, memory_get_peak_usage() - $memory );
			} finally {
				unset( $GLOBALS['wdL10nReads'] );
			}
			$this->assertSame( $digest, hash( 'sha256', serialize( $value ) ) );
			$samples[] = [
				'wall_us_per_op' => $wall / 1000 / $iterations,
				'cpu_us_per_op' => $cpu / $iterations,
				'cdb_reads' => $reads,
				'peak_delta_bytes' => $peak,
			];
			unset( $value );
		}
		return [ 'iterations' => $iterations, 'samples' => $samples, 'digest' => $digest ];
	}

	private static function messageDigest( LocalisationCache $lc, string $code ): array {
		$keys = $lc->getSubitemList( $code, 'messages' );
		sort( $keys, SORT_STRING );
		$hash = hash_init( 'sha256' );
		foreach ( $keys as $key ) {
			hash_update( $hash, serialize( [ $key, $lc->getSubitemWithSource( $code, 'messages', $key ) ] ) );
		}
		return [ 'count' => count( $keys ), 'digest' => hash_final( $hash ) ];
	}

	public static function provideLanguages(): array {
		return [ 'fr' => [ 'fr' ], 'en' => [ 'en' ] ];
	}

	/** @dataProvider provideLanguages */
	public function testLocalisationStudy( string $code ): void {
		$this->clearHook( 'LocalisationCacheRecacheFallback' );
		$this->clearHook( 'LocalisationCacheRecache' );
		$this->overrideConfigValues( [
			MainConfigNames::LanguageCode => $code,
			MainConfigNames::UseDatabaseMessages => true,
			MainConfigNames::EnableSidebarCache => false,
		] );
		$dir = getenv( 'WD_L10N_DIRECTORY' );
		$stage = getenv( 'WD_L10N_STAGE' );
		$reportPath = getenv( 'WD_L10N_REPORT' );
		$variant = getenv( 'WD_L10N_VARIANT' );
		$producer = getenv( 'WD_L10N_PRODUCER' );
		$this->assertNotFalse( $dir );
		$this->assertTrue( is_dir( $dir ) );
		$this->assertContains( $stage, [ 'produce', 'read' ] );
		$this->assertContains( $variant, [ 'baseline', 'experiment' ] );
		$this->assertContains( $producer, [ 'baseline', 'experiment' ] );
		$this->assertNotFalse( $reportPath );
		$report = [ 'language' => $code, 'variant' => $variant, 'producer' => $producer,
			'stage' => $stage, 'php' => PHP_VERSION ];

		if ( $stage === 'produce' ) {
			$this->assertSame( $variant, $producer );
			$report['recache'] = $this->measure( 1, function () use ( $dir, $code ) {
				$lc = $this->makeLocalisation( LocalisationCacheBulkLoad::class, $dir );
				$lc->recache( $code );
				return [
					$lc->getSubitem( $code, 'messages', 'mainpage' ),
					$lc->getSubitem( $code, 'messages', 'go' ),
				];
			} );
			$store = new LCStoreCDB( [ 'directory' => $dir ] );
			$preload = $store->get( $code, 'preload' );
			$this->assertIsArray( $preload );
			$this->assertIsArray( $preload['messages'] );
			$report['cdb_bytes'] = filesize( "$dir/l10n_cache-$code.cdb" );
			$report['preload_bytes'] = strlen( serialize( $preload ) );
			$report['preloaded_keys'] = count( $preload['messages'] );
			$report['bound_keys'] = count( $preload[self::ORIGIN_KEY] ?? [] );
			$report['origin_map_bytes'] = isset( $preload[self::ORIGIN_KEY] )
				? strlen( serialize( $preload[self::ORIGIN_KEY] ) ) : 0;
			$this->assertGreaterThan( 0, $report['bound_keys'] );
			$report['origin_digest'] = hash( 'sha256', serialize( $preload[self::ORIGIN_KEY] ) );
		} else {
			$make = fn () => $this->makeLocalisation( LocalisationCache::class, $dir );
			$GLOBALS['wdL10nReads'] = 0;
			try {
				( new LCStoreCDB( [ 'directory' => $dir ] ) )->get( $code, 'preload' );
				$this->assertSame( 1, $GLOBALS['wdL10nReads'], 'CDB counter calibration' );
			} finally {
				unset( $GLOBALS['wdL10nReads'] );
			}
			// Fresh reader/LocalisationCache per operation, with OS page
			// cache warmed. The second test also loads a separate subitem.
			$report['cold_preload'] = $this->measure( 150, static fn () =>
				$make()->getSubitemWithSource( $code, 'messages', 'mainpage' )
			);
			$report['cold_preload_plus_subitem'] = $this->measure( 150, static function () use ( $make, $code ) {
				$lc = $make();
				return [
					$lc->getSubitemWithSource( $code, 'messages', 'mainpage' ),
					$lc->getSubitemWithSource( $code, 'messages', 'go' ),
				];
			} );
			// Measure the cost that is deferred by the lazy implementation,
			// not merely raw text loading without requesting any provenance.
			$report['cold_selected_origins'] = $this->measure( 150, static function () use ( $make, $code ) {
				$lc = $make();
				$result = [];
				foreach ( [ 'mainpage', 'edit', 'help', 'recentchanges', 'sidebar',
					'search', 'randompage', 'toolbox', 'go', 'mainpage' ] as $key ) {
					$raw = $lc->getSubitem( $code, 'messages', $key );
					$result[] = [ $raw, $lc->getObservedJsonMessageOrigin( $code, $key, $raw ) ];
				}
				return $result;
			} );
			$report['all_messages'] = self::messageDigest( $make(), $code );
			$this->assertGreaterThan( 1000, $report['all_messages']['count'] );

			// Use a fresh CDB-backed service for a small native page
			// workload. Only the exact software fallback actually selected
			// is counted by the temporary laboratory instrumentation.
			$reader = $make();
			$this->setService( 'LocalisationCache', $reader );
			$s = $this->getServiceContainer();
			$this->assertSame( $reader, $s->getLocalisationCache() );
			$this->setUserLang( $code );
			$lang = $s->getLanguageFactory()->getLanguage( $code );
			$title = Title::makeTitle( NS_MAIN, 'Wd-localisation-study' );
			$context = RequestContext::newExtraneousContext( $title );
			$context->setLanguage( $lang );
			$skin = new class( 'wd-l10n-study' ) extends Skin {
				public function outputPage() {
				}
			};
			$skin->setContext( $context );
			$observed = method_exists( MessageCache::class, 'captureRevisionObservations' );
			$GLOBALS['wdL10nSelected'] = [];
			try {
				$run = static function () use ( $s, $lang, $title, $skin ) {
					$mainpage = ( new Message( 'mainpage' ) )->inLanguage( $lang )->useDatabase( false )->plain();
					$go = ( new Message( 'go' ) )->inLanguage( $lang )->useDatabase( false )->plain();
					$options = ParserOptions::newFromAnon();
					$options->setUserLang( $lang );
					$output = $s->getParserFactory()->create()->parse(
						"== Interface ==\n{{int:mainpage}} / {{int:go}}\n[[Main Page]]",
						$title, $options
					);
					return [
						'values' => [ $mainpage, $go, $output->getRawText(), $skin->buildSidebar() ],
						'parser' => $output,
					];
				};
				$result = $observed ? MessageCache::captureRevisionObservations( $run ) : [ 'value' => $run() ];
				$selected = $GLOBALS['wdL10nSelected'];
			} finally {
				unset( $GLOBALS['wdL10nSelected'] );
			}
			$report['render_digest'] = hash( 'sha256', serialize( $result['value']['values'] ) );
			$this->assertNotEmpty( $result['value']['values'][0] );
			$this->assertNotEmpty( $result['value']['values'][1] );
			$this->assertNotEmpty( $result['value']['values'][3] );
			$report['selected'] = $selected;
			$report['origin_reasons'] = $result['observations']['reasons'] ?? [];
			$report['parser_reasons'] = [];
			if ( $observed ) {
				$expected = 'localisation-json-persisted-preload';
				$this->assertSame( $expected,
					$reader->getObservedJsonMessageOrigin( $code, 'mainpage', $result['value']['values'][0] )
					?? 'localisation-origin-unproved' );
				$this->assertContains( $expected, $report['origin_reasons'] );
				$parserSet = $result['value']['parser']->getExtensionData( MessageCache::PARSER_OBSERVATION_DATA );
				$this->assertIsArray( $parserSet );
				$report['parser_reasons'] = $parserSet['reasons'] ?? [];
				$this->assertContains( $expected, $report['parser_reasons'] );
				$this->assertTrue( $parserSet['unresolved'] );
				$this->assertNotEmpty( $selected );
			}
		}

		$this->assertNotFalse( file_put_contents( $reportPath,
			json_encode( $report, JSON_THROW_ON_ERROR ) . "\n", FILE_APPEND ) );
	}
}
