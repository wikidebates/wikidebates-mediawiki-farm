<?php

use MediaWiki\Context\RequestContext;
use MediaWiki\MainConfigNames;
use MediaWiki\Message\Message;
use MediaWiki\Parser\ParserCache;
use MediaWiki\Parser\ParserOptions;
use MediaWiki\Parser\ParserOutput;
use MediaWiki\Title\Title;
use Psr\Log\NullLogger;
use Wikimedia\ObjectCache\HashBagOStuff;
use Wikimedia\TestingAccessWrapper;

/**
 * TEST ONLY: identical native MediaWiki workloads on the installed and
 * experimental commits. The runner adds identical SQL counters to both.
 *
 * @group Database
 * @coversNothing
 */
class WdRevisionObservationBenchmarkTest extends MediaWikiIntegrationTestCase {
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
			$cpu = self::cpuMicros();
			$start = hrtime( true );
			try {
				for ( $i = 0; $i < $iterations; $i++ ) {
					$value = $operation();
				}
				$wall = hrtime( true ) - $start;
				$cpu = self::cpuMicros() - $cpu;
				$queries = $GLOBALS['wdBenchQueries'];
				$peak = max( 0, memory_get_peak_usage() - $memory );
			} finally {
				unset( $GLOBALS['wdBenchQueries'] );
			}
			$this->assertSame( $digest, hash( 'sha256', serialize( $value ) ), $name );
			$samples[] = [
				'wall_us_per_op' => $wall / 1000 / $iterations,
				'cpu_us_per_op' => $cpu / $iterations,
				'sql_attempts' => $queries,
				'peak_delta_bytes' => $peak,
			];
			unset( $value );
		}
		return [ 'iterations' => $iterations, 'digest' => $digest, 'samples' => $samples ];
	}

	public static function provideLanguages(): array {
		return [ 'fr' => [ 'fr' ], 'en' => [ 'en' ] ];
	}

	/** @dataProvider provideLanguages */
	public function testPairedWorkload( string $code ): void {
		$conf = $this->getConfVar( MainConfigNames::LocalisationCacheConf );
		$conf['class'] = LocalisationCache::class;
		$this->overrideConfigValues( [
			MainConfigNames::LanguageCode => $code,
			MainConfigNames::LocalisationCacheConf => $conf,
			MainConfigNames::UseDatabaseMessages => true,
			MainConfigNames::MaxMsgCacheEntrySize => 128,
			MainConfigNames::EnableSidebarCache => true,
			MainConfigNames::SidebarCacheExpiry => 3600,
		] );
		$this->setUserLang( $code );
		$s = $this->getServiceContainer();
		$language = $s->getLanguageFactory()->getLanguage( $code );
		$cache = $s->getMessageCache();
		$cache->enable();
		$source = $code === 'fr' ? 'Un argument et sa justification.' : 'An argument and its justification.';
		$short = $code === 'fr' ? 'Titre du debat' : 'Debate title';
		$large = str_repeat( $source . ' ', 40 );
		$large = rtrim( $large );
		$this->assertStatusGood( $this->editPage( Title::makeTitle( NS_MEDIAWIKI, 'Wd-bench-short' ), $short ) );
		$this->assertStatusGood( $this->editPage( Title::makeTitle( NS_MEDIAWIKI, 'Wd-bench-large' ), $large ) );
		$this->assertStatusGood( $this->editPage( Title::makeTitle( NS_MEDIAWIKI, 'Sidebar' ),
			"* navigation\n** Main_Page|mainpage\n** Special:RecentChanges|recentchanges" ) );
		$this->assertStatusGood( $this->editPage( Title::makeTitle( NS_TEMPLATE, 'Wd-bench-source' ), $source ) );
		$this->assertStatusGood( $this->editPage( Title::makeTitle( NS_MEDIAWIKI, 'Wd-bench-notice' ),
			'{{Wd-bench-source}}' ) );
		$text = "== " . $short . " ==\n" . str_repeat(
			"{{Wd-bench-source}} {{int:wd-bench-short}} [[Main Page]]\n\n", 12
		);
		$title = Title::makeTitle( NS_MAIN, 'Wd-bench-subject' );
		$this->assertStatusGood( $this->editPage( $title, $text ) );
		$page = $s->getWikiPageFactory()->newFromTitle( $title )->toPageRecord();
		$s->getLocalisationCache()->recache( $code );
		$clock = microtime( true ) + 10;
		$s->getMainWANObjectCache()->setMockTime( $clock );

		// Calibrate the identical SQL counter. Count actual driver-call
		// attempts via Database::attemptQuery, not inferred cache misses.
		$GLOBALS['wdBenchQueries'] = 0;
		try {
			$s->getConnectionProvider()->getReplicaDatabase()->query( 'SELECT 1', __METHOD__ );
			$this->assertGreaterThan( 0, $GLOBALS['wdBenchQueries'], 'SQL counter calibration' );
		} finally {
			unset( $GLOBALS['wdBenchQueries'] );
		}

		$this->assertSame( $short, $cache->get( 'wd-bench-short', true, $language ) );
		$this->assertSame( $large, $cache->get( 'wd-bench-large', true, $language ) );
		$this->assertGreaterThan( 128, strlen( $large ) );
		$results = [];
		$results['message-cache-warm'] = $this->measure( 'message-cache-warm', 1000,
			static fn () => [
				$cache->get( 'wd-bench-short', true, $language ),
				$cache->get( 'wd-bench-large', true, $language ),
				$cache->get( 'go', true, $language ),
				$cache->get( 'mainpage', false, $language ),
			] );
		$results['message-object-new'] = $this->measure( 'message-object-new', 500,
			static fn () => [
				( new Message( 'wd-bench-short' ) )->inLanguage( $language )->plain(),
				( new Message( 'wd-bench-large' ) )->inLanguage( $language )->plain(),
				( new Message( 'go' ) )->inLanguage( $language )->plain(),
				( new Message( [ 'wd-bench-missing', 'mainpage' ] ) )->inLanguage( $language )->plain(),
			] );
		$memo = ( new Message( 'wd-bench-short' ) )->inLanguage( $language );
		$memo->plain();
		$results['message-object-warm'] = $this->measure( 'message-object-warm', 2000,
			static fn () => $memo->plain() );
		$parser = $s->getParserFactory()->create();
		$options = ParserOptions::newFromAnon();
		$options->setUserLang( $language );
		$parse = static fn () => $parser->parse( $text, $title, $options, true, true, $page->getLatest() );
		$original = $parse();
		$this->assertStringContainsString( $source, $original->getRawText() );
		$this->assertStringContainsString( $short, $original->getRawText() );
		$results['parse'] = $this->measure( 'parse', 25, static fn () => $parse()->getRawText() );

		// Real ParserCache implementation with isolated in-memory backend.
		$pc = new ParserCache(
			'wd-bench', new HashBagOStuff(), '19900220000000',
			$s->getHookContainer(), $s->getJsonCodec(), $s->getStatsFactory(),
			new NullLogger(), $s->getTitleFactory(), $s->getWikiPageFactory(), $s->getGlobalIdGenerator()
		);
		$pc->save( $original, $page, $options, wfTimestampNow(), $page->getLatest() );
		$this->assertInstanceOf( ParserOutput::class, $pc->get( $page, $options ) );
		$results['parser-cache-warm'] = $this->measure( 'parser-cache-warm', 200,
			static fn () => $pc->get( $page, $options )->getRawText() );
		$serializedBytes = strlen( $s->getJsonCodec()->serialize( $original ) );

		$context = RequestContext::newExtraneousContext( $title );
		$context->setLanguage( $language );
		$makeSkin = static function () use ( $context ) {
			$skin = new class( 'wd-bench' ) extends Skin {
				public function outputPage() {
				}
			};
			$skin->setContext( $context );
			return $skin;
		};
		$first = $makeSkin();
		$first->buildSidebar();
		$results['sidebar-wan-warm'] = $this->measure( 'sidebar-wan-warm', 100,
			static fn () => $makeSkin()->buildSidebar() );
		$results['sidebar-object-warm'] = $this->measure( 'sidebar-object-warm', 2000,
			static fn () => $first->buildSidebar() );
		$wrapper = TestingAccessWrapper::newFromObject( $first );
		$this->assertStringContainsString( $source, $wrapper->getCachedNotice( 'wd-bench-notice' ) );
		$results['notice-wan-warm'] = $this->measure( 'notice-wan-warm', 100,
			static fn () => $wrapper->getCachedNotice( 'wd-bench-notice' ) );

		// Diagnostics are collected separately from comparable timed paths.
		$diagnostic = null;
		if ( method_exists( MessageCache::class, 'captureRevisionObservations' ) ) {
			$diagnostic = MessageCache::captureRevisionObservations( static function () use ( $parse, $first, $wrapper ) {
				$parse();
				$first->buildSidebar();
				$wrapper->getCachedNotice( 'wd-bench-notice' );
			} )['observations'];
			$identities = array_map( static fn ( array $source ) =>
				[ $source['namespace'], $source['title'] ], $diagnostic['sources'] );
			sort( $identities );
			$diagnostic = [
				'source_count' => count( $diagnostic['sources'] ),
				'source_identities' => $identities,
				'unresolved' => $diagnostic['unresolved'],
				'overflow' => $diagnostic['overflow'],
				'reasons' => $diagnostic['reasons'] ?? [],
			];
		}
		$report = [
			'language' => $code,
			'php' => PHP_VERSION,
			'parser_output_json_bytes' => $serializedBytes,
			'phases' => $results,
			'diagnostics' => $diagnostic,
		];
		$path = getenv( 'WD_BENCH_OUTPUT' );
		$this->assertNotFalse( $path );
		$this->assertNotFalse( file_put_contents( $path, json_encode( $report, JSON_THROW_ON_ERROR ) . "\n", FILE_APPEND ) );
	}
}
