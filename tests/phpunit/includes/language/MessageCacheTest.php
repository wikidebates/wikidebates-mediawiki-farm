<?php

use MediaWiki\CommentStore\CommentStoreComment;
use MediaWiki\Content\ContentHandler;
use MediaWiki\Deferred\DeferredUpdates;
use MediaWiki\MainConfigNames;
use MediaWiki\Revision\RevisionRecord;
use MediaWiki\Revision\SlotRecord;
use MediaWiki\Title\Title;
use Wikimedia\ObjectCache\HashBagOStuff;
use Wikimedia\ObjectCache\WANObjectCache;
use Wikimedia\TestingAccessWrapper;

/**
 * @group Language
 * @group Database
 * @covers \MessageCache
 */
class MessageCacheTest extends MediaWikiLangTestCase {

	protected function setUp(): void {
		parent::setUp();
		$this->configureLanguages();
		$this->getServiceContainer()->getMessageCache()->enable();
	}

	/**
	 * Helper function -- setup site language for testing
	 */
	protected function configureLanguages() {
		// for the test, we need the content language to be anything but English,
		// let's choose e.g. German (de)
		$this->setUserLang( 'de' );
		$this->setContentLang( 'de' );
	}

	public function addDBDataOnce() {
		$this->configureLanguages();

		// Set up messages and fallbacks ab -> ru -> de
		$this->makePage( 'FallbackLanguageTest-Full', 'ab' );
		$this->makePage( 'FallbackLanguageTest-Full', 'ru' );
		$this->makePage( 'FallbackLanguageTest-Full', 'de' );

		// Fallbacks where ab does not exist
		$this->makePage( 'FallbackLanguageTest-Partial', 'ru' );
		$this->makePage( 'FallbackLanguageTest-Partial', 'de' );

		// Fallback to the content language
		$this->makePage( 'FallbackLanguageTest-ContLang', 'de' );

		// Full key tests -- always want russian
		$this->makePage( 'MessageCacheTest-FullKeyTest', 'ab' );
		$this->makePage( 'MessageCacheTest-FullKeyTest', 'ru' );

		// In content language -- get base if no derivative
		$this->makePage( 'FallbackLanguageTest-NoDervContLang', 'de', 'de/none' );
	}

	/**
	 * Helper function for addDBData -- adds a simple page to the database
	 *
	 * @param string $title Title of page to be created
	 * @param string $lang Language and content of the created page
	 * @param string|null $content Content of the created page, or null for a generic string
	 *
	 * @return RevisionRecord
	 */
	private function makePage( $title, $lang, $content = null ) {
		$content ??= $lang;
		if ( $lang !== $this->getServiceContainer()->getContentLanguage()->getCode() ) {
			$title = "$title/$lang";
		}

		$title = Title::makeTitle( NS_MEDIAWIKI, $title );
		$wikiPage = $this->getServiceContainer()->getWikiPageFactory()->newFromTitle( $title );
		$content = ContentHandler::makeContent( $content, $title );
		$summary = CommentStoreComment::newUnsavedComment( "$lang translation test case" );

		$newRevision = $wikiPage->newPageUpdater( $this->getTestSysop()->getUser() )
			->setContent( SlotRecord::MAIN, $content )
			->saveRevision( $summary );

		$this->assertNotNull( $newRevision, 'Create page ' . $title->getPrefixedDBkey() );
		return $newRevision;
	}

	/**
	 * Test message fallbacks, T3495
	 *
	 * @dataProvider provideMessagesForFallback
	 */
	public function testMessageFallbacks( $message, $langCode, $expectedContent ) {
		$lang = $this->getServiceContainer()->getLanguageFactory()->getLanguage( $langCode );
		$result = $this->getServiceContainer()->getMessageCache()->get( $message, true, $lang );
		$this->assertEquals( $expectedContent, $result, "Message fallback failed." );
	}

	public static function provideMessagesForFallback() {
		return [
			[ 'FallbackLanguageTest-Full', 'ab', 'ab' ],
			[ 'FallbackLanguageTest-Partial', 'ab', 'ru' ],
			[ 'FallbackLanguageTest-ContLang', 'ab', 'de' ],
			[ 'FallbackLanguageTest-None', 'ab', false ],

			// T48579
			[ 'FallbackLanguageTest-NoDervContLang', 'de', 'de/none' ],
			// UI language different from content language should only use de/none as last option
			[ 'FallbackLanguageTest-NoDervContLang', 'fit', 'de/none' ],
		];
	}

	public function testReplaceMsg() {
		$messageCache = $this->getServiceContainer()->getMessageCache();
		$message = 'go';
		$uckey = $this->getServiceContainer()->getContentLanguage()->ucfirst( $message );
		$oldText = $messageCache->get( $message ); // "Ausführen"

		$dbw = $this->getDb();
		$dbw->startAtomic( __METHOD__ ); // simulate request and block deferred updates
		$messageCache->replace( $uckey, 'Allez!' );
		$this->assertEquals( 'Allez!',
			$messageCache->getMsgFromNamespace( $uckey, 'de' ),
			'Updates are reflected in-process immediately' );
		$this->assertEquals( 'Allez!',
			$messageCache->get( $message ),
			'Updates are reflected in-process immediately' );
		$this->makePage( 'Go', 'de', 'Race!' );
		$dbw->endAtomic( __METHOD__ );

		$this->assertSame( 0,
			DeferredUpdates::pendingUpdatesCount(),
			'Post-commit deferred update triggers a run of all updates' );

		$this->assertEquals( 'Race!', $messageCache->get( $message ), 'Correct final contents' );

		$this->makePage( 'Go', 'de', $oldText );
		$messageCache->replace( $uckey, $oldText ); // deferred update runs immediately
		$this->assertEquals( $oldText, $messageCache->get( $message ), 'Content restored' );
	}

	public function testReplaceCache() {
		$this->overrideConfigValues( [
			MainConfigNames::MainCacheType => CACHE_HASH,
		] );

		$messageCache = $this->getServiceContainer()->getMessageCache();
		$messageCache->enable();

		// Populate one key
		$this->makePage( 'Key1', 'de', 'Value1' );
		$this->assertSame( 0,
			DeferredUpdates::pendingUpdatesCount(),
			'Post-commit deferred update triggers a run of all updates' );
		$this->assertEquals( 'Value1', $messageCache->get( 'Key1' ), 'Key1 was successfully edited' );

		// Screw up the database so MessageCache::loadFromDB() will
		// produce the wrong result for reloading Key1
		$this->getDb()->newDeleteQueryBuilder()
			->deleteFrom( 'page' )
			->where( [ 'page_namespace' => NS_MEDIAWIKI, 'page_title' => 'Key1' ] )
			->caller( __METHOD__ )
			->execute();

		// Populate the second key
		$this->makePage( 'Key2', 'de', 'Value2' );
		$this->assertSame( 0,
			DeferredUpdates::pendingUpdatesCount(),
			'Post-commit deferred update triggers a run of all updates' );
		$this->assertEquals( 'Value2', $messageCache->get( 'Key2' ), 'Key2 was successfully edited' );

		// Now test that the second edit didn't reload Key1
		$this->assertEquals( 'Value1', $messageCache->get( 'Key1' ),
			'Key1 wasn\'t reloaded by edit of Key2' );
	}

	/**
	 * @dataProvider provideNormalizeKey
	 */
	public function testNormalizeKey( $key, $expected ) {
		$actual = MessageCache::normalizeKey( $key );
		$this->assertEquals( $expected, $actual );
	}

	public static function provideNormalizeKey() {
		return [
			[ 'Foo', 'foo' ],
			[ 'foo', 'foo' ],
			[ 'fOo', 'fOo' ],
			[ 'FOO', 'fOO' ],
			[ 'Foo bar', 'foo_bar' ],
			[ 'Ćab', 'ćab' ],
			[ 'Ćab_e 3', 'ćab_e_3' ],
			[ 'ĆAB', 'ćAB' ],
			[ 'ćab', 'ćab' ],
			[ 'ćaB', 'ćaB' ],
		];
	}

	public function testNoDBAccessContentLanguage() {
		$languageCode = $this->getServiceContainer()->getMainConfig()->get( MainConfigNames::LanguageCode );

		$dbr = $this->getDb();

		$messageCache = $this->getServiceContainer()->getMessageCache();
		$messageCache->getMsgFromNamespace( 'allpages', $languageCode );

		$this->assertSame( 0, $dbr->trxLevel() );
		$dbr->setFlag( DBO_TRX, $dbr::REMEMBER_PRIOR ); // make queries trigger TRX

		$messageCache->getMsgFromNamespace( 'go', $languageCode );

		$dbr->restoreFlags();

		$this->assertSame( 0, $dbr->trxLevel(), "No DB read queries (content language)" );
	}

	public function testNoDBAccessNonContentLanguage() {
		$dbr = $this->getDb();

		$messageCache = $this->getServiceContainer()->getMessageCache();
		$messageCache->getMsgFromNamespace( 'allpages/nl', 'nl' );

		$this->assertSame( 0, $dbr->trxLevel() );
		$dbr->setFlag( DBO_TRX, $dbr::REMEMBER_PRIOR ); // make queries trigger TRX

		$messageCache->getMsgFromNamespace( 'go/nl', 'nl' );

		$dbr->restoreFlags();

		$this->assertSame( 0, $dbr->trxLevel(), "No DB read queries (non-content language)" );
	}

	/**
	 * Regression test for T218918
	 */
	public function testLoadFromDB_fetchLatestRevision() {
		// Create three revisions of the same message page.
		// Must be an existing message key.
		$key = 'Log';
		$this->makePage( $key, 'de', 'Test eins' );
		$this->makePage( $key, 'de', 'Test zwei' );
		$r3 = $this->makePage( $key, 'de', 'Test drei' );

		// Create an out-of-sequence revision by importing a
		// revision with an old timestamp. Hacky.
		$importRevision = new WikiRevision();
		$title = Title::newFromLinkTarget( $r3->getPageAsLinkTarget() );
		$importRevision->setTitle( $title );
		$importRevision->setComment( 'Imported edit' );
		$importRevision->setTimestamp( '19991122001122' );
		$content = ContentHandler::makeContent( 'IMPORTED OLD TEST', $title );
		$importRevision->setContent( SlotRecord::MAIN, $content );
		$importRevision->setUsername( 'ext>Alan Smithee' );

		$importer = $this->getServiceContainer()->getWikiRevisionOldRevisionImporterNoUpdates();
		$importer->import( $importRevision );

		// Now, load the message from the wiki page
		$messageCache = $this->getServiceContainer()->getMessageCache();
		$messageCache->enable();
		$messageCache = TestingAccessWrapper::newFromObject( $messageCache );

		$cache = $messageCache->loadFromDB( 'de' );

		$this->assertArrayHasKey( $key, $cache );

		// Text in the cache has an extra space in front!
		$this->assertSame( ' ' . 'Test drei', $cache[$key] );
	}

	/**
	 * A stale small-message string retains its original revision identity.
	 * An immediate text-only replacement cannot borrow that identity.
	 */
	public function testSmallMessageRevisionWitness() {
		$original = $this->makePage( 'Log', 'de', 'Original witness text' );
		$messageCache = $this->getServiceContainer()->getMessageCache();
		$wrapped = TestingAccessWrapper::newFromObject( $messageCache );
		$snapshot = $wrapped->loadFromDB( 'de' );
		$expected = [
			'pageid' => $original->getPageId(),
			'revision' => $original->getId(),
			'namespace' => NS_MEDIAWIKI,
			'title' => 'Log',
		];
		$wrapped->cache->set( 'de', $snapshot );
		$this->assertSame( [
			'message' => 'Original witness text', 'source' => $expected,
		], $messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );
		$this->assertSame( 'Original witness text', $messageCache->getMsgFromNamespace( 'Log', 'de' ) );
		$this->assertContains( 'log', $messageCache->getAllMessageKeys( 'de' ) );
		$this->assertNotContains( "\0wd-message-revision-witness-v1", $messageCache->getAllMessageKeys( 'de' ) );

		$new = $this->makePage( 'Log', 'de', 'Updated witness text' );
		$expectedNew = $expected;
		$expectedNew['revision'] = $new->getId();
		$this->assertSame( [
			'message' => 'Updated witness text', 'source' => $expectedNew,
		], $messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );

		$wrapped->cache->set( 'de', $snapshot );
		$this->assertSame( [
			'message' => 'Original witness text', 'source' => $expected,
		], $messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );

		$legacy = $snapshot;
		unset( $legacy["\0wd-message-revision-witness-v1"] );
		$legacy['VERSION'] = 2;
		$wrapped->cache->set( 'de', $legacy );
		$this->assertSame( [
			'message' => 'Original witness text', 'source' => null,
		], $messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );

		$mismatch = $snapshot;
		$mismatch['Log'] = ' Different cached bytes';
		$wrapped->cache->set( 'de', $mismatch );
		$this->assertSame( [
			'message' => 'Different cached bytes', 'source' => null,
		], $messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );

		$wrapped->cache->set( 'de', $snapshot );
		$dbw = $this->getDb();
		$dbw->startAtomic( __METHOD__ );
		try {
			$messageCache->replace( 'Log', 'Original witness text' );
			$this->assertSame( [
				'message' => 'Original witness text', 'source' => null,
			], $messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );
		} finally {
			$dbw->endAtomic( __METHOD__ );
		}
	}

	/**
	 * Exercise the real two-tier individual-message cache, including old
	 * bytes surviving a later edit. No current revision can replace the
	 * original identity on either warm path.
	 */
	public function testBigMessageRevisionWitness() {
		$this->overrideConfigValues( [ MainConfigNames::MaxMsgCacheEntrySize => 32 ] );
		$messageCache = $this->getServiceContainer()->getMessageCache();
		$messageCache->enable();
		$wrapped = TestingAccessWrapper::newFromObject( $messageCache );
		// Isolated in-memory implementations of the actual native stores.
		$wrapped->srvCache = new HashBagOStuff();
		$wrapped->wanCache = new WANObjectCache( [ 'cache' => new HashBagOStuff() ] );

		$oldText = rtrim( str_repeat( 'Old large message. ', 12 ) );
		$newText = rtrim( str_repeat( 'New large message. ', 12 ) );
		$original = $this->makePage( 'Log', 'de', $oldText );
		$old = $wrapped->loadFromDB( 'de' );
		$this->assertSame( '!TOO BIG', $old['Log'] );
		// An unused hash forces the actual DB callback, not the value
		// prepopulated by refreshAndReplaceInternal on save.
		$old['HASH'] = md5( 'large-message-cold-witness' );
		$wrapped->cache->set( 'de', $old );
		$wrapped->cacheVolatile = [ 'de' => false ];
		$expected = [
			'pageid' => $original->getPageId(),
			'revision' => $original->getId(),
			'namespace' => NS_MEDIAWIKI,
			'title' => 'Log',
		];
		// Ordinary first lookup must carry the original witness forward.
		$this->assertSame( $oldText, $messageCache->getMsgFromNamespace( 'Log', 'de' ) );
		$this->assertSame( [ 'message' => $oldText, 'source' => $expected ],
			$messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );
		$serverKey = $wrapped->bigMessageServerCacheKey( $old['HASH'], 'Log' );
		$wanKey = $wrapped->bigMessageCacheKey( $old['HASH'], 'Log' );
		$payload = [
			'entry' => ' ' . $oldText,
			'witness' => [ $original->getPageId(), $original->getId(), hash( 'sha256', ' ' . $oldText ) ],
		];
		$this->assertSame( $payload, $wrapped->srvCache->get( $serverKey ) );
		$this->assertSame( $payload, $wrapped->wanCache->get( $wanKey ) );

		$new = $this->makePage( 'Log', 'de', $newText );
		$expectedNew = $expected;
		$expectedNew['revision'] = $new->getId();
		$this->assertSame( [ 'message' => $newText, 'source' => $expectedNew ],
			$messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );

		// With the DB now containing different text, the old server-cache
		// hit must retain the old identity. Remove only the process value.
		$wrapped->cache->set( 'de', $old );
		$wrapped->cacheVolatile = [ 'de' => false ];
		$this->assertSame( [ 'message' => $oldText, 'source' => $expected ],
			$messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );
		// Then force a WAN hit, with no server/process copy.
		$wrapped->srvCache->delete( $serverKey );
		$wrapped->cache->set( 'de', $old );
		$this->assertSame( [ 'message' => $oldText, 'source' => $expected ],
			$messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );
		$this->assertSame( $payload, $wrapped->srvCache->get( $serverKey ) );

		// Legacy strings and mismatched metadata are text-only, never
		// retroactively witnessed from current DB content.
		$wrapped->srvCache->set( $serverKey, ' ' . $oldText );
		$wrapped->cache->set( 'de', $old );
		$this->assertSame( [ 'message' => $oldText, 'source' => null ],
			$messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );
		$wrapped->srvCache->set( $serverKey, array_replace( $payload, [ 'entry' => ' Mismatched text' ] ) );
		$wrapped->cache->set( 'de', $old );
		$this->assertSame( [ 'message' => 'Mismatched text', 'source' => null ],
			$messageCache->getMsgFromNamespaceWithRevisionWitness( 'Log', 'de' ) );
	}

	/**
	 * The requested language is not necessarily the actual wiki source.
	 */
	public function testOriginalNegativeMessageLookupDiagnostics() {
		$services = $this->getServiceContainer();
		$cache = $services->getMessageCache();
		$wrapped = TestingAccessWrapper::newFromObject( $cache );
		$wrapped->srvCache = new HashBagOStuff();
		$wrapped->wanCache = new WANObjectCache( [ 'cache' => new HashBagOStuff() ] );
		$this->clearHook( 'MessagesPreLoad' );
		$title = 'Wd-negative-witness';
		$lookup = $services->getRevisionLookup();
		$this->assertSame( \MediaWiki\Revision\RevisionStore::class, get_class( $lookup ) );
		$result = $lookup->getKnownCurrentRevisionWithLookupStatus( Title::makeTitle( NS_MEDIAWIKI, $title ) );
		$this->assertSame( [ 'revision' => false, 'status' => 'no-page-id' ], $result );
		$snapshot = $wrapped->loadFromDB( 'de' );
		$snapshot['HASH'] = md5( 'negative-witness-original' );
		$wrapped->cache->set( 'de', $snapshot );
		$wrapped->cacheVolatile = [ 'de' => false ];
		$serverKey = $wrapped->bigMessageServerCacheKey( $snapshot['HASH'], $title );
		$wanKey = $wrapped->bigMessageCacheKey( $snapshot['HASH'], $title );
		$observe = static fn () => MessageCache::captureRevisionObservations(
			static fn () => $cache->getMsgFromNamespace( $title, 'de' )
		);
		$cold = $observe();
		$this->assertFalse( $cold['value'] );
		$this->assertTrue( $cold['observations']['unresolved'] );
		$this->assertContains( 'message-lookup-no-page-id', $cold['observations']['reasons'] );
		$this->assertSame( $cold, $observe(), 'process hit retains original reason' );
		$payload = [ 'entry' => '!NONEXISTENT', 'negative' => 'message-lookup-no-page-id' ];
		$this->assertSame( $payload, $wrapped->srvCache->get( $serverKey ) );
		$this->assertSame( $payload, $wrapped->wanCache->get( $wanKey ) );

		// Historical negative values remain negative after the page is
		// created; the historical reason does not assert current absence.
		$created = $this->makePage( $title, 'de', 'New actual override' );
		$this->assertSame( 'New actual override', $cache->getMsgFromNamespace( $title, 'de' ) );
		$actual = $lookup->getKnownCurrentRevisionWithLookupStatus( Title::makeTitle( NS_MEDIAWIKI, $title ) );
		$this->assertSame( 'revision-row', $actual['status'] );
		$this->assertSame( $created->getId(), $actual['revision']->getId() );
		$wrapped->cache->set( 'de', $snapshot );
		$this->assertSame( $cold, $observe(), 'original server-cache hit' );
		$wrapped->srvCache->delete( $serverKey );
		$wrapped->cache->set( 'de', $snapshot );
		$this->assertSame( $cold, $observe(), 'original WAN-cache hit' );

		// Legacy negatives and malformed metadata must not acquire a
		// new positive classification from the page's present state.
		foreach ( [ '!NONEXISTENT', [ 'entry' => '!NONEXISTENT', 'negative' => 'invalid' ] ] as $legacy ) {
			$wrapped->srvCache->set( $serverKey, $legacy );
			$wrapped->cache->set( 'de', $snapshot );
			$unknown = $observe();
			$this->assertFalse( $unknown['value'] );
			$this->assertTrue( $unknown['observations']['unresolved'] );
			$this->assertArrayNotHasKey( 'reasons', $unknown['observations'] );
			$this->assertSame( $unknown, $observe() );
		}

		// A cache miss for a known software key is not a native
		// individual page lookup and must remain unproved.
		// Earlier native tests create an actual MediaWiki:Go override.
		// Use a known software key with no local override in this fixture.
		$softwareKey = 'Allpages';
		$this->assertTrue( $wrapped->isMainCacheable( $softwareKey, 'de' ) );
		$this->assertArrayNotHasKey( $softwareKey, $snapshot );
		$this->assertSame(
			[ 'revision' => false, 'status' => 'no-page-id' ],
			$lookup->getKnownCurrentRevisionWithLookupStatus( Title::makeTitle( NS_MEDIAWIKI, $softwareKey ) )
		);
		unset( $snapshot["\0wd-message-revision-witness-v1"]["\0wd-main-map-inventory-v1"] );
		$wrapped->cache->set( 'de', $snapshot );
		$software = MessageCache::captureRevisionObservations(
			static fn () => $cache->getMsgFromNamespace( $softwareKey, 'de' )
		);
		$this->assertFalse( $software['value'] );
		$this->assertContains( 'message-main-map-miss-unproved', $software['observations']['reasons'] );
		$this->assertTrue( $software['observations']['unresolved'] );
	}

	public function testNegativeMessageHookReasonSurvivesProcessHit() {
		$cache = $this->getServiceContainer()->getMessageCache();
		$wrapped = TestingAccessWrapper::newFromObject( $cache );
		$wrapped->srvCache = new HashBagOStuff();
		$wrapped->wanCache = new WANObjectCache( [ 'cache' => new HashBagOStuff() ] );
		$calls = 0;
		$this->setTemporaryHook( 'MessagesPreLoad', static function () use ( &$calls ) {
			$calls++;
		} );
		$wrapped->cache->set( 'de', $wrapped->loadFromDB( 'de' ) );
		$observe = static fn () => MessageCache::captureRevisionObservations(
			static fn () => $cache->getMsgFromNamespace( 'Wd-negative-hook', 'de' )
		);
		$cold = $observe();
		$this->assertFalse( $cold['value'] );
		$this->assertContains( 'message-preload-hook', $cold['observations']['reasons'] );
		$this->assertTrue( $cold['observations']['unresolved'] );
		$this->assertSame( 1, $calls );
		$this->clearHook( 'MessagesPreLoad' );
		$this->assertSame( $cold, $observe() );
		$this->assertSame( 1, $calls );
	}

	public function testResolvedMessageRevisionWitness() {
		$ru = $this->makePage( 'Wd-witness-fallback', 'ru', 'Russian witness&#32;' );
		$de = $this->makePage( 'Wd-witness-fallback', 'de', 'German witness' );
		$cache = $this->getServiceContainer()->getMessageCache();
		$expectedRu = [
			'pageid' => $ru->getPageId(),
			'revision' => $ru->getId(),
			'namespace' => NS_MEDIAWIKI,
			'title' => 'Wd-witness-fallback/ru',
		];
		$expectedDe = [
			'pageid' => $de->getPageId(),
			'revision' => $de->getId(),
			'namespace' => NS_MEDIAWIKI,
			'title' => 'Wd-witness-fallback',
		];
		$languages = $this->getServiceContainer()->getLanguageFactory();
		$ab = $languages->getLanguage( 'ab' );
		$deLang = $languages->getLanguage( 'de' );
		$en = $languages->getLanguage( 'en' );
		$used = '';
		$this->assertSame( [ 'message' => 'Russian witness ', 'source' => $expectedRu ],
			$cache->getWithRevisionWitness( 'wd-witness-fallback', true, $ab, $used ) );
		$this->assertSame( 'wd-witness-fallback', $used );
		$this->assertSame( 'Russian witness ', $cache->get( 'wd-witness-fallback', true, $ab ) );
		$this->assertSame( [ 'message' => 'German witness', 'source' => $expectedDe ],
			$cache->getWithRevisionWitness( 'wd-witness-fallback', true, $deLang ) );

		$missing = $cache->getWithRevisionWitness( 'wd-witness-not-existing', true, $ab );
		$this->assertSame( [ 'message' => false, 'source' => null ], $missing );
		$software = $cache->getWithRevisionWitness( 'go', false, $en );
		$this->assertSame( $cache->get( 'go', false, $en ), $software['message'] );
		$this->assertIsString( $software['message'] );
		$this->assertNull( $software['source'] );

		// A dynamic override can itself read more sources than its target.
		$wrapped = TestingAccessWrapper::newFromObject( $cache );
		$wrapped->messageKeyOverrides = [
			'wd-witness-alias' => 'wd-witness-fallback',
			'wd-witness-callable' => static fn () => 'wd-witness-fallback',
		];
		$this->assertSame( [ 'message' => 'Russian witness ', 'source' => $expectedRu ],
			$cache->getWithRevisionWitness( 'wd-witness-alias', true, $ab, $used ) );
		$this->assertSame( 'wd-witness-fallback', $used );
		$this->assertSame( [ 'message' => 'Russian witness ', 'source' => null ],
			$cache->getWithRevisionWitness( 'wd-witness-callable', true, $ab ) );
	}

	public function testMemoizedMessageRevisionWitness() {
		$ru = $this->makePage( 'Wd-witness-object', 'ru', 'Original object text' );
		$de = $this->makePage( 'Wd-witness-object', 'de', 'German object text' );
		$expected = [
			'pageid' => $ru->getPageId(),
			'revision' => $ru->getId(),
			'namespace' => NS_MEDIAWIKI,
			'title' => 'Wd-witness-object/ru',
		];
		$message = ( new \MediaWiki\Message\Message( [
			'wd-witness-object-missing', 'wd-witness-object',
		] ) )->inLanguage( 'ab' );
		// Initial ordinary formatting must retain the witness.
		$this->assertSame( 'Original object text', $message->plain() );
		$this->assertSame( $expected, $message->getRawRevisionWitness() );
		$new = $this->makePage( 'Wd-witness-object', 'ru', 'Updated object text' );
		$this->assertSame( 'Original object text', $message->plain() );
		$this->assertSame( $expected, $message->getRawRevisionWitness() );
		$this->assertSame( $expected, ( clone $message )->getRawRevisionWitness() );

		$fresh = ( new \MediaWiki\Message\Message( 'wd-witness-object' ) )->inLanguage( 'ab' );
		$this->assertSame( 'Updated object text', $fresh->plain() );
		$this->assertSame( array_replace( $expected, [ 'revision' => $new->getId() ] ),
			$fresh->getRawRevisionWitness() );

		$message->inLanguage( 'de' );
		$this->assertSame( 'German object text', $message->plain() );
		$this->assertSame( [
			'pageid' => $de->getPageId(), 'revision' => $de->getId(),
			'namespace' => NS_MEDIAWIKI, 'title' => 'Wd-witness-object',
		], $message->getRawRevisionWitness() );
		$message->useDatabase( false );
		$this->assertNull( $message->getRawRevisionWitness() );

		$restored = unserialize( serialize( $fresh ) );
		$this->assertSame( 'Updated object text', $restored->plain() );
		$this->assertSame( $fresh->getRawRevisionWitness(), $restored->getRawRevisionWitness() );
	}

	public function testScopedMessageAndParserRevisionObservations() {
		$old = $this->makePage( 'Wd-scope-message', 'de', 'Old scope text' );
		$template = $this->makePage( 'Wd-scope-transclusion', 'de', 'Original transclusion' );
		$message = ( new \MediaWiki\Message\Message( 'wd-scope-message' ) )->inLanguage( 'de' );
		$this->assertSame( 'Old scope text', $message->plain() );
		$new = $this->makePage( 'Wd-scope-message', 'de', 'New scope text' );
		$cache = $this->getServiceContainer()->getMessageCache();
		$lang = $this->getServiceContainer()->getContentLanguage();
		$title = Title::makeTitle( NS_MAIN, 'Scope-test' );

		$this->assertFalse( MessageCache::revisionObservationActive() );
		$result = MessageCache::captureRevisionObservations( function () use (
			$message, $cache, $lang, $title, $old, $template, $new
		) {
			$this->assertSame( 'Old scope text', $message->plain() );
			$this->assertSame( 'New scope text', $cache->get( 'wd-scope-message', true, $lang ) );
			$nested = MessageCache::captureRevisionObservations( function () use ( $cache, $lang, $title ) {
				$expanded = $cache->transform( '{{MediaWiki:Wd-scope-transclusion}}', false, $lang, $title );
				$this->assertStringContainsString( 'Original transclusion', $expanded );
				return $cache->parse( '{{MediaWiki:Wd-scope-transclusion}}', $title, true, false, $lang );
			} );
			$this->assertInstanceOf( \MediaWiki\Parser\ParserOutput::class, $nested['value'] );
			$this->assertContains( $template->getId(),
				array_column( $nested['observations']['sources'], 'revision' ) );
			return 'unchanged result';
		} );
		$this->assertSame( 'unchanged result', $result['value'] );
		$ids = array_column( $result['observations']['sources'], 'revision' );
		foreach ( [ $old, $new, $template ] as $revision ) {
			$this->assertContains( $revision->getId(), $ids );
		}
		$this->assertSame( array_values( array_unique( $ids ) ), $ids );
		$this->assertFalse( $result['observations']['overflow'] );
		$this->assertFalse( MessageCache::revisionObservationActive() );

		// No previous operation's witnesses can leak into the next scope.
		$empty = MessageCache::captureRevisionObservations( static fn () => 5 );
		$this->assertSame( [ 'sources' => [], 'unresolved' => false, 'overflow' => false ], $empty['observations'] );
	}

	public function testColdAndWarmMessageObservationEquivalence() {
		$source = $this->makePage( 'Wd-cost-source', 'de', 'Witnessed text' );
		$message = ( new \MediaWiki\Message\Message( [
			'wd-cost-missing', 'wd-cost-source',
		] ) )->inLanguage( 'de' );
		$cold = MessageCache::captureRevisionObservations( static fn () => $message->plain() );
		$warm = MessageCache::captureRevisionObservations( static fn () => $message->plain() );
		$this->assertSame( 'Witnessed text', $cold['value'] );
		$this->assertSame( $cold, $warm );
		$this->assertContains( $source->getId(), array_column( $cold['observations']['sources'], 'revision' ) );
		$this->assertTrue( $cold['observations']['unresolved'] );
		$this->assertContains( 'message-not-found', $cold['observations']['reasons'] );

		// The depth limit cannot turn a memoized value into a complete
		// observation merely because it is read again in a fresh scope.
		$overflowMessage = ( new \MediaWiki\Message\Message( 'wd-cost-source' ) )->inLanguage( 'de' );
		$nested = static function ( int $depth ) use ( &$nested, $overflowMessage ): array {
			return MessageCache::captureRevisionObservations( static fn () =>
				$depth > 1 ? $nested( $depth - 1 ) : $overflowMessage->plain()
			);
		};
		$deep = $nested( 8 );
		$this->assertTrue( $deep['observations']['overflow'] );
		$this->assertTrue( $deep['observations']['unresolved'] );
		$after = MessageCache::captureRevisionObservations( static fn () => $overflowMessage->plain() );
		$this->assertSame( 'Witnessed text', $after['value'] );
		$this->assertTrue( $after['observations']['overflow'] );
		$this->assertTrue( $after['observations']['unresolved'] );
		$this->assertContains( $source->getId(), array_column( $after['observations']['sources'], 'revision' ) );
	}

	public function testMemoizedObservationBoundToExactRawValue() {
		$old = $this->makePage( 'Wd-exact-raw', 'de', 'Original raw text&#32;' );
		$message = ( new \MediaWiki\Message\Message( 'wd-exact-raw' ) )->inLanguage( 'de' );
		$this->assertSame( 'Original raw text ', $message->plain() );
		$source = $message->getRawRevisionWitness();
		$this->assertSame( $old->getId(), $source['revision'] );
		$this->assertSame( $source, ( clone $message )->getRawRevisionWitness() );
		$warm = MessageCache::captureRevisionObservations( static fn () => $message->plain() );
		$this->assertContains( $old->getId(), array_column( $warm['observations']['sources'], 'revision' ) );

		// Simulate an unexpected change of the memoized raw value without
		// changing the original observation. The former historical set
		// must not be assigned to different bytes.
		$wrapped = TestingAccessWrapper::newFromObject( $message );
		$wrapped->message = 'Different raw text';
		$this->assertNull( $message->getRawRevisionWitness() );
		$changed = MessageCache::captureRevisionObservations( static fn () => $message->plain() );
		$this->assertSame( 'Different raw text', $changed['value'] );
		$this->assertSame( [], $changed['observations']['sources'] );
		$this->assertTrue( $changed['observations']['unresolved'] );
		$this->assertFalse( $changed['observations']['overflow'] );

		$message->useDatabase( true );
		$this->assertSame( 'Original raw text ', $message->plain() );
		$this->assertSame( $source, $message->getRawRevisionWitness() );
	}

	public function testCanonicalRestorePreservesConflictsAndBounds() {
		$one = [ 'pageid' => 1, 'revision' => 1, 'namespace' => NS_MEDIAWIKI, 'title' => 'Original' ];
		$two = [ 'pageid' => 2, 'revision' => 2, 'namespace' => NS_MEDIAWIKI, 'title' => 'Second' ];
		$set = [ 'sources' => [ $two, array_replace( $one, [ 'title' => 'Conflict' ] ), 'invalid' ],
			'unresolved' => false, 'overflow' => false, 'reasons' => [ 'invalid-reason' ] ];
		$observed = MessageCache::captureRevisionObservations( static function () use ( $one, $set ) {
			MessageCache::recordRevisionObservation( $one );
			MessageCache::restoreRevisionObservationSet( $set );
		} )['observations'];
		$this->assertSame( [ $one, $two ], $observed['sources'] );
		$this->assertTrue( $observed['unresolved'] );
		$this->assertFalse( $observed['overflow'] );
		$this->assertSame( [ 'observation-format-unproved' ], $observed['reasons'] );
	}

	public function testRevisionObservationBoundsAndExceptions() {
		$observed = MessageCache::captureRevisionObservations( function () {
			for ( $i = 1; $i <= 2001; $i++ ) {
				MessageCache::recordRevisionObservation( [
					'pageid' => $i, 'revision' => $i, 'namespace' => NS_MEDIAWIKI, 'title' => "Source-$i",
				] );
			}
			try {
				MessageCache::captureRevisionObservations( static function () {
					throw new RuntimeException( 'nested exception' );
				} );
			} catch ( RuntimeException $error ) {
				$this->assertSame( 'nested exception', $error->getMessage() );
			}
			return true;
		} );
		$this->assertTrue( $observed['value'] );
		$this->assertCount( 2000, $observed['observations']['sources'] );
		$this->assertTrue( $observed['observations']['overflow'] );
		$this->assertTrue( $observed['observations']['unresolved'] );
		$this->assertFalse( MessageCache::revisionObservationActive() );

		$conflict = MessageCache::captureRevisionObservations( static function () {
			MessageCache::recordRevisionObservation( [
				'pageid' => 1, 'revision' => 1, 'namespace' => NS_MEDIAWIKI, 'title' => 'A',
			] );
			MessageCache::recordRevisionObservation( [
				'pageid' => 1, 'revision' => 1, 'namespace' => NS_MEDIAWIKI, 'title' => 'B',
			] );
		} );
		$this->assertTrue( $conflict['observations']['unresolved'] );
		$this->assertFalse( $conflict['observations']['overflow'] );
		$this->assertCount( 1, $conflict['observations']['sources'] );
	}

	public function testOriginalParserOutputObservationPersistence() {
		$old = $this->makePage( 'Wd-persisted-source', 'de', 'Original persisted source' );
		$cache = $this->getServiceContainer()->getMessageCache();
		$lang = $this->getServiceContainer()->getContentLanguage();
		$title = Title::makeTitle( NS_MAIN, 'Scope-test' );
		$text = '{{MediaWiki:Wd-persisted-source}}';

		// Prove the transform path independently from a later full parse.
		$expanded = MessageCache::captureRevisionObservations(
			static fn () => $cache->transform( $text, false, $lang, $title )
		);
		$this->assertStringContainsString( 'Original persisted source', $expanded['value'] );
		$this->assertContains( $old->getId(), array_column( $expanded['observations']['sources'], 'revision' ) );

		// No explicit capture at generation time: the parser itself records
		// the original output. Serialize through MediaWiki's own JSON codec.
		$output = $cache->parse( $text, $title, true, false, $lang );
		$key = MessageCache::PARSER_OBSERVATION_DATA;
		$original = $output->getExtensionData( $key );
		$this->assertIsArray( $original );
		$this->assertContains( $old->getId(), array_column( $original['sources'], 'revision' ) );
		$codec = $this->getServiceContainer()->getJsonCodec();
		$serialized = $codec->serialize( $output );
		$new = $this->makePage( 'Wd-persisted-source', 'de', 'Updated persisted source' );
		$restored = $codec->deserialize( $serialized );
		$this->assertSame( $original, $restored->getExtensionData( $key ) );
		$warm = MessageCache::captureRevisionObservations( static function () use ( $restored ) {
			MessageCache::restoreParserOutputRevisionObservations( $restored );
			return $restored->getRawText();
		} );
		$this->assertStringContainsString( 'Original persisted source', $warm['value'] );
		$this->assertContains( $old->getId(), array_column( $warm['observations']['sources'], 'revision' ) );
		$this->assertNotContains( $new->getId(), array_column( $warm['observations']['sources'], 'revision' ) );

		// An old output still has a native transclusion map, but no original
		// message observation data. Never reconstruct that data from the map.
		$legacy = clone $restored;
		$legacy->setExtensionData( $key, null );
		$missing = MessageCache::captureRevisionObservations( static function () use ( $legacy ) {
			MessageCache::restoreParserOutputRevisionObservations( $legacy );
		} );
		$this->assertSame( [], $missing['observations']['sources'] );
		$this->assertTrue( $missing['observations']['unresolved'] );
	}

	public function testParserOutputObservationMerge() {
		$key = MessageCache::PARSER_OBSERVATION_DATA;
		$make = static function ( int $id ): \MediaWiki\Parser\ParserOutput {
			$output = new \MediaWiki\Parser\ParserOutput( 'Example' );
			$output->setExtensionData( MessageCache::PARSER_OBSERVATION_DATA, [
				'sources' => [ [
					'pageid' => $id, 'revision' => $id, 'namespace' => NS_MEDIAWIKI, 'title' => "Source-$id",
				] ], 'unresolved' => false, 'overflow' => false,
			] );
			return $output;
		};
		foreach ( [ 'mergeHtmlMetaDataFrom', 'mergeTrackingMetaDataFrom' ] as $merge ) {
			$left = $make( 1 );
			$right = $make( 2 );
			$left->$merge( $right );
			$left->$merge( $right );
			$this->assertSame( [ 1, 2 ], array_column( $left->getExtensionData( $key )['sources'], 'revision' ) );
			$this->assertFalse( $left->getExtensionData( $key )['unresolved'] );
			$left->$merge( new \MediaWiki\Parser\ParserOutput( 'Legacy' ) );
			$this->assertTrue( $left->getExtensionData( $key )['unresolved'] );
			$this->assertSame( [ 1, 2 ], array_column( $left->getExtensionData( $key )['sources'], 'revision' ) );
		}
		$left = $make( 1 );
		$make( 2 )->collectMetadata( $left );
		$this->assertSame( [ 1, 2 ], array_column( $left->getExtensionData( $key )['sources'], 'revision' ) );
		( new \MediaWiki\Parser\ParserOutput( 'Legacy' ) )->collectMetadata( $left );
		$this->assertTrue( $left->getExtensionData( $key )['unresolved'] );
		$malformed = MessageCache::mergeRevisionObservationSets( [ 'sources' => [ 'invalid' ], 'unresolved' => false, 'overflow' => false ] );
		$this->assertTrue( $malformed['unresolved'] );
		$this->assertSame( [], $malformed['sources'] );
	}

	public function testRevisionObservationDepthLimit() {
		$operation = static function ( int $depth ) use ( &$operation ): array {
			return MessageCache::captureRevisionObservations( static function () use ( $depth, &$operation ) {
				return $depth > 0 ? $operation( $depth - 1 ) : 'original value';
			} );
		};
		$result = $operation( 8 );
		$this->assertTrue( $result['observations']['unresolved'] );
		$this->assertTrue( $result['observations']['overflow'] );
		$this->assertFalse( MessageCache::revisionObservationActive() );
	}

	public function testLocalisationOriginObservedAtGeneration() {
		// Use the exact native producer, not a bulk-loader or a test
		// subclass inherited from the PHPUnit environment.
		$this->overrideConfigValue( MainConfigNames::LocalisationCacheConf, array_replace(
			$this->getConfVar( MainConfigNames::LocalisationCacheConf ),
			[ 'class' => LocalisationCache::class ]
		) );
		$this->clearHook( 'LocalisationCacheRecacheFallback' );
		$this->clearHook( 'LocalisationCacheRecache' );
		$this->clearHook( 'MessageCacheFetchOverrides' );
		$this->clearHook( 'MessageCache__get' );
		$services = $this->getServiceContainer();
		$lc = $services->getLocalisationCache();
		$cache = $services->getMessageCache();
		$lang = $services->getLanguageFactory()->getLanguage( 'en' );
		$this->assertSame( LocalisationCache::class, get_class( $lc ) );
		$wrapped = TestingAccessWrapper::newFromObject( $lc );
		$this->assertFalse( $wrapped->observationHookContainer->isRegistered( 'LocalisationCacheRecacheFallback' ) );
		$this->assertFalse( $wrapped->observationHookContainer->isRegistered( 'LocalisationCacheRecache' ) );
		$lc->recache( 'en' );
		$this->assertArrayHasKey( 'go', $wrapped->observedJsonMessageKeys['en'] ?? [] );
		$raw = $lc->getSubitem( 'en', 'messages', 'go' );
		$this->assertIsString( $raw );
		$this->assertTrue( $lc->isObservedJsonMessage( 'en', 'go', $raw ) );
		$this->assertFalse( $lc->isObservedJsonMessage( 'en', 'go', $raw . 'different' ) );
		$original = ( new \MediaWiki\Message\Message( 'go' ) )->inLanguage( 'en' )->useDatabase( false );
		$original->plain();
		$result = MessageCache::captureRevisionObservations(
			static fn () => $cache->get( 'go', false, $lang )
		);
		$this->assertSame( $raw, $result['value'] );
		$this->assertContains( 'localisation-json-current-generation', $result['observations']['reasons'] );
		// This raw lookup explicitly disabled DB overrides; all of its
		// observed raw input is the identified software string. This is
		// still not a completeness assertion about an entire render.
		$this->assertSame( [
			'sources' => [], 'unresolved' => false, 'overflow' => false,
			'reasons' => [ 'localisation-json-current-generation' ],
		], $result['observations'] );
		$witnessed = MessageCache::captureRevisionObservations(
			static fn () => $cache->getWithRevisionWitness( 'go', false, $lang )
		);
		$this->assertSame( [ 'message' => $raw, 'source' => null ], $witnessed['value'] );
		$this->assertSame( $result['observations'], $witnessed['observations'] );
		$this->assertSame( $result, MessageCache::captureRevisionObservations(
			static fn () => $original->plain()
		) );
		// A previously unresolved observation in the parent scope must
		// not be cleared by a later positively observed software choice.
		$prior = MessageCache::captureRevisionObservations( static function () use ( $cache, $lang ) {
			MessageCache::recordRevisionObservation( null );
			return $cache->get( 'go', false, $lang );
		} );
		$this->assertTrue( $prior['observations']['unresolved'] );
		$this->assertSame( $result['observations']['reasons'], $prior['observations']['reasons'] );
		// Unreviewed runtime hook, even when it leaves the key alone.
		$this->setTemporaryHook( 'MessageCache__get', static function () {
		} );
		$hooked = MessageCache::captureRevisionObservations(
			static fn () => $cache->get( 'go', false, $lang )
		);
		$this->assertSame( $raw, $hooked['value'] );
		$this->assertTrue( $hooked['observations']['unresolved'] );
		$this->assertContains( 'message-get-hook', $hooked['observations']['reasons'] );
		$this->clearHook( 'MessageCache__get' );

		// Even a no-op handler makes a new generation unreviewed.
		$this->setTemporaryHook( 'LocalisationCacheRecache', static function () {
		} );
		$lc->recache( 'en' );
		$this->assertSame( $raw, $lc->getSubitem( 'en', 'messages', 'go' ) );
		$this->assertFalse( $lc->isObservedJsonMessage( 'en', 'go', $raw ) );
		$this->clearHook( 'LocalisationCacheRecache' );
		$this->assertFalse( $lc->isObservedJsonMessage( 'en', 'go', $raw ) );
		$result = MessageCache::captureRevisionObservations(
			static fn () => $cache->get( 'go', false, $lang )
		);
		$this->assertContains( 'localisation-origin-unproved', $result['observations']['reasons'] );
		$this->assertTrue( $result['observations']['unresolved'] );
		$warm = MessageCache::captureRevisionObservations( static fn () => $original->plain() );
		$this->assertFalse( $warm['observations']['unresolved'] );
		$this->assertContains( 'localisation-json-current-generation', $warm['observations']['reasons'] );
		$this->assertNotContains( 'localisation-origin-unproved', $warm['observations']['reasons'] );

		// Native storage format stays unchanged; a reload without observed
		// generation never borrows the previous process marker.
		$lc->unload( 'en' );
		$this->assertFalse( $lc->isObservedJsonMessage( 'en', 'go', $raw ) );
	}

	public function testSoftwareSelectionDoesNotQualifyDatabaseMiss() {
		$this->overrideConfigValue( MainConfigNames::LocalisationCacheConf, array_replace(
			$this->getConfVar( MainConfigNames::LocalisationCacheConf ),
			[ 'class' => LocalisationCache::class ]
		) );
		foreach ( [ 'LocalisationCacheRecacheFallback', 'LocalisationCacheRecache',
			'MessageCacheFetchOverrides', 'MessageCache__get', 'MessagesPreLoad' ] as $hook ) {
			$this->clearHook( $hook );
		}
		$s = $this->getServiceContainer();
		$lc = $s->getLocalisationCache();
		$lc->recache( 'de' );
		$cache = $s->getMessageCache();
		$wrapped = TestingAccessWrapper::newFromObject( $cache );
		$cache->enable();
		$lang = $s->getLanguageFactory()->getLanguage( 'de' );
		$key = 'allpages';
		$snapshot = $wrapped->loadFromDB( 'de' );
		$this->assertArrayNotHasKey( 'Allpages', $snapshot );
		unset( $snapshot["\0wd-message-revision-witness-v1"]["\0wd-main-map-inventory-v1"] );
		$wrapped->cache->set( 'de', $snapshot );
		$wrapped->cacheVolatile = [ 'de' => false ];
		$raw = $lc->getSubitem( 'de', 'messages', $key );
		$this->assertIsString( $raw );
		$lookup = static fn () => MessageCache::captureRevisionObservations(
			static fn () => $cache->get( $key, true, $lang )
		);
		$cold = $lookup();
		$this->assertSame( $raw, $cold['value'] );
		$this->assertSame( [], $cold['observations']['sources'] );
		$this->assertTrue( $cold['observations']['unresolved'] );
		$this->assertContains( 'localisation-json-current-generation', $cold['observations']['reasons'] );
		$this->assertContains( 'message-candidate-absence-unproved', $cold['observations']['reasons'] );
		$this->assertContains( 'message-main-map-miss-unproved', $cold['observations']['reasons'] );
		$this->assertSame( $cold, $lookup() );
		$missing = MessageCache::captureRevisionObservations(
			static fn () => $cache->get( 'wd-no-such-software-message', false, $lang )
		);
		$this->assertFalse( $missing['value'] );
		$this->assertTrue( $missing['observations']['unresolved'] );
		$this->assertContains( 'message-not-found', $missing['observations']['reasons'] );
	}

	public function testOriginalFullMessageMapInventory(): void {
		$this->overrideConfigValues( [
			MainConfigNames::AdaptiveMessageCache => false,
			MainConfigNames::LocalisationCacheConf => array_replace(
				$this->getConfVar( MainConfigNames::LocalisationCacheConf ),
				[ 'class' => LocalisationCache::class ]
			),
		] );
		foreach ( [ 'LocalisationCacheRecacheFallback', 'LocalisationCacheRecache',
			'MessageCacheFetchOverrides', 'MessageCache__get', 'MessagesPreLoad' ] as $hook ) {
			$this->clearHook( $hook );
		}
		$s = $this->getServiceContainer();
		$cache = $s->getMessageCache();
		$cache->enable();
		$wrapped = TestingAccessWrapper::newFromObject( $cache );
		$lc = $s->getLocalisationCache();
		$lc->recache( 'de' );
		$lang = $s->getLanguageFactory()->getLanguage( 'de' );
		$this->makePage( 'Recentchanges', 'de', '#REDIRECT [[Main Page]]' );
		$redirect = Title::makeTitle( NS_MEDIAWIKI, 'Recentchanges' );
		$this->assertSame( 1, (int)$this->getDb()->newSelectQueryBuilder()
			->select( 'page_is_redirect' )->from( 'page' )
			->where( [ 'page_namespace' => NS_MEDIAWIKI, 'page_title' => $redirect->getDBkey() ] )
			->caller( __METHOD__ )->fetchField() );
		$this->makePage( 'Wd-map-inventory-custom', 'de', 'Actual custom page' );
		$snapshot = $wrapped->loadFromDB( 'de' );
		$witnessKey = "\0wd-message-revision-witness-v1";
		$inventoryKey = "\0wd-main-map-inventory-v1";
		$inventory = $snapshot[$witnessKey][$inventoryKey];
		$this->assertSame( 'de', $inventory['code'] );
		$this->assertArrayHasKey( 'Recentchanges', $inventory['titles'] );
		$this->assertArrayHasKey( 'Wd-map-inventory-custom', $inventory['titles'] );
		$this->assertArrayHasKey( 'Go', $inventory['titles'] );
		$this->assertArrayNotHasKey( 'Allpages', $inventory['titles'] );
		$this->assertArrayNotHasKey( 'Allpages', $snapshot );
		$this->assertArrayNotHasKey( 'Recentchanges', $snapshot );
		$this->assertArrayNotHasKey( 'Wd-map-inventory-custom', $snapshot );
		$wrapped->cacheVolatile = [ 'de' => false ];
		$wrapped->cache->set( 'de', $snapshot );
		$read = static fn () => MessageCache::captureRevisionObservations(
			static fn () => $cache->get( 'allpages', true, $lang )
		);
		$cold = $read();
		$this->assertSame( $lc->getSubitem( 'de', 'messages', 'allpages' ), $cold['value'] );
		$this->assertSame( [
			'sources' => [], 'unresolved' => false, 'overflow' => false,
			'reasons' => [ 'localisation-json-current-generation', 'message-main-map-no-page-observed' ],
		], $cold['observations'] );
		$this->assertSame( $cold, $read(), 'original negative process hit' );
		$direct = MessageCache::captureRevisionObservations(
			static fn () => $cache->getMsgFromNamespace( 'Allpages', 'de' )
		);
		$this->assertFalse( $direct['value'] );
		$this->assertTrue( $direct['observations']['unresolved'] );
		$directWitness = MessageCache::captureRevisionObservations(
			static fn () => $cache->getMsgFromNamespaceWithRevisionWitness( 'Allpages', 'de' )
		);
		$this->assertSame( [ 'message' => false, 'source' => null ], $directWitness['value'] );
		$this->assertTrue( $directWitness['observations']['unresolved'] );
		$this->assertFalse( $wrapped->observedMainMapAbsence( 'de', 'Recentchanges' ) );
		$this->assertFalse( $wrapped->observedMainMapAbsence( 'de', 'Wd-map-inventory-custom' ) );
		$this->assertFalse( $wrapped->observedMainMapAbsence( 'de', 'Allpages/en' ) );
		$redirectFallback = MessageCache::captureRevisionObservations(
			static fn () => $cache->get( 'recentchanges', true, $lang )
		);
		$this->assertTrue( $redirectFallback['observations']['unresolved'] );
		$this->assertContains( 'message-main-map-miss-unproved', $redirectFallback['observations']['reasons'] );
		$other = $wrapped->loadFromDB( 'en' );
		$this->assertArrayNotHasKey( $inventoryKey, $other[$witnessKey] );

		// Existing negative diagnostics and qualified historical absences
		// must not survive a missing/corrupt inventory or a volatile map.
		$qualified = $wrapped->cache->get( 'de' );
		foreach ( [ null, array_replace( $inventory, [ 'digest' => str_repeat( '0', 64 ) ] ),
			array_replace( $inventory, [ 'code' => 'en' ] ) ] as $bad ) {
			$fixture = $qualified;
			if ( $bad === null ) {
				unset( $fixture[$witnessKey][$inventoryKey] );
			} else {
				$fixture[$witnessKey][$inventoryKey] = $bad;
			}
			$wrapped->cache->set( 'de', $fixture );
			$result = $read();
			$this->assertSame( $cold['value'], $result['value'] );
			$this->assertTrue( $result['observations']['unresolved'] );
			$this->assertNotContains( 'message-main-map-no-page-observed', $result['observations']['reasons'] );
		}
		$wrapped->cache->set( 'de', $snapshot );
		$wrapped->cacheVolatile = [ 'de' => true ];
		$this->assertTrue( $read()['observations']['unresolved'] );
		$wrapped->cacheVolatile = [ 'de' => false ];
		$wrapped->cache->set( 'de', $snapshot );
		$wrapped->adaptive = true;
		$this->assertTrue( $read()['observations']['unresolved'] );
		$this->assertArrayNotHasKey( $inventoryKey, $wrapped->loadFromDB( 'de' )[$witnessKey] );
		$wrapped->adaptive = false;

		// A registered preload hook is unreviewed even if it leaves
		// the returned negative unchanged. Preserve that fact on hit.
		$wrapped->cache->set( 'de', $snapshot );
		$this->setTemporaryHook( 'MessagesPreLoad', static function () {
		} );
		$hooked = $read();
		$this->assertTrue( $hooked['observations']['unresolved'] );
		$this->assertContains( 'message-preload-hook', $hooked['observations']['reasons'] );
		$this->clearHook( 'MessagesPreLoad' );
		$this->assertSame( $hooked, $read() );

		// The original map said nothing about a subsequent page creation.
		// Actual replacement changes the result; old bytes keep old evidence.
		$this->makePage( 'Allpages', 'de', 'Actual new override' );
		$this->assertSame( 'Actual new override', $cache->get( 'allpages', true, $lang ) );
		$wrapped->cache->set( 'de', $snapshot );
		$this->assertSame( $cold, $read() );
	}

	public function testMainMapInventoryStorageAndRefresh(): void {
		$this->overrideConfigValues( [
			MainConfigNames::AdaptiveMessageCache => false,
			MainConfigNames::LocalisationCacheConf => array_replace(
				$this->getConfVar( MainConfigNames::LocalisationCacheConf ),
				[ 'class' => LocalisationCache::class ]
			),
		] );
		foreach ( [ 'LocalisationCacheRecacheFallback', 'LocalisationCacheRecache',
			'MessageCacheFetchOverrides', 'MessageCache__get', 'MessagesPreLoad' ] as $hook ) {
			$this->clearHook( $hook );
		}
		$s = $this->getServiceContainer();
		$cache = $s->getMessageCache();
		$cache->enable();
		$w = TestingAccessWrapper::newFromObject( $cache );
		$w->srvCache = new HashBagOStuff();
		$w->clusterCache = new HashBagOStuff();
		$w->wanCache = new WANObjectCache( [ 'cache' => new HashBagOStuff() ] );
		$clock = microtime( true ) + 10;
		$w->wanCache->setMockTime( $clock );
		$s->getLocalisationCache()->recache( 'de' );
		$lang = $s->getContentLanguage();
		$wk = "\0wd-message-revision-witness-v1";
		$ik = "\0wd-main-map-inventory-v1";
		$map = $w->loadFromDB( 'de' );
		$this->assertArrayNotHasKey( 'Randompage', $map[$wk][$ik]['titles'] );
		$this->assertArrayNotHasKey( 'Randompage', $map );
		$map['LATEST'] = time();
		$this->assertTrue( $w->saveToCaches( $map, 'all', 'de' ) );
		$read = static fn () => MessageCache::captureRevisionObservations(
			static fn () => $cache->get( 'randompage', true, $lang )
		);
		$w->cache = new MapCacheLRU( MessageCache::MAX_REQUEST_LANGUAGES );
		$local = $read();
		$this->assertFalse( $local['observations']['unresolved'] );
		$this->assertContains( 'message-main-map-no-page-observed', $local['observations']['reasons'] );
		$w->srvCache->clear();
		$w->cache = new MapCacheLRU( MessageCache::MAX_REQUEST_LANGUAGES );
		$this->assertSame( $local, $read(), 'Original cluster blob is read through the native loader' );
		$this->assertSame( $map, $w->getLocalCache( 'de' ) );
		$originalNegative = $w->cache->get( 'de' );
		$this->assertSame( $map[$wk][$ik]['digest'], $originalNegative[$wk]['Randompage']['inventory_digest'] );

		// A different valid inventory must not be used to requalify a
		// previously memoized negative. No revision or text is changed.
		$titles = $map[$wk][$ik]['titles'] + [ 'Wd-unrelated-exclusion' => true ];
		$otherInventory = $w->makeMainMapInventory( 'de', $titles );
		$mixed = $originalNegative;
		$mixed[$wk][$ik] = $otherInventory;
		$w->cache->set( 'de', $mixed );
		$this->assertTrue( $read()['observations']['unresolved'] );
		$legacyNegative = $originalNegative;
		unset( $legacyNegative[$wk]['Randompage']['inventory_digest'] );
		$w->cache->set( 'de', $legacyNegative );
		$this->assertTrue( $read()['observations']['unresolved'] );

		// Refresh the actual shared map using native primary page lookup.
		// Include touched titles even for a deleted/missing page; never
		// manufacture a fresh proof of absence from a point lookup.
		$w->cache = new MapCacheLRU( MessageCache::MAX_REQUEST_LANGUAGES );
		$cache->refreshAndReplaceInternal( 'de', [ [ 'Wd-never-in-map', 'wd-never-in-map' ] ] );
		$refreshed = $w->getLocalCache( 'de' );
		$this->assertArrayHasKey( 'Wd-never-in-map', $refreshed[$wk][$ik]['titles'] );
		$this->assertSame( '!NONEXISTENT', $refreshed['Wd-never-in-map'] );
		foreach ( $map[$wk][$ik]['titles'] as $name => $present ) {
			$this->assertArrayHasKey( $name, $refreshed[$wk][$ik]['titles'] );
		}
		$beforeEdit = $w->cache->get( 'de' );
		$w->cacheVolatile = [ 'de' => false ];
		$this->assertSame( $local, $read() );
		$this->makePage( 'Randompage', 'de', 'New actual override' );
		$this->assertSame( 'New actual override', $cache->get( 'randompage', true, $lang ) );
		$w->cache->set( 'de', $beforeEdit );
		$w->cacheVolatile = [ 'de' => false ];
		$this->assertSame( $local, $read(), 'Old process blob still has original evidence' );

		// A mismatched cluster blob can still serve the original native
		// text, but cannot supply evidence of a newly qualified absence.
		$w->srvCache->clear();
		$w->cache = new MapCacheLRU( MessageCache::MAX_REQUEST_LANGUAGES );
		$w->saveToCaches( $map, 'all', 'de' );
		$differentHash = array_replace( $map, [ 'HASH' => md5( 'different generation' ) ] );
		$w->setValidationHash( 'de', $differentHash );
		$w->srvCache->clear();
		$stale = $read();
		$this->assertSame( $local['value'], $stale['value'] );
		$this->assertTrue( $stale['observations']['unresolved'] );
		$this->assertArrayNotHasKey( $ik, $w->cache->get( 'de' )[$wk] );

		// Native expired-map fallback when regeneration is unavailable.
		// Keep the served bytes but never qualify a new historical miss.
		$expired = array_replace( $map, [ 'EXPIRY' => '20000101000000' ] );
		$w->saveToCaches( $expired, 'all', 'de' );
		$w->clusterCache->set( $w->clusterCache->makeKey( 'messages', 'de', 'status' ), 'error' );
		$w->cache = new MapCacheLRU( MessageCache::MAX_REQUEST_LANGUAGES );
		$fallback = $read();
		$this->assertSame( $local['value'], $fallback['value'] );
		$this->assertTrue( $fallback['observations']['unresolved'] );
		$this->assertArrayNotHasKey( $ik, $w->cache->get( 'de' )[$wk] );

		// A malformed old witness map must not break native text loading.
		$bad = $map;
		$bad[$wk] = 'invalid metadata';
		$w->saveToCaches( $bad, 'all', 'de' );
		$w->setValidationHash( 'de', $differentHash );
		$w->srvCache->clear();
		$w->cache = new MapCacheLRU( MessageCache::MAX_REQUEST_LANGUAGES );
		$unknown = $read();
		$this->assertSame( $local['value'], $unknown['value'] );
		$this->assertTrue( $unknown['observations']['unresolved'] );
	}

	public function testMainMapInventoryBoundIsSticky(): void {
		$include = new ReflectionMethod( MessageCache::class, 'includeInventoryTitle' );
		// Exercise the exact bounded accumulator used by both DB scans
		// and refresh, without inserting thousands of unnecessary pages.
		$titles = [];
		for ( $i = 0; $i < 4096; $i++ ) {
			$include->invokeArgs( null, [ &$titles, "Wd-title-$i" ] );
		}
		$this->assertCount( 4096, $titles );
		$include->invokeArgs( null, [ &$titles, 'Wd-title-0' ] );
		$this->assertCount( 4096, $titles );
		$include->invokeArgs( null, [ &$titles, 'Wd-overflow' ] );
		$this->assertNull( $titles );
		$include->invokeArgs( null, [ &$titles, 'Wd-after-overflow' ] );
		$this->assertNull( $titles );
	}

	public function testObservationReasonsSurviveMergeAndRestore() {
		$set = MessageCache::captureRevisionObservations( static function () {
			MessageCache::recordObservationReason( 'localisation-json-current-generation' );
			MessageCache::captureRevisionObservations( static function () {
				MessageCache::recordObservationReason( 'message-candidate-absence-unproved' );
				MessageCache::recordObservationReason( 'message-candidate-absence-unproved' );
			} );
		} )['observations'];
		$this->assertSame( [
			'localisation-json-current-generation', 'message-candidate-absence-unproved',
		], $set['reasons'] );
		$this->assertTrue( $set['unresolved'] );
		$merged = MessageCache::mergeRevisionObservationSets( $set, $set );
		$this->assertSame( $set, $merged );
		$restored = MessageCache::captureRevisionObservations( static function () use ( $merged ) {
			MessageCache::restoreRevisionObservationSet( $merged );
		} );
		$this->assertSame( $set, $restored['observations'] );
		$unknown = MessageCache::mergeRevisionObservationSets( [
			'sources' => [], 'unresolved' => false, 'overflow' => false,
			'reasons' => [ 'arbitrary external value' ],
		] );
		$this->assertSame( [ 'observation-format-unproved' ], $unknown['reasons'] );
		$this->assertTrue( $unknown['unresolved'] );
	}

	/**
	 * @dataProvider provideIsMainCacheable
	 * @param string|null $code The language code
	 * @param string $message The message key
	 * @param bool $expected
	 */
	public function testIsMainCacheable( $code, $message, $expected ) {
		$messageCache = TestingAccessWrapper::newFromObject(
			$this->getServiceContainer()->getMessageCache() );
		$this->assertSame( $expected, $messageCache->isMainCacheable( $message, $code ) );
	}

	public static function provideIsMainCacheable() {
		$cases = [
			[ 'allpages', true ],
			[ 'Allpages', true ],
			[ 'Allpages/bat', true ],
			[ 'Conversiontable/zh-tw', true ],
			[ 'My_special_message', false ],
		];
		foreach ( [ null, 'en', 'fr' ] as $code ) {
			foreach ( $cases as $case ) {
				yield array_merge( [ $code ], $case );
			}
		}
	}

	/**
	 * @dataProvider provideLocalOverride
	 * @param string $messageKey
	 */
	public function testLocalOverride( $messageKey ) {
		$messageCache = $this->getServiceContainer()->getMessageCache();
		$languageFactory = $this->getServiceContainer()->getLanguageFactory();
		$languageZh = $languageFactory->getLanguage( 'zh' );
		$languageZh_tw = $languageFactory->getLanguage( 'zh-tw' );
		$languageZh_hk = $languageFactory->getLanguage( 'zh-hk' );
		$languageZh_mo = $languageFactory->getLanguage( 'zh-mo' );
		$oldMessageZh = $messageCache->get( $messageKey, true, $languageZh );
		$oldMessageZh_tw = $messageCache->get( $messageKey, true, $languageZh_tw );

		$localOverrideHK = $messageKey . '_zh-hk';
		$this->makePage( ucfirst( $messageKey ), 'zh-hk', $localOverrideHK );
		$this->assertEquals( $oldMessageZh, $messageCache->get( $messageKey, true, $languageZh ), 'Local override overlapped (main code)' );
		$this->assertEquals( $oldMessageZh_tw, $messageCache->get( $messageKey, true, $languageZh_tw ), 'Local override overlapped' );
		$this->assertEquals( $localOverrideHK, $messageCache->get( $messageKey, true, $languageZh_hk ), 'Local override failed (self)' );
		$this->assertEquals( $localOverrideHK, $messageCache->get( $messageKey, true, $languageZh_mo ), 'Local override failed (fallback)' );
	}

	public static function provideLocalOverride() {
		return [
			// Preloaded with preloadedMessages
			[ 'nstab-main' ],
			// Not preloaded
			[ 'nstab-help' ],
		];
	}

	/** @dataProvider provideXssLanguage */
	public function testXssLanguage( array $config, bool $expectXssMessage ): void {
		$this->overrideConfigValues( $config + [
			MainConfigNames::UseXssLanguage => false,
			MainConfigNames::RawHtmlMessages => [],
		] );

		$xss = $this->getServiceContainer()->getLanguageFactory()->getLanguage( 'x-xss' );
		$message = $this->getServiceContainer()->getMessageCache()
			->get( 'key', true, $xss );
		if ( $expectXssMessage ) {
			$this->assertSame(
				"<script>alert('key')</script>\"><script>alert('key')</script><x y=\"(\$*)",
				$message
			);
		} else {
			$this->assertFalse( $message );
		}
	}

	public static function provideXssLanguage(): iterable {
		yield 'default' => [
			'config' => [],
			'expectXssMessage' => false,
		];

		yield 'enabled' => [
			'config' => [
				MainConfigNames::UseXssLanguage => true,
			],
			'expectXssMessage' => true,
		];

		yield 'enabled but message marked as raw' => [
			'config' => [
				MainConfigNames::UseXssLanguage => true,
				MainConfigNames::RawHtmlMessages => [ 'key' ],
			],
			'expectXssMessage' => false,
		];
	}
}
