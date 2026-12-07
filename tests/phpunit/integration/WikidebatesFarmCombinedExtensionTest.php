<?php

/**
 * Tests loaded together in a disposable MediaWiki 1.43 installation.
 *
 * @coversNothing
 * @group WikidebatesFarm
 * @group Database
 */
class WikidebatesFarmCombinedExtensionTest extends MediaWikiIntegrationTestCase {

	public function testCoreExtensionsCoexistWithPinnedSubmodules(): void {
		$registry = \MediaWiki\Registration\ExtensionRegistry::getInstance();
		foreach ( [
			'Wikidebates', 'VEForAll', 'VisualEditor', 'Flow', 'PageForms Wikidebates', 'Abuse Filter'
		] as $name ) {
			$this->assertTrue( $registry->isLoaded( $name ), "$name should load from the pinned farm" );
		}
	}

	public function testMediaWiki143AndResourceLoaderModules(): void {
		$this->assertStringStartsWith( '1.43.', MW_VERSION );
		$loader = \MediaWiki\MediaWikiServices::getInstance()->getResourceLoader();
		foreach ( [
			'ext.wikidebates.common.core',
			'ext.veforall.core',
			'ext.pageforms.editstate',
			'ext.flow',
		] as $name ) {
			$this->assertNotNull( $loader->getModule( $name ), "$name must resolve" );
		}
	}

	public function testImmediateAutoParentHookRemainsRegistered(): void {
		$this->assertTrue( method_exists(
			\MediaWiki\Extension\Wikidebates\Hooks::class, 'onPageSaveComplete'
		) );
		$this->assertTrue( class_exists(
			\MediaWiki\Extension\Wikidebates\AutoParentLink::class
		) );
	}

	public function testRetiredSemanticSettingsAbsentAndPreparationDisabledByDefault(): void {
		$config = \MediaWiki\MediaWikiServices::getInstance()->getMainConfig();
		$this->assertFalse( $config->get( 'WikidebatesCachePreparationDirectory' ) );
		foreach ( [
			'WikidebatesSemanticCacheTracking', 'WikidebatesSemanticCacheEagerPurge',
			'WikidebatesSemanticCachePurgeBatchSize', 'WikidebatesSemanticCachePurgeLog'
		] as $setting ) {
			$this->assertFalse( $config->has( $setting ), "$setting must not be registered" );
		}
	}

	public function testRetiredSemanticCacheDoesNotLoadOldClasses(): void {
		$namespace = 'MediaWiki\\Extension\\Wikidebates\\Reading\\';
		foreach ( [
			'SemanticCacheGuard', 'SemanticCacheHooks', 'SemanticPageCacheHooks',
			'SemanticPurgeState', 'SemanticRevisionStore', 'SemanticPurgeScope',
			'SemanticTouchRecovery', 'SemanticTouchBarrier'
		] as $class ) {
			$this->assertFalse( class_exists( $namespace . $class ), "$class must not be loaded" );
		}
		$services = \MediaWiki\MediaWikiServices::getInstance();
		$job = $services->getJobFactory()->newJob( 'wikidebatesSemanticCachePurge', [
			'namespace' => NS_MAIN, 'title' => 'Wikidebates_farm_legacy_job_fixture',
			'dependencyIds' => [ 1, 2 ], 'cursor' => 100, 'semanticRevision' => 'legacy'
		] );
		$this->assertTrue( $job->run() );
		$this->assertSame( [ 'status' => 'retired', 'invalidations' => 0 ], $job->getMetrics() );
	}

	public function testNoObsoleteMobileDependenciesDirectory(): void {
		$this->assertDirectoryDoesNotExist(
			MW_INSTALL_PATH . '/extensions/VEForAllMobileDeps'
		);
	}

	public function testNativePageTitleSourceThroughRealPageFormsApi(): void {
		$this->insertPage( 'WD Éthique argument', '[[Category:Arguments]]' );
		$this->insertPage( 'WD Éthique debate', '[[Category:Debates]]' );
		$this->insertPage( 'WD former argument', '#REDIRECT [[WD Éthique argument]]' );
		$this->insertPage( 'WD unrelated title', 'No category' );
		$this->insertPage( 'WD God can choose', '[[Category:Arguments]]' );
		$this->insertPage( "WD God's nature", '[[Category:Arguments]]' );
		$services = \MediaWiki\MediaWikiServices::getInstance();
		\MediaWiki\Deferred\DeferredUpdates::doUpdates();
		$context = new \MediaWiki\Context\DerivativeContext( \MediaWiki\Context\RequestContext::getMain() );
		$context->setUser( $services->getUserFactory()->newAnonymous() );
		$search = static function ( string $kind, string $prefix, int $limit = 10 ) use ( $context ): array {
			$context->setRequest( new \MediaWiki\Request\FauxRequest( [
				'action' => 'pfautocomplete', 'substr' => $prefix,
				'page_titles' => $kind, 'limit' => (string)$limit, 'format' => 'json',
			] ) );
			$api = new \MediaWiki\Api\ApiMain( $context );
			$api->execute();
			return $api->getResult()->getResultData( null, [ 'Strip' => 'all' ] );
		};
		$arguments = $search( 'arguments', 'wd ethique' );
		$this->assertSame( [ [ 'title' => 'WD Éthique argument' ] ], $arguments['pfautocomplete'] );
		$this->assertFalse( $arguments['pfautocomplete_more'] );
		$this->assertSame( [ [ 'title' => 'WD Éthique debate' ] ],
			$search( 'debates', 'wd ethique' )['pfautocomplete'] );
		$this->assertSame( [ [ 'title' => 'WD Éthique argument' ] ],
			$search( 'arguments', 'wd former' )['pfautocomplete'] );
		$this->assertSame( [], $search( 'arguments', 'wd unrelated' )['pfautocomplete'] );
		$limited = $search( 'arguments', 'wd god', 1 );
		$this->assertCount( 1, $limited['pfautocomplete'] );
		$this->assertTrue( $limited['pfautocomplete_more'] );
	}
	public function testNativeMetadataThroughPageFormsApi(): void {
		$services = \MediaWiki\MediaWikiServices::getInstance();
		$db = $services->getConnectionProvider()->getPrimaryDatabase();
		$index = \MediaWiki\Extension\Wikidebates\Search\MetadataIndex::class;
		$this->assertTrue( $index::available( $db ), 'Combined extension schema includes metadata' );
		$this->insertPage( 'Template:Argument', '<includeonly>[[Category:Arguments]]</includeonly>' );
		$this->insertPage( 'WD metadata author one',
			'{{Argument|keywords=Ethics|bibliography={{Bibliographical reference|authors=Émile, Ada|work=Book, complete|publisher=Little, Brown}}}}' );
		$this->insertPage( 'WD metadata author two',
			'{{Argument|keywords=Ethics|webliography={{Web reference|authors=Émile|page=An article, intact|site=Journal}}}}' );
		\MediaWiki\Deferred\DeferredUpdates::doUpdates();
		$context = new \MediaWiki\Context\DerivativeContext( \MediaWiki\Context\RequestContext::getMain() );
		$context->setUser( $services->getUserFactory()->newAnonymous() );
		$search = static function ( string $field, string $prefix ) use ( $context ): array {
			$context->setRequest( new \MediaWiki\Request\FauxRequest( [
				'action' => 'pfautocomplete', 'substr' => $prefix, 'page_metadata' => $field,
				'limit' => '10', 'format' => 'json',
			] ) );
			$api = new \MediaWiki\Api\ApiMain( $context );
			$api->execute();
			return $api->getResult()->getResultData( null, [ 'Strip' => 'all' ] );
		};
		$this->assertSame( [ [ 'title' => 'Émile' ] ], $search( 'authors', 'emil' )['pfautocomplete'] );
		$this->assertSame( [ [ 'title' => 'Little, Brown' ] ], $search( 'publisher', 'little' )['pfautocomplete'] );
		$this->assertSame( [ [ 'title' => 'An article, intact' ] ], $search( 'article', 'an article' )['pfautocomplete'] );
		$this->assertSame( [ [ 'title' => 'Ethics' ] ], $search( 'keywords', 'eth' )['pfautocomplete'] );
		$this->assertSame( [], $search( 'site', 'unrelated' )['pfautocomplete'] );
		$this->assertFalse( $search( 'authors', 'emil' )['pfautocomplete_more'] );
	}
}
