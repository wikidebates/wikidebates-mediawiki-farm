<?php

declare( strict_types=1 );

require dirname( __DIR__, 2 ) . '/scripts/editorial-seo/EditorialSeoMigration.php';

/** Exercise the real read-only source checker with complete synthetic API responses. */
function checkSources( string $lang, array $input ): array {
	$process = proc_open(
		[ PHP_BINARY, __DIR__ . '/checkEditorialSeoSources.php', $lang ],
		[ [ 'pipe', 'r' ], [ 'pipe', 'w' ], [ 'pipe', 'w' ] ],
		$pipes
	);
	if ( !is_resource( $process ) ) {
		throw new RuntimeException( 'Cannot start source checker' );
	}
	$json = json_encode( $input, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE );
	if ( fwrite( $pipes[0], $json ) !== strlen( $json ) ) {
		throw new RuntimeException( 'Incomplete synthetic API input' );
	}
	fclose( $pipes[0] );
	$out = stream_get_contents( $pipes[1] );
	$err = stream_get_contents( $pipes[2] );
	fclose( $pipes[1] );
	fclose( $pipes[2] );
	return [ proc_close( $process ), $out, $err ];
}

function mustReject( string $lang, array $input, string $reason ): void {
	[ $code, $out, $err ] = checkSources( $lang, $input );
	if ( $code === 0 || str_contains( $out, 'FULL_SOURCE_OK' ) || !str_contains( $err, $reason ) ) {
		throw new RuntimeException( 'Expected strict rejection: ' . $reason . "\n" . $out . "\n" . $err );
	}
}

$dir = dirname( __DIR__, 2 ) . '/docs/editorial-seo';
$valid = 0;
$rejected = 0;
$covered = [ 'existing-metadata' => false, 'duplicate-replacement' => false, 'unchanged-template' => false ];
foreach ( EditorialSeoMigration::COUNTS as $lang => $count ) {
	$entries = EditorialSeoMigration::load( $lang, $dir );
	$pages = [];
	foreach ( $entries as $entry ) {
		$source = "Synthetic pre-migration page.\n";
		foreach ( $entry['operations'] ?? [] as $op ) {
			if ( $op['kind'] === 'replace' ) {
				$source .= $op['before'] . "\n";
			}
		}
		$pages[] = [
			'title' => $entry['title'],
			'revisions' => [ [
				'revid' => $entry['revid'],
				'slots' => [ 'main' => [ 'content' => $source ] ],
			] ],
		];
	}
	$input = [
		'pages' => $pages,
		'callers' => array_map(
			static fn ( string $title ): array => [ 'title' => $title ],
			EditorialSeoMigration::expectedCallers( $lang, $entries )
		),
	];
	[ $code, $out, $err ] = checkSources( $lang, $input );
	if ( $code !== 0 || trim( $out ) !== 'FULL_SOURCE_OK ' . $lang . ' ' . count( $entries ) . ' pages' ) {
		throw new RuntimeException( 'Valid fixture rejected: ' . $lang . "\n" . $out . "\n" . $err );
	}
	$valid++;
	$changed = $input;
	$changed['callers'][] = [ 'title' => 'Unexpected synthetic caller' ];
	mustReject( $lang, $changed, 'Caller inventory changed: ' . $lang );
	$rejected++;
	foreach ( [ 'stale-revision', 'missing', 'redirect', 'missing-content' ] as $case ) {
		$changed = $input;
		switch ( $case ) {
			case 'stale-revision':
				$changed['pages'][0]['revisions'][0]['revid']++;
				break;
			case 'missing':
			case 'redirect':
				$changed['pages'][0][$case] = true;
				break;
			case 'missing-content':
				unset( $changed['pages'][0]['revisions'][0]['slots']['main']['content'] );
				break;
		}
		mustReject( $lang, $changed, 'Unverified or changed source: ' . $entries[0]['title'] );
		$rejected++;
	}
	foreach ( $entries as $i => $entry ) {
		$changed = $input;
		if ( isset( $entry['template'] ) && !$covered['unchanged-template'] ) {
			$changed['pages'][$i]['revisions'][0]['slots']['main']['content'] = $entry['template'];
			mustReject( $lang, $changed, 'Unchanged: ' . $entry['title'] );
			$covered['unchanged-template'] = true;
			$rejected++;
		} elseif ( ( $entry['operations'][0]['kind'] ?? null ) === 'append' && !$covered['existing-metadata'] ) {
			$changed['pages'][$i]['pageprops'] = [ 'description' => 'Already present' ];
			mustReject( $lang, $changed, 'Existing metadata: ' . $entry['title'] );
			$covered['existing-metadata'] = true;
			$rejected++;
		} elseif ( ( $entry['operations'][0]['kind'] ?? null ) === 'replace' && !$covered['duplicate-replacement'] ) {
			$changed['pages'][$i]['revisions'][0]['slots']['main']['content'] .= $entry['operations'][0]['before'];
			mustReject( $lang, $changed, 'Missing or ambiguous replacement: ' . $entry['title'] );
			$covered['duplicate-replacement'] = true;
			$rejected++;
		}
	}
}
if ( in_array( false, $covered, true ) || $valid !== count( EditorialSeoMigration::COUNTS ) ) {
	throw new RuntimeException( 'Incomplete source preflight contract coverage' );
}
echo "OK: $valid complete source fixtures; $rejected strict rejections\n";
