<?php
/** Disposable native two-runtime pipe exchange. Never an installed endpoint. */
use MediaWiki\Extension\Wikidebates\Reading\InterlanguageReplayFence as Fence;
use MediaWiki\MediaWikiServices;
use MediaWiki\Title\Title;
use MediaWiki\WikiMap\WikiMap;

if ( PHP_SAPI !== 'cli' || getenv( 'CI' ) !== 'true' ||
	getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ) {
	throw new RuntimeException( 'Wrong disposable authenticated pair context' );
}
$role = getenv( 'WD_CI_AUTH_PAIR_ROLE' );
$wiki = WikiMap::getCurrentWikiId();
if ( !in_array( $role, [ 'source', 'dependent' ], true ) ||
	$wiki !== ( $role === 'source' ? 'ill_ci_fr' : 'ill_ci_en' ) ) {
	throw new RuntimeException( 'Wrong disposable transport role' );
}
$config = MediaWikiServices::getInstance()->getMainConfig();
$review = $config->get( Fence::CONFIG );
$root = getenv( 'WD_BOUNDARY_CONFIG' );
if ( !is_string( $root ) || !is_array( $review ) ||
	$review['directory'] !== $root . '/boundary-pair-fence' ||
	array_keys( $review['epochs'] ) !== [ 'ill_ci_fr', 'ill_ci_en' ] ) {
	throw new RuntimeException( 'Wrong disposable pair descriptor' );
}
$pair = [
	'source_wiki' => 'ill_ci_fr', 'source_language' => 'fr',
	'source_epoch' => $review['epochs']['ill_ci_fr'],
	'dependent_wiki' => 'ill_ci_en', 'dependent_language' => 'en',
	'dependent_epoch' => $review['epochs']['ill_ci_en'],
];
$keyPath = $review['directory'] . '/transport-key';
if ( is_link( $keyPath ) || !is_file( $keyPath ) ||
	( fileperms( $keyPath ) & 0077 ) !== 0 ) {
	throw new RuntimeException( 'Missing private disposable key' );
}
$key = file_get_contents( $keyPath, false, null, 0, 33 );
if ( !is_string( $key ) || strlen( $key ) !== 32 ) {
	throw new RuntimeException( 'Wrong disposable key size' );
}
$auth = InterlanguageAuthenticatedPairObservation::class;
$frameLimit = 4096;
$encode = static fn ( $value ) => json_encode(
	$value, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES
);
$decode = static function ( $bytes ) use ( $encode, $frameLimit ) {
	try {
		if ( !is_string( $bytes ) || $bytes === '' || strlen( $bytes ) > $frameLimit ) {
			return null;
		}
		$value = json_decode( $bytes, true, 8, JSON_THROW_ON_ERROR );
		// Exact re-encoding rejects duplicate keys, alternate encodings,
		// whitespace/trailing data and noncanonical numeric syntax.
		return $encode( $value ) === $bytes ? $value : null;
	} catch ( Throwable $error ) {
		return null;
	}
};
$lease = Fence::acquireForPair( $config, 'ill_ci_fr', 'ill_ci_en' );
try {
	if ( $role === 'source' ) {
		// Dedicated inherited descriptors, distinct from eval input and
		// all MediaWiki diagnostics. No HTTP or public route.
		$input = fopen( 'php://fd/3', 'rb' );
		$output = fopen( 'php://fd/4', 'wb' );
		if ( !$input || !$output ) {
			throw new RuntimeException( 'Missing private pipe' );
		}
		try {
			$request = $decode( stream_get_contents( $input, $frameLimit + 1 ) );
			$response = $lease === null ? null : $auth::answer( $request, $pair, $key );
			$frame = $encode( $response );
			if ( strlen( $frame ) > $frameLimit || fwrite( $output, $frame ) !== strlen( $frame ) ) {
				throw new RuntimeException( 'Private response write failed' );
			}
		} finally {
			fclose( $input );
			fclose( $output );
		}
	} else {
		$observed = null;
		if ( $lease !== null ) {
			$case = getenv( 'WD_CI_AUTH_PAIR_CASE' );
			if ( in_array( $case, [ 'socket-valid', 'socket-wrong-title', 'socket-stale-epoch',
				'socket-wrong-key', 'socket-real-store', 'socket-store' ], true ) ) {
				$socket = $root . '/private-pair-http/pair.sock';
				$pageid = (int)getenv( 'WD_CI_AUTH_PAIR_PAGE' );
				$peerTitle = (string)getenv( 'WD_CI_AUTH_PAIR_TITLE' );
				$challengePair = $pair;
				if ( $case === 'socket-stale-epoch' ) {
					$challengePair['source_epoch'] = str_repeat( '0', 64 );
				}
				$source = InterlanguagePrivatePairTransport::observe( $socket, $challengePair, $pageid,
					$case === 'socket-wrong-title' ? 'Wrong disposable target' : $peerTitle,
					$case === 'socket-wrong-key' ? str_repeat( 'x', 32 ) : $key );
				$observed = $source === null ? null : InterlanguageDirectPairObservation::dependent(
					$source, Title::newFromText( $peerTitle )
				);
				if ( $case === 'socket-store' ) {
					if ( $observed === null ) { throw new RuntimeException( 'No private source observation' ); }
					require __DIR__ . '/interlanguage-store-envelope.php';
					wdTestPairStorageEnvelope( $observed, $review, $lease );
				} elseif ( $case === 'socket-real-store' ) {
					if ( $observed === null ) { throw new RuntimeException( 'No private source observation' ); }
					require_once __DIR__ . '/interlanguage-real-graph-store.php';
					wdTestPublishRealGraphStore( $observed, $review, $lease );
				}
				echo 'WD_AUTH_PAIR ' . $encode( $observed ) . "\n";
				return;
			}
			if ( !in_array( $case, [ 'valid', 'tampered-request', 'duplicate-request',
				'tampered-response', 'wrong-title', 'stale-epoch', 'store', 'real-store' ], true ) ) {
				throw new RuntimeException( 'Unknown disposable transport case' );
			}
			$pageid = (int)getenv( 'WD_CI_AUTH_PAIR_PAGE' );
			$peerTitle = (string)getenv( 'WD_CI_AUTH_PAIR_TITLE' );
			$challengePair = $pair;
			if ( $case === 'stale-epoch' ) {
				$challengePair['source_epoch'] = str_repeat( '0', 64 );
			}
			$pending = $auth::challenge( $challengePair, $pageid,
				$case === 'wrong-title' ? 'Wrong disposable target' : $peerTitle, $key );
			if ( $pending === null ) {
				throw new RuntimeException( 'Could not create disposable challenge' );
			}
			$request = $pending;
			if ( $case === 'tampered-request' ) {
				$request['source_pageid']++;
			}
			$frame = $encode( $request );
			if ( $case === 'duplicate-request' ) {
				$frame = '{"version":1,' . substr( $frame, 1 );
			}
			if ( strlen( $frame ) > $frameLimit ) {
				throw new RuntimeException( 'Oversize disposable request' );
			}
			$env = getenv();
			$env['MW_CONFIG_FILE'] = $root . '/fr/LocalSettings.php';
			$env['WD_CI_AUTH_PAIR_ROLE'] = 'source';
			$env['WD_CI_AUTH_PAIR_FILE'] = __FILE__;
			$proc = proc_open( [ PHP_BINARY, 'maintenance/run.php', 'eval' ], [
				0 => [ 'pipe', 'r' ], 1 => [ 'file', '/dev/null', 'w' ],
				2 => [ 'file', '/dev/null', 'w' ], 3 => [ 'pipe', 'r' ], 4 => [ 'pipe', 'w' ],
			], $pipes, dirname( __DIR__, 2 ), $env, [ 'bypass_shell' => true ] );
			if ( !is_resource( $proc ) ) {
				throw new RuntimeException( 'Cannot start disposable source runtime' );
			}
			try {
				$deadline = hrtime( true ) + 4_000_000_000;
				$command = "require getenv('WD_CI_AUTH_PAIR_FILE');\n";
				if ( fwrite( $pipes[0], $command ) !== strlen( $command ) ||
					fwrite( $pipes[3], $frame ) !== strlen( $frame ) ) {
					throw new RuntimeException( 'Private request write failed' );
				}
				fclose( $pipes[0] );
				fclose( $pipes[3] );
				stream_set_blocking( $pipes[4], false );
				$bytes = '';
				do {
					if ( hrtime( true ) >= $deadline ) {
						throw new RuntimeException( 'Disposable transport deadline exceeded' );
					}
					$chunk = fread( $pipes[4], $frameLimit + 1 - strlen( $bytes ) );
					if ( $chunk === false ) {
						throw new RuntimeException( 'Private response read failed' );
					}
					$bytes .= $chunk;
					if ( strlen( $bytes ) > $frameLimit ) {
						throw new RuntimeException( 'Oversize private response' );
					}
					$status = proc_get_status( $proc );
					if ( feof( $pipes[4] ) && !$status['running'] ) {
						break;
					}
					usleep( 1000 );
				} while ( true );
				if ( $status['exitcode'] !== 0 || $bytes === '' ) {
					throw new RuntimeException( 'Disposable source process failed' );
				}
				$response = $decode( $bytes );
				if ( $case === 'tampered-response' ) {
					if ( !is_array( $response ) ) {
						throw new RuntimeException( 'Expected signed response to tamper' );
					}
					$response['observation']['revision']++;
				}
				$source = $auth::consume( $pending, $response, $pair, $key );
				if ( $pending !== null ) {
					throw new RuntimeException( 'Outstanding challenge not consumed' );
				}
				if ( $source !== null ) {
					$observed = InterlanguageDirectPairObservation::dependent(
						$source, Title::newFromText( $peerTitle )
					);
				}
				if ( $case === 'store' ) {
					if ( $observed === null ) {
						throw new RuntimeException( 'No actual dependent observation for storage fixture' );
					}
					require __DIR__ . '/interlanguage-store-envelope.php';
					wdTestPairStorageEnvelope( $observed, $review, $lease );
				} elseif ( $case === 'real-store' ) {
					if ( $observed === null ) {
						throw new RuntimeException( 'No actual dependent observation for real storage' );
					}
					require_once __DIR__ . '/interlanguage-real-graph-store.php';
					wdTestPublishRealGraphStore( $observed, $review, $lease );
				}
			} finally {
				foreach ( $pipes as $pipe ) {
					if ( is_resource( $pipe ) ) { fclose( $pipe ); }
				}
				if ( proc_get_status( $proc )['running'] ) {
					proc_terminate( $proc, 9 );
				}
				proc_close( $proc );
			}
		}
		// The actual dependent runtime holds both locks through observation
		// and this synchronous synthetic result handoff (not HTML replay).
		echo 'WD_AUTH_PAIR ' . $encode( $observed ) . "\n";
	}
} finally {
	if ( $lease !== null ) { Fence::release( $lease ); }
}
