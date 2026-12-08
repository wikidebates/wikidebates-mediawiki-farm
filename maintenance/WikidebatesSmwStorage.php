<?php

/**
 * Exact SQL storage retirement for an already disabled Semantic MediaWiki.
 * This library neither loads SMW nor changes the native graph.
 */
final class WikidebatesSmwStorage {
	private const CACHE_SIGNATURES = [
		'wd_smw_entity_revisions' => [ 'entity_id', 'revision' ],
		'wd_smw_purge_state' => [ 'page_id', 'fingerprint', 'generation' ],
	];

	private const SIGNATURES = [
		'smw_object_ids' => [ 'smw_id', 'smw_title', 'smw_namespace' ],
		'smw_object_aux' => [ 'smw_id' ],
		'smw_concept_cache' => [ 's_id', 'o_id' ],
		'smw_prop_stats' => [ 'p_id', 'usage_count' ],
		'smw_query_links' => [ 's_id', 'o_id' ],
		'smw_ft_search' => [ 's_id', 'p_id' ],
		'smw_meta' => [ 'meta_key', 'meta_value' ],
	];

	public function __construct(
		private readonly Closure $query,
		private readonly string $database,
		private readonly string $identity,
		private readonly bool $legacyCache = false
	) {
		self::identifier( $database );
		if ( !preg_match( '/^[a-f0-9]{64}$/D', $identity ) ) {
			throw new RuntimeException( 'Invalid database identity' );
		}
	}

	private static function check( bool $ok, string $message ): void {
		if ( !$ok ) {
			throw new RuntimeException( $message );
		}
	}

	private static function identifier( string $name ): string {
		self::check( (bool)preg_match( '/^[a-zA-Z0-9_]{1,64}$/D', $name ), 'Invalid SQL identifier' );
		return chr( 96 ) . $name . chr( 96 );
	}

	private function table( string $name ): string {
		return self::identifier( $this->database ) . '.' . self::identifier( $name );
	}

	public static function isSmwTable( string $name, array $columns ): bool {
		if ( isset( self::SIGNATURES[$name] ) ) {
			return array_diff( self::SIGNATURES[$name], $columns ) === [];
		}
		if ( preg_match( '/^smw_di_[a-z0-9_]+$/D', $name ) ) {
			return array_diff( [ 's_id', 'p_id' ], $columns ) === [];
		}
		if ( preg_match( '/^smw_fpt_[a-z0-9_]+$/D', $name ) ) {
			return in_array( 's_id', $columns, true ) ||
				array_diff( [ 's_title', 's_namespace', 'o_id' ], $columns ) === [];
		}
		return false;
	}

	private function isCandidate( string $name, array $columns ): bool {
		return $this->legacyCache ? isset( self::CACHE_SIGNATURES[$name] ) &&
			self::CACHE_SIGNATURES[$name] === $columns : self::isSmwTable( $name, $columns );
	}

	public function inventory(): array {
		$tables = [];
		$unknown = [];
		$filter = $this->legacyCache ? "LEFT(TABLE_NAME,7)='wd_smw_'" :
			"(LEFT(TABLE_NAME,4)='smw_' OR LEFT(TABLE_NAME,4)='srf_'
				OR LEFT(TABLE_NAME,6)='sespg_' OR LEFT(TABLE_NAME,5)='maps_')";
		$rows = ( $this->query )( "SELECT TABLE_NAME AS name, TABLE_TYPE AS kind, ENGINE AS engine,
			COALESCE(DATA_LENGTH,0)+COALESCE(INDEX_LENGTH,0) AS bytes
			FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()
			AND $filter ORDER BY TABLE_NAME" );
		$columns = [];
		foreach ( ( $this->query )( "SELECT TABLE_NAME AS name, COLUMN_NAME AS col
			FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()
			AND $filter ORDER BY TABLE_NAME, ORDINAL_POSITION" ) as $row ) {
			$columns[$row['name']][] = $row['col'];
		}
		foreach ( $rows as $row ) {
			$name = $row['name'];
			if ( $row['kind'] !== 'BASE TABLE' || !in_array( $row['engine'], [ 'InnoDB', 'MyISAM' ], true ) ||
				!$this->isCandidate( $name, $columns[$name] ?? [] ) ||
				( $this->legacyCache && $row['engine'] !== 'InnoDB' ) ) {
				$unknown[] = $name;
				continue;
			}
			$tables[$name] = [ 'engine' => $row['engine'], 'bytes' => (int)$row['bytes'] ];
		}
		return [ 'tables' => $tables, 'unknown' => $unknown ];
	}

	private function checkDependencies( array $names ): void {
		$pattern = $this->legacyCache ? '/\\bwd_smw_[a-z0-9_]+\\b/i' : '/\\bsmw_[a-z0-9_]+\\b/i';
		foreach ( ( $this->query )( "SELECT TABLE_SCHEMA AS owner_db, TABLE_NAME AS owner_table,
			REFERENCED_TABLE_SCHEMA AS target_db, REFERENCED_TABLE_NAME AS target_table
			FROM information_schema.KEY_COLUMN_USAGE WHERE REFERENCED_TABLE_NAME IS NOT NULL
			AND (TABLE_SCHEMA=DATABASE() OR REFERENCED_TABLE_SCHEMA=DATABASE())" ) as $row ) {
			self::check( !( $row['owner_db'] === $this->database && in_array( $row['owner_table'], $names, true ) ) &&
				!( $row['target_db'] === $this->database && in_array( $row['target_table'], $names, true ) ),
				'Foreign key involving retired storage; inspect before removal' );
		}
		foreach ( ( $this->query )( "SELECT EVENT_OBJECT_TABLE AS owner_table, ACTION_STATEMENT AS body
			FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE()" ) as $row ) {
			self::check( !in_array( $row['owner_table'], $names, true ) &&
				!preg_match( $pattern, (string)$row['body'] ), 'Trigger still refers to SMW storage' );
		}
		foreach ( ( $this->query )( "SELECT VIEW_DEFINITION AS body FROM information_schema.VIEWS
			WHERE TABLE_SCHEMA=DATABASE()" ) as $row ) {
			self::check( is_string( $row['body'] ) && !preg_match( $pattern, $row['body'] ),
				'View may still refer to SMW storage' );
		}
	}

	private function fingerprints( array $names ): array {
		$out = [];
		foreach ( $names as $name ) {
			$ddl = ( $this->query )( 'SHOW CREATE TABLE ' . $this->table( $name ) );
			$count = ( $this->query )( 'SELECT COUNT(*) AS n FROM ' . $this->table( $name ) );
			$checksum = ( $this->query )( 'CHECKSUM TABLE ' . $this->table( $name ) . ' EXTENDED' );
			$values = array_values( $ddl[0] ?? [] );
			self::check( count( $values ) === 2 && isset( $count[0]['n'], $checksum[0]['Checksum'] ),
				'Incomplete storage fingerprint: ' . $name );
			$out[$name] = [
				'ddl_sha256' => hash( 'sha256', $values[1] ),
				'rows' => (string)$count[0]['n'],
				'checksum' => (string)$checksum[0]['Checksum'],
			];
		}
		ksort( $out, SORT_STRING );
		return $out;
	}

	public static function privateDirectory( string $directory ): string {
		$real = realpath( $directory );
		self::check( $real !== false && $real === $directory && is_dir( $real ) &&
			( fileperms( $real ) & 0777 ) === 0700 &&
			( !function_exists( 'posix_geteuid' ) || fileowner( $real ) === posix_geteuid() ),
			'Canonical owned 0700 backup directory required' );
		return $real;
	}

	private static function privateFile( string $file ): void {
		self::check( !is_link( $file ) && is_file( $file ) && ( fileperms( $file ) & 0777 ) === 0600 &&
			( !function_exists( 'posix_geteuid' ) || fileowner( $file ) === posix_geteuid() ) &&
			( stat( $file )['nlink'] ?? 0 ) === 1, 'Invalid private backup file' );
	}

	private static function writePrivate( string $path, string $bytes ): void {
		$out = fopen( $path, 'xb' );
		self::check( is_resource( $out ), 'Cannot create private file' );
		try {
			self::check( chmod( $path, 0600 ) && fwrite( $out, $bytes ) === strlen( $bytes ) &&
				fflush( $out ) && fsync( $out ), 'Cannot persist private file' );
		} finally {
			fclose( $out );
		}
	}

	/**
	 * Archive precisely the obsolete SMW update jobs, in a cancelable
	 * transaction on the primary. Preserve every column (binary-safe).
	 * The caller has already checked that SMW is disabled.
	 */
	public function retireUpdateJobs( string $directory, Closure $atomic ): array {
		self::check( !$this->legacyCache, 'Legacy cache retirement never deletes jobs' );
		$directory = self::privateDirectory( $directory );
		$engine = ( $this->query )( "SELECT ENGINE AS engine FROM information_schema.TABLES
			WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='job' AND TABLE_TYPE='BASE TABLE'" );
		self::check( count( $engine ) === 1 && $engine[0]['engine'] === 'InnoDB',
			'Obsolete job retirement requires an InnoDB job table' );
		return $atomic( function () use ( $directory ): array {
			$table = $this->table( 'job' );
			$rows = ( $this->query )( "SELECT * FROM $table WHERE job_cmd='smw.update' ORDER BY job_id FOR UPDATE" );
			if ( !$rows ) {
				return [ 'removed' => 0, 'archive' => null ];
			}
			$ids = [];
			$encoded = [];
			foreach ( $rows as $row ) {
				self::check( $row['job_cmd'] === 'smw.update' &&
					(bool)preg_match( '/^[1-9][0-9]{0,9}$/D', (string)$row['job_id'] ), 'Unexpected job row' );
				$ids[] = (string)$row['job_id'];
				$encoded[] = array_map( static fn ( $value ) => $value === null ? null : base64_encode( (string)$value ), $row );
			}
			self::check( count( $ids ) === count( array_unique( $ids ) ), 'Duplicate job identity' );
			$bytes = json_encode( [
				'version' => 1, 'database' => $this->database, 'identity' => $this->identity,
				'command' => 'smw.update', 'encoding' => 'base64-or-null', 'rows' => $encoded,
			], JSON_THROW_ON_ERROR | JSON_PRETTY_PRINT ) . "\n";
			$name = $this->database . '-smw-update-' . bin2hex( random_bytes( 12 ) ) . '.json';
			$file = $directory . '/' . $name;
			self::writePrivate( $file, $bytes );
			self::privateFile( $file );
			self::check( hash_file( 'sha256', $file ) === hash( 'sha256', $bytes ), 'Job archive integrity check failed' );
			foreach ( array_chunk( $ids, 500 ) as $chunk ) {
				( $this->query )( "DELETE FROM $table WHERE job_cmd='smw.update' AND job_id IN (" .
					implode( ',', $chunk ) . ')' );
			}
			self::check( !( $this->query )( "SELECT job_id FROM $table WHERE job_cmd='smw.update' LIMIT 1 FOR UPDATE" ),
				'Obsolete jobs remain after exact deletion' );
			return [ 'removed' => count( $ids ), 'archive' => $name, 'archive_sha256' => hash( 'sha256', $bytes ) ];
		} );
	}

	private static function iniValue( string $value ): string {
		self::check( !str_contains( $value, chr( 0 ) ), 'Invalid database client setting' );
		return '"' . strtr( $value, [ "\\" => "\\\\", '"' => '\\"', "\n" => "\\n", "\r" => "\\r", "\t" => "\\t" ] ) . '"';
	}

	private static function dumpExecutable(): string {
		foreach ( [ '/usr/bin/mariadb-dump', '/usr/bin/mysqldump', '/usr/local/bin/mariadb-dump',
			'/usr/local/bin/mysqldump' ] as $path ) {
			if ( is_file( $path ) && is_executable( $path ) ) {
				return $path;
			}
		}
		throw new RuntimeException( 'mariadb-dump or mysqldump not available' );
	}

	public static function verifyDump( string $path, array $names ): string {
		self::privateFile( $path );
		$file = fopen( $path, 'rb' );
		self::check( is_resource( $file ), 'Cannot read backup dump' );
		$seen = [];
		try {
			while ( ( $line = fgets( $file ) ) !== false ) {
				if ( preg_match( '/^CREATE TABLE ' . chr( 96 ) . '([a-zA-Z0-9_]+)' . chr( 96 ) . '\s*\(/D', $line, $match ) ) {
					$seen[] = $match[1];
				}
			}
			self::check( feof( $file ), 'Incomplete backup read' );
		} finally {
			fclose( $file );
		}
		sort( $seen, SORT_STRING );
		sort( $names, SORT_STRING );
		self::check( $seen === $names, 'Backup does not contain exactly the inventoried tables' );
		$digest = hash_file( 'sha256', $path );
		self::check( is_string( $digest ) && filesize( $path ) > 0, 'Empty or unreadable backup' );
		return $digest;
	}

	/**
	 * All table names come from a fresh inventory, never command-line SQL.
	 * The backup includes CREATE and data, but no DROP, triggers or other databases.
	 */
	public function backup( string $directory, string $user, string $password, string $socket ): array {
		$directory = self::privateDirectory( $directory );
		$inventory = $this->inventory();
		self::check( !$inventory['unknown'], 'Unclassified retired-storage candidates; inspect inventory first' );
		$names = array_keys( $inventory['tables'] );
		$this->checkDependencies( $names );
		$before = $this->fingerprints( $names );
		$dump = $directory . '/' . $this->database . '.sql';
		$receipt = $directory . '/' . $this->database . '.json';
		self::check( !file_exists( $receipt ) && !is_link( $receipt ) && !file_exists( $dump ) && !is_link( $dump ),
			'Backup already exists; preserve it and use a new directory' );
		$digest = null;
		if ( $names ) {
			self::check( str_starts_with( $socket, '/' ) && file_exists( $socket ), 'Local database socket required' );
			$client = $directory . '/.client-' . bin2hex( random_bytes( 12 ) ) . '.cnf';
			$log = $directory . '/' . $this->database . '.dump.log';
			try {
				self::writePrivate( $client, "[client]\nuser=" . self::iniValue( $user ) .
					"\npassword=" . self::iniValue( $password ) . "\n" );
				$exe = self::dumpExecutable();
				$transaction = in_array( 'MyISAM', array_column( $inventory['tables'], 'engine' ), true ) ?
					[ '--lock-tables' ] : [ '--single-transaction', '--skip-lock-tables' ];
				$command = [ $exe, '--defaults-file=' . $client, '--protocol=socket', '--socket=' . $socket,
					'--quick', '--hex-blob', '--skip-add-drop-table', '--skip-add-locks', '--skip-triggers',
					'--skip-extended-insert', ...$transaction, $this->database, ...$names ];
				$out = fopen( $dump, 'xb' );
				self::check( is_resource( $out ) && chmod( $dump, 0600 ), 'Cannot open private backup' );
				try {
					$err = fopen( $log, 'xb' );
					self::check( is_resource( $err ) && chmod( $log, 0600 ), 'Cannot open private dump log' );
					try {
						$proc = proc_open( $command, [ 0 => [ 'file', '/dev/null', 'r' ], 1 => $out, 2 => $err ], $pipes );
						self::check( is_resource( $proc ) && proc_close( $proc ) === 0, 'Database dump failed; inspect private log' );
						self::check( fflush( $out ) && fsync( $out ), 'Cannot persist SQL backup' );
					} finally {
						fclose( $err );
					}
				} finally {
					fclose( $out );
				}
				$digest = self::verifyDump( $dump, $names );
			} finally {
				if ( is_file( $client ) ) {
					unlink( $client );
				}
			}
		}
		$after = $this->inventory();
		self::check( !$after['unknown'] && array_keys( $after['tables'] ) === $names &&
			$this->fingerprints( $names ) === $before, 'SMW storage changed during backup; nothing may be dropped' );
		$result = [ 'version' => 1, 'database' => $this->database, 'identity' => $this->identity,
			'dump_sha256' => $digest, 'tables' => $before ];
		if ( $this->legacyCache ) {
			$result['scope'] = 'legacy-wikidebates-cache';
		}
		self::writePrivate( $receipt, json_encode( $result, JSON_THROW_ON_ERROR | JSON_PRETTY_PRINT ) . "\n" );
		return $result;
	}

	public function drop( string $directory, bool $apply = true ): array {
		$directory = self::privateDirectory( $directory );
		$receipt = $directory . '/' . $this->database . '.json';
		self::privateFile( $receipt );
		$data = json_decode( file_get_contents( $receipt ), true, 512, JSON_THROW_ON_ERROR );
		self::check( is_array( $data ) && ( $data['version'] ?? null ) === 1 &&
			( $data['database'] ?? null ) === $this->database && ( $data['identity'] ?? null ) === $this->identity &&
			is_array( $data['tables'] ?? null ), 'Backup belongs to another database or schema' );
		self::check( ( $data['scope'] ?? null ) === ( $this->legacyCache ? 'legacy-wikidebates-cache' : null ),
			'Backup storage scope differs' );
		$original = array_keys( $data['tables'] );
		if ( $this->legacyCache ) {
			self::check( !array_diff( $original, array_keys( self::CACHE_SIGNATURES ) ),
				'Unexpected legacy cache table in backup' );
		}
		if ( $original ) {
			self::check( self::verifyDump( $directory . '/' . $this->database . '.sql', $original ) ===
				$data['dump_sha256'], 'Backup checksum differs' );
		} else {
			self::check( $data['dump_sha256'] === null, 'Invalid empty backup receipt' );
		}
		$inventory = $this->inventory();
		$remaining = array_keys( $inventory['tables'] );
		self::check( !$inventory['unknown'] && !array_diff( $remaining, $original ),
			'Unreviewed table appeared after backup' );
		$this->checkDependencies( $remaining );
		self::check( $this->fingerprints( $remaining ) === array_intersect_key( $data['tables'], array_flip( $remaining ) ),
			'Remaining storage differs from verified backup' );
		if ( !$apply ) {
			return [ 'verified' => $remaining, 'already_absent' => array_values( array_diff( $original, $remaining ) ) ];
		}
		if ( $remaining ) {
			( $this->query )( 'DROP TABLE ' . implode( ', ', array_map( fn ( $name ) => $this->table( $name ), $remaining ) ) );
		}
		$after = $this->inventory();
		self::check( !$after['tables'] && !$after['unknown'], 'Some retired storage still remains' );
		return [ 'dropped' => $remaining, 'already_absent' => array_values( array_diff( $original, $remaining ) ) ];
	}
}
