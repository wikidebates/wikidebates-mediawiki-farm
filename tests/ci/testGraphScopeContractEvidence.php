<?php
/**
 * Execute exact native Core methods, with disposable synthetic services and
 * read-only database fixtures. No production config, FPM or SQL execution.
 */
namespace Wikimedia\Rdbms {
	interface IDatabase {
		public const DBO_TRX = 1;
	}
	interface ILoadBalancer {
		public const DB_PRIMARY = -1;
		public const CONN_TRX_AUTOCOMMIT = 1;
	}
	class DBError extends \RuntimeException {
	}
}
namespace MediaWiki {
	final class MediaWikiServices {
		public static $fixture;
		public static function getInstance() {
			return self::$fixture;
		}
	}
}
namespace {
	use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphDependencyMutationGuard as Guard;
	use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphNavigationCache;
	use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphNavigationReview;
	use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview;
	use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphScopedNavigationProof as Scope;
	use MediaWiki\MediaWikiServices;
	use Wikimedia\Rdbms\IDatabase;
	use Wikimedia\Rdbms\ILoadBalancer;

	function check( bool $value, string $label ): void {
		if ( !$value ) {
			throw new RuntimeException( 'FAILED: ' . $label );
		}
	}
	function refused( callable $call, string $label ): void {
		try {
			$call();
		} catch ( RuntimeException $error ) {
			return;
		}
		throw new RuntimeException( 'NOT REFUSED: ' . $label );
	}
	// The native semantic fence also checks unused templates.
	define( 'NS_TEMPLATE', 10 );
	check( PHP_SAPI === 'cli' && PHP_MAJOR_VERSION === 8 && PHP_MINOR_VERSION === 4 &&
		count( $argv ) === 2, 'PHP 8.4 and exact Core fixture' );
	$core = realpath( $argv[1] );
	check( is_string( $core ), 'Core fixture' );
	foreach ( [ 'GraphStore', 'GraphCandidate', 'GraphChangeJournal', 'GraphNavigationReview', 'GraphNavigationCache',
		'GraphReadReview', 'GraphScopedNavigationProof', 'GraphDependencyMutationGuard' ] as $class ) {
		require_once $core . '/src/ArgumentGraph/' . $class . '.php';
	}
	require_once __DIR__ . '/../../maintenance/GraphScopeContractEvidence.php';

	final class ConfigFixture {
		public array $values;
		public function get( string $name ): mixed {
			check( array_key_exists( $name, $this->values ), 'known config key' );
			return $this->values[$name];
		}
	}
	final class ResultFixture extends ArrayIterator {
		public function fetchRow() {
			$row = $this->current();
			return $row ? (array)$row : false;
		}
		public function fetchObject() {
			return $this->current() ?: false;
		}
	}
	final class SelectFixture {
		private mixed $fields;
		private string $table;
		private mixed $conditions;
		public function __construct( private DbFixture $db ) {
		}
		public function select( mixed $fields ): self {
			$this->fields = $fields;
			return $this;
		}
		public function from( string $table ): self {
			$this->table = $table;
			return $this;
		}
		public function where( mixed $conditions ): self {
			$this->conditions = $conditions;
			return $this;
		}
		public function caller( string $caller ): self {
			return $this;
		}
		public function orderBy( mixed $fields ): self {
			return $this;
		}
		public function limit( int $limit ): self {
			check( $limit === 1, 'bounded pending read' );
			return $this;
		}
		public function fetchField(): mixed {
			if ( $this->table === Scope::TABLE ) {
				check( $this->fields === 'COUNT(*)', 'publication count only' );
				return (string)$this->db->publication;
			}
			check( $this->fields === 'wagc_generation', 'epoch only' );
			if ( count( $this->conditions ) > 3 ) {
				return $this->db->fence ? $this->db->epoch : false;
			}
			$this->db->epochReads++;
			return $this->db->epoch + ( $this->db->drift && $this->db->epochReads > 1 ? 1 : 0 );
		}
		public function fetchResultSet(): array {
			return $this->db->dirty ? [ (object)[ 'wagc_token' => null, 'wagc_generation' => 0 ] ] : [];
		}
	}
	final class DbFixture implements IDatabase {
		public int $epoch = 42;
		public int $epochReads = 0;
		public bool $drift = false;
		public bool $dirty = false;
		public bool $fence = true;
		public bool $primary = true;
		public bool $transaction = false;
		public int $publication = 0;
		public string $dbName = 'fixture';
		public string $account = 'fixture-reader';
		public array $identities;
		public function getType(): string {
			return 'mysql';
		}
		public function getReferenceRole(): int {
			return $this->primary ? ILoadBalancer::DB_PRIMARY : 0;
		}
		public function trxLevel(): int {
			return $this->transaction ? 1 : 0;
		}
		public function getFlag( int $flag ): bool {
			return false;
		}
		public function getDBname(): string {
			return $this->dbName;
		}
		public function addQuotes( string $value ): string {
			return "'" . str_replace( "'", "''", $value ) . "'";
		}
		public function tableName( string $table ): string {
			return $table;
		}
		public function newSelectQueryBuilder(): SelectFixture {
			return new SelectFixture( $this );
		}
		public function query( string $sql, string $caller ): ResultFixture {
			check( str_starts_with( $sql, 'SELECT ' ), 'no mutation' );
			if ( str_starts_with( $sql, 'SELECT CASE WHEN' ) ) {
				return new ResultFixture( [ (object)[ 'matched' => $this->fence ? 1 : 0 ] ] );
			}
			if ( str_starts_with( $sql, 'SELECT NAME,TABLE_ID,SPACE' ) ) {
				check( str_contains( $sql, 'wikidebates_graph_guard.identity_' ) &&
					str_ends_with( $sql, 'ORDER BY BINARY NAME LIMIT 6' ), 'restricted bounded identity read' );
				return new ResultFixture( $this->identities );
			}
			check( str_starts_with( $sql, 'SELECT DATABASE() AS db' ), 'instance only' );
			return new ResultFixture( [ (object)[ 'db' => $this->dbName, 'account' => $this->account,
				'host' => 'fixture-host', 'port' => 3306, 'socket' => '/fixture', 'server_id' => 1 ] ] );
		}
	}
	final class ServiceFixture {
		public ConfigFixture $config;
		public DbFixture $db;
		public function __construct( public string $lang ) {
			$this->config = new ConfigFixture();
			$this->db = new DbFixture();
			$names = array_map( fn ( $table ) => $this->db->dbName . '/' . $table, array_values( Guard::WATCHED ) );
			sort( $names, SORT_STRING );
			$this->db->identities = array_map( static fn ( $name ) => (object)[
				'NAME' => $name, 'TABLE_ID' => 12, 'SPACE' => 34 ], $names );
		}
		public function getMainConfig(): ConfigFixture {
			return $this->config;
		}
		public function getContentLanguage(): self {
			return $this;
		}
		public function getCode(): string {
			return $this->lang;
		}
		public function getDBLoadBalancer(): self {
			return $this;
		}
		public function getConnection( $role, $groups, $wiki, $flags ): DbFixture {
			check( $role === ILoadBalancer::DB_PRIMARY &&
				$flags === ILoadBalancer::CONN_TRX_AUTOCOMMIT, 'autocommit primary request' );
			return $this->db;
		}
	}
	function descriptor( string $lang ): array {
		$review = [ 'language' => $lang, 'campaign_id' => str_repeat( 'a', 32 ),
			'schema_sha256' => [ 'wk_argument_graph_change' => str_repeat( '1', 64 ),
				'wk_argument_graph_edge' => str_repeat( '2', 64 ), 'wk_argument_graph_page' => str_repeat( '3', 64 ) ] ];
		foreach ( [ 'database_sha256', 'capture_sha256', 'producer_runtime_sha256',
			'maintenance_runtime_sha256', 'maintenance_compatibility_sha256', 'review_sha256',
			'web_deployment_sha256', 'reader_review_sha256' ] as $key ) {
			$review[$key] = str_repeat( 'b', 64 );
		}
		return $review;
	}
	function setup( string $lang ): ServiceFixture {
		$service = new ServiceFixture( $lang );
		$review = descriptor( $lang );
		$contract = GraphReadReview::readerContract( $review, $lang );
		check( is_string( $contract ), 'native contract' );
		$service->config->values = [
			GraphReadReview::CONFIG => $review, Scope::CONFIG => $contract,
			GraphNavigationReview::CONFIG => false,
			GraphNavigationCache::PILOT_TITLES => [], GraphNavigationCache::PILOT_CONTRACT => false,
			Guard::IDENTITY_REVIEW => str_repeat( 'c', 64 ),
		];
		MediaWikiServices::$fixture = $service;
		return $service;
	}
	$contracts = [];
	foreach ( [ 'fr', 'en' ] as $lang ) {
		$service = setup( $lang );
		$review = descriptor( $lang );
		$derived = GraphScopeContractEvidence::derive( $review, $lang );
		$contracts[$lang] = $derived['contract'];
		check( $derived['contract'] === GraphReadReview::readerContract( $review, $lang ), 'native derivation' );
		check( $derived === GraphScopeContractEvidence::derive( array_reverse( $review, true ), $lang ),
			'canonical descriptor order' );
		$legacy = $review;
		unset( $legacy['maintenance_compatibility_sha256'] );
		check( GraphScopeContractEvidence::derive( $legacy, $lang )['contract'] !== $derived['contract'],
			'native version domain separation' );
		$actual = GraphScopeContractEvidence::observe();
		check( $actual['contract'] === $derived['contract'] &&
			$actual['descriptor_sha256'] === $derived['descriptor_sha256'] &&
			$actual['scope_enabled'] === true && $actual['epoch'] === 42 &&
			$actual['sapi'] === 'cli', 'native configured scope' );
		$service->config->values[Scope::CONFIG] = false;
		$disabled = GraphScopeContractEvidence::observe();
		check( $disabled['scope_value'] === false && !$disabled['scope_enabled'], 'disabled preserved' );
		$service->config->values[Scope::CONFIG] = str_repeat( 'f', 64 );
		check( !GraphScopeContractEvidence::observe()['scope_enabled'], 'stale literal not enabled' );
	}
	check( $contracts['fr'] !== $contracts['en'], 'language domain separation' );
	refused( fn () => GraphScopeContractEvidence::derive( descriptor( 'fr' ), 'en' ), 'wrong language' );
	refused( fn () => GraphScopeContractEvidence::derive( descriptor( 'fr' ) +
		[ 'unexpected' => 'field' ], 'fr' ), 'unknown descriptor key' );
	foreach ( [
		'malformed scope' => static function ( $s ) { $s->config->values[Scope::CONFIG] = true; },
		'legacy pilot' => static function ( $s ) { $s->config->values[GraphNavigationCache::PILOT_TITLES] = [ 'x' ]; },
		'direct identity' => static function ( $s ) { $s->config->values[Guard::IDENTITY_REVIEW] = false; },
		'not primary' => static function ( $s ) { $s->db->primary = false; },
		'transaction' => static function ( $s ) { $s->db->transaction = true; },
		'dirty journal' => static function ( $s ) { $s->db->dirty = true; },
		'uncertified fence' => static function ( $s ) { $s->db->fence = false; },
		'epoch drift' => static function ( $s ) { $s->db->drift = true; },
		'missing identity' => static function ( $s ) { array_pop( $s->db->identities ); },
		'duplicate identity' => static function ( $s ) { $s->db->identities[1] = $s->db->identities[0]; },
		'excess publication' => static function ( $s ) { $s->db->publication = 2; },
		'disabled with publication' => static function ( $s ) {
			$s->config->values[Scope::CONFIG] = false;
			$s->db->publication = 1;
		},
	] as $label => $mutate ) {
		$service = setup( 'fr' );
		$mutate( $service );
		refused( [ GraphScopeContractEvidence::class, 'observe' ], $label );
	}
	$service = setup( 'fr' );
	$first = GraphScopeContractEvidence::observe();
	$service->db->account = 'other-reader';
	$service->db->identities[0]->TABLE_ID++;
	$second = GraphScopeContractEvidence::observe();
	check( $first['physical_sha256'] !== $second['physical_sha256'] &&
		$first['instance_sha256'] !== $second['instance_sha256'], 'physical binding changes' );
	echo "WD_SCOPE_NATIVE_OBSERVATION=PASS\n";
}
