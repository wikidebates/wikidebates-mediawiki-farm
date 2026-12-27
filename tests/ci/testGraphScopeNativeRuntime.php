<?php

/** Real PHP 8.4 CLI/FPM, OPcache, MediaWiki and restricted MariaDB fixture. */
$language = $argv[1] ?? '';
$install = realpath( __DIR__ . '/../..' );
$socket = getenv( 'WD_TEST_MARIADB_SOCKET' );
if ( PHP_SAPI !== 'cli' || PHP_MAJOR_VERSION !== 8 || PHP_MINOR_VERSION !== 4 ||
	getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	getenv( 'WD_TEST_DISPOSABLE_MARIADB' ) !== '1' ||
	!in_array( $language, [ 'fr', 'en' ], true ) || !$socket ||
	!preg_match( '~^/tmp/wikidebates-lab-[A-Za-z0-9]{8}/mariadb\.sock$~D', $socket ) ||
	is_link( $socket ) || filetype( $socket ) !== 'socket' ||
	is_file( $install . '/LocalSettings.php' ) || posix_geteuid() === 0 ) {
	throw new RuntimeException( 'Isolated non-root CI scope runtime required' );
}
$admin = new mysqli( 'localhost', 'root', '', '', 0, $socket );
if ( (int)$admin->query( 'SELECT @@skip_networking' )->fetch_row()[0] !== 1 ||
	$admin->query( 'SELECT @@socket' )->fetch_row()[0] !== '/run/mysqld/mariadb.sock' ||
	array_diff( array_column( $admin->query( 'SHOW DATABASES' )->fetch_all(), 0 ),
		[ 'information_schema', 'mysql', 'performance_schema', 'sys' ] ) ) {
	throw new RuntimeException( 'Refuse nonempty or networked MariaDB fixture' );
}
$admin->close();
putenv( 'MW_INSTALL_PATH=' . $install );
putenv( 'WD_TEST_LANGUAGE=' . $language );
putenv( 'WD_TEST_EXTENSIONS=' );
define( 'WD_TEST_GRAPH_RESTRICTED_IDENTITY', true );

use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphChangeJournal as Journal;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphInstallation;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphStore;
use MediaWiki\MediaWikiServices;

$core = $install . '/extensions/Wikidebates';
foreach ( [ 'GraphStore', 'GraphChangeJournal', 'GraphReadReview' ] as $class ) {
	require_once $core . '/src/ArgumentGraph/' . $class . '.php';
}
require_once $install . '/maintenance/GraphScopeContractEvidence.php';
$token = str_repeat( 'd', 32 );
$review = [
	'language' => $language, 'campaign_id' => $token,
	'database_sha256' => str_repeat( 'b', 64 ), 'capture_sha256' => str_repeat( 'c', 64 ),
	'producer_runtime_sha256' => str_repeat( 'd', 64 ), 'maintenance_runtime_sha256' => str_repeat( 'e', 64 ),
	'maintenance_compatibility_sha256' => str_repeat( '8', 64 ),
	'review_sha256' => str_repeat( 'f', 64 ), 'web_deployment_sha256' => str_repeat( 'a', 64 ),
	'reader_review_sha256' => str_repeat( '9', 64 ),
	'schema_sha256' => [
		'wk_argument_graph_change' => str_repeat( '1', 64 ),
		'wk_argument_graph_edge' => str_repeat( '2', 64 ),
		'wk_argument_graph_page' => str_repeat( '3', 64 ),
	],
];
$old = GraphScopeContractEvidence::derive( $review, $language );
define( 'WD_TEST_GRAPH_READ_REVIEW', $review );
define( 'WD_TEST_GRAPH_SCOPED_CONTRACT', $old['contract'] );
require $core . '/tests/mediawikiEnvironment.php';
require_once $core . '/maintenance/ArgumentGraphDependencyObservationInstallation.php';

$state = $temporary . '/scope-native';
check( mkdir( $state, 0700 ) && mkdir( $state . '/cache', 0700 ), 'Private scope fixture directory' );
check( copy( __DIR__ . '/graphScopeNativeProbe.php', $state . '/probe.php' ), 'Private probe copy' );
chmod( $state . '/probe.php', 0600 );
$write = static function ( string $name, mixed $value ) use ( $state ): void {
	$path = $state . '/' . $name;
	$next = $path . '.new';
	$bytes = "<?php\nreturn " . var_export( $value, true ) . ";\n";
	check( file_put_contents( $next, $bytes ) === strlen( $bytes ), 'Fixture file written' );
	chmod( $next, 0600 );
	check( rename( $next, $path ), 'Fixture atomic replacement' );
};
$write( 'review.php', $review );
check( mkdir( $state . '/farm', 0700 ) && mkdir( $state . '/receipts', 0700 ), 'Private file-step fixture' );
foreach ( [ 'LocalSettings.php', 'LocalSettingsHooks.php', 'LocalSettings_fr.php', 'LocalSettings_en.php',
	'LocalSettings_de.php', 'LocalSettings_es.php', 'LocalSettings_it.php', 'LocalSettings_pt.php' ] as $name ) {
	$path = $state . '/farm/' . $name;
	check( file_put_contents( $path, "<?php\n// Disposable scope fixture\n" ) > 0 &&
		chmod( $path, 0600 ), 'Private dummy configuration' );
}
$scopePath = $state . '/farm/LocalSettings_' . $language . '.php';
$writeScope = static function ( string|bool $value ) use ( $scopePath ): void {
	$bytes = "<?php\n// Disposable scope fixture\n\n" .
		'$wgWikidebatesNativeGraphScopedReadContract = ' . var_export( $value, true ) . ";\n";
	check( file_put_contents( $scopePath . '.new', $bytes ) === strlen( $bytes ) &&
		chmod( $scopePath . '.new', 0600 ) && rename( $scopePath . '.new', $scopePath ),
		'Initialize or disable disposable scope' );
};
$writeScope( $old['contract'] );
$write( 'sentinel.php', 'scope-fixture-sentinel' );
file_put_contents( $state . '/fixture.json', json_encode( [
	'install' => $install, 'language' => $language, 'database' => $testDatabase,
	'socket' => $testSocket, 'user' => WD_TEST_GRAPH_IDENTITY_USER,
	'identity_review' => WD_TEST_GRAPH_IDENTITY_REVIEW,
], JSON_THROW_ON_ERROR ) );
chmod( $state . '/fixture.json', 0600 );
$services = MediaWikiServices::getInstance();
$db = GraphStore::database();
$commit = static fn () => $services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
$owner = new GraphInstallation( $db, $token );
$owner->acquire();
$fpm = null;
$failed = true;
try {
	$owner->configure();
	$installed = $owner->install();
	$checkpoint = static function ( string $contract ) use ( $db, $commit ): void {
		$epoch = Journal::epoch( $db );
		$commit();
		check( Journal::checkpoint( $db, $epoch, $contract, time() + 300, time() ),
			'Disposable reviewed fixture checkpoint' );
		$commit();
	};
	$checkpoint( $old['contract'] );
	$observation = new ArgumentGraphDependencyObservationInstallation( $db, $token,
		$installed['database_sha256'], $old['contract'] );
	$observation->runLocked( 'install' );
	$observation->runLocked( 'start' );
	for ( $i = 0; $i < 10; $i++ ) {
		$status = $observation->runLocked( 'step', 100 );
		if ( $status['generation_matches_observed'] ) {
			break;
		}
	}
	check( $status['generation_matches_observed'], 'Fixture dependency generation' );
	same( 'installed', $observation->runLocked( 'seal-install' )['detail']['status'], 'Native seal installed' );
	same( 'sealed', $observation->runLocked( 'seal-audit' )['detail']['status'], 'Native seal audited' );
	same( 'installed', $observation->runLocked( 'scope-install' )['detail']['status'], 'Native scope installed' );
	$commit();

	// Actual FPM, one non-root worker and a private Unix socket. Disable
	// timestamp validation to prove stale OPcache and targeted recovery.
	$pool = "[global]\nerror_log=$state/fpm.log\npid=$state/fpm.pid\ndaemonize=no\n" .
		"[scope-fixture]\nlisten=$state/fpm.sock\nlisten.mode=0600\npm=static\npm.max_children=1\n" .
		"clear_env=yes\ncatch_workers_output=yes\n" .
		"env[CI]=\"true\"\nenv[GITHUB_ACTIONS]=\"true\"\nenv[WD_TEST_DISPOSABLE_MARIADB]=\"1\"\n" .
		"env[WD_SCOPE_NATIVE_LAB]=$state\n" .
		"php_admin_flag[opcache.enable]=on\nphp_admin_flag[opcache.validate_timestamps]=off\n" .
		"php_admin_value[opcache.file_update_protection]=0\nphp_admin_flag[display_errors]=off\n";
	file_put_contents( $state . '/fpm.conf', $pool );
	$fpm = proc_open( [ '/usr/sbin/php-fpm8.4', '-F', '-y', $state . '/fpm.conf',
		'-d', 'opcache.enable=1', '-d', 'opcache.validate_timestamps=0',
		'-d', 'opcache.file_update_protection=0' ],
		[ [ 'file', '/dev/null', 'r' ], [ 'file', $state . '/fpm.log', 'a' ],
			[ 'file', $state . '/fpm.log', 'a' ] ], $pipes, null, [ 'PATH' => '/usr/bin:/bin' ] );
	check( is_resource( $fpm ), 'Actual PHP-FPM process' );
	for ( $i = 0; $i < 100; $i++ ) {
		clearstatcache();
		if ( file_exists( $state . '/fpm.sock' ) ) {
			break;
		}
		if ( !proc_get_status( $fpm )['running'] ) {
			break;
		}
		usleep( 50000 );
	}
	check( filetype( $state . '/fpm.sock' ) === 'socket', 'Private FPM socket ready' );
	$run = static function ( array $command, array $environment ) use ( $state ): string {
		$process = proc_open( $command, [ [ 'file', '/dev/null', 'r' ], [ 'pipe', 'w' ],
			[ 'file', $state . '/probe-errors.log', 'a' ] ], $pipes, null, $environment );
		check( is_resource( $process ), 'Fixture child starts' );
		stream_set_timeout( $pipes[1], 20 );
		$output = stream_get_contents( $pipes[1], 8193 );
		$meta = stream_get_meta_data( $pipes[1] );
		fclose( $pipes[1] );
		if ( $meta['timed_out'] || !is_string( $output ) || strlen( $output ) > 8192 ) {
			proc_terminate( $process, 9 );
			proc_close( $process );
			throw new RuntimeException( 'Bounded fixture observation failed' );
		}
		check( proc_close( $process ) === 0, 'Fixture child completed' );
		return $output;
	};
	$cli = static function () use ( $run, $state ): array {
		$raw = $run( [ PHP_BINARY, '-d', 'opcache.enable_cli=0', $state . '/probe.php', 'observe' ],
			[ 'PATH' => '/usr/bin:/bin', 'CI' => 'true', 'GITHUB_ACTIONS' => 'true',
				'WD_TEST_DISPOSABLE_MARIADB' => '1', 'WD_SCOPE_NATIVE_LAB' => $state ] );
		return json_decode( $raw, true, 16, JSON_THROW_ON_ERROR );
	};
	$web = static function ( string $action = 'observe' ) use ( $run, $state ): array {
		$raw = $run( [ '/usr/bin/cgi-fcgi', '-bind', '-connect', $state . '/fpm.sock' ], [
			'PATH' => '/usr/bin:/bin', 'SCRIPT_FILENAME' => $state . '/probe.php',
			'SCRIPT_NAME' => '/probe.php', 'REQUEST_METHOD' => 'GET', 'QUERY_STRING' => $action,
			'REQUEST_URI' => '/probe.php?' . $action, 'SERVER_PROTOCOL' => 'HTTP/1.1',
			'SERVER_NAME' => 'example.test', 'SERVER_PORT' => '443', 'HTTPS' => 'on',
			'REMOTE_ADDR' => '127.0.0.1', 'REDIRECT_STATUS' => '200',
		] );
		$parts = preg_split( '/\r?\n\r?\n/', $raw, 2 );
		check( count( $parts ) === 2 && !preg_match( '/^Status: [45]/mi', $parts[0] ),
			'Successful private FastCGI response' );
		return json_decode( $parts[1], true, 16, JSON_THROW_ON_ERROR );
	};
	$pair = static function ( string $contract, string|bool $scope ) use ( $cli, $web, $language ): array {
		$a = $cli();
		$b = $web();
		same( 'cli', $a['sapi'], 'Actual CLI SAPI' );
		same( 'fpm-fcgi', $b['sapi'], 'Actual FPM SAPI' );
		foreach ( [ &$a, &$b ] as &$row ) {
			unset( $row['sapi'], $row['observed_at'] );
		}
		unset( $row );
		same( $a, $b, 'CLI/FPM native scope evidence parity' );
		same( $language, $a['language'], 'Exact wiki language' );
		same( $contract, $a['contract'], 'Exact native reader' );
		same( $scope, $a['scope_value'], 'Actual scope literal' );
		same( $scope === $contract, $a['scope_enabled'], 'Strict native enablement' );
		return $a;
	};
	$baseline = $pair( $old['contract'], $old['contract'] );
	$initialEpoch = $baseline['epoch'];
	$nextReview = $review;
	$previous = $old['contract'];
	for ( $rotation = 1; $rotation <= 2; $rotation++ ) {
		// In this empty, disposable graph only, emulate a separately
		// reviewed handoff; do not infer or publish production authority.
		$predecessorCli = $cli();
		$predecessorFpm = $web();
		$nextReview['reader_review_sha256'] = hash( 'sha256', 'fixture-review-' . $rotation );
		$next = GraphScopeContractEvidence::derive( $nextReview, $language );
		check( $next['contract'] !== $previous, 'Next exact reader differs' );
		$write( 'review.php', $nextReview );
		$checkpoint( $next['contract'] );
		$observation = new ArgumentGraphDependencyObservationInstallation( $db, $token,
			$installed['database_sha256'], $next['contract'] );
		same( false, $observation->runLocked( 'status' )['seal']['planner_current'],
			'Old planner seal cannot authorize new contract' );
		same( 'sealed', $observation->runLocked( 'seal-audit' )['detail']['status'],
			'Fixture independently audits retained rows for new contract' );
		$commit();
		same( [ 'invalidated' => true, 'sentinel_retained' => true ], $web( 'invalidate-review' ),
			'Only new review file invalidated' );
		$stale = $pair( $next['contract'], $previous );
		check( !$stale['scope_enabled'], 'Stale scope fails closed after handoff' );
		// Exercise the actual finite Python file step, not a second PHP
		// replacement. The handoff, peer seal and claim are fixture inputs;
		// CLI/FPM evidence, PHP syntax checks, files and OPcache are real.
		$input = json_encode( [
			'language' => $language, 'rotation' => $rotation,
			'predecessor_cli' => $predecessorCli, 'predecessor_fpm' => $predecessorFpm,
			'next' => $next,
		], JSON_THROW_ON_ERROR );
		check( file_put_contents( $state . '/rotation.json', $input ) === strlen( $input ) &&
			chmod( $state . '/rotation.json', 0600 ), 'Private fixture rotation inputs' );
		$result = $run( [ '/usr/bin/python3', '-B', __DIR__ . '/testGraphScopeNativeFiles.py', $state ],
			[ 'PATH' => '/usr/bin:/bin', 'CI' => 'true', 'GITHUB_ACTIONS' => 'true',
				'WD_TEST_DISPOSABLE_MARIADB' => '1' ] );
		same( "WD_SCOPE_NATIVE_FILE_ROTATION=PASS $language rotation=$rotation\n" .
			"WD_SCOPE_NATIVE_HTTPS=PASS $language rotation=$rotation", trim( $result ),
			'Real file-step and FPM composition' );
		echo $result;
		$after = $pair( $next['contract'], $next['contract'] );
		foreach ( [ 'identity_review', 'physical_sha256', 'instance_sha256', 'epoch' ] as $key ) {
			same( $baseline[$key], $after[$key], 'Stable fixture ' . $key );
		}
		check( $observation->runLocked( 'status' )['seal']['planner_current'], 'Real current planner seal' );
		$previous = $next['contract'];
	}
	$writeScope( false );
	$web( 'invalidate-scope' );
	$pair( $previous, false );
	same( $initialEpoch, Journal::epoch( $db ), 'Scope changes never modify graph epoch' );
	$commit();
	echo "WD_SCOPE_REAL_FPM=PASS $language php=" . PHP_VERSION . " rotations=2\n";
	$failed = false;
} finally {
	if ( is_resource( $fpm ) ) {
		proc_terminate( $fpm );
		proc_close( $fpm );
	}
	if ( $failed ) {
		foreach ( [ 'fpm.log', 'probe-errors.log' ] as $log ) {
			if ( is_file( $state . '/' . $log ) ) {
				fwrite( STDERR, substr( file_get_contents( $state . '/' . $log ), -12000 ) );
			}
		}
	}
	$owner->release( $failed );
}
