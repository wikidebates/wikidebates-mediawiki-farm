<?php
declare( strict_types = 1 );
require_once __DIR__ . '/../../maintenance/ServerIncidentArchive.php';

$now = 1798305600;
$file = tempnam( sys_get_temp_dir(), 'incident-probe-' );
try {
	$base = [
		'schema' => 1,
		'end_utc' => gmdate( DATE_ATOM, $now ),
		'fpm' => [ 'completed' => 42 ],
		'sources' => [ 'fpm_error' => 'ok' ],
	];
	$check = static function ( array $data, ?array $expected ) use ( $file, $now ): void {
		file_put_contents( $file, json_encode( $data, JSON_THROW_ON_ERROR ) );
		$result = ServerIncidentArchive::loadRecentFpmProbe( $file, $now );
		if ( !array_key_exists( 'max_children_events_at', $result )
			|| $result['max_children_events_at'] !== $expected || $result['completed'] !== 42
		) {
			throw new RuntimeException( 'Unexpected probe projection' );
		}
	};
	$check( $base, null );
	$check( $base + [ 'max_children_events_utc' => [] ], [] );
	$a = gmdate( DATE_ATOM, $now - 100 );
	$b = gmdate( DATE_ATOM, $now - 200 );
	$check( $base + [ 'max_children_events_utc' => [ $a, $b, $a ] ], [ $now - 200, $now - 100 ] );
	foreach ( [ [ 'bad' ], [ gmdate( DATE_ATOM, $now + 1 ) ],
		[ gmdate( DATE_ATOM, $now - 901 ) ], array_fill( 0, 6, $a ),
		[ 'x' => $a ], [ 123 ], [ '2026-02-30T00:00:00+00:00' ] ] as $invalid
	) {
		$check( $base + [ 'max_children_events_utc' => $invalid ], null );
	}
	$unavailable = $base;
	$unavailable['sources']['fpm_error'] = 'unavailable';
	$check( $unavailable + [ 'max_children_events_utc' => [ $a ] ], null );
	echo "Incident probe warning projection OK\n";
} finally {
	unlink( $file );
}
