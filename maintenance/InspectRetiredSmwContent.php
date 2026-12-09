<?php

use MediaWiki\Maintenance\Maintenance;
use MediaWiki\Revision\RevisionRecord;
use MediaWiki\Content\TextContent;
use MediaWiki\Registration\ExtensionRegistry;
use Wikimedia\Rdbms\IDatabase;
use Wikimedia\Rdbms\ILoadBalancer;

if ( PHP_SAPI !== 'cli' ) {
	throw new RuntimeException( 'CLI only' );
}
require_once ( getenv( 'MW_INSTALL_PATH' ) ?: dirname( __DIR__ ) ) . '/maintenance/Maintenance.php';
require_once __DIR__ . '/WikidebatesSmwContentInventory.php';

final class InspectRetiredSmwContent extends Maintenance {
	private const LANGUAGES = [ 'fr', 'en', 'de', 'es', 'it', 'pt' ];

	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Read-only inventory of current semantic source and stored dependencies; no archival or edits' );
		$this->addOption( 'language', 'Expected production wiki language', true, true );
		$this->addOption( 'batch-size', 'Pages per primary database batch (1-1000)', false, true );
	}

	private function emit( array $row ): void {
		$this->output( json_encode( $row, JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE | JSON_THROW_ON_ERROR ) . "\n" );
	}

	private function identity( $row ): array {
		return [
			'page_id' => (int)$row->page_id, 'revision_id' => (int)$row->page_latest,
			'namespace' => (int)$row->page_namespace, 'dbkey' => $row->page_title,
			'redirect' => (bool)$row->page_is_redirect,
		];
	}

	private function walk( IDatabase $db, int $batch, callable $visit ): string {
		$hash = hash_init( 'sha256' );
		$after = 0;
		do {
			$rows = $db->newSelectQueryBuilder()->select( [
				'page_id', 'page_latest', 'page_namespace', 'page_title', 'page_is_redirect',
			] )->from( 'page' )->where( $db->expr( 'page_id', '>', $after ) )
				->orderBy( 'page_id' )->limit( $batch )->caller( __METHOD__ )->fetchResultSet();
			$count = 0;
			foreach ( $rows as $row ) {
				$count++;
				$after = (int)$row->page_id;
				$base = $this->identity( $row );
				hash_update( $hash, serialize( $base ) );
				$visit( $base );
			}
		} while ( $count === $batch );
		return hash_final( $hash );
	}

	/** Cached links complement lexical evidence; they can be stale. */
	private function stored( IDatabase $db, string $table, int|array $namespace, ?array $titles, array $nonincludable ): int {
		$prefix = $table === 'templatelinks' ? 'tl' : 'pl';
		$conditions = [ 'lt_namespace' => $namespace ];
		if ( $titles !== null ) {
			$conditions['lt_title'] = $titles;
		}
		$rows = $db->newSelectQueryBuilder()->select( [
			'page_id', 'page_latest', 'page_namespace', 'page_title', 'page_is_redirect', 'lt_namespace', 'lt_title',
		] )->from( $table )->join( 'linktarget', null, "lt_id = {$prefix}_target_id" )
			->join( 'page', null, "page_id = {$prefix}_from" )->where( $conditions )
			->orderBy( [ 'page_id', 'lt_namespace', 'lt_title' ] )->caller( __METHOD__ )->fetchResultSet();
		$n = 0;
		foreach ( $rows as $row ) {
			$this->emit( [
				'type' => 'stored_dependency', 'kind' => $table,
				'target_namespace' => (int)$row->lt_namespace, 'target_dbkey' => $row->lt_title,
				'nonincludable_archive' => WikidebatesSmwContentInventory::archived( (int)$row->page_namespace, $nonincludable ),
			] + $this->identity( $row ) );
			$n++;
		}
		return $n;
	}

	public function execute() {
		$lang = $this->getOption( 'language' );
		$batch = (int)$this->getOption( 'batch-size', 200 );
		$services = $this->getServiceContainer();
		$config = $services->getMainConfig();
		if ( !in_array( $lang, self::LANGUAGES, true ) || $batch < 1 || $batch > 1000 ||
			$services->getContentLanguage()->getCode() !== $lang ||
			$config->get( 'DBname' ) !== $lang . 'wikidebates' ||
			$config->get( 'DBtype' ) !== 'mysql' || $config->get( 'DBprefix' ) !== '' ) {
			throw new RuntimeException( 'Unexpected wiki/database or invalid batch size' );
		}
		foreach ( [ 'SemanticMediaWiki', 'SemanticResultFormats', 'SemanticExtraSpecialProperties', 'Maps' ] as $ext ) {
			if ( ExtensionRegistry::getInstance()->isLoaded( $ext ) ) {
				throw new RuntimeException( 'Retired extension still loaded: ' . $ext );
			}
		}
		if ( defined( 'SMW_VERSION' ) ) {
			throw new RuntimeException( 'SMW runtime still present' );
		}
		$db = $services->getDBLoadBalancer()->getConnection(
			ILoadBalancer::DB_PRIMARY, [], false, ILoadBalancer::CONN_TRX_AUTOCOMMIT
		);
		if ( $db->getType() !== 'mysql' || $db->getReferenceRole() !== ILoadBalancer::DB_PRIMARY ||
			$db->trxLevel() || $db->getFlag( IDatabase::DBO_TRX ) ) {
			throw new RuntimeException( 'Fresh primary required' );
		}
		$actual = $db->query( 'SELECT DATABASE() AS db', __METHOD__ )->fetchObject();
		if ( !$actual || $actual->db !== $lang . 'wikidebates' ) {
			throw new RuntimeException( 'Connected database differs' );
		}
		$nonincludable = array_map( 'intval', $config->get( 'NonincludableNamespaces' ) );
		$this->emit( [
			'type' => 'environment', 'language' => $lang, 'wiki' => $actual->db,
			'mediawiki' => MW_VERSION, 'php' => PHP_VERSION,
			'nonincludable_namespaces' => $nonincludable,
			'legacy_namespace_candidates' => WikidebatesSmwContentInventory::LEGACY_NAMESPACES,
			'inventory_only' => true,
		] );
		$lookup = $services->getRevisionLookup();
		$templates = [];
		$summary = [
			'type' => 'summary', 'language' => $lang, 'pages' => 0, 'slots' => 0,
			'namespace_counts' => [], 'legacy_namespace_pages' => 0,
			'nonarchive_signal_pages' => 0, 'archive_signal_pages' => 0,
			'example_only_pages' => 0, 'lexical_signals' => [], 'example_signals' => [],
			'candidate_templates' => 0, 'stored_dependencies' => 0,
			'unreadable' => 0, 'errors' => 0,
		];
		$before = $this->walk( $db, $batch, function ( array $base ) use (
			$lookup, $nonincludable, &$templates, &$summary
		): void {
			$summary['pages']++;
			$ns = $base['namespace'];
			$summary['namespace_counts'][$ns] = ( $summary['namespace_counts'][$ns] ?? 0 ) + 1;
			$base['nonincludable_archive'] = WikidebatesSmwContentInventory::archived( $ns, $nonincludable );
			if ( in_array( $ns, WikidebatesSmwContentInventory::LEGACY_NAMESPACES, true ) ) {
				$summary['legacy_namespace_pages']++;
				$this->emit( [ 'type' => 'legacy_namespace_page' ] + $base );
			}
			$lexical = $example = false;
			try {
				$revision = $lookup->getRevisionById( $base['revision_id'] );
				if ( !$revision || (int)$revision->getPageId() !== $base['page_id'] ||
					$revision->isDeleted( RevisionRecord::DELETED_TEXT ) || !$revision->getSlotRoles() ) {
					$summary['unreadable']++;
					$this->emit( [ 'type' => 'unreadable' ] + $base );
					return;
				}
				foreach ( $revision->getSlotRoles() as $role ) {
					$content = $revision->getContent( $role, RevisionRecord::FOR_PUBLIC );
					if ( !$content ) {
						$summary['unreadable']++;
						$this->emit( [ 'type' => 'unreadable', 'slot' => $role ] + $base );
						continue;
					}
					$source = $content instanceof TextContent ? $content->getText() : $content->serialize();
					if ( !is_string( $source ) ) {
						throw new RuntimeException( 'Nonserializable content' );
					}
					$summary['slots']++;
					$signals = WikidebatesSmwContentInventory::signals( $source );
					foreach ( [ 'lexical' => 'lexical_signals', 'example_or_comment' => 'example_signals' ] as $kind => $key ) {
						foreach ( $signals[$kind] as $signal ) {
							$summary[$key][$signal] = ( $summary[$key][$signal] ?? 0 ) + 1;
						}
					}
					if ( $signals['lexical'] || $signals['example_or_comment'] ) {
						$this->emit( [
							'type' => 'candidate', 'slot' => $role, 'model' => $content->getModel(),
							'signals' => $signals,
						] + $base );
					}
					$lexical = $lexical || (bool)$signals['lexical'];
					$example = $example || (bool)$signals['example_or_comment'];
					if ( $ns === NS_TEMPLATE && WikidebatesSmwContentInventory::templateCandidate( $signals ) ) {
						$templates[$base['dbkey']] = true;
					}
				}
			} catch ( Throwable $error ) {
				$summary['errors']++;
				$this->emit( [ 'type' => 'error', 'exception' => get_class( $error ) ] + $base );
			}
			if ( $lexical ) {
				$summary[$base['nonincludable_archive'] ? 'archive_signal_pages' : 'nonarchive_signal_pages']++;
			} elseif ( $example ) {
				$summary['example_only_pages']++;
			}
		} );
		$summary['candidate_templates'] = count( $templates );
		foreach ( [ 'templatelinks', 'pagelinks' ] as $table ) {
			$summary['stored_dependencies'] += $this->stored(
				$db, $table, WikidebatesSmwContentInventory::LEGACY_NAMESPACES, null, $nonincludable
			);
			foreach ( array_chunk( array_keys( $templates ), 100 ) as $titles ) {
				$summary['stored_dependencies'] += $this->stored( $db, $table, NS_TEMPLATE, $titles, $nonincludable );
			}
		}
		$after = $this->walk( $db, $batch, static function (): void {} );
		$summary['page_identity_sha256'] = $before;
		$summary['stable_page_identities'] = hash_equals( $before, $after );
		$summary['full_current_scan'] = $summary['stable_page_identities'] && !$summary['errors'] && !$summary['unreadable'];
		$summary['requires_manual_review'] = true;
		$summary['inventory_only'] = true;
		$this->emit( $summary );
		if ( !$summary['full_current_scan'] ) {
			$this->fatalError( 'Inventory incomplete or pages changed; preserve report and review before any edits.' );
		}
	}
}

$maintClass = InspectRetiredSmwContent::class;
require_once RUN_MAINTENANCE_IF_MAIN;
