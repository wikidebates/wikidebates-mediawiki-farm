<?php
/**
 * Draft private FR source entrypoint, NOT a public MediaWiki route.
 * Provision a reviewed COPY outside the installation/document root and
 * set WD_INTERLANGUAGE_SOURCE_CONFIG only in its dedicated FPM pool.
 * A fixed local gateway must enforce the route, method, request length,
 * client isolation and concurrency. No automatic installation or opt-in.
 */
use MediaWiki\Extension\Wikidebates\Reading\InterlanguageReplayFence as Fence;
use MediaWiki\MediaWikiServices;
use MediaWiki\WikiMap\WikiMap;

/** Trusted local private file, never a request-selected filename. */
function wdPrivatePairFile( string $path, int $limit ): ?string {
	if ( $path === '' || $path[0] !== '/' || realpath( $path ) !== $path ) {
		return null;
	}
	clearstatcache( true, $path );
	$before = @lstat( $path );
	if ( !is_array( $before ) || ( $before['mode'] & 0170000 ) !== 0100000 ||
		( $before['mode'] & 0077 ) !== 0 || $before['nlink'] !== 1 ||
		$before['size'] < 1 || $before['size'] > $limit ) {
		return null;
	}
	$handle = @fopen( $path, 'rb' );
	if ( $handle === false ) { return null; }
	try {
		$opened = fstat( $handle );
		$bytes = stream_get_contents( $handle, $limit + 1 );
		clearstatcache( true, $path );
		$after = @lstat( $path );
		if ( !is_array( $opened ) || !is_array( $after ) ) { return null; }
		// Reading may itself change atime (relatime/strictatime). Compare
		// the immutable identity, permissions and modification metadata,
		// not that access timestamp.
		foreach ( [ 'dev', 'ino', 'mode', 'nlink', 'uid', 'gid', 'size', 'mtime', 'ctime' ] as $field ) {
			if ( $before[$field] !== $opened[$field] || $before[$field] !== $after[$field] ) {
				return null;
			}
		}
		return is_string( $bytes ) && strlen( $bytes ) === $before['size'] ? $bytes : null;
	} finally { fclose( $handle ); }
}

function wdPrivatePairRefuse( int $status ): void {
	if ( !headers_sent() ) {
		header_remove();
		http_response_code( $status );
		header( 'Content-Length: 0' );
		header( 'Cache-Control: no-store' );
	}
}

function wdPrivatePairSource(): void {
	// local_only=true: do not accept CGI/request environment as provisioning.
	$descriptor = getenv( 'WD_INTERLANGUAGE_SOURCE_CONFIG', true );
	if ( PHP_SAPI !== 'fpm-fcgi' || !is_string( $descriptor ) || $descriptor === '' ||
		( $_SERVER['REQUEST_METHOD'] ?? '' ) !== 'POST' ||
		( $_SERVER['REQUEST_URI'] ?? '' ) !== '/wd-interlanguage-pair-v1' ||
		( $_SERVER['QUERY_STRING'] ?? '' ) !== '' ||
		( $_SERVER['CONTENT_TYPE'] ?? '' ) !== 'application/json' ||
		isset( $_SERVER['HTTP_COOKIE'] ) || isset( $_SERVER['HTTP_AUTHORIZATION'] ) ) {
		wdPrivatePairRefuse( 404 );
		return;
	}
	$length = $_SERVER['CONTENT_LENGTH'] ?? '';
	if ( !is_string( $length ) || !preg_match( '/\A[1-9][0-9]{0,3}\z/D', $length ) ||
		(int)$length > 4096 ) {
		wdPrivatePairRefuse( 400 );
		return;
	}
	$input = fopen( 'php://input', 'rb' );
	$frame = $input === false ? false : stream_get_contents( $input, 4097 );
	if ( is_resource( $input ) ) { fclose( $input ); }
	if ( !is_string( $frame ) || strlen( $frame ) !== (int)$length ) {
		wdPrivatePairRefuse( 400 );
		return;
	}
	$initialLevel = ob_get_level();
	if ( $initialLevel !== 0 || headers_sent() ) { wdPrivatePairRefuse( 503 ); return; }
	ob_start();
	try {
		$raw = wdPrivatePairFile( $descriptor, 4096 );
		$local = $raw === null ? null : json_decode( $raw, true, 8, JSON_THROW_ON_ERROR );
		if ( !is_array( $local ) || count( $local ) !== 7 ) { throw new RuntimeException( 'descriptor' ); }
		foreach ( [ 'install', 'settings', 'source_wiki', 'source_language',
			'dependent_wiki', 'dependent_language', 'key_path' ] as $field ) {
			if ( !is_string( $local[$field] ?? null ) || $local[$field] === '' ) {
				throw new RuntimeException( 'descriptor field' );
			}
		}
		$install = $local['install'];
		$settings = $local['settings'];
		$script = realpath( __FILE__ );
		if ( $install === '/' || realpath( $install ) !== $install ||
			realpath( $settings ) !== $settings || !is_file( $settings ) ||
			!is_string( $script ) || str_starts_with( $script, $install . '/' ) ||
			str_starts_with( $descriptor, $install . '/' ) ||
			str_starts_with( $local['key_path'], $install . '/' ) ||
			!is_file( $install . '/includes/WebStart.php' ) ) {
			throw new RuntimeException( 'private installation boundary' );
		}
		$key = wdPrivatePairFile( $local['key_path'], 32 );
		if ( $key === null || strlen( $key ) !== 32 ) { throw new RuntimeException( 'key' ); }
		define( 'MW_INSTALL_PATH', $install );
		define( 'MW_CONFIG_FILE', $settings );
		define( 'MW_ENTRY_POINT', 'wikidebates-private-pair' );
		define( 'MW_NO_SESSION', true );
		define( 'WD_INTERLANGUAGE_PRIVATE_SOURCE', true );
		// WebStart uses global configuration variables; bootstrap at file
		// scope through a dedicated function-free include below is required.
		// Do not instantiate a second MediaWiki runtime in an existing one.
		$GLOBALS['wdPrivatePairInvocation'] = [ $local, $frame, $key ];
	} catch ( Throwable $error ) {
		while ( ob_get_level() > $initialLevel ) { ob_end_clean(); }
		wdPrivatePairRefuse( 503 );
	}
}

wdPrivatePairSource();
if ( !isset( $GLOBALS['wdPrivatePairInvocation'] ) ) { return; }
[ $wdPairLocal, $wdPairFrame, $wdPairKey ] = $GLOBALS['wdPrivatePairInvocation'];
unset( $GLOBALS['wdPrivatePairInvocation'] );
$wdPairLease = null;
$wdPairPhase = 'bootstrap';
try {
	// Mirror the normal installation-root entrypoint's working directory.
	// This is an independently provisioned canonical path, never a request value.
	if ( !chdir( MW_INSTALL_PATH ) ) { throw new RuntimeException( 'working directory' ); }
	require MW_INSTALL_PATH . '/includes/WebStart.php';
	$wdPairPhase = 'configuration';
	$wdPairConfig = MediaWikiServices::getInstance()->getMainConfig();
	$wdPairReview = $wdPairConfig->get( Fence::CONFIG );
	$wdPairSource = $wdPairLocal['source_wiki'];
	$wdPairDependent = $wdPairLocal['dependent_wiki'];
	if ( WikiMap::getCurrentWikiId() !== $wdPairSource ||
		$wdPairConfig->get( 'LanguageCode' ) !== $wdPairLocal['source_language'] ||
		!is_array( $wdPairReview ) ) {
		throw new RuntimeException( 'source role' );
	}
	$wdPairPhase = 'lease';
	$wdPairLease = Fence::acquireForPair( $wdPairConfig, $wdPairSource, $wdPairDependent );
	if ( $wdPairLease === null ) { throw new RuntimeException( 'pair lease' ); }
	$wdPair = [
		'source_wiki' => $wdPairSource, 'source_language' => $wdPairLocal['source_language'],
		'source_epoch' => $wdPairReview['epochs'][$wdPairSource],
		'dependent_wiki' => $wdPairDependent, 'dependent_language' => $wdPairLocal['dependent_language'],
		'dependent_epoch' => $wdPairReview['epochs'][$wdPairDependent],
	];
	$wdPairPhase = 'observation';
	$wdPairAnswer = InterlanguagePrivatePairTransport::answerFrame( $wdPairFrame, $wdPair, $wdPairKey );
	unset( $wdPairKey, $wdPairFrame );
	$wdPairPhase = $wdPairAnswer === null ? 'refused' : 'response';
	// Do not accidentally return bootstrap warnings or native cookies.
	// The dedicated pool has output_buffering=0 and display_errors=off.
	if ( ob_get_level() !== 1 || ob_get_contents() !== '' || headers_sent() ||
		!is_string( $wdPairAnswer ) ) { throw new RuntimeException( 'private answer' ); }
	ob_end_clean();
	header_remove();
	http_response_code( 200 );
	header( 'Content-Type: application/json' );
	header( 'Content-Length: ' . strlen( $wdPairAnswer ) );
	header( 'Cache-Control: no-store' );
	echo $wdPairAnswer;
	// Keep the source lease until the bounded FPM response is handed off.
	fastcgi_finish_request();
} catch ( Throwable $error ) {
	while ( ob_get_level() > 0 ) { ob_end_clean(); }
	// Fixed phase only. Never log exception strings, payloads, key or
	// challenge. Ordinary negative observation is not an incident.
	if ( $wdPairPhase !== 'refused' ) {
		error_log( 'WD_PRIVATE_PAIR_SOURCE_FAILURE phase=' . $wdPairPhase );
		// In the disposable CI only, record the exact public tracked
		// source location and exception class, never messages or traces.
		if ( getenv( 'WD_CI_PAIR_SOURCE_TEST', true ) === 'fixture-v1' &&
			$wdPairLocal['source_wiki'] === 'ill_ci_fr' && $wdPairLocal['dependent_wiki'] === 'ill_ci_en' ) {
			// FPM's INI parser can coerce bare boolean words. Check
			// exact synthetic guard values without exposing environment.
			error_log( 'WD_PRIVATE_PAIR_CI_ENV ci=' . (int)( getenv( 'CI' ) === 'true' ) .
				' actions=' . (int)( getenv( 'GITHUB_ACTIONS' ) === 'true' ) .
				' boundary=' . (int)( getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) === '1' ) );
			$file = $error->getFile();
			$prefix = MW_INSTALL_PATH . '/';
			$site = str_starts_with( $file, $prefix ) ? substr( $file, strlen( $prefix ) ) : '';
			if ( $file === __FILE__ ) {
				$site = 'private-entrypoint';
			} elseif ( $file === MW_CONFIG_FILE ) {
				$site = 'fixture-settings';
			} elseif ( !preg_match( '~\A(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.php\z~D', $site ) ||
				strlen( $site ) > 220 ) {
				$site = 'other';
			}
			$type = str_replace( '\\', '.', get_class( $error ) );
			if ( !preg_match( '~\A[A-Za-z_][A-Za-z0-9_.]{0,180}\z~D', $type ) ) { $type = 'unknown'; }
			// Class and line remain visible even for a non-installation file.
			// Do not log paths to local/private files or exception text.
			error_log( 'WD_PRIVATE_PAIR_CI_EXCEPTION ' . $site . ':' . $error->getLine() . ' ' . $type );
		}
	}
	wdPrivatePairRefuse( 503 );
} finally {
	if ( $wdPairLease !== null ) { Fence::release( $wdPairLease ); }
}
