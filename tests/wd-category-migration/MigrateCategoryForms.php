<?php

declare(strict_types=1);

use MediaWiki\CommentStore\CommentStoreComment;
use MediaWiki\Content\WikitextContent;
use MediaWiki\Deferred\DeferredUpdates;
use MediaWiki\MediaWikiServices;
use MediaWiki\Revision\RevisionRecord;
use MediaWiki\Revision\SlotRecord;
use MediaWiki\Title\Title;
use MediaWiki\User\User;
use MediaWiki\WikiMap\WikiMap;
use Wikimedia\Rdbms\IDBAccessObject;

require_once __DIR__ . '/CategoryFormMigrationPlan.php';
require_once ( getenv( 'MW_INSTALL_PATH' ) ?: dirname( __DIR__, 2 ) ) . '/maintenance/Maintenance.php';

final class MigrateCategoryForms extends Maintenance {
	private const HASHES = [
		'includes/PF_FormField.php' => '4f85693ee90037f14749b722c19a0c757e0d534f3d6bf6b6df3e2725f8023144',
		'includes/forminputs/PF_TokensInput.php' => '2e2991c9298f9a09f5fb3ccb848b0c22d425916143bcc45cc1212d623fe85e7f',
		'includes/forminputs/PF_ComboBoxInput.php' => '2cf40fef31a4165775a129e6cd1552013967e8c8c6057ec402407df46f5c6756',
		'libs/PF_ComboBoxInput.js' => '34e654a7573a9ad7be3e67ece9b84bdadc67a26e8d3afc441ad4f3c657e6f708',
		'libs/PF_drafts.js' => '5b6d707697b98d04e3f314a01dcb33f7cc4858ff8a52cf64d82b428d7e5238dc',
		'libs/PF_formSubmission.js' => 'ea865fa0a40392bf834c88110c0476709a8a07d08ae801243de8a5c76594d752',
		'libs/ext.pf.select2.base.js' => 'd0d46e254280648aa4925e06e3dec1fd65a119d060236c2ce62b73d8b1fc3bdd',
		'libs/ext.pf.select2.tokens.js' => 'ae629ebdbf699bf676cf95c364ecea2d0053cb7fd208987015380e379abd31f2',
	];

	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Preview, apply or restore only the four reviewed relation form fields per wiki.' );
		foreach ( [
			'preview' => 'New private backup/plan file',
			'apply' => 'Reviewed backup/plan file',
			'restore' => 'Reviewed backup/plan file',
			'approve' => 'SHA-256 of exact reviewed plan',
			'actor' => 'Existing registered editor',
			'journal' => 'New apply journal, or existing journal for restore',
			'journal-approve' => 'SHA-256 of reviewed apply journal for restore',
		] as $name => $description ) {
			$this->addOption( $name, $description, false, true );
		}
		$this->addOption( 'write', 'Explicitly permit guarded writes' );
	}

	private function identity(): array {
		$lang = MediaWikiServices::getInstance()->getContentLanguage()->getCode();
		$manifest = json_decode( file_get_contents( __DIR__ . '/manifest.json' ), true, 32, JSON_THROW_ON_ERROR );
		if ( !in_array( $lang, [ 'fr', 'en' ], true ) || count( $manifest['wikis'][$lang] ?? [] ) !== 4 ||
			!defined( 'PF_NS_FORM' ) || PF_NS_FORM !== 106 ) {
			throw new RuntimeException( 'Expected a FR/EN wiki with Page Forms namespace 106' );
		}
		return [ $lang, WikiMap::getCurrentWikiId(), $manifest['wikis'][$lang] ];
	}

	private function current( string $name ): array {
		$services = MediaWikiServices::getInstance();
		$title = Title::makeTitle( PF_NS_FORM, $name );
		$revision = $services->getRevisionLookup()->getRevisionByTitle( $title, 0, IDBAccessObject::READ_LATEST );
		$anon = $services->getUserFactory()->newAnonymous();
		if ( !$revision || $revision->getVisibility() !== 0 ||
			!$services->getPermissionManager()->userCan( 'read', $anon, $title ) ) {
			throw new RuntimeException( 'Unavailable form: ' . $name );
		}
		$content = $revision->getContent( SlotRecord::MAIN, RevisionRecord::FOR_PUBLIC );
		if ( !$content instanceof WikitextContent || $content->isRedirect() ) {
			throw new RuntimeException( 'Not a public wikitext form: ' . $name );
		}
		return [
			'page_id' => (int)$revision->getPageId(),
			'revision_id' => (int)$revision->getId(),
			'old_source' => $content->getText(),
			'old_sha256' => hash( 'sha256', $content->getText() ),
		];
	}

	private function snapshot(): array {
		[ $lang, $wiki, $forms ] = $this->identity();
		$pages = [];
		foreach ( $forms as $name => $expected ) {
			$old = $this->current( $name );
			$next = CategoryFormMigrationPlan::transform( $old['old_source'], $expected );
			$pages[$name] = $old + $next + [
				'new_sha256' => hash( 'sha256', $next['new_source'] ),
				'reference_unchanged' => $old['revision_id'] === $expected['reference_revision'] &&
					hash_equals( $old['old_sha256'], $expected['reference_sha256'] ),
			];
		}
		return [ 'version' => 1, 'wiki' => $wiki, 'language' => $lang, 'pages' => $pages ];
	}

	private function openPrivate( string $path ) {
		umask( 0077 );
		$handle = fopen( $path, 'xb' );
		if ( !$handle ) {
			throw new RuntimeException( 'Output file must be new: ' . $path );
		}
		return $handle;
	}

	private function persist( $handle, string $data ): void {
		if ( fwrite( $handle, $data ) !== strlen( $data ) || !fflush( $handle ) || !fsync( $handle ) ) {
			throw new RuntimeException( 'Incomplete backup or journal write' );
		}
	}

	private function encode( array $value, bool $pretty = false ): string {
		return json_encode( $value, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES |
			( $pretty ? JSON_PRETTY_PRINT : 0 ) ) . "\n";
	}

	private function approvedFile( string $path, string $hash ): string {
		$size = filesize( $path );
		if ( $size === false || $size < 1 || $size > 2 * 1024 * 1024 ) {
			throw new RuntimeException( 'Invalid reviewed file size' );
		}
		$data = file_get_contents( $path );
		if ( $data === false || !hash_equals( hash( 'sha256', $data ), $hash ) ) {
			throw new RuntimeException( 'Reviewed file checksum mismatch' );
		}
		return $data;
	}

	private function verifyEmitter(): void {
		$root = dirname( ( new ReflectionClass( PFFormField::class ) )->getFileName(), 2 );
		foreach ( self::HASHES as $path => $hash ) {
			if ( !is_file( $root . '/' . $path ) || !hash_equals( $hash, hash_file( 'sha256', $root . '/' . $path ) ) ) {
				throw new RuntimeException( 'Exact phase-2 emitter not installed: ' . $path );
			}
		}
	}

	private function actor(): User {
		$services = MediaWikiServices::getInstance();
		if ( !$this->hasOption( 'write' ) || !$this->hasOption( 'actor' ) ||
			$services->getReadOnlyMode()->isReadOnly() ) {
			throw new RuntimeException( 'Writes require --write, --actor and a writable wiki' );
		}
		$user = $services->getUserFactory()->newFromName( $this->getOption( 'actor' ) );
		if ( !$user || !$user->isRegistered() ) {
			throw new RuntimeException( 'Use an existing registered editor' );
		}
		return $user;
	}

	private function checkEdit( string $name, User $actor ): void {
		$permissions = MediaWikiServices::getInstance()->getPermissionManager();
		$title = Title::makeTitle( PF_NS_FORM, $name );
		if ( !$permissions->userCan( 'read', $actor, $title ) || !$permissions->userCan( 'edit', $actor, $title ) ) {
			throw new RuntimeException( 'Permission denied: ' . $name );
		}
	}

	private function save( string $name, array $action, User $actor, string $summary ): int {
		$services = MediaWikiServices::getInstance();
		$this->checkEdit( $name, $actor );
		$title = Title::makeTitle( PF_NS_FORM, $name );
		$page = $services->getWikiPageFactory()->newFromID( $action['page_id'], IDBAccessObject::READ_LATEST );
		if ( !$page || !$page->getTitle()->equals( $title ) || $page->isRedirect() ) {
			throw new RuntimeException( 'Page identity changed: ' . $name );
		}
		$updater = $page->newPageUpdater( $actor );
		$parent = $updater->grabParentRevision();
		$content = $parent?->getContent( SlotRecord::MAIN, RevisionRecord::FOR_PUBLIC );
		if ( !$parent || (int)$parent->getId() !== $action['revision_id'] ||
			$parent->getVisibility() !== 0 || !$content instanceof WikitextContent ||
			!hash_equals( $action['old_sha256'], hash( 'sha256', $content->getText() ) ) ) {
			throw new RuntimeException( 'Concurrent edit: ' . $name );
		}
		$flags = EDIT_UPDATE | EDIT_INTERNAL;
		$updater->setContent( SlotRecord::MAIN, new WikitextContent( $action['new_source'] ) );
		$prepared = $updater->prepareUpdate( $flags );
		$preparedContent = $prepared->getRevision()->getContent( SlotRecord::MAIN );
		if ( $prepared->isRedirect() || !$preparedContent instanceof WikitextContent ||
			!hash_equals( $action['new_sha256'], hash( 'sha256', $preparedContent->getText() ) ) ) {
			throw new RuntimeException( 'Pre-save transformation changed reviewed source: ' . $name );
		}
		// Check the primary again after preparing the content.
		$live = $this->current( $name );
		if ( $live['page_id'] !== $action['page_id'] || $live['revision_id'] !== $action['revision_id'] ||
			!hash_equals( $action['old_sha256'], $live['old_sha256'] ) ) {
			throw new RuntimeException( 'Live page changed: ' . $name );
		}
		$this->checkEdit( $name, $actor );
		$new = $updater->saveRevision( CommentStoreComment::newUnsavedComment( $summary ), $flags );
		if ( !$updater->wasSuccessful() || !$updater->wasRevisionCreated() || !$new ) {
			throw new RuntimeException( 'Save refused: ' . $name );
		}
		$saved = $new->getContent( SlotRecord::MAIN );
		if ( !$saved instanceof WikitextContent || !hash_equals( $action['new_sha256'], hash( 'sha256', $saved->getText() ) ) ) {
			throw new RuntimeException( 'Unexpected saved content: ' . $name );
		}
		$services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
		return (int)$new->getId();
	}

	private function drain(): void {
		DeferredUpdates::doUpdates();
		MediaWikiServices::getInstance()->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
	}

	private function apply( array $plan, string $planHash ): void {
		$this->verifyEmitter();
		$actor = $this->actor();
		if ( $plan !== $this->snapshot() || !$this->hasOption( 'journal' ) ) {
			throw new RuntimeException( 'Plan changed or no new journal specified. No edits made.' );
		}
		foreach ( $plan['pages'] as $name => $action ) {
			if ( $action['status'] === 'ready' ) {
				$this->checkEdit( $name, $actor );
			}
		}
		$journal = $this->openPrivate( $this->getOption( 'journal' ) );
		try {
			$this->persist( $journal, $this->encode( [ 'wiki' => $plan['wiki'], 'plan_sha256' => $planHash ] ) );
			foreach ( $plan['pages'] as $name => $action ) {
				if ( $action['status'] !== 'ready' ) {
					continue;
				}
				$revision = $this->save( $name, $action, $actor, $plan['language'] === 'fr'
					? 'Autocomplétion des arguments par catégorie native' : 'Use native category autocomplete for arguments' );
				$this->persist( $journal, $this->encode( [ 'name' => $name, 'revision_id' => $revision ] ) );
				$this->output( "$name: revision $revision\n" );
				$this->drain();
			}
		} finally {
			fclose( $journal );
		}
	}

	private function restore( array $plan, string $planHash ): void {
		$actor = $this->actor();
		[ $lang, $wiki, $forms ] = $this->identity();
		if ( $plan['wiki'] !== $wiki || $plan['language'] !== $lang ||
			array_keys( $plan['pages'] ) !== array_keys( $forms ) ||
			!$this->hasOption( 'journal' ) || !$this->hasOption( 'journal-approve' ) ) {
			throw new RuntimeException( 'Wrong wiki or missing approved journal' );
		}
		$bytes = $this->approvedFile( $this->getOption( 'journal' ), $this->getOption( 'journal-approve' ) );
		$rows = array_map( static fn ( string $line ): array => json_decode( $line, true, 32, JSON_THROW_ON_ERROR ),
			explode( "\n", rtrim( $bytes, "\n" ) ) );
		if ( array_shift( $rows ) !== [ 'wiki' => $wiki, 'plan_sha256' => $planHash ] ) {
			throw new RuntimeException( 'Journal does not match backup' );
		}
		$actions = [];
		foreach ( $rows as $row ) {
			$name = $row['name'] ?? '';
			$old = $plan['pages'][$name] ?? null;
			if ( !$old || isset( $actions[$name] ) || $old['status'] !== 'ready' ||
				CategoryFormMigrationPlan::transform( $old['old_source'], $forms[$name] )['new_source'] !== $old['new_source'] ||
				!hash_equals( $old['old_sha256'], hash( 'sha256', $old['old_source'] ) ) ||
				!hash_equals( $old['new_sha256'], hash( 'sha256', $old['new_source'] ) ) ) {
				throw new RuntimeException( 'Invalid backup/journal entry' );
			}
			$live = $this->current( $name );
			if ( $live['page_id'] !== $old['page_id'] || $live['revision_id'] !== $row['revision_id'] ||
				!hash_equals( $live['old_sha256'], $old['new_sha256'] ) ) {
				throw new RuntimeException( 'Later edit or identity change; restore refused: ' . $name );
			}
			$this->checkEdit( $name, $actor );
			$actions[$name] = $live + [ 'new_source' => $old['old_source'], 'new_sha256' => $old['old_sha256'] ];
		}
		foreach ( $actions as $name => $action ) {
			$revision = $this->save( $name, $action, $actor, $lang === 'fr'
				? 'Restauration du champ de formulaire précédent' : 'Restore previous form field' );
			$this->output( "$name: restored revision $revision\n" );
			$this->drain();
		}
	}

	public function execute() {
		$modes = array_values( array_filter( [ 'preview', 'apply', 'restore' ], fn ( $mode ) => $this->hasOption( $mode ) ) );
		if ( count( $modes ) !== 1 ) {
			throw new RuntimeException( 'Choose exactly one mode' );
		}
		$mode = $modes[0];
		$path = $this->getOption( $mode );
		if ( $mode === 'preview' ) {
			if ( $this->hasOption( 'write' ) ) {
				throw new RuntimeException( 'Preview never writes wiki revisions' );
			}
			$plan = $this->snapshot();
			$bytes = $this->encode( $plan, true );
			$handle = $this->openPrivate( $path );
			try {
				$this->persist( $handle, $bytes );
			} finally {
				fclose( $handle );
			}
			foreach ( $plan['pages'] as $name => $row ) {
				$this->output( "$name: {$row['status']}, revision {$row['revision_id']}, reference " .
					( $row['reference_unchanged'] ? 'unchanged' : 'changed; review full diff' ) . "\n" );
			}
			$this->output( 'No wiki edits. SHA-256: ' . hash( 'sha256', $bytes ) . "\n" );
			return;
		}
		$hash = $this->getOption( 'approve', '' );
		$bytes = $this->approvedFile( $path, $hash );
		$plan = json_decode( $bytes, true, 32, JSON_THROW_ON_ERROR );
		if ( $mode === 'apply' ) {
			$this->apply( $plan, $hash );
		} else {
			$this->restore( $plan, $hash );
		}
	}
}

$maintClass = MigrateCategoryForms::class;
require_once RUN_MAINTENANCE_IF_MAIN;
