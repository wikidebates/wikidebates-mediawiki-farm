<?php
/** Disposable convergence of actual HTTP producer, graph validator and atomic Store. */
use MediaWiki\Extension\MinervaFileCache\ResponsePolicy;
use MediaWiki\Extension\MinervaFileCache\Store;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphRenderCache;
use MediaWiki\Extension\Wikidebates\Reading\AnonymousCacheSafety;
use MediaWiki\Extension\Wikidebates\Reading\FileSecurityFence;
use MediaWiki\Extension\Wikidebates\Reading\FileTransclusionWitness;
use MediaWiki\Extension\Wikidebates\Reading\GraphHtmlCache;
use MediaWiki\Extension\Wikidebates\Reading\InterlanguageHtmlEnvelope as Envelope;
use MediaWiki\Extension\Wikidebates\Reading\InterlanguageReplayFence;
use MediaWiki\MediaWikiServices;
use MediaWiki\Registration\ExtensionRegistry;
use MediaWiki\Title\Title;
use MediaWiki\WikiMap\WikiMap;

function wdRealGraphCheck( bool $ok, string $reason ): void {
	if ( !$ok ) { throw new RuntimeException( 'Real graph store fixture: ' . $reason ); }
}

function wdRealGraphRoot(): string {
	$root = getenv( 'WD_BOUNDARY_CONFIG' );
	wdRealGraphCheck( getenv( 'CI' ) === 'true' && getenv( 'GITHUB_ACTIONS' ) === 'true' &&
		getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) === '1' &&
		in_array( PHP_SAPI, [ 'cli', 'cli-server' ], true ) &&
		WikiMap::getCurrentWikiId() === 'ill_ci_en' &&
		is_string( $root ) && is_file( $root . '/en/boundary-full-core' ) &&
		ExtensionRegistry::getInstance()->isLoaded( 'Wikidebates' ), 'disposable context' );
	return $root;
}

function wdRealGraphStore(): Store {
	$root = wdRealGraphRoot() . '/boundary-pair-fence/real-graph-store';
	return new Store( $root, 'ill_ci_en', 0, 8388608 );
}

function wdRealGraphIdentity( $config, Title $title, string $skin ): ?array {
	$public = AnonymousCacheSafety::forTitle( $title );
	$contract = GraphReadReview::configuredContract( 'en' );
	if ( $public === null || $contract === null ) { return null; }
	// Test-only access to the exact ordinary identity constructor. The
	// interlanguage domain stays distinct; no production API reflection.
	$method = new ReflectionMethod( GraphHtmlCache::class, 'identity' );
	$identity = $method->invoke( null, $config, $contract, $skin,
		$public['pageId'], $public['revisionId'], $public['touched'] );
	return array_replace( $identity, [ 'format' => Envelope::FORMAT ] );
}

function wdRealGraphVariant( $context, string $skin ): string {
	$method = new ReflectionMethod( GraphHtmlCache::class, 'requestVariant' );
	$value = json_decode( $method->invoke( null, $context, $skin ), true, 16, JSON_THROW_ON_ERROR );
	$value[0] = Envelope::FORMAT;
	return json_encode( $value, JSON_THROW_ON_ERROR );
}

/** Capture the actual Store generation before Article rendering begins. */
function wdTestRealGraphStoreStart( $title, $unused, $out, $user, $request ): void {
	$root = wdRealGraphRoot();
	$mode = $root . '/en/boundary-final-output-mode';
	if ( $title->getDBkey() !== 'WD_cache_boundary_producer_peer_old' ||
		!is_file( $mode ) || !in_array( trim( file_get_contents( $mode ) ),
			[ 'fresh-graph', 'fresh-graph-veto' ], true ) ) { return; }
	wdRealGraphCheck( PHP_SAPI === 'cli-server' && $title->getNamespace() === NS_MAIN &&
		$user->isAnon() && $request->getMethod() === 'GET' &&
		!$request->getHeader( 'Cookie' ) && !$request->getHeader( 'Authorization' ) &&
		is_file( $root . '/en/boundary-original-direct-pair.json' ), 'anonymous request' );
	$context = $out->getContext();
	$skin = $context->getSkin()->getSkinName();
	$identity = wdRealGraphIdentity( $context->getConfig(), $title, $skin );
	wdRealGraphCheck( $identity !== null && Envelope::validIdentity( $identity ), 'initial identity' );
	$variant = wdRealGraphVariant( $context, $skin );
	$shot = wdRealGraphStore()->readIfPresent( $title->getDBkey(), $variant, $identity );
	$out->setProperty( 'wd-ci-real-store-start', [
		'identity' => $identity, 'variant' => $variant, 'generation' => $shot['generation'],
		'initialize' => $shot['fresh'],
	] );
	// Do not manufacture transport eligibility here. The real reviewed
	// Article/CacheView path must register its candidate and private headers.
}

/** Transfer real final bytes only to a private fixture file, never to stdout. */
function wdTestRealGraphStoreCapture( $out, string $html, array $candidate, mixed $nativeStamp,
	int $nativeDeadline ): void {
	$root = wdRealGraphRoot();
	$start = $out->getProperty( 'wd-ci-real-store-start' );
	$context = $out->getContext();
	$skin = $context->getSkin()->getSkinName();
	wdRealGraphCheck( PHP_SAPI === 'cli-server' && is_array( $start ), 'missing initial store snapshot' );
	wdRealGraphCheck( $start['identity'] === $candidate['identity'], 'identity changed' );
	wdRealGraphCheck( $start['variant'] === wdRealGraphVariant( $context, $skin ), 'variant changed' );
	wdRealGraphCheck( $nativeStamp === $candidate['stamp'], 'original stamp changed' );
	wdRealGraphCheck( $candidate['source_expires'] <= $nativeDeadline, 'original deadline extended' );
	wdRealGraphCheck( hash( 'sha256', $html ) === $candidate['body_sha256'], 'body digest mismatch' );
	wdRealGraphCheck( http_response_code() === 200, 'http status' );
	wdRealGraphCheck( !headers_sent(), 'headers already sent' );
	wdRealGraphCheck( GraphHtmlCache::candidate( $out ), 'ordinary reviewed candidate missing' );
	wdRealGraphCheck( $out->couldBePublicCached(), 'native public cache veto' );
	wdRealGraphCheck( $out->getRedirect() === '', 'redirect' );
	// Reuse exactly the normal chronology-header filter; don't strip
	// arbitrary cookies or synthesize the response policy in the fixture.
	$method = new ReflectionMethod( GraphHtmlCache::class, 'storageHeaderLines' );
	$lines = $method->invoke( null, $html, headers_list(), $context );
	$headers = ResponsePolicy::headersForReviewedStorage( $html, $lines, $skin, $reason );
	wdRealGraphCheck( $headers !== null, 'response policy ' . ( $reason ?? 'unknown' ) );
	$path = $root . '/en/real-graph-candidate.json';
	$file = fopen( $path, 'x' );
	wdRealGraphCheck( is_resource( $file ), 'private handoff file' );
	try {
		wdRealGraphCheck( chmod( $path, 0600 ), 'handoff mode' );
		$bytes = json_encode( [ 'candidate' => $candidate, 'start' => $start,
			'body' => $html, 'headers' => $headers ], JSON_THROW_ON_ERROR );
		wdRealGraphCheck( fwrite( $file, $bytes ) === strlen( $bytes ), 'handoff write' );
	} finally { fclose( $file ); }
}

/** Real graph validator + actual Core MAC + real atomic Store, no HTTP reader. */
function wdTestPublishRealGraphStore( array $observed, array $review, array $lease ): void {
	$root = wdRealGraphRoot();
	wdRealGraphCheck( PHP_SAPI === 'cli' && count( $lease ) === 2 &&
		count( array_filter( $lease, 'is_resource' ) ) === 2 &&
		$review['directory'] === $root . '/boundary-pair-fence', 'pair lease' );
	$path = $root . '/en/real-graph-candidate.json';
	wdRealGraphCheck( is_file( $path ) && !is_link( $path ) && ( fileperms( $path ) & 0077 ) === 0 &&
		filesize( $path ) <= 16777216, 'private handoff' );
	$data = json_decode( file_get_contents( $path ), true, 32, JSON_THROW_ON_ERROR );
	unlink( $path );
	$c = $data['candidate'];
	$i = $c['identity'];
	$stamp = $c['stamp'];
	$page = $observed['title'];
	$title = Title::makeTitle( NS_MAIN, $page );
	$config = MediaWikiServices::getInstance()->getMainConfig();
	$localEpoch = str_repeat( 'd', 64 ); // existing independent fixture marker
	$local = FileSecurityFence::acquire( $review['directory'], 'ill_ci_en', $localEpoch );
	wdRealGraphCheck( is_resource( $local ), 'local security fence' );
	try {
		$checkCurrent = static function () use ( $c, $i, $stamp, $observed, $title, $config ): bool {
			$epoch = $stamp['epoch'];
			return $c['observation'] === $observed && $c['source_expires'] > time() &&
				wdRealGraphIdentity( $config, $title, $i['skin'] ) === $i &&
				GraphRenderCache::admits( $stamp, $title, $i['pageid'], $i['revision'], $i['touched'], 'page-view' ) &&
				( $epoch === null || GraphReadReview::currentEpochMatches( $i['contract'], $epoch, $stamp['valid_until'] ) ) &&
				FileTransclusionWitness::stillPublic( $c['local_sources'] ) &&
				InterlanguageDirectPairObservation::dependent( $observed['source'], $title ) === $observed;
		};
		wdRealGraphCheck( $checkCurrent() && $data['start']['identity'] === $i &&
			hash( 'sha256', $data['body'] ) === $c['body_sha256'], 'live actual witness' );
		$binding = Envelope::binding( $observed, $review['epochs'] );
		$proof = $binding === null ? null : Envelope::proof( $data['body'], $stamp, $binding );
		wdRealGraphCheck( $proof !== null, 'actual body proof' );
		$keyPath = $review['directory'] . '/real-graph-seal-key';
		wdRealGraphCheck( is_file( $keyPath ) && !is_link( $keyPath ) &&
			( fileperms( $keyPath ) & 0077 ) === 0, 'separate fixture seal key' );
		$secret = file_get_contents( $keyPath, false, null, 0, 33 );
		wdRealGraphCheck( is_string( $secret ) && strlen( $secret ) === 32, 'seal key length' );
		$variant = $data['start']['variant'];
		$store = wdRealGraphStore();
		$sign = static fn( array $entry ) => $checkCurrent() ? Envelope::createSeal(
			$entry, 'ill_ci_en', $page, $variant, $secret, $localEpoch, $c['local_sources']
		) : null;
		wdRealGraphCheck( $store->publishInterlanguageCandidate( $page, $variant, $i,
			$data['start']['generation'], $data['body'], $data['headers'], $c['source_expires'],
			$data['start']['initialize'], $proof, $sign ), 'atomic publication' );
		$entry = $store->readInterlanguageCandidate( $page, $variant, $i );
		wdRealGraphCheck( $entry !== null && Envelope::verifies( $entry, $i, 'ill_ci_en', $page,
			$variant, $secret, $localEpoch ) && Envelope::matchesObservation( $entry, $observed, $review['epochs'] ) &&
			$entry['body'] === $data['body'] && $entry['headers'] === $data['headers'] &&
			$entry['expires'] === $c['source_expires'] && $entry['reviewed_proof']['stamp'] === $stamp &&
			$entry['retention']['transclusions'] === $c['local_sources'] && $checkCurrent(),
			'authenticated exact decoded original bytes' );
		wdRealGraphCheck( $store->read( $page, $variant, $i )['entry'] === null &&
			$store->readSealedCandidate( $page, $variant, true ) === null, 'ordinary reader isolation' );
		echo "WD_AUTH_PAIR_REAL_GRAPH_STORE=PASS\n";
	} finally { FileSecurityFence::release( $local ); }
}
