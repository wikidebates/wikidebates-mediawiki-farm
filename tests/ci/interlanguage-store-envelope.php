<?php
/** Storage/cryptographic interoperability only, using an actual observed pair. */
use MediaWiki\Extension\MinervaFileCache\Store;
use MediaWiki\Extension\Wikidebates\Reading\FilePublicationSeal as Seal;
use MediaWiki\Extension\Wikidebates\Reading\InterlanguageHtmlEnvelope as Envelope;
use MediaWiki\WikiMap\WikiMap;

function wdTestPairStorageEnvelope( array $observed, array $review, array $lease ): void {
	if ( PHP_SAPI !== 'cli' || getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
		getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
		WikiMap::getCurrentWikiId() !== 'ill_ci_en' || count( $lease ) !== 2 ||
		count( array_filter( $lease, 'is_resource' ) ) !== 2 ||
		$observed['wiki'] !== 'ill_ci_en' || $observed['source']['wiki'] !== 'ill_ci_fr' ) {
		throw new RuntimeException( 'Wrong disposable storage fixture context' );
	}
	$repo = dirname( __DIR__, 2 );
	foreach ( [ 'FilePublicationSeal', 'FileReplayIdentity', 'InterlanguageHtmlEnvelope' ] as $class ) {
		require_once "$repo/extensions/Wikidebates/src/Reading/$class.php";
	}
	require_once "$repo/extensions/MinervaFileCache/src/Store.php";
	$check = static function ( bool $ok, string $label ): void {
		if ( !$ok ) {
			throw new RuntimeException( 'Storage fixture: ' . $label );
		}
	};
	$root = $review['directory'] . '/candidate-store';
	$check( mkdir( $root, 0700 ), 'New private disposable storage' );
	$wiki = $observed['wiki'];
	$page = $observed['title'];
	$variant = 'disposable-exact-vector';
	$secret = random_bytes( 32 );
	$localEpoch = bin2hex( random_bytes( 32 ) );
	$store = new Store( $root, $wiki, 0, 16384 );
	// Identity fields page/revision/title and the interwiki observation are
	// real. The local stamp, source list, deadline, renderer contract and
	// HTML below are deliberately SYNTHETIC. This fixture is not publication
	// provenance, not a native renderer or actual HTML/Reading admission.
	$identity = [
		'format' => Envelope::FORMAT, 'pageid' => $observed['pageid'],
		'revision' => $observed['revision'], 'touched' => '20261215010000',
		'epoch' => 'fixture-file', 'coreEpoch' => 'fixture-core',
		'contract' => str_repeat( 'a', 64 ), 'skin' => 'vector-2022',
	];
	$stamp = [
		'namespace' => 0, 'title' => $page, 'revision' => $observed['revision'],
		'reason' => 'page-view', 'version' => 2, 'contract' => $identity['contract'],
		'epoch' => null, 'valid_until' => null, 'nodes' => [], 'recent_sample' => null,
	];
	$body = '<html><body>Only a disposable storage fixture, never served.</body></html>';
	$binding = Envelope::binding( $observed, $review['epochs'] );
	$check( is_array( $binding ), 'Real pair metadata accepted by envelope shape' );
	$proof = Envelope::proof( $body, $stamp, $binding );
	$check( is_array( $proof ), 'Fixture proof assembled' );
	$sign = static fn ( array $entry ) => Envelope::createSeal(
		$entry, $wiki, $page, $variant, $secret, $localEpoch, []
	);
	$verify = static fn ( array $entry ) => Envelope::verifies(
		$entry, $identity, $wiki, $page, $variant, $secret, $localEpoch
	);
	$shot = $store->readIfPresent( $page, $variant, $identity );
	$deadline = time() + 300;
	$check( $shot['fresh'] && $shot['entry'] === null &&
		$store->publishInterlanguageCandidate( $page, $variant, $identity, $shot['generation'],
			$body, [], $deadline, true, $proof, $sign ), 'Real Core MAC through real Store publication' );
	$entry = $store->readInterlanguageCandidate( $page, $variant, $identity );
	$check( is_array( $entry ) && $verify( $entry ) &&
		Envelope::matchesObservation( $entry, $observed, $review['epochs'] ) &&
		$entry['body'] === $body && $entry['expires'] === $deadline,
		'Decoded atomic bytes authenticate, bound to actual observation' );
	$check( $store->read( $page, $variant, $identity )['entry'] === null &&
		$store->readSealedCandidate( $page, $variant, true ) === null &&
		!Seal::verifies( $entry, 'html', $wiki, $page, $variant, $secret ),
		'Original readers and original key cannot consume new format' );
	$paths = glob( $root . '/*/*/*/*.interlanguage.reviewed.cache' );
	$check( count( $paths ) === 1, 'Only distinct physical file' );
	$path = $paths[0];
	$facts = static function () use ( $path ) {
		clearstatcache( true, $path );
		return [ file_get_contents( $path ), fileinode( $path ), filemtime( $path ) ];
	};
	$before = $facts();
	$rotated = $review['epochs'];
	$rotated['ill_ci_fr'] = str_repeat( '0', 64 );
	$check( !Envelope::matchesObservation( $entry, $observed, $rotated ) &&
		$verify( $entry ) && $facts() === $before,
		'Valid original MAC is not fresh pair approval; refusal preserves original bytes' );
	$changed = $entry;
	$changed['retention']['mac'] = str_repeat( 'f', 64 );
	$check( file_put_contents( $path, gzencode( json_encode( $changed, JSON_THROW_ON_ERROR ), 3 ) ) !== false,
		'Deliberately corrupt fixture MAC' );
	$structural = $store->readInterlanguageCandidate( $page, $variant, $identity );
	$check( is_array( $structural ) && !$verify( $structural ),
		'Structural Store candidate is explicitly not authenticated admission' );
	$store->invalidate( $page );
	$check( !is_file( $path ) && $store->readInterlanguageCandidate( $page, $variant, $identity ) === null,
		'Hard generation invalidation of distinct file' );
	echo "WD_AUTH_PAIR_STORE_ENVELOPE=PASS\n";
}
