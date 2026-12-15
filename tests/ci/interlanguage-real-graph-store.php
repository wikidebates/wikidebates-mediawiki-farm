<?php
/** Disposable convergence of actual HTTP producer, graph validator and atomic Store. */
use MediaWiki\Extension\MinervaFileCache\ResponsePolicy;
use MediaWiki\Extension\MinervaFileCache\Hooks as FileHooks;
use MediaWiki\Extension\MinervaFileCache\Store;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphChangeJournal;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphInstallation;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphInventory;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphLiteralEvidence;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphStore;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphStoredAudit;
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

function wdRealGraphRoot( bool $allowCentral = false ): string {
	$root = getenv( 'WD_BOUNDARY_CONFIG' );
	$wiki = WikiMap::getCurrentWikiId();
	$language = $wiki === 'ill_ci_fr' && $allowCentral ? 'fr' : 'en';
	wdRealGraphCheck( getenv( 'CI' ) === 'true' && getenv( 'GITHUB_ACTIONS' ) === 'true' &&
		getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) === '1' &&
		in_array( PHP_SAPI, [ 'cli', 'cli-server' ], true ) &&
		$wiki === 'ill_ci_' . $language &&
		is_string( $root ) && is_file( $root . '/' . $language . '/boundary-full-core' ) &&
		ExtensionRegistry::getInstance()->isLoaded( 'Wikidebates' ), 'disposable context' );
	return $root;
}

/**
 * Stage and independently audit the entire small disposable MAIN population.
 * Use the same native installation, projection and journal as the Core HTTP
 * lab. Only a fresh complete audit can precede this fixture-only checkpoint.
 * No test-created stamp, graph row, dirty-token acknowledgement or skipped ID.
 */
function wdTestPrepareRealGraph(): array {
	wdRealGraphRoot( true );
	$language = MediaWikiServices::getInstance()->getContentLanguage()->getCode();
	$services = MediaWikiServices::getInstance();
	$db = GraphStore::database();
	wdRealGraphCheck( PHP_SAPI === 'cli' && $db->getDBname() === 'ill_ci_' . $language &&
		$db->getType() === 'mysql' && !GraphStore::available( $db ) &&
		GraphRenderCache::enabled(), 'disposable graph installation' );
	$commit = static fn () => $services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
	$owner = new GraphInstallation( $db, str_repeat( 'd', 32 ) );
	$owner->acquire();
	$success = false;
	try {
		$owner->configure();
		$owner->install();
		wdRealGraphCheck( GraphLiteralEvidence::inspectModels( $language )['status'] === 'compatible-models',
			'actual relation models' );
		$through = GraphInventory::upperBound( $db, true );
		// A hard bound, not a truncated population. The integration wiki
		// must never quietly become a larger or partially scanned fixture.
		$ids = GraphInventory::nextIds( $db, true, 0, $through, 500 );
		wdRealGraphCheck( count( $ids ) >= 3 && count( $ids ) < 500 && end( $ids ) === $through,
			'complete disposable inventory' );
		$commit();
		$staged = 0;
		foreach ( $ids as $id ) {
			$source = GraphStore::preparePage( $id, false, true, true );
			wdRealGraphCheck( GraphStore::actionable( $source ), 'source ' . $id . ' ' . $source['status'] );
			$commit();
			$status = GraphStore::applyPrepared( $source );
			wdRealGraphCheck( in_array( $status, [ 'staged', 'unchanged-edges', 'excluded-cleared' ], true ),
				'stage ' . $id . ' ' . $status );
			$staged += $status === 'excluded-cleared' ? 0 : 1;
			$commit();
		}
		wdRealGraphCheck( GraphChangeJournal::pending( $db ) === [] &&
			GraphInventory::nextIds( $db, true, 0, GraphInventory::upperBound( $db, true ), 500 ) === $ids,
			'stable full inventory' );
		$commit();
		// Independently reconstruct every staged source; inspect actual
		// edges, literal agreements where applicable, and structural gaps
		// against the current pages, not merely the staged row count.
		$audit = GraphStoredAudit::run( $language, 500, 50, null, true, true );
		if ( $audit['status'] !== 'observations-match' ||
			!$audit['complete_staged_scan'] || !$audit['journal_stable'] ||
			$audit['sources'] !== $staged || $audit['fresh_sources_without_agreement'] !== 0 ||
			( $audit['fresh_matched_by_kind']['argument'] ?? 0 ) < 2 ||
			( $audit['fresh_matched_by_kind']['debate'] ?? 0 ) < 1 || $audit['edges'] < 2 ) {
			throw new RuntimeException( 'Disposable full graph audit: ' . json_encode( $audit, JSON_THROW_ON_ERROR ) );
		}
		$contract = GraphReadReview::configuredContract( $language );
		$epoch = $audit['epoch_end'];
		$now = time();
		$until = min( $now + 300, $audit['min_valid_until'] );
		wdRealGraphCheck( is_string( $contract ) && $until > $now &&
			GraphChangeJournal::checkpoint( $db, $epoch, $contract, $until, $now ),
			'fixture checkpoint after full audit' );
		$commit();
		wdRealGraphCheck( GraphReadReview::currentEpochMatches( $contract, $epoch, $until ),
			'actual live graph checkpoint' );
		$success = true;
		return [ 'epoch' => $epoch, 'until' => $until, 'inventory' => count( $ids ),
			'sources' => $audit['sources'], 'edges' => $audit['edges'] ];
	} finally { $owner->release( !$success ); }
}

/**
 * Shorten (never extend) the just-audited disposable graph lease and
 * invalidate the subject's native parser metadata and strict file generation.
 * A subsequent actual render must observe the short live graph proof.
 */
function wdTestShortenRealGraph( string $name, int $epoch, int $auditedUntil ): int {
	wdRealGraphRoot( true );
	$language = MediaWikiServices::getInstance()->getContentLanguage()->getCode();
	$services = MediaWikiServices::getInstance();
	$db = GraphStore::database();
	$contract = GraphReadReview::configuredContract( $language );
	$now = time();
	$until = min( $auditedUntil, $now + 20 );
	wdRealGraphCheck( PHP_SAPI === 'cli' && $db->getDBname() === 'ill_ci_' . $language &&
		$until > $now + 10 && is_string( $contract ) &&
		GraphReadReview::currentEpochMatches( $contract, $epoch, $auditedUntil ) &&
		GraphChangeJournal::pending( $db ) === [] &&
		GraphChangeJournal::checkpoint( $db, $epoch, $contract, $until, $now ),
		'strictly shortened existing audited checkpoint' );
	$services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
	$page = $services->getPageStore()->getPageByName( NS_MAIN, $name,
		\Wikimedia\Rdbms\IDBAccessObject::READ_LATEST );
	wdRealGraphCheck( $page !== null, 'existing subject' );
	$services->getParserCache()->deleteOptionsKey( $page );
	wdRealGraphStore( true )->invalidateIndirect( $name );
	return $until;
}

/** Actual native hard quarantine; this is the last disposable phase. */
function wdTestQuarantineRealGraph(): bool {
	wdRealGraphRoot();
	$db = GraphStore::database();
	wdRealGraphCheck( PHP_SAPI === 'cli' && $db->getDBname() === 'ill_ci_en', 'quarantine fixture' );
	$db->doAtomicSection( __METHOD__, static fn () => GraphChangeJournal::invalidateAll( $db ) );
	MediaWikiServices::getInstance()->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
	return true;
}

function wdRealGraphStore( bool $allowCentral = false ): Store {
	$root = wdRealGraphRoot( $allowCentral );
	$language = MediaWikiServices::getInstance()->getContentLanguage()->getCode();
	$config = MediaWikiServices::getInstance()->getMainConfig();
	wdRealGraphCheck( $config->get( 'MinervaFileCacheDirectory' ) ===
		$root . '/' . $language . '/boundary-ordinary-graph-cache', 'same native Store' );
	return FileHooks::store( $config );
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
	$local = FileSecurityFence::acquireForConfig( $config );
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
		$secret = $config->get( 'SecretKey' );
		wdRealGraphCheck( is_string( $secret ) && strlen( $secret ) >= 32, 'native local seal key' );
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
			$entry['expires'] <= $c['source_expires'] && $entry['expires'] > time() && $entry['reviewed_proof']['stamp'] === $stamp &&
			$entry['retention']['transclusions'] === $c['local_sources'] && $checkCurrent(),
			'authenticated exact decoded original bytes' );
		// Check the REAL ordinary key, not merely a request for the
		// incompatible interlanguage format through the ordinary reader.
		$ordinary = json_decode( $variant, true, 16, JSON_THROW_ON_ERROR );
		$ordinary[0] = GraphHtmlCache::FORMAT;
		$ordinary = json_encode( $ordinary, JSON_THROW_ON_ERROR );
		$ordinaryIdentity = array_replace( $i, [ 'format' => GraphHtmlCache::FORMAT ] );
		$ordinaryEntry = $store->readIfPresent( $page, $ordinary, $ordinaryIdentity )['entry'];
		wdRealGraphCheck( $store->read( $page, $variant, $i )['entry'] === null &&
			$store->readSealedCandidate( $page, $variant, true ) === null &&
			( $ordinaryEntry === null || $ordinaryEntry['body'] !== $data['body'] ),
			'ordinary reader and actual key isolation' );
		echo "WD_AUTH_PAIR_REAL_GRAPH_STORE=PASS\n";
	} finally { FileSecurityFence::release( $local ); }
}


/** Call the existing bounded coverage observer, not a second candidate validator. */
function wdTestObservePairCoverage( bool $sample = false, string $subject = 'WD cache boundary producer peer old' ): array {
	wdRealGraphRoot( true );
	wdRealGraphCheck( PHP_SAPI === 'cli', 'CLI coverage only' );
	$class = \MediaWiki\Extension\Wikidebates\Reading\ReviewedCacheCoverage::class;
	$class::verifyRelease();
	$title = Title::newFromText( $subject );
	$page = AnonymousCacheSafety::forTitle( $title );
	wdRealGraphCheck( $page !== null, 'canonical public coverage subject' );
	$durability = [];
	$method = new ReflectionMethod( $class, 'observe' );
	$states = $method->invokeArgs( null, [ $title, $page, true, &$durability ] );
	$result = [
		'states' => $states,
		'durability' => $durability,
		'joint' => $class::jointState( $states, true, true ),
		'durable_joint' => $class::durableJoint( $states, $durability, true, true ),
	];
	if ( $sample ) {
		$result['sample'] = $class::sampleHtml( 'disposable-pair-coverage', 60 );
	}
	return $result;
}
