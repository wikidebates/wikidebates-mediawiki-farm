<?php

require dirname( __DIR__, 2 ) . '/maintenance/WikidebatesGraphReviewSettings.php';

function same( mixed $expected, mixed $actual, string $label ): void {
	if ( $expected !== $actual ) {
		throw new RuntimeException( $label );
	}
}

$dir = sys_get_temp_dir() . '/wd-graph-review-' . bin2hex( random_bytes( 12 ) );
mkdir( $dir, 0700 );
$path = $dir . '/review.json';
$tmp = $dir . '/replacement.json';
$link = $dir . '/link.json';
$review = [ 'language' => 'fr', 'review_sha256' => str_repeat( 'a', 64 ) ];
$write = static function ( string $name, string $bytes ): void {
	file_put_contents( $name, $bytes );
	chmod( $name, 0600 );
};
try {
	same( [], WikidebatesGraphReviewSettings::read( $path, 'fr' ), 'Missing file must fail closed' );
	$write( $path, json_encode( $review, JSON_THROW_ON_ERROR ) );
	same( $review, WikidebatesGraphReviewSettings::read( $path, 'fr' ), 'Valid private descriptor' );
	same( [], WikidebatesGraphReviewSettings::read( $path, 'en' ), 'Wrong wiki refused' );
	same( [], WikidebatesGraphReviewSettings::read( $path, 'de' ), 'Unknown wiki refused' );
	same( [], WikidebatesGraphReviewSettings::read( 'review.json', 'fr' ), 'Relative path refused' );
	chmod( $path, 0644 );
	same( [], WikidebatesGraphReviewSettings::read( $path, 'fr' ), 'Public file refused' );
	chmod( $path, 0600 );
	chmod( $dir, 0755 );
	same( [], WikidebatesGraphReviewSettings::read( $path, 'fr' ), 'Public directory refused' );
	chmod( $dir, 0700 );
	symlink( $path, $link );
	same( [], WikidebatesGraphReviewSettings::read( $link, 'fr' ), 'Symbolic link refused' );
	unlink( $link );
	link( $path, $link );
	same( [], WikidebatesGraphReviewSettings::read( $path, 'fr' ), 'Hard link refused' );
	unlink( $link );
	same( [], WikidebatesGraphReviewSettings::read( $dir . '/../' . basename( $dir ) . '/review.json', 'fr' ),
		'Noncanonical path refused' );
	$write( $path, '{' );
	same( [], WikidebatesGraphReviewSettings::read( $path, 'fr' ), 'Malformed JSON refused' );
	$write( $path, str_repeat( 'x', 16385 ) );
	same( [], WikidebatesGraphReviewSettings::read( $path, 'fr' ), 'Oversized file refused' );
	$write( $path, json_encode( $review, JSON_THROW_ON_ERROR ) );
	same( $review, WikidebatesGraphReviewSettings::load( $path, 'fr' ), 'LocalSettings load' );
	same( hash( 'sha256', $path ), WD_GRAPH_READ_REVIEW_SOURCE_SHA256, 'Source path bound without exposing it' );
	$next = [ 'review_sha256' => str_repeat( 'b', 64 ) ] + $review;
	$write( $tmp, json_encode( $next, JSON_THROW_ON_ERROR ) );
	rename( $tmp, $path );
	same( $next, WikidebatesGraphReviewSettings::read( $path, 'fr' ), 'Atomic replacement visible without OPcache' );
	$write( $tmp, json_encode( $next, JSON_THROW_ON_ERROR ) );
	same( [], WikidebatesGraphReviewSettings::load( $tmp, 'fr' ), 'Conflicting configured source refused' );
	echo "OK: private graph review file and atomic replacement\n";
} finally {
	foreach ( [ $link, $tmp, $path ] as $name ) {
		if ( is_file( $name ) || is_link( $name ) ) {
			unlink( $name );
		}
	}
	rmdir( $dir );
}
