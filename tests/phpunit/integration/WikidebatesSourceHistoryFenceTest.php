<?php

use MediaWiki\Title\Title;

/**
 * Native mutation boundary for the farm's untracked interface-source fence.
 * The installed Core owns the actual marker; here a hook observes and vetoes
 * the operation to prove that the backend honors withdrawal before mutation.
 *
 * @group Database
 * @covers \MediaWiki\Page\MovePage
 * @covers \MediaWiki\Page\MergeHistory
 */
class WikidebatesSourceHistoryFenceTest extends MediaWikiIntegrationTestCase {
	private const HOOK = 'WikidebatesBeforeSourceVisibilityReduction';
	private const ERROR = 'wikidebates-file-security-fence-unavailable';

	public function testNativeGuardCapabilities(): void {
		$this->assertSame( 1, \MediaWiki\Page\MovePage::WIKIDEBATES_SOURCE_HISTORY_GUARD_VERSION );
		$this->assertSame( 1, \MediaWiki\Page\MergeHistory::WIKIDEBATES_SOURCE_HISTORY_GUARD_VERSION );
	}

	private function revisionOwner( int $revision ): int {
		return (int)$this->getDb()->newSelectQueryBuilder()
			->select( 'rev_page' )
			->from( 'revision' )
			->where( [ 'rev_id' => $revision ] )
			->caller( __METHOD__ )->fetchField();
	}

	private function pageNamespace( int $id ): int {
		return (int)$this->getDb()->newSelectQueryBuilder()
			->select( 'page_namespace' )
			->from( 'page' )
			->where( [ 'page_id' => $id ] )
			->caller( __METHOD__ )->fetchField();
	}

	public static function provideMoveNamespaces(): array {
		return [
			'interface leaves guarded domain' => [ NS_MEDIAWIKI, NS_PROJECT, true ],
			'ordinary cross-namespace move' => [ NS_MAIN, NS_PROJECT, false ],
			'interface stays guarded' => [ NS_MEDIAWIKI, NS_MEDIAWIKI, false ],
		];
	}

	/**
	 * @dataProvider provideMoveNamespaces
	 */
	public function testNativeMove( int $sourceNs, int $destNs, bool $guarded ): void {
		$source = Title::makeTitle( $sourceNs, 'Wd source history fence move' );
		$dest = Title::makeTitle( $destNs, 'Wd source history fence move target' );
		$id = $this->insertPage( $source, 'Disposable original message.' )['id'];
		$revision = $this->getServiceContainer()->getRevisionStore()->getFirstRevision( $source )->getId();
		$calls = [];
		$allow = false;
		$this->setTemporaryHook( self::HOOK, function ( int $namespace ) use ( &$calls, &$allow, $id, $sourceNs, $revision ) {
			$calls[] = $namespace;
			$this->assertSame( $sourceNs, $this->pageNamespace( $id ) );
			$this->assertSame( $id, $this->revisionOwner( $revision ) );
			return $allow;
		} );
		$factory = $this->getServiceContainer()->getMovePageFactory();
		$user = $this->getTestSysop()->getUser();
		if ( $guarded ) {
			$status = $factory->newMovePage( $source, $dest )->move( $user );
			$this->assertStatusError( self::ERROR, $status );
			$this->assertSame( [ $sourceNs ], $calls );
			$this->assertSame( $sourceNs, $this->pageNamespace( $id ) );
			$this->assertSame( $id, $this->revisionOwner( $revision ) );
			$this->assertFalse( $dest->exists() );
			$allow = true;
		}
		$status = $factory->newMovePage( $source, $dest )->move( $user );
		$this->assertStatusOK( $status );
		$this->assertSame( $guarded ? [ $sourceNs, $sourceNs ] : [], $calls );
		$this->assertSame( $destNs, $this->pageNamespace( $id ) );
		$this->assertSame( $id, $this->revisionOwner( $revision ) );
	}

	public static function provideMergeNamespaces(): array {
		return [
			'interface history leaves guarded domain' => [ NS_MEDIAWIKI, NS_PROJECT, true ],
			'file description history leaves guarded domain' => [ NS_FILE, NS_PROJECT, true ],
			'ordinary history merge' => [ NS_MAIN, NS_PROJECT, false ],
			'interface history stays guarded' => [ NS_MEDIAWIKI, NS_MEDIAWIKI, false ],
		];
	}

	/**
	 * @dataProvider provideMergeNamespaces
	 */
	public function testNativePartialMerge( int $sourceNs, int $destNs, bool $guarded ): void {
		$source = Title::makeTitle( $sourceNs, 'Wd source history fence merge.txt' );
		$dest = Title::makeTitle( $destNs, 'Wd source history fence merge target.txt' );
		$id = $this->insertPage( $source, 'Disposable original message.' )['id'];
		$first = $this->getServiceContainer()->getRevisionStore()->getFirstRevision( $source );
		$revision = $first->getId();
		$this->assertStatusOK( $this->editPage( $source, 'A later source revision remains.',
			'', NS_MAIN, $this->getTestSysop()->getAuthority() ) );
		$destId = $this->insertPage( $dest, 'Disposable destination.' )['id'];
		$limit = $first->getTimestamp() . '|' . $revision;
		$calls = [];
		$allow = false;
		$this->setTemporaryHook( self::HOOK, function ( int $namespace ) use ( &$calls, &$allow, $revision, $id ) {
			$calls[] = $namespace;
			$this->assertSame( $id, $this->revisionOwner( $revision ) );
			return $allow;
		} );
		$factory = $this->getServiceContainer()->getMergeHistoryFactory();
		$user = $this->getTestSysop()->getUser();
		if ( $guarded ) {
			$history = $factory->newMergeHistory( $source, $dest, $limit );
			$this->assertStatusError( self::ERROR, $history->merge( $user ) );
			$this->assertSame( [ $sourceNs ], $calls );
			$this->assertSame( $id, $this->revisionOwner( $revision ) );
			$allow = true;
		}
		$history = $factory->newMergeHistory( $source, $dest, $limit );
		$this->assertStatusOK( $history->merge( $user ) );
		$this->assertSame( 1, $history->getMergedRevisionCount() );
		$this->assertSame( $guarded ? [ $sourceNs, $sourceNs ] : [], $calls );
		$this->assertSame( $destId, $this->revisionOwner( $revision ) );
		$this->assertTrue( $source->exists() );
	}
}
