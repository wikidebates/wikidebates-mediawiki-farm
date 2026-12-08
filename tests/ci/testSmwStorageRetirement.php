<?php

/** Test the exact destructive operation and actual dump/restore in a disposable MariaDB. */
require_once dirname( __DIR__, 2 ) . '/maintenance/WikidebatesSmwStorage.php';
if ( PHP_SAPI !== 'cli' || getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	!preg_match( '#^/tmp/wd-smw-retirement-[a-zA-Z0-9]+/mariadb.sock$#D', $argv[1] ?? '' ) ) {
	throw new RuntimeException( 'Disposable CI socket required' );
}
umask( 0077 );
$socket = $argv[1];
$directory = $argv[2] ?? '';
WikidebatesSmwStorage::privateDirectory( $directory );
mysqli_report( MYSQLI_REPORT_ERROR | MYSQLI_REPORT_STRICT );
$db = new mysqli( 'localhost', 'root', '', '', 0, $socket );
$db->query( 'CREATE DATABASE wd_retirement_fixture' );
$db->select_db( 'wd_retirement_fixture' );
$query = static function ( string $sql ) use ( $db ): array {
	$result = $db->query( $sql );
	return $result instanceof mysqli_result ? $result->fetch_all( MYSQLI_ASSOC ) : [];
};
$check = static function ( bool $ok, string $message ): void {
	if ( !$ok ) {
		throw new RuntimeException( $message );
	}
};
$refused = static function ( Closure $operation ) use ( $check ): void {
	try {
		$operation();
	} catch ( RuntimeException $error ) {
		return;
	}
	$check( false, 'Unsafe operation was accepted' );
};
$storage = new WikidebatesSmwStorage( $query, 'wd_retirement_fixture', str_repeat( 'a', 64 ) );
$query( 'CREATE TABLE smw_object_ids (smw_id INT PRIMARY KEY, smw_namespace INT, smw_title VARBINARY(255)) ENGINE=InnoDB' );
$query( 'CREATE TABLE smw_fpt_custom (s_id INT NOT NULL, o_blob BLOB) ENGINE=InnoDB' );
$query( 'CREATE TABLE smw_di_blob (s_id INT NOT NULL, p_id INT NOT NULL, o_blob BLOB) ENGINE=InnoDB' );
$query( 'CREATE TABLE wk_argument_graph_page (id INT PRIMARY KEY) ENGINE=InnoDB' );
$query( 'CREATE TABLE page (id INT PRIMARY KEY) ENGINE=InnoDB' );
$query( 'INSERT INTO smw_object_ids VALUES (1,0,0xC3A974C3A9)' );
$query( 'INSERT INTO smw_fpt_custom VALUES (1,0x00010AFF)' );
$query( 'INSERT INTO smw_di_blob VALUES (1,2,0xC3A900FF)' );
$query( 'INSERT INTO wk_argument_graph_page VALUES (11)' );
$query( 'INSERT INTO page VALUES (12)' );
$names = [ 'smw_di_blob', 'smw_fpt_custom', 'smw_object_ids' ];
$check( array_keys( $storage->inventory()['tables'] ) === $names, 'Inventory differs' );
$query( 'CREATE TABLE smw_unrecognized (id INT)' );
$check( $storage->inventory()['unknown'] === [ 'smw_unrecognized' ], 'Unknown table not reported' );
$refused( fn () => $storage->backup( $directory, 'root', '', $socket ) );
$query( 'DROP TABLE smw_unrecognized' );
$query( 'CREATE VIEW retained_view AS SELECT * FROM smw_object_ids' );
$refused( fn () => $storage->backup( $directory, 'root', '', $socket ) );
$query( 'DROP VIEW retained_view' );
$receipt = $storage->backup( $directory, 'root', '', $socket );
$check( array_keys( $receipt['tables'] ) === $names, 'Backup receipt differs' );
$check( $storage->drop( $directory, false )['verified'] === $names, 'Verification differs' );
$dump = $directory . '/wd_retirement_fixture.sql';
$original = file_get_contents( $dump );
file_put_contents( $dump, $original . "\n-- modified\n" );
$refused( fn () => $storage->drop( $directory ) );
file_put_contents( $dump, $original );
$query( 'UPDATE smw_fpt_custom SET o_blob=0xFF' );
$refused( fn () => $storage->drop( $directory ) );
$query( 'UPDATE smw_fpt_custom SET o_blob=0x00010AFF' );
$other = new WikidebatesSmwStorage( $query, 'wd_retirement_fixture', str_repeat( 'b', 64 ) );
$refused( fn () => $other->drop( $directory ) );
$check( $storage->drop( $directory )['dropped'] === $names, 'Wrong tables dropped' );
$check( $storage->drop( $directory )['already_absent'] === $names, 'Retry must preserve receipt' );
$check( $query( 'SELECT id FROM wk_argument_graph_page' )[0]['id'] == 11 &&
	$query( 'SELECT id FROM page' )[0]['id'] == 12, 'Native or MediaWiki table changed' );
$client = is_executable( '/usr/bin/mariadb' ) ? '/usr/bin/mariadb' : '/usr/bin/mysql';
$proc = proc_open( [ $client, '--no-defaults', '--protocol=socket', '--socket=' . $socket,
	'-uroot', 'wd_retirement_fixture' ], [ 0 => [ 'file', $dump, 'r' ], 1 => STDOUT, 2 => STDERR ], $pipes );
$check( is_resource( $proc ) && proc_close( $proc ) === 0, 'SQL dump could not be restored' );
$check( $query( 'SELECT HEX(o_blob) AS data FROM smw_di_blob' )[0]['data'] === 'C3A900FF', 'Binary data not restored' );
$check( $query( 'SELECT HEX(smw_title) AS data FROM smw_object_ids' )[0]['data'] === 'C3A974C3A9', 'UTF-8 data not restored' );
$check( $storage->drop( $directory, false )['verified'] === $names, 'Restored storage fingerprint differs' );
// Real InnoDB job rows: archive binary columns, preserve unrelated commands,
// and roll back all writes if the atomic callback fails before commit.
$query( "CREATE TABLE job (job_id INT UNSIGNED PRIMARY KEY, job_cmd VARBINARY(60) NOT NULL,
	job_params MEDIUMBLOB NOT NULL, job_timestamp BINARY(14) NULL, INDEX(job_cmd)) ENGINE=InnoDB" );
$query( "INSERT INTO job VALUES (1,'smw.update',0x0001FF,NULL),(2,'refreshLinks',0xABCD,NULL),
	(3,'smw.update',0xC3A900,'20261208190000'),(4,'smw.other',0xAABB,NULL)" );
$atomic = static function ( Closure $operation ) use ( $db ) {
	$db->begin_transaction();
	try {
		$result = $operation();
		$db->commit();
		return $result;
	} catch ( Throwable $error ) {
		$db->rollback();
		throw $error;
	}
};
$refused( fn () => $storage->retireUpdateJobs( $directory, static function ( Closure $operation ) use ( $atomic ) {
	return $atomic( static function () use ( $operation ) {
		$operation();
		throw new RuntimeException( 'Interrupted before commit' );
	} );
} ) );
$check( count( $query( 'SELECT job_id FROM job' ) ) === 4, 'Failed job retirement must roll back' );
$jobReceipt = $storage->retireUpdateJobs( $directory, $atomic );
$check( $jobReceipt['removed'] === 2, 'Only obsolete update jobs should be removed' );
$archivePath = $directory . '/' . $jobReceipt['archive'];
$archive = json_decode( file_get_contents( $archivePath ), true, 512, JSON_THROW_ON_ERROR );
$check( hash_file( 'sha256', $archivePath ) === $jobReceipt['archive_sha256'] &&
	( fileperms( $archivePath ) & 0777 ) === 0600 &&
	base64_decode( $archive['rows'][0]['job_params'], true ) === hex2bin( '0001FF' ) &&
	$archive['rows'][0]['job_timestamp'] === null &&
	base64_decode( $archive['rows'][1]['job_timestamp'], true ) === '20261208190000', 'Job archive is not lossless' );
$check( array_column( $query( 'SELECT job_cmd FROM job ORDER BY job_id' ), 'job_cmd' ) ===
	[ 'refreshLinks', 'smw.other' ], 'Unrelated jobs were modified' );
$check( $storage->retireUpdateJobs( $directory, $atomic )['removed'] === 0, 'Job retirement retry must be harmless' );
// Separate legacy-cache scope: exact names, exact column order, no jobs.
$cacheDirectory = $directory . '/legacy-cache';
mkdir( $cacheDirectory, 0700 );
$cache = new WikidebatesSmwStorage( $query, 'wd_retirement_fixture', str_repeat( 'a', 64 ), true );
$query( 'CREATE TABLE wd_smw_entity_revisions (entity_id INT UNSIGNED PRIMARY KEY, revision BIGINT UNSIGNED NOT NULL DEFAULT 0) ENGINE=InnoDB' );
$query( 'CREATE TABLE wd_smw_purge_state (page_id INT UNSIGNED PRIMARY KEY, fingerprint VARBINARY(64) NOT NULL, generation VARBINARY(32) NOT NULL) ENGINE=InnoDB' );
$query( 'INSERT INTO wd_smw_entity_revisions VALUES (1,18446744073709551615)' );
$query( 'INSERT INTO wd_smw_purge_state VALUES (1,0x0001FF,0x00FF)' );
$cacheNames = [ 'wd_smw_entity_revisions', 'wd_smw_purge_state' ];
$check( array_keys( $cache->inventory()['tables'] ) === $cacheNames &&
	array_keys( $storage->inventory()['tables'] ) === $names, 'Storage scopes mixed' );
$query( 'CREATE TABLE wd_smw_unknown (id INT PRIMARY KEY) ENGINE=InnoDB' );
$refused( fn () => $cache->backup( $cacheDirectory, 'root', '', $socket ) );
$query( 'DROP TABLE wd_smw_unknown' );
$query( 'CREATE VIEW retained_cache_view AS SELECT * FROM wd_smw_purge_state' );
$refused( fn () => $cache->backup( $cacheDirectory, 'root', '', $socket ) );
$query( 'DROP VIEW retained_cache_view' );
$refused( fn () => $cache->retireUpdateJobs( $cacheDirectory, $atomic ) );
$cacheReceipt = $cache->backup( $cacheDirectory, 'root', '', $socket );
$check( $cacheReceipt['scope'] === 'legacy-wikidebates-cache' && array_keys( $cacheReceipt['tables'] ) === $cacheNames,
	'Incorrect cache receipt' );
$refused( fn () => $storage->drop( $cacheDirectory ) );
$refused( fn () => $cache->drop( $directory ) );
$check( $cache->drop( $cacheDirectory, false )['verified'] === $cacheNames, 'Cache verification failed' );
$query( 'UPDATE wd_smw_entity_revisions SET revision=1' );
$refused( fn () => $cache->drop( $cacheDirectory ) );
$query( 'UPDATE wd_smw_entity_revisions SET revision=18446744073709551615' );
$check( $cache->drop( $cacheDirectory )['dropped'] === $cacheNames, 'Wrong legacy tables dropped' );
$check( $cache->drop( $cacheDirectory )['already_absent'] === $cacheNames, 'Cache retry must preserve receipt' );
$check( array_keys( $storage->inventory()['tables'] ) === $names && count( $query( 'SELECT job_id FROM job' ) ) === 2,
	'Legacy scope changed SQLStore or jobs' );
$proc = proc_open( [ $client, '--no-defaults', '--protocol=socket', '--socket=' . $socket,
	'-uroot', 'wd_retirement_fixture' ], [ 0 => [ 'file', $cacheDirectory . '/wd_retirement_fixture.sql', 'r' ],
	1 => STDOUT, 2 => STDERR ], $pipes );
$check( is_resource( $proc ) && proc_close( $proc ) === 0, 'Legacy cache dump could not be restored' );
$check( $query( 'SELECT HEX(fingerprint) AS data FROM wd_smw_purge_state' )[0]['data'] === '0001FF' &&
	(string)$query( 'SELECT revision FROM wd_smw_entity_revisions' )[0]['revision'] === '18446744073709551615',
	'Legacy binary or unsigned counter not restored' );
$check( $cache->drop( $cacheDirectory, false )['verified'] === $cacheNames, 'Restored cache fingerprint differs' );
echo "SMW_SQL_RETIREMENT_PASS\n";
