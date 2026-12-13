<?php

use MediaWiki\Config\ServiceOptions;
use MediaWiki\Tests\Language\MockLocalisationCacheTrait;
use Psr\Log\NullLogger;
use MediaWiki\Tests\Unit\DummyServicesTrait;
use Wikimedia\TestingAccessWrapper;

/**
 * @group Language
 * @group Database
 * @covers \LocalisationCache
 * @author Niklas Laxström
 */
class LocalisationCacheTest extends MediaWikiIntegrationTestCase {
	use DummyServicesTrait;
	use MockLocalisationCacheTrait;

	/**
	 * @dataProvider provideOriginalJsonPreloadProducers
	 */
	public function testOriginalJsonPreloadCdbRoundTrip( string $producerClass, string $code ): void {
		$this->clearHook( 'LocalisationCacheRecacheFallback' );
		$this->clearHook( 'LocalisationCacheRecache' );
		$services = $this->getServiceContainer();
		$directory = $this->getNewTempDirectory();
		$make = static function ( string $class, LCStore $store ) use ( $services ): LocalisationCache {
			return new $class(
				new ServiceOptions( LocalisationCache::CONSTRUCTOR_OPTIONS, [
					'forceRecache' => false, 'manualRecache' => true,
				], $services->getMainConfig() ),
				$store, new NullLogger(), [],
				$services->getLanguageNameUtils(), $services->getHookContainer()
			);
		};
		$newStore = static fn () => new LCStoreCDB( [ 'directory' => $directory ] );
		$producer = $make( $producerClass, $newStore() );
		$producer->recache( $code );
		$raw = $producer->getSubitem( $code, 'messages', 'mainpage' );
		$this->assertIsString( $raw );
		$this->assertSame( 'localisation-json-current-generation',
			$producer->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );
		$readerStore = $newStore();
		$preload = $readerStore->get( $code, 'preload' );
		$key = 'wd-json-origin-preload-v1';
		$this->assertArrayHasKey( 'mainpage', $preload[$key] );
		$this->assertSame( hash( 'sha256', $preload['messages']['mainpage'] ), $preload[$key]['mainpage'] );
		$this->assertSame( $preload['messages']['mainpage'], $readerStore->get( $code, 'messages:mainpage' ) );
		$reader = $make( LocalisationCache::class, $readerStore );
		$this->assertSame( $raw, $reader->getSubitem( $code, 'messages', 'mainpage' ) );
		$wrapped = TestingAccessWrapper::newFromObject( $reader );
		$this->assertSame( [], $wrapped->persistedJsonPreloads[$code]['checked'] );
		$this->assertSame( 'localisation-json-persisted-preload',
			$reader->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );
		$this->assertSame( [ 'mainpage' => true ], $wrapped->persistedJsonPreloads[$code]['checked'] );
		$this->assertSame( 'localisation-json-persisted-preload',
			$reader->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );
		$this->assertSame( [ 'mainpage' => true ], $wrapped->persistedJsonPreloads[$code]['checked'] );
		$this->assertNull( $reader->getObservedJsonMessageOrigin( $code, 'mainpage', $raw . 'changed' ) );

		// A checked digest is not a license to reattribute different text
		// or a different source language to the historical preload.
		$data = $wrapped->data;
		$changed = $data;
		$changed[$code]['messages']['mainpage'] = $raw . 'changed';
		$wrapped->data = $changed;
		$this->assertNull( $reader->getObservedJsonMessageOrigin( $code, 'mainpage', $raw . 'changed' ) );
		$wrapped->data = $data;
		$source = $wrapped->sourceLanguage;
		$changedSource = $source;
		$changedSource[$code]['messages']['mainpage'] = 'wd-other-source';
		$wrapped->sourceLanguage = $changedSource;
		$this->assertNull( $reader->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );
		$wrapped->sourceLanguage = $source;

		// Do not qualify bytes already present before the preload is
		// attached, even if they happen to have identical content.
		$existing = $make( LocalisationCache::class, $newStore() );
		$existingWrapped = TestingAccessWrapper::newFromObject( $existing );
		$existingWrapped->data = [ $code => [ 'messages' => [ 'mainpage' => $raw ] ] ];
		$this->assertSame( $raw, $existing->getSubitem( $code, 'messages', 'mainpage' ) );
		$this->assertNull( $existing->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );
		$other = $reader->getSubitem( $code, 'messages', 'go' );
		$this->assertIsString( $other );
		$this->assertArrayNotHasKey( 'go', $preload['messages'] );
		$this->assertNull( $reader->getObservedJsonMessageOrigin( $code, 'go', $other ) );

		// A later recache involving a handler may produce exactly the same
		// text. Its new preload must not inherit the original JSON marker.
		$this->setTemporaryHook( 'LocalisationCacheRecache', static function () {
		} );
		$producer->recache( $code );
		$this->clearHook( 'LocalisationCacheRecache' );
		$this->assertSame( $raw, $producer->getSubitem( $code, 'messages', 'mainpage' ) );
		$this->assertNull( $producer->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );
		$newReaderStore = $newStore();
		$this->assertArrayNotHasKey( $key, $newReaderStore->get( $code, 'preload' ) );
		$newReader = $make( LocalisationCache::class, $newReaderStore );
		$this->assertSame( $raw, $newReader->getSubitem( $code, 'messages', 'mainpage' ) );
		$this->assertNull( $newReader->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );
		// The original reader still holds its own historical value.
		$this->assertSame( 'localisation-json-persisted-preload',
			$reader->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );

		// Exercise legacy and malformed bindings in a real CDB without
		// introducing another lookup to manufacture provenance.
		foreach ( [ null, [ 'mainpage' => str_repeat( '0', 64 ) ] ] as $binding ) {
			$fixture = $preload;
			if ( $binding === null ) {
				unset( $fixture[$key] );
			} else {
				$fixture[$key] = $binding;
			}
			$store = $newStore();
			$store->startWrite( $code );
			$store->set( 'preload', $fixture );
			$store->finishWrite();
			$oldReader = $make( LocalisationCache::class, $newStore() );
			$this->assertSame( $raw, $oldReader->getSubitem( $code, 'messages', 'mainpage' ) );
			$this->assertNull( $oldReader->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );
			if ( $binding !== null ) {
				$oldWrapped = TestingAccessWrapper::newFromObject( $oldReader );
				$this->assertSame( [ 'mainpage' => false ], $oldWrapped->persistedJsonPreloads[$code]['checked'] );
				$this->assertNull( $oldReader->getObservedJsonMessageOrigin( $code, 'mainpage', $raw ) );
			}

		}
	}

	public static function provideOriginalJsonPreloadProducers(): array {
		return [
			'native French' => [ LocalisationCache::class, 'fr' ],
			'bulk English' => [ LocalisationCacheBulkLoad::class, 'en' ],
		];
	}

	public function testPluralRulesFallback() {
		$cache = $this->getMockLocalisationCache();

		$this->assertEquals(
			$cache->getItem( 'ar', 'pluralRules' ),
			$cache->getItem( 'arz', 'pluralRules' ),
			'arz plural rules (undefined) fallback to ar (defined)'
		);

		$this->assertEquals(
			$cache->getItem( 'ar', 'compiledPluralRules' ),
			$cache->getItem( 'arz', 'compiledPluralRules' ),
			'arz compiled plural rules (undefined) fallback to ar (defined)'
		);

		$this->assertNotEquals(
			$cache->getItem( 'ksh', 'pluralRules' ),
			$cache->getItem( 'de', 'pluralRules' ),
			'ksh plural rules (defined) dont fallback to de (defined)'
		);

		$this->assertNotEquals(
			$cache->getItem( 'ksh', 'compiledPluralRules' ),
			$cache->getItem( 'de', 'compiledPluralRules' ),
			'ksh compiled plural rules (defined) dont fallback to de (defined)'
		);
	}

	public function testRecacheFallbacks() {
		$lc = $this->getMockLocalisationCache();
		$lc->recache( 'ba' );
		$messages = $lc->getItem( 'ba', 'messages' );

		// Fallbacks are only used to fill missing data
		$this->assertSame( 'ba', $messages['present-ba'] );
		$this->assertSame( 'ru', $messages['present-ru'] );
		$this->assertSame( 'en', $messages['present-en'] );
	}

	public function testRecacheFallbacksWithHooks() {
		// Use hook to provide updates for messages. This is what the
		// LocalisationUpdate extension does. See T70781.

		$lc = $this->getMockLocalisationCache( [
			'LocalisationCacheRecacheFallback' =>
				static function (
					LocalisationCache $lc,
					$code,
					array &$cache
				) {
					if ( $code === 'ru' ) {
						$cache['messages']['present-ba'] = 'ru-override';
						$cache['messages']['present-ru'] = 'ru-override';
						$cache['messages']['present-en'] = 'ru-override';
					}
				}
		] );
		$lc->recache( 'ba' );
		$messages = $lc->getItem( 'ba', 'messages' );

		// Updates provided by hooks follow the normal fallback order.
		$this->assertSame( 'ba', $messages['present-ba'] );
		$this->assertSame( 'ru-override', $messages['present-ru'] );
		$this->assertSame( 'ru-override', $messages['present-en'] );
	}

	public function testRecacheExtensionMessagesFiles(): void {
		global $IP;

		// first, recache the l10n cache and test it
		$lc = $this->getMockLocalisationCache( [], [
			'ExtensionMessagesFiles' => [
				__METHOD__ => "$IP/tests/phpunit/data/localisationcache/ExtensionMessagesFiles.php",
			]
		] );
		$lc->recache( 'de' );
		$this->assertExtensionMessagesFiles( $lc );

		// then, make another l10n cache sharing the first one’s LCStore and test that (T343375)
		$lc = $this->getMockLocalisationCache( [], [
			'ExtensionMessagesFiles' => [
				__METHOD__ => "$IP/tests/phpunit/data/localisationcache/ExtensionMessagesFiles.php",
			]
		] );
		// no recache this time, but load only the core data first by getting the fallbackSequence
		$lc->getItem( 'de', 'fallbackSequence' );
		$this->assertExtensionMessagesFiles( $lc );
	}

	public function testRecacheTranslationAliasesDirs(): void {
		global $IP;

		$lc = $this->getMockLocalisationCache( [], [
			'TranslationAliasesDirs' => [
				__METHOD__ => "$IP/tests/phpunit/data/localisationcache/translation-alias/"
			]
		] );

		$lc->recache( 'nl' );
		$specialPageAliases = $lc->getItem( 'nl', 'specialPageAliases' );
		$this->assertSame(
			[ "Vertalersmeldingen(TEST)", "NotifyTranslators(TEST)" ],
			$specialPageAliases['NotifyTranslators'],
			'specialPageAliases can be set in TranslationAliasesDirs'
		);
		$this->assertSame(
			[ 'ActieveGebruikers(TEST)', 'ActieveGebruikers', 'ActiveUsers' ],
			$specialPageAliases['Activeusers'],
			'specialPageAliases from extension/core files are merged'
		);

		$lc->recache( 'pt' );
		$specialPageAliases = $lc->getItem( 'pt', 'specialPageAliases' );
		$this->assertSame(
			[ 'Utilizadores_activos(TEST)', 'Utilizadores_activos', 'Usuários_ativos', 'ActiveUsers' ],
			$specialPageAliases['Activeusers'],
			'specialPageAliases from extension/core files and fallback languages are merged'
		);

		$this->expectException( UnexpectedValueException::class );
		$this->expectExceptionMessageMatches( '/invalid key:/i' );
		$lc->recache( 'fr' );
	}

	/**
	 * Assert that the given LocalisationCache, which should be configured with
	 * ExtensionMessagesFiles containing the ExtensionMessagesFiles.php test fixture file,
	 * contains the expected data.
	 */
	private function assertExtensionMessagesFiles( LocalisationCache $lc ): void {
		$specialPageAliases = $lc->getItem( 'de', 'specialPageAliases' );
		$this->assertSame(
			[ 'LokalisierungsPufferTest' ],
			$specialPageAliases['LocalisationCacheTest'],
			'specialPageAliases can be set in ExtensionMessagesFiles'
		);
		$this->assertSame(
			[ 'Aktive_Benutzer*innen', 'Aktive_Benutzer', 'ActiveFolx', 'ActiveUsers' ],
			$specialPageAliases['Activeusers'],
			'specialPageAliases from extension/core files and fallback languages are merged'
		);
		$namespaceNames = $lc->getItem( 'de', 'namespaceNames' );
		$this->assertSame(
			'LokalisierungsPufferTest',
			$namespaceNames[98]
		);
		$this->assertFalse(
			$lc->getItem( 'de', 'rtl' ),
			'rtl cannot be set in ExtensionMessagesFiles'
		);
	}

	public function testLoadCoreDataAvoidsInitLanguage(): void {
		$lc = $this->getMockLocalisationCache();

		$lc->getItem( 'de', 'fallback' );
		$lc->getItem( 'de', 'rtl' );
		$lc->getItem( 'de', 'fallbackSequence' );
		$lc->getItem( 'de', 'originalFallbackSequence' );

		$this->assertArrayNotHasKey( 'de',
			TestingAccessWrapper::newFromObject( $lc )->initialisedLangs );
	}

	public function testShallowFallbackForInvalidCode(): void {
		$lc = $this->getMockLocalisationCache();
		$invalidCode = '!invalid!';

		$this->assertSame( false, $lc->getItem( $invalidCode, 'rtl' ) );
		$this->assertSame( 'windows-1252', $lc->getItem( $invalidCode, 'fallback8bitEncoding' ) );
	}
}
