<?php

/**
 * Tests loaded together in a disposable MediaWiki 1.43 installation.
 *
 * @coversNothing
 * @group WikidebatesFarm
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

	public function testDeferredSemanticCacheAndPreparationDisabledByDefault(): void {
		$config = \MediaWiki\MediaWikiServices::getInstance()->getMainConfig();
		$this->assertFalse( $config->get( 'WikidebatesCachePreparationDirectory' ) );
		$this->assertFalse( $config->get( 'WikidebatesSemanticCacheTracking' ) );
		$this->assertFalse( $config->get( 'WikidebatesSemanticCacheEagerPurge' ) );
	}

	public function testRetiredSemanticCacheDoesNotLoadOldClasses(): void {
		$namespace = 'MediaWiki\\Extension\\Wikidebates\\Reading\\';
		foreach ( [
			'SemanticCacheGuard', 'SemanticCacheHooks', 'SemanticPageCacheHooks',
			'SemanticPurgeState', 'SemanticRevisionStore', 'SemanticPurgeScope'
		] as $class ) {
			$this->assertFalse( class_exists( $namespace . $class ), "$class must not be loaded" );
		}
		$this->assertTrue( class_exists( $namespace . 'SemanticTouchRecovery' ) );
		$this->assertTrue( class_exists( $namespace . 'SemanticTouchBarrier' ) );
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
}
