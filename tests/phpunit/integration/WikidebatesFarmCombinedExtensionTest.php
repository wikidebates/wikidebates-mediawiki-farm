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
			'Wikidebates', 'VisualEditor', 'Flow', 'PageForms Wikidebates', 'Abuse Filter'
		] as $name ) {
			$this->assertTrue( $registry->isLoaded( $name ), "$name should load from the pinned farm" );
		}
	}

	public function testNativeOnlyRehearsalHasNoRetiredExtension(): void {
		if ( getenv( 'WD_FARM_NATIVE_ONLY' ) !== '1' ) {
			$this->markTestSkipped( 'Only the native-only retirement rehearsal' );
		}
		$registry = \MediaWiki\Registration\ExtensionRegistry::getInstance();
		foreach ( [
			'SemanticMediaWiki' => 'mediawiki/semantic-media-wiki',
			'SemanticResultFormats' => 'mediawiki/semantic-result-formats',
			'SemanticExtraSpecialProperties' => 'mediawiki/semantic-extra-special-properties',
			'Maps' => 'mediawiki/maps'
		] as $extension => $package ) {
			$this->assertFalse( $registry->isLoaded( $extension ) );
			$this->assertFalse( \Composer\InstalledVersions::isInstalled( $package ) );
			$this->assertDirectoryDoesNotExist( MW_INSTALL_PATH . '/extensions/' . $extension );
		}
		$this->assertFalse( defined( 'SMW_VERSION' ) );
		$this->assertFalse( class_exists( \SMW\Services\ServicesFactory::class ) );
		$this->assertTrue( \Composer\InstalledVersions::isInstalled( 'wikimedia/textcat' ) );
	}

	public function testInternalVisualEditorProvider(): void {
		$registry = \MediaWiki\Registration\ExtensionRegistry::getInstance();
		$this->assertFalse( $registry->isLoaded( 'VEForAll' ) );
		$this->assertTrue( PFVisualEditorIntegration::isActive() );
		$config = \MediaWiki\MediaWikiServices::getInstance()->getMainConfig();
		$this->assertTrue( $config->get( 'VEForAllLazyPageForms' ) );
		$this->assertSame( 4194304, $config->get( 'VEForAllMaxConversionBytes' ) );
		$loader = \MediaWiki\MediaWikiServices::getInstance()->getResourceLoader();
		foreach ( [
			'ext.veforall.main', 'ext.veforall.core', 'ext.veforall.core.desktop',
			'ext.veforall.core.mobile', 'ext.veforall.mobileToolbar'
		] as $name ) {
			$this->assertInstanceOf( \MediaWiki\ResourceLoader\FileModule::class, $loader->getModule( $name ) );
		}
		$this->assertSame(
			realpath( MW_INSTALL_PATH . '/extensions/PageFormsWikidebates/veforall/includes/VEForAllHooks.php' ),
			realpath( ( new \ReflectionClass( \VEForAll\VEForAllHooks::class ) )->getFileName() )
		);
		$this->assertSame( \VEForAll\ApiParsoidUtils::class, $GLOBALS['wgAPIModules']['veforall-parsoid-utils'] );
		$this->assertTrue( wfMessage( 'veforall-switch-editor-tool-title' )->inLanguage( 'fr' )->exists() );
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

	/**
	 * Exercise the real Page Forms query serialization and actual Core reader
	 * together, without a stored search template or a mock parser function.
	 * The French names and arguments match the two live RunQuery forms.
	 */
	public function testNativeMetadataQueryFormsWithoutStoredTemplate(): void {
		global $wgPageFormsFormPrinter, $wgOut;
		\OOUI\Theme::setSingleton( new \OOUI\BlankTheme() );
		$this->setTemporaryHook(
			'PageForms::UserCanEditPage',
			static function ( $title, &$allowed ) {
				$allowed = true;
			}
		);
		$services = \MediaWiki\MediaWikiServices::getInstance();
		$title = \MediaWiki\Title\Title::newFromText( 'WD native query form result' );
		$this->insertPage( 'Template:Argument',
			'<includeonly>[[Category:Arguments]][[Category:WD Metadata section]]</includeonly>' );
		$this->insertPage( 'WD native query first',
			'{{Argument|keywords=wd-query,wd-one|bibliography={{Bibliographical reference|authors=Ada Lovelace|work=Book, complete}}}}' );
		$this->insertPage( 'WD native query second',
			'{{Argument|keywords=wd-query,wd-two|bibliography={{Bibliographical reference|authors=Grace Hopper|work=Another book}}}}' );
		\MediaWiki\Deferred\DeferredUpdates::doUpdates();
		$context = \MediaWiki\Context\RequestContext::getMain();
		$previousRequest = $context->getRequest();
		$previousTitle = $context->getTitle();
		$wgOut->getContext()->setTitle( $title );
		$this->setMwGlobals( [ 'wgTitle' => $title ] );
		try {
			foreach ( [ 'Recherche avancée' => 'native-advanced',
				'Recherche par mots-clés' => 'native-keywords' ] as $name => $mode ) {
				$this->assertFalse( \MediaWiki\Title\Title::makeTitle( NS_TEMPLATE, $name )->exists() );
				$form = "{{{for template|$name|query function=#wksearch:$mode}}}\n" .
					"{{{field|type|mandatory|input type=radiobutton|values=Arguments, Débats|default=Débats}}}\n" .
					"{{{field|rubriques|input type=checkboxes|values=WD Metadata section|hide select all}}}\n" .
					"{{{field|mots-clés|input type=tokens|values from page metadata=keywords}}}\n" .
					"{{{field|auteurs|input type=tokens|values from page metadata=authors}}}\n" .
					"{{{end template}}}\n{{{standard input|run query|label=Rechercher}}}";
				$request = new \MediaWiki\Request\FauxRequest( [
					'_run' => '',
					str_replace( ' ', '_', $name ) => [
						'type' => 'Arguments',
						'rubriques' => [ 'is_list' => 1, 'WD Metadata section' ],
						'mots-clés' => [ 'is_list' => 1, 'wd-query' ],
						'auteurs' => [ 'is_list' => 1, 'Ada Lovelace' ],
					],
				], false );
				$this->setMwGlobals( [ 'wgRequest' => $request ] );
				$context->setRequest( $request );
				[ $formHtml, $queryText ] = $wgPageFormsFormPrinter->formHTML(
					$form, true, false, null, null, 'WD native query form result', null,
					PFFormPrinter::CONTEXT_QUERY, [], $this->getTestUser()->getUser()
				);
				$this->assertStringStartsWith( '{{#wksearch:' . $mode, $queryText );
				$this->assertStringContainsString( 'wd-query', $queryText );
				$this->assertStringContainsString( 'Ada Lovelace', $queryText );
				$this->assertStringContainsString( 'page_metadata', $formHtml );
				$output = $services->getParserFactory()->create()->parse(
					$queryText, $title, \MediaWiki\Parser\ParserOptions::newFromAnon()
				);
				$doc = new \DOMDocument();
				$doc->loadHTML( '<meta charset="UTF-8">' . $output->getText(), LIBXML_NOERROR | LIBXML_NOWARNING );
				$xpath = new \DOMXPath( $doc );
				$links = $xpath->query( '//span[@class="hover-map"]/a' );
				$this->assertSame( 1, $links->length, $output->getText() );
				$this->assertSame( 'WD native query first', trim( $links->item( 0 )->textContent ) );
				$this->assertFalse( \MediaWiki\Title\Title::makeTitle( NS_TEMPLATE, $name )->exists() );
				if ( $mode === 'native-keywords' ) {
					$this->assertStringContainsString( '>wd-two</a>', $output->getText(),
						'Related links keep the historical omission of author filter' );
				}
			}
		} finally {
			$context->setRequest( $previousRequest );
			$context->setTitle( $previousTitle );
		}
	}
}
