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
echo "SMW_SQL_RETIREMENT_PASS\n";
