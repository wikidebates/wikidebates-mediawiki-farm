<?php

// Use the actual pinned Core fingerprint class, not a surrogate.
if ( PHP_SAPI !== 'cli' ) {
	throw new RuntimeException( 'CLI only' );
}
$source = getenv( 'WD_GRAPH_FINGERPRINT_SOURCE' );
if ( !is_string( $source ) || !is_file( $source ) ) {
	throw new RuntimeException( 'Missing exact pinned fingerprint implementation' );
}
require_once $source;
putenv( 'WD_GRAPH_RELOCATION_LIBRARY_ONLY=1' );
require_once dirname( __DIR__, 2 ) . '/maintenance/InspectGraphHookRelocation.php';

function checkRelocation( bool $ok, string $message ): void {
	if ( !$ok ) {
		throw new RuntimeException( $message );
	}
}

if ( ( $argv[1] ?? '' ) === '--child' ) {
	require $argv[2] . '/fixture.php';
	$count = 0;
	[ $raw, $mapped ] = WDGraphHookRelocationEvidence::closurePair(
		RelocationFixture::make( (int)$argv[4] ), [ 17 ], $argv[2], $argv[3], $count
	);
	echo json_encode( [ $raw, $mapped, $count ], JSON_THROW_ON_ERROR );
	exit;
}
$directory = sys_get_temp_dir() . '/wd-relocation-test-' . bin2hex( random_bytes( 8 ) );
mkdir( $directory, 0700 );
$one = $directory . '/installed';
$two = $directory . '/staged';
mkdir( $one, 0700 );
mkdir( $two, 0700 );
$fixture = <<<'FIXTURE'
<?php
final class RelocationFixture {
	public static function make( int $value ): Closure {
		return static function () use ( $value ) { return $value; };
	}
}
FIXTURE;
file_put_contents( $one . '/fixture.php', $fixture );
file_put_contents( $two . '/fixture.php', $fixture );
$run = static function ( string $from, string $to, int $value ): array {
	$p = proc_open( [ PHP_BINARY, __FILE__, '--child', $from, $to, (string)$value ],
		[ 0 => [ 'pipe', 'r' ], 1 => [ 'pipe', 'w' ], 2 => [ 'pipe', 'w' ] ], $pipes );
	checkRelocation( is_resource( $p ), 'Cannot launch child' );
	fclose( $pipes[0] );
	$out = stream_get_contents( $pipes[1] );
	$err = stream_get_contents( $pipes[2] );
	fclose( $pipes[1] );
	fclose( $pipes[2] );
	return [ proc_close( $p ), $out, $err ];
};
try {
	[ $status, $out, $err ] = $run( $one, $one, 7 );
	checkRelocation( $status === 0, $err );
	$a = json_decode( $out, true, 512, JSON_THROW_ON_ERROR );
	[ $status, $out, $err ] = $run( $two, $one, 7 );
	checkRelocation( $status === 0, $err );
	$b = json_decode( $out, true, 512, JSON_THROW_ON_ERROR );
	checkRelocation( $a[0] === $a[1] && $a[2] === 0 && $a[0] !== $b[0] &&
		$a[0] === $b[1] && $b[2] === 3, 'Path-only scope/defining-file relocation not reproduced' );
	[ $status, $out, $err ] = $run( $two, $one, 8 );
	checkRelocation( $status === 0, $err );
	$c = json_decode( $out, true, 512, JSON_THROW_ON_ERROR );
	checkRelocation( $c[1] !== $a[0], 'Capture change incorrectly normalized' );
	file_put_contents( $two . '/fixture.php', $fixture . "\n// changed source\n" );
	[ $status ] = $run( $two, $one, 7 );
	checkRelocation( $status !== 0, 'Different defining file incorrectly accepted' );
} finally {
	unlink( $one . '/fixture.php' );
	unlink( $two . '/fixture.php' );
	rmdir( $one );
	rmdir( $two );
	rmdir( $directory );
}
echo "HOOK_RELOCATION_REAL_CORE_FIXTURE_PASS\n";
