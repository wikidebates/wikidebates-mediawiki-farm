<?php
/**
 * Disposable experiment: retain original transformed content and native
 * ParserOutput metadata in an authenticated, skin-specific test file.
 *
 * Not a production cache reader, format or authorization mechanism. The
 * fixture's preselected public plain-text subjects have no hidden content
 * or remote security dependencies. No GraphHtmlCache or V3 admission.
 */
use MediaWiki\MediaWikiServices;
use MediaWiki\Parser\ParserOutput;
use MediaWiki\Permissions\PermissionManager;
use MediaWiki\Revision\RevisionRecord;
use MediaWiki\Title\Title;
use MediaWiki\WikiMap\WikiMap;
use Wikimedia\Rdbms\ILoadBalancer;

if ( getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
	!in_array( PHP_SAPI, [ 'cli', 'cli-server' ], true ) ||
	$wgDBname !== 'ill_ci_en' ) {
	throw new RuntimeException( 'Wrong disposable disk replay context' );
}

final class InterlanguageDiskReplayRefusal extends RuntimeException {
}

final class InterlanguageDiskReplayFixture {
	private const SUBJECTS = [ 'WD_cache_boundary_disk_old', 'WD_cache_boundary_disk_new' ];
	private const LIMIT = 2097152;

	public static function subject( ?Title $title ): bool {
		return $title !== null && $title->getNamespace() === NS_MAIN &&
			in_array( $title->getDBkey(), self::SUBJECTS, true );
	}

	private static function root(): string {
		$root = getenv( 'WD_BOUNDARY_CONFIG' );
		if ( !is_string( $root ) || $root === '' ||
			WikiMap::getCurrentWikiId() !== 'ill_ci_en' ||
			!is_dir( $root . '/en' ) ||
			PHP_SAPI !== 'cli-server' ) {
			throw new RuntimeException( 'Wrong disposable HTTP replay context' );
		}
		return $root . '/en';
	}

	private static function context( $out ): array {
		$title = $out->getTitle();
		$skin = $out->getSkin()->getSkinName();
		$request = $out->getRequest();
		if ( !self::subject( $title ) || !in_array( $skin, [ 'vector', 'minerva' ], true ) ||
			!$out->getContext()->getUser()->isAnon() ||
			$out->getContext()->getActionName() !== 'view' ||
			$request->getMethod() !== 'GET' ||
			array_diff( array_keys( $request->getValues() ), [ 'title', 'useskin' ] ) ||
			$request->getHeader( 'Cookie' ) || $request->getHeader( 'Authorization' ) ) {
			throw new RuntimeException( 'Unexpected disposable replay request' );
		}
		return [ self::root() . '/disk-' . $title->getDBkey() . '-' . $skin, $skin ];
	}

	private static function identity( Title $title ): array {
		$db = MediaWikiServices::getInstance()->getConnectionProvider()->getPrimaryDatabase();
		if ( $db->getDomainID() !== 'ill_ci_en' ||
			$db->getReferenceRole() !== ILoadBalancer::DB_PRIMARY ) {
			throw new RuntimeException( 'Wrong disposable primary identity' );
		}
		$row = $db->selectRow(
			[ 'p' => 'page', 'r' => 'revision' ],
			[ 'p.page_id', 'p.page_latest', 'p.page_touched', 'p.page_is_redirect', 'r.rev_deleted' ],
			[ 'p.page_namespace' => NS_MAIN, 'p.page_title' => $title->getDBkey() ],
			__METHOD__, [],
			[ 'r' => [ 'JOIN', 'r.rev_id = p.page_latest AND r.rev_page = p.page_id' ] ]
		);
		if ( !$row || (int)$row->page_id <= 0 || (int)$row->page_latest <= 0 ||
			(int)$row->page_is_redirect !== 0 || (int)$row->rev_deleted !== 0 ) {
			throw new InterlanguageDiskReplayRefusal( 'local-subject-not-public' );
		}
		$services = MediaWikiServices::getInstance();
		if ( !$services->getPermissionManager()->userCan(
			'read', $services->getUserFactory()->newAnonymous(), $title, PermissionManager::RIGOR_SECURE
		) ) {
			throw new InterlanguageDiskReplayRefusal( 'local-read-denied' );
		}
		return [ (int)$row->page_id, (int)$row->page_latest, (string)$row->page_touched ];
	}

	private static function key(): string {
		$key = file_get_contents( self::root() . '/disk-fixture-key', false, null, 0, 65 );
		if ( !is_string( $key ) || !preg_match( '/\A[a-f0-9]{64}\z/D', $key ) ) {
			throw new RuntimeException( 'Missing disposable MAC key' );
		}
		return $key;
	}

	public static function observeOutput( $out, ParserOutput $po ): void {
		if ( !self::subject( $out->getTitle() ) ||
			!is_file( self::root() . '/boundary-disk-capture' ) ) {
			return;
		}
		[ $path, $skin ] = self::context( $out );
		$identity = self::identity( $out->getTitle() );
		$state = InterlanguageExtension::inspectOriginalAutomaticOutput( $po, $out->getTitle() );
		$deadline = (int)wfTimestamp( TS_UNIX, $po->getCacheTime() ) + $po->getCacheExpiry();
		if ( $out->getProperty( 'wd-ci-disk-candidate' ) !== null ||
			!$po->isCacheable() || $po->getCacheRevisionId() !== $identity[1] ||
			!$po->getRenderId() || $deadline <= time() ||
			!in_array( $state, [ 'native', 'no-match' ], true ) ) {
			throw new RuntimeException( 'Unexpected original disk capture' );
		}
		$out->setProperty( 'wd-ci-disk-candidate', [
			'title' => $out->getTitle()->getDBkey(), 'skin' => $skin,
			'identity' => $identity, 'render_id' => $po->getRenderId(),
			'cache_time' => $po->getCacheTime(), 'source_deadline' => $deadline,
			'raw_sha256' => hash( 'sha256', $po->getRawText() ), 'state' => $state,
			'metadata' => MediaWikiServices::getInstance()->getJsonCodec()->serialize( $po ),
		] );
	}

	public static function captureText( $out, string $text ): void {
		if ( !self::subject( $out->getTitle() ) ||
			!is_file( self::root() . '/boundary-disk-capture' ) ) {
			return;
		}
		[ $path, $skin ] = self::context( $out );
		$data = $out->getProperty( 'wd-ci-disk-candidate' );
		if ( !is_array( $data ) || $out->getProperty( 'wd-ci-disk-capture' ) !== null ||
			$data['skin'] !== $skin || $data['identity'] !== self::identity( $out->getTitle() ) ||
			!str_contains( $text, 'mw-parser-output' ) ) {
			throw new RuntimeException( 'Unexpected transformed disk capture' );
		}
		$data['content'] = $text;
		$data['content_sha256'] = hash( 'sha256', $text );
		$payload = json_encode( $data, JSON_THROW_ON_ERROR );
		$wire = json_encode( [
			'payload' => $payload, 'mac' => hash_hmac( 'sha256', $payload, self::key() ),
		], JSON_THROW_ON_ERROR );
		if ( strlen( $wire ) > self::LIMIT ) {
			throw new RuntimeException( 'Oversized disposable disk capture' );
		}
		$handle = fopen( $path . '.json', 'xb' );
		if ( !$handle ) {
			throw new RuntimeException( 'Disposable capture must be original' );
		}
		try {
			if ( !chmod( $path . '.json', 0600 ) || fwrite( $handle, $wire ) !== strlen( $wire ) ||
				!fflush( $handle ) || !fsync( $handle ) ) {
				throw new RuntimeException( 'Disposable capture incomplete' );
			}
		} finally {
			fclose( $handle );
		}
		$out->setProperty( 'wd-ci-disk-capture', [
			'file_sha256' => hash( 'sha256', $wire ),
			'content_sha256' => $data['content_sha256'],
			'source_deadline' => $data['source_deadline'],
		] );
	}

	/**
	 * A presentation-only projection of an authenticated original.
	 * The exact native 1.43 serialization format is used only in this
	 * disposable fixture, not introduced as a production cache contract.
	 * Never pass a historical origin marker as evidence for the projection.
	 */
	private static function projectUi( ParserOutput $original, Title $title ): array {
		$start = hrtime( true );
		$provider = MediaWikiServices::getInstance()->getConnectionProvider();
		$local = $provider->getPrimaryDatabase();
		$central = $provider->getPrimaryDatabase( 'ill_ci_fr' );
		foreach ( [ [ $local, 'ill_ci_en' ], [ $central, 'ill_ci_fr' ] ] as [ $db, $domain ] ) {
			if ( $db->getDomainID() !== $domain ||
				$db->getReferenceRole() !== ILoadBalancer::DB_PRIMARY ) {
				throw new RuntimeException( 'Wrong disposable UI projection primary' );
			}
		}
		$resolved = ( new InterlanguageExtension() )->inspectAutomaticMapping( $local, $central, $title );
		$state = $resolved['state'];
		if ( $state !== 'no-match' &&
			( $state !== 'native' ||
				$resolved['central']['namespace'] !== NS_MAIN ||
				$resolved['central']['title'] !== 'WD_cache_boundary_disk_central' ||
				$resolved['links'] !== [ [ 'lang' => 'fr', '*' => 'WD_cache_boundary_disk_central' ] ] ||
				$resolved['centralTitle'] !== 'WD_cache_boundary_disk_central' ) ) {
			throw new RuntimeException( 'Unexpected disposable UI projection mapping' );
		}
		$source = $original->toJsonArray();
		if ( $source['Modules'] !== $original->getModules() ||
			in_array( 'ext.Interlanguage', $original->getModuleStyles(), true ) ) {
			throw new RuntimeException( 'Unexpected native module encoding' );
		}
		$projectedData = $source;
		$projectedData['Modules'] = array_values( array_diff( $source['Modules'], [ 'ext.Interlanguage' ] ) );
		if ( $state === 'native' ) {
			$projectedData['Modules'][] = 'ext.Interlanguage';
		}
		$projected = ParserOutput::newFromJsonArray( $projectedData );
		$projected->unsetPageProperty( 'wikirouge-langlinks' );
		$projected->unsetPageProperty( 'interlanguage_pages' );
		if ( $state === 'native' ) {
			$projected->setPageProperty( 'wikirouge-langlinks', serialize( $resolved['links'] ) );
			$projected->setPageProperty( 'interlanguage_pages', serialize( [ $resolved['centralTitle'] => true ] ) );
		}
		$projected->setExtensionData( InterlanguageExtension::ORIGIN_DATA, null );
		$projected->setExtensionData( InterlanguageExtension::ORIGIN_UI_DATA, null );
		// Check the complete metadata representation outside the three
		// deliberately changed fields, in addition to the original object.
		$actual = $projected->toJsonArray();
		$expected = $source;
		$expected['Modules'] = $projectedData['Modules'];
		unset( $expected['Properties']['wikirouge-langlinks'], $expected['Properties']['interlanguage_pages'] );
		if ( $state === 'native' ) {
			$expected['Properties']['wikirouge-langlinks'] = serialize( $resolved['links'] );
			$expected['Properties']['interlanguage_pages'] = serialize( [ $resolved['centralTitle'] => true ] );
		}
		unset( $expected['ExtensionData'][InterlanguageExtension::ORIGIN_DATA],
			$expected['ExtensionData'][InterlanguageExtension::ORIGIN_UI_DATA] );
		// Property ordering is not semantic. The original source itself
		// must still have the exact same representation and ordering.
		ksort( $actual['Properties'], SORT_STRING );
		ksort( $expected['Properties'], SORT_STRING );
		if ( $actual !== $expected || $original->toJsonArray() !== $source ||
			InterlanguageExtension::inspectOriginalAutomaticOutput( $projected, $title ) !== null ||
			$projected->getRawText() !== $original->getRawText() ||
			$projected->getRenderId() !== $original->getRenderId() ||
			$projected->getCacheRevisionId() !== $original->getCacheRevisionId() ) {
			throw new RuntimeException( 'Disposable UI projection changed non-UI metadata' );
		}
		return [ $projected, [
			'state' => $state,
			'module' => in_array( 'ext.Interlanguage', $projected->getModules(), true ),
			'original_unchanged' => true,
			'non_ui_metadata_unchanged' => true,
			'has_original_authority' => false,
			'projection_us' => (int)round( ( hrtime( true ) - $start ) / 1000 ),
		] ];
	}

	public static function replay( $article, &$outputDone ): void {
		if ( !self::subject( $article->getTitle() ) ||
			!is_file( self::root() . '/boundary-disk-replay' ) ) {
			return;
		}
		$out = $article->getContext()->getOutput();
		if ( $outputDone || $out->getProperty( 'wd-ci-disk-replay' ) !== null ) {
			throw new RuntimeException( 'Output already processed before disposable replay' );
		}
		try {
			self::replayCandidate( $article, $outputDone, $out );
		} catch ( InterlanguageDiskReplayRefusal $error ) {
			// A diagnostic refusal is explicit. Never fall through to a parse,
			// publish or reuse an earlier partial output in this test path.
			// This is a fixture response, NOT the production fallback policy.
			if ( $outputDone || $out->getProperty( 'wd-ci-disk-original' ) !== null ||
				$out->getProperty( 'wd-ci-disk-ui-projection' ) !== null ) {
				throw new RuntimeException( 'Disposable refusal after output mutation' );
			}
			$out->forcePrivateCacheResponse();
			$out->setStatusCode( 409 );
			$out->clearHTML();
			$out->setProperty( 'wd-ci-disk-refusal', $error->getMessage() );
			$out->addHTML( '<p>WD_DISK_REPLAY_REFUSED</p>' );
			$outputDone = true;
		}
	}

	private static function replayCandidate( $article, &$outputDone, $out ): void {
		[ $path, $skin ] = self::context( $out );
		// Negative controls always use a separate disposable copy, never
		// replace or modify the original captured file.
		$path .= is_file( self::root() . '/boundary-disk-negative' ) ? '.negative.json' : '.json';
		$title = $article->getTitle();
		$identity = self::identity( $title );
		$revision = $article->fetchRevisionRecord();
		if ( $outputDone || $article->getOldID() !== 0 ||
			!$revision || $revision->getId() !== $identity[1] ||
			$revision->getVisibility() !== 0 ||
			!$revision->userCan( RevisionRecord::DELETED_TEXT, $article->getContext()->getAuthority() ) ||
			!is_file( $path ) || is_link( $path ) ) {
			throw new InterlanguageDiskReplayRefusal( 'subject-or-file-unavailable' );
		}
		$wire = file_get_contents( $path, false, null, 0, self::LIMIT + 1 );
		if ( !is_string( $wire ) || strlen( $wire ) > self::LIMIT ) {
			throw new InterlanguageDiskReplayRefusal( 'file-unavailable' );
		}
		try {
			$envelope = json_decode( $wire, true, 16, JSON_THROW_ON_ERROR );
		} catch ( JsonException $error ) {
			throw new InterlanguageDiskReplayRefusal( 'invalid-envelope' );
		}
		if ( !is_array( $envelope ) ) {
			throw new InterlanguageDiskReplayRefusal( 'invalid-envelope' );
		}
		$payload = $envelope['payload'] ?? null;
		$mac = $envelope['mac'] ?? null;
		// Authenticate before any class-aware JSON deserialization.
		if ( !is_string( $payload ) || !is_string( $mac ) ||
			!hash_equals( hash_hmac( 'sha256', $payload, self::key() ), $mac ) ) {
			throw new InterlanguageDiskReplayRefusal( 'authentication-failed' );
		}
		$data = json_decode( $payload, true, 16, JSON_THROW_ON_ERROR );
		if ( $data['identity'] !== $identity || $data['title'] !== $title->getDBkey() ||
			$data['skin'] !== $skin || time() <= $data['source_deadline'] ||
			!hash_equals( $data['content_sha256'], hash( 'sha256', $data['content'] ) ) ) {
			throw new InterlanguageDiskReplayRefusal( 'identity-content-or-deadline' );
		}
		$services = MediaWikiServices::getInstance();
		$native = $services->getParserOutputAccess()->getCachedParserOutput(
			$article->getPage(), $article->getParserOptions()
		);
		if ( $native ) {
			throw new InterlanguageDiskReplayRefusal( 'native-cache-available' );
		}
		$po = $services->getJsonCodec()->deserialize( $data['metadata'], ParserOutput::class );
		if ( !$po instanceof ParserOutput || $po->getCacheRevisionId() !== $identity[1] ||
			$po->getRenderId() !== $data['render_id'] ||
			$po->getCacheTime() !== $data['cache_time'] ||
			!$po->expired( $identity[2] ) ||
			!hash_equals( $data['raw_sha256'], hash( 'sha256', $po->getRawText() ) ) ||
			InterlanguageExtension::inspectOriginalAutomaticOutput( $po, $title ) !== $data['state'] ||
			self::identity( $title ) !== $identity ) {
			throw new InterlanguageDiskReplayRefusal( 'original-metadata-mismatch' );
		}
		[ $projected, $projection ] = self::projectUi( $po, $title );
		if ( self::identity( $title ) !== $identity ) {
			throw new InterlanguageDiskReplayRefusal( 'local-identity-changed' );
		}
		// ArticleViewHeader is deliberately used ONLY in this fixture.
		// Keep the native Article metadata/footer path, without re-running
		// the output-transform pipeline or writing the ParserCache.
		$out->forcePrivateCacheResponse();
		$out->setRevisionId( $identity[1] );
		$out->setRevisionIsCurrent( true );
		$out->setRevisionTimestamp( $revision->getTimestamp() );
		$article->getPage()->setTimestamp( $revision->getTimestamp() );
		// Keep the evidence of the original separate from the metadata
		// actually supplied to OutputPage. The lab records both.
		$out->setProperty( 'wd-ci-disk-original', $po );
		$out->setProperty( 'wd-ci-disk-ui-projection', $projection );
		$out->addParserOutputMetadata( $projected );
		$out->addParserOutputText( $data['content'] );
		$outputDone = $projected;
		$out->setProperty( 'wd-ci-disk-replay', [
			'file_sha256' => hash( 'sha256', $wire ),
			'content_sha256' => $data['content_sha256'],
			'source_deadline' => $data['source_deadline'],
			'native_cache_miss' => true, 'original_expired' => true,
			'replayed_at' => time(),
			'file_bytes' => strlen( $wire ),
			'metadata_bytes' => strlen( $data['metadata'] ),
		] );
	}
}

$wgHooks['ParserAfterParse'][] = static function ( $parser, &$text, $stripState ) {
	if ( InterlanguageDiskReplayFixture::subject( $parser->getTitle() ) ) {
		$parser->getOutput()->updateCacheExpiry( 30 );
	}
};
$wgHooks['OutputPageParserOutput'][] = static function ( $out, $po ) {
	InterlanguageDiskReplayFixture::observeOutput( $out, $po );
};
$wgHooks['OutputPageBeforeHTML'][] = static function ( $out, &$text ) {
	InterlanguageDiskReplayFixture::captureText( $out, $text );
};
$wgHooks['ArticleViewHeader'][] = static function ( $article, &$outputDone, &$pcache ) {
	InterlanguageDiskReplayFixture::replay( $article, $outputDone );
};
