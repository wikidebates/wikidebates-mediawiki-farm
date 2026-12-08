<?php

use MediaWiki\MediaWikiServices;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphChangeJournal;
use Wikimedia\Rdbms\IDatabase;
use Wikimedia\Rdbms\ILoadBalancer;

require_once __DIR__ . '/Maintenance.php';
require_once __DIR__ . '/WikidebatesSmwStorage.php';

/** CLI only. Never reactivate SMW to remove its obsolete SQL storage. */
final class RetireSmwTables extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Inventory, back up or remove disabled SMW SQL tables' );
		$this->addOption( 'language', 'Expected wiki language', true, true );
		$this->addOption( 'phase', 'inventory, retire-jobs, backup, verify or drop', true, true );
		$this->addOption( 'directory', 'Private backup directory', false, true );
		$this->addOption( 'confirm', 'Explicit backup/drop authorization', false, true );
		$this->addOption( 'legacy-cache', 'Only the retired Wikidebates cache tables; never delete jobs' );
	}

	public function execute() {
		umask( 0077 );
		$lang = $this->getOption( 'language' );
		$phase = $this->getOption( 'phase' );
		$legacyCache = $this->hasOption( 'legacy-cache' );
		if ( $legacyCache && $phase === 'retire-jobs' ) {
			throw new RuntimeException( 'Legacy cache retirement never deletes jobs' );
		}
		$services = MediaWikiServices::getInstance();
		$config = $services->getMainConfig();
		$dbName = $lang . 'wikidebates';
		if ( PHP_SAPI !== 'cli' || !in_array( $lang, [ 'fr', 'en', 'de', 'es', 'it', 'pt' ], true ) ||
			!in_array( $phase, [ 'inventory', 'retire-jobs', 'backup', 'verify', 'drop' ], true ) ||
			$services->getContentLanguage()->getCode() !== $lang || $config->get( 'DBname' ) !== $dbName ||
			$config->get( 'DBtype' ) !== 'mysql' || $config->get( 'DBprefix' ) !== '' ||
			$config->get( 'DBserver' ) !== 'localhost' ) {
			throw new RuntimeException( 'Unexpected wiki, database or phase' );
		}
		$db = $services->getDBLoadBalancer()->getConnection(
			ILoadBalancer::DB_PRIMARY, [], false, ILoadBalancer::CONN_TRX_AUTOCOMMIT );
		if ( $db->getType() !== 'mysql' || $db->getReferenceRole() !== ILoadBalancer::DB_PRIMARY ||
			$db->trxLevel() || $db->getFlag( IDatabase::DBO_TRX ) ) {
			throw new RuntimeException( 'Fresh MariaDB primary connection required' );
		}
		$query = static function ( string $sql ) use ( $db ): array {
			$flags = IDatabase::QUERY_NO_RETRY;
			if ( str_starts_with( $sql, 'DROP TABLE ' ) ) {
				$flags |= IDatabase::QUERY_CHANGE_SCHEMA;
			}
			$result = $db->query( $sql, __METHOD__, $flags );
			$rows = [];
			if ( is_iterable( $result ) ) {
				foreach ( $result as $row ) {
					$rows[] = (array)$row;
				}
			}
			return $rows;
		};
		$server = $query( 'SELECT DATABASE() AS db, @@socket AS socket, @@hostname AS host,
			@@port AS port, @@server_id AS server_id' )[0] ?? [];
		if ( ( $server['db'] ?? null ) !== $dbName ) {
			throw new RuntimeException( 'Connected database differs' );
		}
		$identity = hash( 'sha256', json_encode( $server, JSON_THROW_ON_ERROR ) );
		$storage = new WikidebatesSmwStorage( $query, $dbName, $identity, $legacyCache );
		$inventory = $storage->inventory();
		$registry = \ExtensionRegistry::getInstance();
		$loaded = [];
		foreach ( $registry->getAllThings() as $name => $info ) {
			if ( in_array( strtolower( preg_replace( '/[^a-zA-Z0-9]/', '', $name ) ),
				[ 'semanticmediawiki', 'semanticresultformats', 'semanticextraspecialproperties', 'maps' ], true ) ) {
				$loaded[] = $name;
			}
		}
		if ( defined( 'SMW_VERSION' ) && !in_array( 'SemanticMediaWiki', $loaded, true ) ) {
			$loaded[] = 'SMW_VERSION';
		}
		$jobs = [];
		if ( $db->tableExists( 'job', __METHOD__ ) ) {
			foreach ( $query( "SELECT job_cmd AS type, COUNT(*) AS n FROM job GROUP BY job_cmd" ) as $job ) {
				if ( preg_match( '/^(smw|srf|sespg?|maps)([._:-]|$)/i', $job['type'] ) ) {
					$jobs[$job['type']] = (int)$job['n'];
				}
			}
		}
		$native = in_array( $lang, [ 'fr', 'en' ], true ) && $registry->isLoaded( 'Wikidebates' ) &&
			GraphReadReview::enabled() && GraphReadReview::configuredContract( $lang ) !== null;
		$nativeTables = true;
		foreach ( [ 'wk_argument_graph_change', 'wk_argument_graph_page', 'wk_argument_graph_edge' ] as $table ) {
			$nativeTables = $nativeTables && $db->tableExists( $table, __METHOD__ );
		}
		$fence = $native && $nativeTables && GraphChangeJournal::matchesFence(
			$db, GraphReadReview::configuredContract( $lang ), time() );
		$this->output( json_encode( [
			'event' => 'smw-inventory', 'language' => $lang, 'database' => $dbName,
			'loaded' => $loaded, 'sql_jobs' => $jobs, 'native_reader' => $native,
			'native_tables' => $nativeTables, 'native_fence' => $fence, ...$inventory
		], JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES ) . "\n" );
		if ( $phase === 'inventory' ) {
			return;
		}
		$expectedConfirmation = match ( $phase ) {
			'retire-jobs' => 'archive-disabled-smw-update-jobs',
			'backup' => 'backup-disabled-smw-storage',
			default => 'drop-backed-up-smw-storage',
		};
		if ( $legacyCache ) {
			$expectedConfirmation .= '-legacy-cache';
		}
		$blockingJobs = $phase === 'retire-jobs' ? array_diff_key( $jobs, [ 'smw.update' => true ] ) : $jobs;
		if ( $loaded || $blockingJobs || !$native || !$nativeTables || $inventory['unknown'] ||
			getenv( 'WD_FARM_DEPLOY_LOCK_MODE' ) !== 'exclusive' ||
			$this->getOption( 'confirm' ) !== $expectedConfirmation ) {
			throw new RuntimeException( 'Retirement prerequisites not satisfied; inspect the inventory' );
		}
		$directory = WikidebatesSmwStorage::privateDirectory( $this->getOption( 'directory', '' ) );
		$web = realpath( '/home/users/webmaster/www' );
		if ( $web === false || $directory === $web || str_starts_with( $directory, $web . '/' ) ) {
			throw new RuntimeException( 'Backup must be outside the web tree' );
		}
		if ( $phase === 'retire-jobs' ) {
			$result = $jobs ? $storage->retireUpdateJobs( $directory, static function ( Closure $operation ) use ( $db ) {
				return $db->doAtomicSection( __METHOD__, $operation, IDatabase::ATOMIC_CANCELABLE );
			} ) : [ 'removed' => 0, 'archive' => null ];
		} elseif ( $phase === 'backup' ) {
			$receipt = $storage->backup( $directory, $config->get( 'DBuser' ),
				$config->get( 'DBpassword' ), $server['socket'] );
			$result = [ 'backed_up' => array_keys( $receipt['tables'] ), 'dump_sha256' => $receipt['dump_sha256'] ];
		} else {
			$result = $storage->drop( $directory, $phase === 'drop' );
		}
		$this->output( json_encode( [ 'event' => 'smw-' . $phase, 'language' => $lang, ...$result ],
			JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES ) . "\n" );
	}
}

$maintClass = RetireSmwTables::class;
require_once RUN_MAINTENANCE_IF_MAIN;
