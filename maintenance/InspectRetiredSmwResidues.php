<?php

use MediaWiki\Maintenance\Maintenance;
use MediaWiki\MediaWikiServices;
use Wikimedia\Rdbms\IDatabase;
use Wikimedia\Rdbms\ILoadBalancer;

require_once ( getenv( 'MW_INSTALL_PATH' ) ?: dirname( __DIR__ ) ) . '/maintenance/Maintenance.php';

/**
 * Read-only post-retirement inventory, including old Wikidebates cache
 * tables that are NOT SMW SQLStore tables. Never deletes or restores data.
 */
final class InspectRetiredSmwResidues extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Read-only inventory of retired SMW and historic Wikidebates cache storage' );
		$this->addOption( 'language', 'Expected wiki language', true, true );
	}

	public function execute() {
		$lang = $this->getOption( 'language' );
		$services = MediaWikiServices::getInstance();
		$config = $services->getMainConfig();
		if ( PHP_SAPI !== 'cli' || !in_array( $lang, [ 'fr', 'en', 'de', 'es', 'it', 'pt' ], true ) ||
			$services->getContentLanguage()->getCode() !== $lang ||
			$config->get( 'DBname' ) !== $lang . 'wikidebates' ||
			$config->get( 'DBtype' ) !== 'mysql' || $config->get( 'DBprefix' ) !== '' ) {
			throw new RuntimeException( 'Unexpected wiki/database' );
		}
		$db = $services->getDBLoadBalancer()->getConnection(
			ILoadBalancer::DB_PRIMARY, [], false, ILoadBalancer::CONN_TRX_AUTOCOMMIT );
		if ( $db->getType() !== 'mysql' || $db->getReferenceRole() !== ILoadBalancer::DB_PRIMARY ||
			$db->trxLevel() || $db->getFlag( IDatabase::DBO_TRX ) ) {
			throw new RuntimeException( 'Fresh primary required' );
		}
		$actual = $db->query( 'SELECT DATABASE() AS db', __METHOD__ )->fetchObject();
		if ( !$actual || $actual->db !== $lang . 'wikidebates' ) {
			throw new RuntimeException( 'Connected database differs' );
		}
		$registry = \ExtensionRegistry::getInstance();
		$loaded = [];
		foreach ( [ 'SemanticMediaWiki', 'SemanticResultFormats', 'SemanticExtraSpecialProperties', 'Maps' ] as $name ) {
			if ( $registry->isLoaded( $name ) ) {
				$loaded[] = $name;
			}
		}
		if ( defined( 'SMW_VERSION' ) && !in_array( 'SemanticMediaWiki', $loaded, true ) ) {
			$loaded[] = 'SMW_VERSION';
		}
		$retired = $legacy = [];
		foreach ( $db->query( "SELECT TABLE_NAME AS name, TABLE_TYPE AS kind
			FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()
			AND (LEFT(TABLE_NAME,4) IN ('smw_','srf_') OR LEFT(TABLE_NAME,6)='sespg_'
				OR LEFT(TABLE_NAME,5)='maps_' OR LEFT(TABLE_NAME,7)='wd_smw_')
			ORDER BY TABLE_NAME", __METHOD__ ) as $row ) {
			if ( str_starts_with( $row->name, 'wd_smw_' ) ) {
				$legacy[$row->name] = $row->kind;
			} else {
				$retired[$row->name] = $row->kind;
			}
		}
		$jobs = [];
		if ( $db->tableExists( 'job', __METHOD__ ) ) {
			foreach ( $db->query( 'SELECT job_cmd AS type, COUNT(*) AS n FROM job GROUP BY job_cmd', __METHOD__ ) as $row ) {
				if ( preg_match( '/^(smw|srf|sespg?|maps)([._:-]|$)/i', $row->type ) ||
					$row->type === 'wikidebatesSemanticCachePurge' ) {
					$jobs[$row->type] = (int)$row->n;
				}
			}
		}
		$this->output( json_encode( [
			'event' => 'retired-smw-residues', 'language' => $lang,
			'loaded' => $loaded, 'extension_tables' => $retired,
			'legacy_wikidebates_cache_tables' => $legacy, 'sql_jobs' => $jobs,
			'inventory_only' => true
		], JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES ) . "\n" );
	}
}

$maintClass = InspectRetiredSmwResidues::class;
require_once RUN_MAINTENANCE_IF_MAIN;
