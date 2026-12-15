#!/usr/bin/env bash
# Test-only continuation of the existing disposable Interlanguage integration.
# Never invoke on an installed wiki or without the parent lab's configuration.
[[ "${CI:-}" == true && "${GITHUB_ACTIONS:-}" == true ]]
[[ "${WD_INTERLANGUAGE_CACHE_BOUNDARY:-}" == 1 ]]
[[ ( "${GITHUB_EVENT_NAME:-}" == pull_request && "${GITHUB_HEAD_REF:-}" == test/398-interlanguage-cache-boundary ) ||
	( ( "${GITHUB_EVENT_NAME:-}" == push || "${GITHUB_EVENT_NAME:-}" == workflow_dispatch ) &&
		"${GITHUB_REF:-}" == refs/heads/test/398-interlanguage-cache-boundary ) ]]
[[ "${langs[*]}" == 'fr en' && -d "$config/fr" && -d "$config/en" ]]
test ! -e LocalSettings.php
test -f "$root/extensions/Wikidebates/src/Reading/FileTransclusionWitness.php"
test "$(git -C "$root/extensions/Wikidebates" rev-parse HEAD)" = "4f8872e17f1c1d592e5bd9803deafd2068f6b1a5"
php -l "$root/includes/api/ApiMain.php"
php -l "$root/tests/ci/interlanguage-pair-native.php"
php -l "$root/tests/ci/interlanguage-authenticated-pair.php"
php -l "$root/tests/ci/interlanguage-store-envelope.php"
php -l "$root/tests/ci/interlanguage-real-graph-store.php"
test "$(git hash-object "$root/extensions/MinervaFileCache/src/Store.php")" = "7e8cd8f7cda276379ac611c521e0858c9cb5dec4"
php -l "$root/extensions/MinervaFileCache/src/Store.php"
test "$(git -C "$root/extensions/Interlanguage" rev-parse HEAD)" = "da8937578abcfc2d8b503a8f45fe54f4a4104adc"
php -l "$root/ops/interlanguage/privatePairSource.php"
for lang in fr en; do
	cat >> "$config/$lang/LocalSettings.php" <<'PHP'
$wgParserCacheType = CACHE_DB;
// Test-only change of the central wiki's native anonymous read policy.
// The dependent's mapping reader and SQL credentials stay unchanged.
if ( is_file( __DIR__ . '/boundary-peer-read-denied' ) ) {
	if ( getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
		getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
		!in_array( PHP_SAPI, [ 'cli', 'cli-server' ], true ) ||
		$wgDBname !== 'ill_ci_en' ) {
		throw new RuntimeException( 'Wrong disposable peer visibility context' );
	}
	$wgGroupPermissions['*']['read'] = false;
	$wgWhitelistRead = [];
}
if ( is_file( __DIR__ . '/boundary-read-denied' ) ) {
	if ( getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
		getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
		!in_array( PHP_SAPI, [ 'cli', 'cli-server' ], true ) ||
		$wgDBname !== 'ill_ci_fr' ) {
		throw new RuntimeException( 'Wrong disposable visibility context' );
	}
	$wgGroupPermissions['*']['read'] = false;
	$wgWhitelistRead = [];
	$wgWhitelistReadRegexp = [];
}
$wgDebugLogGroups['ParserCache'] = __DIR__ . '/boundary-parser.log';
require_once "$IP/extensions/Wikidebates/src/ArgumentGraph/GraphRenderCache.php";
require_once "$IP/extensions/Wikidebates/src/Reading/FileTransclusionWitness.php";
require_once "$IP/extensions/Wikidebates/src/Reading/InterlanguageFinalOutputWitness.php";
require_once "$IP/extensions/Wikidebates/src/Reading/InterlanguageCurrentProjectionRender.php";
require_once "$IP/extensions/Wikidebates/src/Reading/FileSecurityFence.php";
require_once "$IP/extensions/Wikidebates/src/Reading/InterlanguageReplayFence.php";
// The minimal Interlanguage lab does not load the full Core extension.
// Register its EXACT handler, not a substitute guard, in both runtimes.
$wgWikidebatesInterlanguageReplayFence = false;
if ( in_array( $wgDBname, [ 'ill_ci_fr', 'ill_ci_en' ], true ) && is_file( __DIR__ . '/boundary-full-core' ) ) {
	if ( getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
		getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
		!in_array( PHP_SAPI, [ 'cli', 'cli-server' ], true ) ) {
		throw new RuntimeException( 'Wrong disposable full-Core context' );
	}
	wfLoadExtension( 'Wikidebates' );
	wfLoadExtension( 'MinervaFileCache' );
	// Same explicit synthetic administrative review as the existing native
	// Core HTTP fixture. Never manufacture a ParserOutput stamp or graph row.
	$wgWikidebatesNativeGraphReadReview = [
		'language' => $wgLanguageCode, 'campaign_id' => str_repeat( 'd', 32 ),
		'database_sha256' => str_repeat( 'b', 64 ), 'capture_sha256' => str_repeat( 'c', 64 ),
		'producer_runtime_sha256' => str_repeat( 'd', 64 ), 'maintenance_runtime_sha256' => str_repeat( 'e', 64 ),
		'review_sha256' => str_repeat( 'f', 64 ), 'web_deployment_sha256' => str_repeat( 'a', 64 ),
		'reader_review_sha256' => str_repeat( '9', 64 ),
		'schema_sha256' => [
			'wk_argument_graph_change' => str_repeat( '1', 64 ),
			'wk_argument_graph_edge' => str_repeat( '2', 64 ),
			'wk_argument_graph_page' => str_repeat( '3', 64 ),
		],
	];
	$wgWikidebatesNativeGraphCacheReuse = true;
	// Exercise the real Article/CacheView eligibility and private transport.
	// Keep the ordinary strict cache separate from the experimental envelope.
	$wgWikidebatesNativeGraphHtmlCacheReuse = true;
	$wgMinervaFileCacheEnabled = true;
	$wgMinervaFileCacheDirectory = __DIR__ . '/boundary-ordinary-graph-cache';
	$wgMinervaFileCacheEpoch = '1';
	$wgMinervaFileCacheMaxBytes = 8388608;
	$wgMinervaFileCacheDebugHeaders = true;
	$wgWikidebatesNativeGraphParentFileRetention = true;
	$wgWikidebatesNativeGraphFileReplayReview = [ 'security_epoch' => str_repeat( 'd', 64 ), 'legacy_sources' => [] ];
	$wgWikidebatesNativeGraphIndirectFileRetention = str_repeat( 'd', 64 );
	$wgWikidebatesInterlanguageHtmlReplay = false;
	$wgWikidebatesNativeGraphStandardVectorProfile = is_file( __DIR__ . '/boundary-standard-pair' );
	$wgMinervaFileCacheSharedMobileProfile = $wgWikidebatesNativeGraphStandardVectorProfile;
	if ( is_file( __DIR__ . '/boundary-pair-profile-review' ) ) {
		$wgWikidebatesInterlanguageSharedProfileReview = str_repeat( 'd', 64 );
	}
	if ( is_file( __DIR__ . '/boundary-durable-pair' ) ) {
		$wgWikidebatesNativeGraphIndependentFileDeadline = str_repeat( 'd', 64 );
		$wgWikidebatesInterlanguageDurableFileReplay = str_repeat( 'd', 64 );
	}
	$wgWikidebatesInterlanguageHtmlPublication = is_file( __DIR__ . '/boundary-produce-pair' );
	if ( is_file( __DIR__ . '/boundary-serve-pair' ) ) {
		$wgWikidebatesInterlanguageHtmlReplay = [
			'version' => 1, 'source_wiki' => 'ill_ci_fr', 'source_language' => 'fr',
			'dependent_wiki' => 'ill_ci_en', 'dependent_language' => 'en',
			'socket' => dirname( __DIR__ ) . '/private-pair-http/pair.sock',
			'key_path' => dirname( __DIR__ ) . '/boundary-pair-fence/transport-key',
		];
	}
	// Reading uses its own disposable store and independent approval.
	$wgWikidebatesReadingCacheDirectory = __DIR__ . ( is_file( __DIR__ . '/boundary-reading-cli-store' ) ?
		'/boundary-reading-cli-cache' : '/boundary-reading-cache' );
	$wgWikidebatesReadingCacheTTL = 0;
	$wgWikidebatesReadingFragments = true;
	$wgWikidebatesReadingSharedFragments = true;
	if ( is_file( __DIR__ . '/boundary-reading-review' ) ) {
		$wgWikidebatesInterlanguageReadingReplay = str_repeat( 'd', 64 );
	}
	$wgHooks['APIAfterExecute'][] = static function ( $module ) {
		if ( $module->getModuleName() !== 'wikidebatesreading' ||
			!is_file( __DIR__ . '/boundary-reading-race' ) ) { return; }
		// Race a real generation update after the native result was added,
		// before the native JSON printer and final handoff.
		\MediaWiki\Extension\Wikidebates\Reading\FragmentService::store()->invalidateIndirect(
			'WD_cache_boundary_producer_peer_old'
		);
	};
	$wgUseFileCache = true;
	$wgFileCacheDirectory = __DIR__ . '/boundary-native-file-cache';
	$wgDefaultSkin = 'vector';
	$wgMFAutodetectMobileView = true;
	require_once "$IP/tests/ci/interlanguage-real-graph-store.php";
	if ( $wgDBname === 'ill_ci_en' ) {
		$wgHooks['BeforeInitialize'][] = 'wdTestRealGraphStoreStart';
	} else {
		// Native central output uses its ordinary local source witness.
		// No dependent pair config, no private source client, no forged proof.
		$wgMinervaFileCacheTTL = 0;
		$wgWikidebatesNativeGraphIndependentFileDeadline = str_repeat( 'd', 64 );
		if ( is_file( __DIR__ . '/boundary-fr-short-parser' ) ) {
			// Native ParserOutput expiry is independent of the graph lease.
			// Limit the real disposable producer, never edit a sealed file.
			$wgParserCacheExpireTime = 25;
		}
	}
	// Genuine native veto, independent of the old manual scope fixture.
	$wgHooks['BeforePageDisplay'][] = static function ( $out ) {
		if ( is_file( __DIR__ . '/boundary-pair-publication-veto' ) &&
			$out->getTitle()->getDBkey() === 'WD_cache_boundary_producer_peer_old' ) {
			$out->disableClientCache();
		}
	};
} else {
	$wgHooks['WikidebatesBeforeInterlanguageVisibilityReduction'][] =
		[ \MediaWiki\Extension\Wikidebates\Reading\InterlanguageReplayFence::class, 'onBeforeVisibilityReduction' ];
}
if ( is_file( dirname( __DIR__ ) . '/boundary-pair-fence.json' ) ) {
	if ( getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
		getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
		!in_array( $wgDBname, [ 'ill_ci_fr', 'ill_ci_en' ], true ) ) {
		throw new RuntimeException( 'Wrong disposable pair fence configuration' );
	}
	$wgWikidebatesInterlanguageReplayFence = json_decode(
		file_get_contents( dirname( __DIR__ ) . '/boundary-pair-fence.json' ),
		true, 16, JSON_THROW_ON_ERROR
	);
	$wgGroupPermissions['sysop']['mergehistory'] = true;
}
// Distinguish the actual revision input from native interface parses
// using the same Title (and sometimes the same revision ID). All traces
// are confined to the synthetic disk subjects and contain no input text.
$wgHooks['ParserBeforeInternalParse'][] = static function ( $parser, &$text, $stripState ) {
	$name = $parser->getTitle()?->getDBkey() ?? '';
	if ( !in_array( $name, [ 'WD_cache_boundary_disk_old', 'WD_cache_boundary_disk_new' ], true ) ) {
		return true;
	}
	$frames = [];
	foreach ( debug_backtrace( DEBUG_BACKTRACE_IGNORE_ARGS, 48 ) as $frame ) {
		$frames[] = ( $frame['class'] ?? '' ) . '::' . $frame['function'];
	}
	file_put_contents( __DIR__ . '/boundary-disk-input.log', json_encode( [
		'title' => $name, 'reason' => $parser->getOptions()->getRenderReason(),
		'revision' => $parser->getRevisionId(),
		'interface' => $parser->getOptions()->getInterfaceMessage() === true,
		'contains_subject_body' => str_contains( $text, 'Original public fixture content for' ) ||
			str_contains( $text, 'New public fixture revision' ),
		'input_sha256' => hash( 'sha256', $text ),
		'frames' => $frames,
	], JSON_THROW_ON_ERROR ) . "\n", FILE_APPEND | LOCK_EX );
	return true;
};
$wgHooks['ParserAfterParse'][] = static function ( $parser, &$text, $stripState ) {
	$name = $parser->getTitle()?->getDBkey() ?? '';
	if ( str_starts_with( $name, 'WD_cache_boundary_' ) ) {
		file_put_contents( __DIR__ . '/boundary-parses.log', json_encode( [
			'title' => $name, 'reason' => $parser->getOptions()->getRenderReason(),
			'revision' => $parser->getRevisionId(),
		], JSON_THROW_ON_ERROR ) . "\n", FILE_APPEND | LOCK_EX );
	}
};
$wgHooks['OutputPageParserOutput'][] = static function ( $out, $po ) {
	$name = $out->getTitle()?->getDBkey() ?? '';
	if ( !str_starts_with( $name, 'WD_cache_boundary_' ) ) { return true; }
	$witness = \MediaWiki\Extension\Wikidebates\Reading\FileTransclusionWitness::class;
	$rows = $out->getProperty( 'wd-ci-boundary-rows' ) ?? [];
	$original = $out->getProperty( 'wd-ci-disk-original' );
	if ( $original !== null ) {
		$projection = $out->getProperty( 'wd-ci-disk-ui-projection' );
		if ( !$original instanceof \MediaWiki\Parser\ParserOutput || $original === $po ||
			!in_array( $name, [ 'WD_cache_boundary_disk_old', 'WD_cache_boundary_disk_new' ], true ) ||
			!is_array( $projection ) || $rows !== [] ||
			InterlanguageExtension::inspectOriginalAutomaticOutput( $po, $out->getTitle() ) !== null ||
			$po->getExtensionData( InterlanguageExtension::ORIGIN_DATA ) !== null ||
			$po->getExtensionData( InterlanguageExtension::ORIGIN_UI_DATA ) !== null ||
			$projection['module'] !== in_array( 'ext.Interlanguage', $po->getModules(), true ) ||
			$original->getRenderId() !== $po->getRenderId() ||
			$original->getRawText() !== $po->getRawText() ) {
			throw new RuntimeException( 'Invalid separation of original and projected metadata' );
		}
		$out->setProperty( 'wd-ci-disk-projection-observed', true );
		// The rows below describe the actual authenticated historical
		// producer in this path, NOT the projected presentation object.
		// The effective OutputPage boundary is measured separately.
		$po = $original;
	}
	// Observe the producer metadata from the actual ParserOutput, including
	// cache hits. Null is distinct from a recorded automatic no-match.
	$origin = $po->getExtensionData( 'interlanguage-producer-origin-v1' );
	if ( $origin !== null ) {
		if ( !is_array( $origin ) || !$origin ||
			in_array( false, array_map( static fn ( $v ) => $v === true, $origin ), true ) ) {
			throw new RuntimeException( 'Unexpected native producer origin union' );
		}
		$origin = array_keys( $origin );
		sort( $origin, SORT_STRING );
	}
	// Exercise the real read-only classifier on the actual native output.
	// A coherent original does not authorize public access or cache reuse.
	$bindingState = null;
	$bindingTokens = null;
	$bindingControls = [];
	if ( \MediaWiki\WikiMap\WikiMap::getCurrentWikiId() === 'ill_ci_en' ) {
		$extension = InterlanguageExtension::class;
		$title = $out->getTitle();
		$bindingState = $extension::inspectOriginalAutomaticOutput( $po, $title );
		$bindingTokens = $po->getExtensionData( $extension::ORIGIN_UI_DATA );
		if ( $bindingTokens !== null ) {
			if ( !is_array( $bindingTokens ) || !$bindingTokens ) {
				throw new RuntimeException( 'Unexpected native UI binding union' );
			}
			foreach ( $bindingTokens as $digest => $value ) {
				if ( !is_string( $digest ) || !preg_match( '/\A[0-9a-f]{64}\z/D', $digest ) ||
					$value !== true ) {
					throw new RuntimeException( 'Malformed native UI binding' );
				}
			}
			$bindingTokens = array_keys( $bindingTokens );
			sort( $bindingTokens, SORT_STRING );
		}
		if ( $bindingState !== null ) {
			$before = [
				$po->getPageProperties(), $po->getExtensionData( $extension::ORIGIN_DATA ),
				$po->getExtensionData( $extension::ORIGIN_UI_DATA ), $po->getModules(),
				$po->getLanguageLinks(), hash( 'sha256', $po->getRawText() ),
			];
			// Negative controls are copies only. Never publish or cache them.
			$mutations = [
				'legacy-origin-only' => static function ( $p ) use ( $extension ) {
					$p->setExtensionData( $extension::ORIGIN_UI_DATA, null );
				},
				'changed-ui-property' => static function ( $p ) {
					$p->setPageProperty( 'wikirouge-langlinks', 'fixture-inconsistent' );
				},
				'changed-edit-property' => static function ( $p ) {
					$p->setPageProperty( 'interlanguage_pages', 'fixture-inconsistent' );
				},
				'mixed-magic' => static function ( $p ) use ( $extension ) {
					$p->appendExtensionData( $extension::ORIGIN_DATA, 'magic' );
				},
				'native-language-link' => static function ( $p ) {
					$p->addLanguageLink( 'de:WD cache boundary synthetic' );
				},
			];
			foreach ( $mutations as $control => $mutate ) {
				$copy = clone $po;
				$mutate( $copy );
				$bindingControls[$control] = $extension::inspectOriginalAutomaticOutput( $copy, $title ) === null;
			}
			$other = \MediaWiki\Title\Title::makeTitleSafe( NS_MAIN, 'WD_cache_boundary_other_subject' );
			$bindingControls['wrong-subject'] = $other !== null &&
				$extension::inspectOriginalAutomaticOutput( $po, $other ) === null;
			$after = [
				$po->getPageProperties(), $po->getExtensionData( $extension::ORIGIN_DATA ),
				$po->getExtensionData( $extension::ORIGIN_UI_DATA ), $po->getModules(),
				$po->getLanguageLinks(), hash( 'sha256', $po->getRawText() ),
			];
			if ( $before !== $after || in_array( false, $bindingControls, true ) ||
				$extension::inspectOriginalAutomaticOutput( $po, $title ) !== $bindingState ) {
				throw new RuntimeException( 'Original UI binding negative control failed' );
			}
		}
	}
	$pairProjection = null;
	$pairLocalSources = null;
	$pairFile = __DIR__ . '/boundary-original-direct-pair.json';
	if ( $name === 'WD_cache_boundary_producer_peer_old' && is_file( $pairFile ) ) {
		if ( PHP_SAPI !== 'cli-server' || getenv( 'CI' ) !== 'true' ||
			getenv( 'GITHUB_ACTIONS' ) !== 'true' || getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
			\MediaWiki\WikiMap\WikiMap::getCurrentWikiId() !== 'ill_ci_en' || $original !== null || $rows !== [] ) {
			throw new RuntimeException( 'Wrong disposable original projection context' );
		}
		$pair = json_decode( file_get_contents( $pairFile ), true, 16, JSON_THROW_ON_ERROR );
		$matches = static fn ( $p, $v ) => InterlanguageDirectPairObservation::matchesOriginalProjection(
			$p, $out->getTitle(), $v
		);
		$snapshot = static fn () => [
			$po->getPageProperties(), $po->getExtensionData( InterlanguageExtension::ORIGIN_DATA ),
			$po->getExtensionData( InterlanguageExtension::ORIGIN_UI_DATA ), $po->getModules(),
			$po->getLanguageLinks(), hash( 'sha256', $po->getRawText() ),
		];
		$beforePair = $snapshot();
		$badSource = $pair;
		$badSource['source']['pageid']++;
		$badTitle = $pair;
		$badTitle['source']['title'] .= '_changed';
		$wrongRevision = $pair;
		$wrongRevision['revision']++;
		$foreignRevision = $pair;
		$foreignRevision['source']['revision']++;
		$copy = clone $po;
		$copy->appendExtensionData( InterlanguageExtension::ORIGIN_DATA, 'magic' );
		$badProperty = clone $po;
		$badProperty->setPageProperty( 'wikirouge-langlinks', 'fixture-inconsistent' );
		$pairProjection = [
			'original' => $matches( $po, $pair ),
			'wrong-source-id-refused' => !$matches( $po, $badSource ),
			'wrong-source-title-refused' => !$matches( $po, $badTitle ),
			'wrong-local-revision-refused' => !$matches( $po, $wrongRevision ),
			'wrong-wiki-refused' => !$matches( $po, array_replace( $pair, [ 'wiki' => 'other' ] ) ),
			'mixed-origin-refused' => !$matches( $copy, $pair ),
			'changed-property-refused' => !$matches( $badProperty, $pair ),
			'foreign-revision-not-attested' => $matches( $po, $foreignRevision ),
			'ordinary-capture-still-refuses' => $witness::capture( $po ) === null,
		];
		$pairLocalSources = $witness::captureDirectInterlanguageSources( $po, $out->getTitle(), $pair );
		$pairProjection['local-sources-captured'] = is_array( $pairLocalSources ) && $pairLocalSources !== [];
		$pairProjection['local-sources-wrong-pair-refused'] =
			$witness::captureDirectInterlanguageSources( $po, $out->getTitle(), $badSource ) === null;
		$pairProjection['local-sources-mixed-refused'] =
			$witness::captureDirectInterlanguageSources( $copy, $out->getTitle(), $pair ) === null;
		$pairProjection['local-sources-bad-property-refused'] =
			$witness::captureDirectInterlanguageSources( $badProperty, $out->getTitle(), $pair ) === null;
		// Track the selected OutputPage's exact original producer. This outer
		// buffer is installed before OutputPage::output starts its own buffer.
		// Observe the bytes AFTER native skin, WikiSEO and final-output hooks.
		$final = new \MediaWiki\Extension\Wikidebates\Reading\InterlanguageFinalOutputWitness( $out, $pair );
		$final->observe( $po );
		$mixedFinal = new \MediaWiki\Extension\Wikidebates\Reading\InterlanguageFinalOutputWitness( $out, $pair );
		$mixedFinal->observe( $po );
		$mixedFinal->observe( $po );
		$routes = $GLOBALS['wgWikiSeoInterlanguageArticleUrls'];
		if ( $routes['en']['article'] !== 'http://127.0.0.1:18781/index.php?title=$1' ||
			$routes['fr']['article'] !== 'http://127.0.0.1:18782/index.php?title=$1' ) {
			throw new RuntimeException( 'Unexpected disposable canonical routes' );
		}
		$canonical = str_replace( '$1', wfUrlencode( $pair['title'] ), $routes['en']['article'] );
		$peerUrl = str_replace( '$1', wfUrlencode( $pair['source']['title'] ), $routes['fr']['article'] );
		$modePath = __DIR__ . '/boundary-final-output-mode';
		$mode = is_file( $modePath ) ? trim( file_get_contents( $modePath ) ) : 'valid';
		if ( !in_array( $mode, [ 'valid', 'late-html', 'late-metadata', 'fresh', 'fresh-late-html', 'fresh-graph', 'fresh-graph-veto' ], true ) ) {
			throw new RuntimeException( 'Unexpected final-output fixture mode' );
		}
		$scope = null;
		$staleRefused = null;
		if ( str_starts_with( $mode, 'fresh' ) ) {
			$render = \MediaWiki\Extension\Wikidebates\Reading\InterlanguageCurrentProjectionRender::class;
			// A mismatched foreign revision passes the original UI classifier,
			// but must fail actual current-pair observation before composition.
			$stale = $render::begin( $out, $foreignRevision );
			$staleRefused = $stale === null;
			if ( $stale !== null ) { $stale->close(); }
			$scope = $render::begin( $out, $pair );
			if ( $scope !== null ) { $scope->observe( $po ); }
		}
		$finalState = (object)[ 'complete' => false, 'partial' => false, 'mode' => $mode,
			'scope' => $scope, 'scope_composed' => false, 'stale_refused' => $staleRefused,
			'native_stamp' => $po->getExtensionData( \MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphRenderCache::DATA_KEY ),
			'native_deadline' => (int)wfTimestamp( TS_UNIX, $po->getCacheTime() ) + $po->getCacheExpiry() ];
		$out->setProperty( 'wd-ci-final-state', $finalState );
		if ( !ob_start( static function ( $html, $phase ) use (
			$final, $mixedFinal, $finalState, $canonical, $peerUrl, $out
		) {
			if ( !( $phase & PHP_OUTPUT_HANDLER_FINAL ) ) {
				$finalState->partial = true;
				return $html;
			}
			$complete = $finalState->complete && !$finalState->partial && !( $phase & PHP_OUTPUT_HANDLER_CLEAN );
			$witness = $complete ? $final->finish( $html, $canonical, $peerUrl ) : null;
			$scopeResult = null;
			$scopeClosed = null;
			$captureError = null;
			if ( $finalState->scope !== null ) {
				try {
					if ( $complete ) {
						if ( in_array( $finalState->mode, [ 'fresh-graph', 'fresh-graph-veto' ], true ) ) {
							$scopeResult = $finalState->scope->finishGraphCandidate( $html, $canonical, $peerUrl );
							if ( $scopeResult !== null ) {
								try {
									wdTestRealGraphStoreCapture( $out, $html, $scopeResult, $finalState->native_stamp,
										$finalState->native_deadline );
								} catch ( \Throwable $error ) {
									// The fixture must report the veto before PHP flushes the
									// buffer. Never treat a failed handoff as a candidate.
									$reason = $error->getMessage();
									$captureError = $error instanceof \RuntimeException &&
										preg_match( '/\AReal graph store fixture: [a-z0-9 -]{1,100}\z/D', $reason )
										? $reason : get_class( $error );
									$scopeResult = null;
								}
							}
						} else {
							$scopeResult = $finalState->scope->finish( $html, $canonical, $peerUrl );
						}
					}
				} finally {
					$finalState->scope->close();
				}
				$scopeClosed = $finalState->scope->finish( $html, $canonical, $peerUrl ) === null &&
					!$finalState->scope->compose();
			}
			file_put_contents( __DIR__ . '/boundary-final-output.json', json_encode( [
				'complete' => $complete, 'mode' => $finalState->mode,
				'body_sha256' => hash( 'sha256', $html ), 'witness' => $witness,
				'scope_started' => $finalState->scope !== null,
				'scope_composed' => $finalState->scope_composed,
				'scope_result' => $scopeResult, 'scope_closed' => $scopeClosed,
				'graph_capture_error' => $captureError,
				'stale_refused' => $finalState->stale_refused,
				'mixed_refused' => $complete && $mixedFinal->finish( $html, $canonical, $peerUrl ) === null,
				'single_use' => $complete && $final->finish( $html, $canonical, $peerUrl ) === null,
			], JSON_THROW_ON_ERROR ) );
			return $html;
		} ) ) {
			throw new RuntimeException( 'Disposable final buffer unavailable' );
		}
		$pairProjection['original-unchanged'] = $beforePair === $snapshot();
		if ( in_array( false, $pairProjection, true ) ) {
			throw new RuntimeException( 'Original pair projection control failed' );
		}
	}
	$rows[] = [
		'pair_projection' => $pairProjection,
		'pair_local_sources' => $pairLocalSources,
		'origin' => $origin,
		'ui_binding' => $bindingTokens,
		'ui_binding_state' => $bindingState,
		'ui_binding_controls' => $bindingControls,
		'revision' => $po->getCacheRevisionId(),
		'cacheable' => $po->isCacheable(),
		'module' => in_array( 'ext.Interlanguage', $po->getModules(), true ),
		'links' => $witness::languageLinks( $po ),
		'capture' => $witness::capture( $po ) !== null,
		'body_sha256' => hash( 'sha256', $po->getRawText() ),
		'cache_time' => $po->getCacheTime(),
		'render_id' => $po->getRenderId(),
	];
	$out->setProperty( 'wd-ci-boundary-rows', $rows );
	// Independently obtain the exact diagnostic suffix from the native
	// stage on a clone. Never rewrite the real output or its stored bytes.
	// Only the two synthetic plain-text subjects need this observation.
	if ( in_array( $name, [ 'WD_cache_boundary_dependent', 'WD_cache_boundary_replacement' ], true ) ) {
		$services = \MediaWiki\MediaWikiServices::getInstance();
		$stage = new \MediaWiki\OutputTransform\Stages\RenderDebugInfo(
			new \MediaWiki\Config\ServiceOptions(
				\MediaWiki\OutputTransform\Stages\RenderDebugInfo::CONSTRUCTOR_OPTIONS,
				$services->getMainConfig()
			),
			new \Psr\Log\NullLogger(),
			$services->getHookContainer()
		);
		$clone = clone $po;
		$clone->setRawText( '' );
		$options = [ 'includeDebugInfo' => true ];
		$suffixes = $out->getProperty( 'wd-ci-debug-suffixes' ) ?? [];
		$suffixes[] = $stage->transform( $clone, null, $options )->getRawText();
		$out->setProperty( 'wd-ci-debug-suffixes', $suffixes );
	}
	return true;
};
$wgHooks['BeforePageDisplay'][] = static function ( $out, $skin ) {
	$name = $out->getTitle()?->getDBkey() ?? '';
	if ( !str_starts_with( $name, 'WD_cache_boundary_' ) ) { return true; }
	$witness = \MediaWiki\Extension\Wikidebates\Reading\FileTransclusionWitness::class;
	$rows = $out->getProperty( 'wd-ci-boundary-rows' ) ?? [];
	foreach ( $rows as &$row ) {
		$row['output_boundary'] = $witness::matchesOutputBoundary( $out, $row['links'] );
	}
	unset( $row );
	$finalState = $out->getProperty( 'wd-ci-final-state' );
	if ( $finalState !== null && $finalState->scope !== null ) {
		// Native BeforePageDisplay precedes skin and WikiSEO head generation.
		// Only the matching exact metadata is re-emitted; no original PO
		// or content body is changed.
		$finalState->scope_composed = $finalState->scope->compose();
		if ( $finalState->mode === 'fresh-graph-veto' ) {
			// A genuine late native veto must remain effective even after
			// Article has entered the reviewed private transport path.
			$out->disableClientCache();
		}
	}
	$composition = null;
	if ( is_file( __DIR__ . '/boundary-compose' ) ) {
		// Isolated experiment, not a production hook or a source witness.
		// Only the two deliberately authored plain-text subjects qualify.
		if ( PHP_SAPI !== 'cli-server' || getenv( 'CI' ) !== 'true' ||
			getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
			getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
			\MediaWiki\WikiMap\WikiMap::getCurrentWikiId() !== 'ill_ci_en' ||
			$GLOBALS['wgInterlanguageExtensionDB'] !== 'ill_ci_fr' ) {
			throw new RuntimeException( 'Wrong disposable composition context' );
		}
		if ( in_array( $name, [
			'WD_cache_boundary_dependent', 'WD_cache_boundary_replacement',
			'WD_cache_boundary_disk_old', 'WD_cache_boundary_disk_new',
		], true ) ) {
			if ( count( $rows ) !== 1 || !$rows[0]['cacheable'] ||
				$rows[0]['revision'] !== $out->getRevisionId() ||
				!$out->isRevisionCurrent() || !$out->isArticle() ||
				$out->getTitle()->getNamespace() !== NS_MAIN ||
				$out->getContext()->getActionName() !== 'view' ||
				!$out->getContext()->getUser()->isAnon() ||
				$rows[0]['links'] !== [] || !$rows[0]['render_id'] ||
				!in_array( $rows[0]['ui_binding_state'], [ 'native', 'no-match' ], true ) ) {
				throw new RuntimeException( 'Unexpected disposable content boundary' );
			}
			$provider = \MediaWiki\MediaWikiServices::getInstance()->getConnectionProvider();
			$local = $provider->getPrimaryDatabase();
			$central = $provider->getPrimaryDatabase( 'ill_ci_fr' );
			foreach ( [ [ $local, 'ill_ci_en' ], [ $central, 'ill_ci_fr' ] ] as [ $db, $domain ] ) {
				if ( $db->getDomainID() !== $domain ||
					$db->getReferenceRole() !== \Wikimedia\Rdbms\ILoadBalancer::DB_PRIMARY ) {
					throw new RuntimeException( 'Wrong disposable primary identity' );
				}
			}
			$start = hrtime( true );
			$resolved = ( new InterlanguageExtension() )->inspectAutomaticMapping( $local, $central, $out->getTitle() );
			$resolveUs = (int)round( ( hrtime( true ) - $start ) / 1000 );
			$links = [];
			$pages = [];
			$centralName = str_starts_with( $name, 'WD_cache_boundary_disk_' )
				? 'WD_cache_boundary_disk_central' : 'WD_cache_boundary_central';
			if ( $resolved['state'] === 'native' &&
				$resolved['central']['namespace'] === NS_MAIN &&
				$resolved['central']['title'] === $centralName &&
				count( $resolved['links'] ) === 1 &&
				$resolved['links'][0]['lang'] === 'fr' ) {
				$links[] = 'fr:' . $resolved['links'][0]['*'];
				$pages[$resolved['centralTitle']] = true;
			} elseif ( $resolved !== [ 'state' => 'no-match' ] ) {
				throw new RuntimeException( 'Unexpected mapping observation in synthetic fixture' );
			}
			$before = hash( 'sha256', $out->getHTML() );
			// This deliberately exercises the 1.43 OutputPage boundary
			// before skin and SEO generation. setLanguageLinks is deprecated;
			// this is not a proposed production API or a cache admission path.
			$out->setLanguageLinks( $links );
			$out->setProperty( 'interlanguage_pages', $pages );
			$composition = [
				'state' => $resolved['state'], 'resolve_us' => $resolveUs,
				'body_unchanged' => $before === hash( 'sha256', $out->getHTML() ),
			];
		} else {
			$composition = [ 'state' => 'outside-experiment' ];
		}
	}
	file_put_contents( __DIR__ . '/boundary-output.json', json_encode( [
		'title' => $name, 'skin' => $skin->getSkinName(),
		'outputs' => $rows, 'final_links' => $witness::languageLinks( $out ),
		'composition' => $composition,
		'disk_capture' => $out->getProperty( 'wd-ci-disk-capture' ),
		'disk_replay' => $out->getProperty( 'wd-ci-disk-replay' ),
		'disk_refusal' => $out->getProperty( 'wd-ci-disk-refusal' ),
		'disk_projection' => $out->getProperty( 'wd-ci-disk-ui-projection' ),
		'disk_projection_observed' => $out->getProperty( 'wd-ci-disk-projection-observed' ) === true,
		'effective_modules' => array_values( array_unique( $out->getModules() ) ),
		'effective_styles' => array_values( array_unique( $out->getModuleStyles() ) ),
		'debug_suffixes' => $out->getProperty( 'wd-ci-debug-suffixes' ) ?? []
	], JSON_THROW_ON_ERROR ) );
	return true;
};
$wgHooks['AfterFinalPageOutput'][] = static function ( $out ): void {
	$state = $out->getProperty( 'wd-ci-final-state' );
	if ( $state === null ) { return; }
	// Guard the late mutation controls identically to the original-pair lab.
	if ( PHP_SAPI !== 'cli-server' || getenv( 'CI' ) !== 'true' ||
		getenv( 'GITHUB_ACTIONS' ) !== 'true' || getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
		\MediaWiki\WikiMap\WikiMap::getCurrentWikiId() !== 'ill_ci_en' ||
		$out->getTitle()?->getDBkey() !== 'WD_cache_boundary_producer_peer_old' ||
		!is_file( __DIR__ . '/boundary-original-direct-pair.json' ) ) {
		throw new RuntimeException( 'Wrong disposable final-output context' );
	}
	if ( in_array( $state->mode, [ 'late-html', 'fresh-late-html' ], true ) ) {
		// A genuine native final-output hook adds a conflicting language link.
		// The witness must see these altered bytes, not BeforePageDisplay.
		$html = ob_get_clean();
		if ( !is_string( $html ) || substr_count( $html, '</head>' ) !== 1 ) {
			throw new RuntimeException( 'Unexpected disposable final HTML' );
		}
		ob_start();
		echo str_replace( '</head>',
			'<link rel="alternate" hreflang="de" href="http://127.0.0.1:18783/index.php?title=Unexpected">' .
			'</head>', $html );
	} elseif ( $state->mode === 'late-metadata' ) {
		$out->setProperty( 'interlanguage_pages', [ 'Unexpected' => true ] );
	}
	$state->complete = true;
};
PHP
done
php -l "$root/tests/ci/interlanguage-disk-replay.php"
php -l "$root/tests/ci/interlanguage-native-producer.php"
php -l "$root/tests/ci/interlanguage-register-transaction.php"
export WD_BOUNDARY_CONFIG="$config"
printf '\nrequire_once "$IP/tests/ci/interlanguage-disk-replay.php";\n' >> "$config/en/LocalSettings.php"
cat >> "$config/fr/LocalSettings.php" <<'PHP'
// Only the normal CLI/HTTP producer fixture needs mutation-test hooks.
// The dedicated read-only source endpoint uses the same native wiki,
// database, visibility guards and witness register, but must never
// install the deliberate held-update/register-writer test hooks.
// Separate acceptance of the actual extension hook class, never both writers.
$wdProductionWriter = is_file( __DIR__ . '/boundary-production-writer' );
if ( $wdProductionWriter ) {
	if ( getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
		getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' || $wgDBname !== 'ill_ci_fr' ) {
		throw new RuntimeException( 'Wrong disposable production writer context' );
	}
	$wgInterlanguageNativeWitnessWriterWiki = 'ill_ci_fr';
}
if ( !defined( 'WD_INTERLANGUAGE_PRIVATE_SOURCE' ) ) {
	if ( !$wdProductionWriter ) {
		require_once "$IP/tests/ci/interlanguage-native-producer.php";
	}
} elseif ( PHP_SAPI !== 'fpm-fcgi' || getenv( 'CI' ) !== 'true' ||
	getenv( 'GITHUB_ACTIONS' ) !== 'true' || getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
	getenv( 'WD_CI_PAIR_SOURCE_TEST', true ) !== 'fixture-v1' || $wgDBname !== 'ill_ci_fr' ) {
	throw new RuntimeException( 'Wrong disposable private source context' );
}
PHP

# Native edit paths on both sides; do not manufacture ParserOutput metadata.
edit_page fr 'WD cache boundary central' 'French source [[en:WD cache boundary dependent]]'
edit_page en 'WD cache boundary dependent' 'English source'
edit_page fr 'WD cache boundary fallback' 'French fallback'
edit_page en 'WD cache boundary fallback' 'English fallback'
edit_page en 'WD cache boundary unlinked' 'No central mapping'
edit_page en 'WD cache boundary magic' '{{interlanguage:WD cache boundary central}}'
edit_page fr 'WD cache boundary mixed source' 'Mixed French source [[en:WD cache boundary mixed]]'
edit_page en 'WD cache boundary mixed' '{{interlanguage:WD cache boundary central}}'
edit_page fr 'WD cache boundary native source' 'Native source [[en:WD cache boundary native mixed]]'
edit_page en 'WD cache boundary native mixed' 'Native link in body metadata [[de:WD cache boundary german]]'
edit_page en 'WD cache boundary replacement' 'Replacement peer'
edit_page en 'WD cache boundary unregistered' 'Local page before central creation'
edit_page fr 'WD cache boundary unregistered' 'Central page after local creation'
test "$(sql ill_ci_fr -e "SELECT COUNT(*) FROM langlinks JOIN page ON page_id=ll_from WHERE page_title='WD_cache_boundary_central' AND ll_lang='en' AND ll_title='WD cache boundary dependent'")" = 1 || \
	test "$(sql ill_ci_fr -e "SELECT COUNT(*) FROM langlinks JOIN page ON page_id=ll_from WHERE page_title='WD_cache_boundary_central' AND ll_lang='en' AND REPLACE(ll_title,'_',' ')='WD cache boundary dependent'")" = 1
test "$(sql ill_ci_fr -e "SELECT COUNT(*) FROM interlanguage_links JOIN page ON page_id=ill_from WHERE page_title='WD_cache_boundary_fallback' AND ill_lang='en'")" = 1
for lang in fr en; do
	MW_CONFIG_FILE="$config/$lang/LocalSettings.php" php -S "127.0.0.1:${ports[$lang]}" -t "$root" >"$config/$lang.log" 2>&1 &
	pids+=("$!")
done
for lang in fr en; do
	curl --fail --silent --show-error --retry 20 --retry-connrefused --retry-delay 1 \
		"http://127.0.0.1:${ports[$lang]}/api.php?action=query&meta=siteinfo&format=json" >/dev/null
done
# The read-only resolver is measured independently of the HTTP producer.
cat > "$config/en/inspect-fixture.php" <<'PHP'
<?php
// This file is generated only by the disposable CI fixture, never deployed.
if ( PHP_SAPI !== 'cli' || getenv( 'CI' ) !== 'true' ||
	getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
	\MediaWiki\WikiMap\WikiMap::getCurrentWikiId() !== 'ill_ci_en' ||
	$GLOBALS['wgInterlanguageExtensionDB'] !== 'ill_ci_fr' ) {
	throw new RuntimeException( 'Wrong disposable inspection context' );
}
$name = getenv( 'WD_INSPECTION_SUBJECT' );
if ( !in_array( $name, [ 'dependent', 'fallback', 'magic', 'unlinked', 'replacement', 'unregistered', 'disk new',
	'durable absent', 'durable ambiguous', 'durable group' ], true ) ) {
	throw new RuntimeException( 'Unexpected synthetic subject' );
}
$title = \MediaWiki\Title\Title::newFromText( 'WD cache boundary ' . $name );
$provider = \MediaWiki\MediaWikiServices::getInstance()->getConnectionProvider();
$local = $provider->getPrimaryDatabase();
$central = $provider->getPrimaryDatabase( 'ill_ci_fr' );
foreach ( [ [ $local, 'ill_ci_en' ], [ $central, 'ill_ci_fr' ] ] as [ $db, $domain ] ) {
	if ( $db->getDomainID() !== $domain || $db->getReferenceRole() !== \Wikimedia\Rdbms\ILoadBalancer::DB_PRIMARY ) {
		throw new RuntimeException( 'Wrong fixture primary identity' );
	}
}
$questions = static function ( $db ): int {
	$row = $db->query( "SHOW SESSION STATUS LIKE 'Questions'", __METHOD__ )->fetchRow();
	if ( !$row || !isset( $row[1] ) || !ctype_digit( (string)$row[1] ) ) {
		throw new RuntimeException( 'Missing disposable statement counter' );
	}
	return (int)$row[1];
};
$extension = new InterlanguageExtension();
$connectionId = static function ( $db ): string {
	return (string)$db->query( 'SELECT CONNECTION_ID()', __METHOD__ )->fetchRow()[0];
};
// These are local disposable schemas on the same MariaDB server.
$sameSession = $connectionId( $local ) === $connectionId( $central );
$startLocal = $questions( $local );
$startCentral = $sameSession ? null : $questions( $central );
$times = [];
$observations = [];
for ( $i = 0; $i < 5; $i++ ) {
	$start = hrtime( true );
	$observations[] = $extension->inspectAutomaticMapping( $local, $central, $title );
	$times[] = (int)round( ( hrtime( true ) - $start ) / 1000 );
}
$localDelta = $questions( $local ) - $startLocal;
$centralDelta = $sameSession ? null : $questions( $central ) - $startCentral;
foreach ( $observations as $observation ) {
	if ( $observation !== $observations[0] ) {
		throw new RuntimeException( 'Inconsistent stable fixture observations' );
	}
}
sort( $times, SORT_NUMERIC );
echo 'WD_INSPECTION_RESULT ' . json_encode( [
	'observation' => $observations[0], 'samples' => count( $times ),
	'median_us' => $times[2], 'max_us' => $times[4],
	'local_session_questions_delta' => $localDelta,
	'central_session_questions_delta' => $centralDelta,
	'shared_sql_session' => $sameSession,
], JSON_THROW_ON_ERROR ) . "\n";
PHP
# Observe public access only within the target wiki's own MW runtime.
# This is not a remote endpoint, an authorization token or a production reader.
cat > "$config/visibility-fixture.php" <<'PHP'
<?php
use MediaWiki\MediaWikiServices;
use MediaWiki\Permissions\PermissionManager;
use MediaWiki\Title\Title;
use MediaWiki\WikiMap\WikiMap;
use Wikimedia\Rdbms\ILoadBalancer;

$wiki = WikiMap::getCurrentWikiId();
if ( PHP_SAPI !== 'cli' || getenv( 'CI' ) !== 'true' ||
	getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
	!in_array( $wiki, [ 'ill_ci_fr', 'ill_ci_en' ], true ) ) {
	throw new RuntimeException( 'Wrong disposable visibility probe context' );
}
$name = $wiki === 'ill_ci_fr' ? 'WD_cache_boundary_central' : 'WD_cache_boundary_replacement';
$title = Title::makeTitleSafe( NS_MAIN, $name );
$services = MediaWikiServices::getInstance();
$db = $services->getConnectionProvider()->getPrimaryDatabase();
if ( !$title || $title->getDBkey() !== $name ||
	$db->getDomainID() !== $wiki || $db->getReferenceRole() !== ILoadBalancer::DB_PRIMARY ) {
	throw new RuntimeException( 'Wrong local identity' );
}
$observe = static function () use ( $db, $name ): ?array {
	$row = $db->selectRow(
		[ 'p' => 'page', 'r' => 'revision' ],
		[ 'p.page_id', 'p.page_latest', 'p.page_is_redirect', 'r.rev_deleted' ],
		[ 'p.page_namespace' => NS_MAIN, 'p.page_title' => $name ],
		__METHOD__, [],
		[ 'r' => [ 'JOIN', 'r.rev_id = p.page_latest AND r.rev_page = p.page_id' ] ]
	);
	if ( !$row || (int)$row->page_id <= 0 || (int)$row->page_latest <= 0 ) {
		return null;
	}
	return [ (int)$row->page_id, (int)$row->page_latest,
		(int)$row->page_is_redirect, (int)$row->rev_deleted ];
};
$before = $observe();
$permission = $services->getPermissionManager()->userCan(
	'read', $services->getUserFactory()->newAnonymous(), $title, PermissionManager::RIGOR_SECURE
);
$after = $observe();
$state = 'refused';
if ( $before !== null && $before === $after && $before[2] === 0 &&
	$before[3] === 0 && $permission ) {
	$state = 'observed-public';
}
echo 'WD_LOCAL_VISIBILITY_RESULT ' . json_encode( [
	'wiki' => $wiki, 'state' => $state,
	'stable_local_identity' => $before !== null && $before === $after,
	'pageid' => $before[0] ?? null, 'revision' => $before[1] ?? null,
	'redirect' => $before[2] ?? null, 'revision_visibility' => $before[3] ?? null,
	'permission' => $permission,
], JSON_THROW_ON_ERROR ) . "\n";
PHP
# Exercise actual MediaWiki revision-deletion logic on one synthetic
# historical revision. No direct mutation of revision flags or job drain.
cat > "$config/fr/revdel-fixture.php" <<'PHP'
<?php
use MediaWiki\Context\RequestContext;
use MediaWiki\MediaWikiServices;
use MediaWiki\Revision\RevisionRecord;
use MediaWiki\Title\Title;
use MediaWiki\WikiMap\WikiMap;

if ( PHP_SAPI !== 'cli' || getenv( 'CI' ) !== 'true' ||
	getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
	!in_array( WikiMap::getCurrentWikiId(), [ 'ill_ci_fr', 'ill_ci_en' ], true ) ) {
	throw new RuntimeException( 'Wrong disposable RevDel context' );
}
$id = getenv( 'WD_CI_REVDEL_ID' );
$action = getenv( 'WD_CI_REVDEL_ACTION' );
if ( !ctype_digit( $id ) || (int)$id <= 0 ||
	!in_array( $action, [ 'hide', 'show' ], true ) ) {
	throw new RuntimeException( 'Invalid fixture revision operation' );
}
$id = (int)$id;
$dependency = getenv( 'WD_CI_REVDEL_DEPENDENCY' );
if ( WikiMap::getCurrentWikiId() === 'ill_ci_en' ) {
	if ( $dependency !== '2' ) {
		throw new RuntimeException( 'Wrong disposable EN source selector' );
	}
	$title = Title::makeTitleSafe( NS_TEMPLATE, 'WD_cache_boundary_peer_template' );
} else {
	if ( !in_array( $dependency, [ false, '1', '3' ], true ) ) {
		throw new RuntimeException( 'Unexpected disposable dependency selector' );
	}
	$title = match ( $dependency ) {
		'1' => Title::makeTitleSafe( NS_TEMPLATE, 'WD_cache_boundary_producer_template' ),
		'3' => Title::makeTitleSafe( NS_TEMPLATE, 'WD_cache_boundary_live_visibility_template' ),
		default => Title::makeTitleSafe( NS_MAIN, 'WD_cache_boundary_central' ),
	};
}
$services = MediaWikiServices::getInstance();
$db = $services->getConnectionProvider()->getPrimaryDatabase();
$row = $db->selectRow(
	[ 'p' => 'page', 'r' => 'revision' ],
	[ 'p.page_latest', 'r.rev_deleted' ],
	[ 'p.page_namespace' => $title->getNamespace(), 'p.page_title' => $title->getDBkey(), 'r.rev_id' => $id ],
	__METHOD__, [],
	[ 'r' => [ 'JOIN', 'r.rev_page = p.page_id' ] ]
);
$expected = $action === 'hide' ? 0 : RevisionRecord::DELETED_TEXT;
if ( !$row || (int)$row->page_latest === $id || (int)$row->rev_deleted !== $expected ) {
	throw new RuntimeException( 'Not the expected historical fixture revision' );
}
$user = $services->getUserFactory()->newFromName( 'Admin' );
if ( !$user || !$user->isRegistered() || !$services->getPermissionManager()->userHasRight( $user, 'deleterevision' ) ) {
	throw new RuntimeException( 'Missing disposable revision-deletion right' );
}
$context = RequestContext::getMain();
$context->setUser( $user );
$context->setTitle( $title );
$list = RevisionDeleter::createList( 'revision', $context, $title, [ $id ] );
$status = $list->setVisibility( [
	'value' => [
		RevisionRecord::DELETED_TEXT => $action === 'hide' ? 1 : 0,
		RevisionRecord::DELETED_COMMENT => -1,
		RevisionRecord::DELETED_USER => -1,
		RevisionRecord::DELETED_RESTRICTED => -1,
	],
	'comment' => 'Disposable historical source visibility',
	'tags' => [],
] );
if ( getenv( 'WD_CI_REVDEL_EXPECT_FENCE_REFUSAL' ) === '1' ) {
	if ( $status->successCount !== 0 || !$status->hasMessage( 'wikidebates-file-security-fence-unavailable' ) ) {
		throw new RuntimeException( 'Native RevDel did not refuse at the expected fence' );
	}
	echo "WD_NATIVE_REVDEL_FENCE_REFUSED\n";
	return;
}
if ( !$status->isGood() || $status->successCount !== 1 ) {
	throw new RuntimeException( 'Native revision deletion did not succeed' );
}
echo "WD_NATIVE_REVDEL=PASS\n";
PHP
# Grant the already installed synthetic Admin only the fixture right
# needed for the native operation. No production config is involved.
for lang in fr en; do
	printf '\n$wgGroupPermissions["sysop"]["deleterevision"] = true;\n' >> "$config/$lang/LocalSettings.php"
done
# Independent HTTP processes, no fabricated proof, no cache admission change.
export WD_BOUNDARY_CONFIG="$config"
python3 - <<'PY'
import fcntl
import gzip
import hashlib
import hmac
import json
import os
import pathlib
import re
import subprocess
import secrets
import shutil
import stat
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

root = pathlib.Path(os.environ['WD_BOUNDARY_CONFIG'])
ports = {'fr': 18782, 'en': 18781}

# MW 1.43 CacheTime::expired rejects cache_time <= CacheEpoch; native
# SetupDynamicConfig raises the epoch to the LocalSettings.php mtime.
# The RevDel fixture appends settings after starting the HTTP servers.
# Cross that exact second boundary before the first measured render.
# Do not change the epoch, bypass invalidation, retry a failed HIT or
# change any of the original warm-render assertions.
settings_second = max((root / lang / 'LocalSettings.php').stat().st_mtime_ns // 1_000_000_000
	for lang in ('fr', 'en'))
clock_deadline = time.monotonic() + 5
while time.time_ns() // 1_000_000_000 <= settings_second:
	assert time.monotonic() < clock_deadline, 'Fixture clock did not cross the native CacheEpoch'
	time.sleep(0.05)
print('WD_INTERLANGUAGE_NATIVE_EPOCH_BOUNDARY=PASS', flush=True)

class Head(HTMLParser):
	def __init__(self, html):
		super().__init__()
		self.html = html
		self.offsets = [0]
		for line in html.split('\n')[:-1]:
			self.offsets.append(self.offsets[-1] + len(line) + 1)
		self.in_head = False
		self.alternates = []
		self.alternate_urls = []
		self.central_anchors = []
		self.disk_anchors = []
		self.content_hashes = []
		self.content_blocks = []
		self.div_depth = 0
		self.start = None
	def source_offset(self):
		line, col = self.getpos()
		return self.offsets[line - 1] + col
	def handle_starttag(self, tag, attrs):
		a = dict(attrs)
		if tag == 'head':
			self.in_head = True
		elif self.in_head and tag == 'link' and a.get('rel') == 'alternate' and 'hreflang' in a:
			assert a.get('hreflang') and a.get('href'), a
			self.alternates.append(a['hreflang'])
			self.alternate_urls.append((a['hreflang'], a['href']))
		if tag == 'a' and a.get('href'):
			url = urllib.parse.urlparse(a['href'])
			params = urllib.parse.parse_qs(url.query)
			if url.netloc == '127.0.0.1:18782' and params.get('title', [''])[0].replace('_', ' ') == 'WD cache boundary central':
				self.central_anchors.append(params.get('action', ['view'])[0])
			target = params.get('title', [''])[0].replace('_', ' ')
			if url.netloc == '127.0.0.1:18782' and target.startswith('WD cache boundary disk '):
				self.disk_anchors.append((target, params.get('action', ['view'])[0]))
		if tag == 'div':
			if self.div_depth:
				self.div_depth += 1
			elif 'mw-parser-output' in (a.get('class') or '').split():
				self.div_depth = 1
				self.start = self.source_offset()
	def handle_endtag(self, tag):
		if tag == 'head':
			self.in_head = False
		if tag == 'div' and self.div_depth:
			self.div_depth -= 1
			if not self.div_depth:
				end = self.html.index('>', self.source_offset()) + 1
				block = self.html[self.start:end]
				self.content_blocks.append(block)
				self.content_hashes.append(hashlib.sha256(block.encode()).hexdigest())
				self.start = None

# HTMLParser owns an integer named offset. Exercise source offsets,
# nesting and UTF-8 before making any HTTP assertions.
sample_body = '<div class="mw-parser-output">é\n<div>nested</div></div>'
sample = ('<html>\n<head><link rel="alternate" type="application/rss+xml" href="/feed">'
	'<link rel="alternate" hreflang="fr" href="http://127.0.0.1:18782/index.php?title=WD_cache_boundary_central">'
	'<link rel="alternate" hreflang="en" href="/index.php?title=Example"></head><body>\n'
	'<a href="//127.0.0.1:18782/index.php?title=WD_cache_boundary_central">French</a>'
	'<a href="//127.0.0.1:18782/index.php?title=WD_cache_boundary_central&amp;action=formedit">Edit</a>'
	'<a href>Empty</a><div class>Other</div>' + sample_body + '</body></html>')
sample_parser = Head(sample)
sample_parser.feed(sample)
sample_parser.close()
assert sample_parser.content_hashes == [hashlib.sha256(sample_body.encode()).hexdigest()]
assert sample_parser.div_depth == 0
assert sorted(sample_parser.alternate_urls) == [
	('en', '/index.php?title=Example'),
	('fr', 'http://127.0.0.1:18782/index.php?title=WD_cache_boundary_central'),
]
assert sorted(sample_parser.central_anchors) == ['formedit', 'view']
print('WD_INTERLANGUAGE_HTML_OBSERVER=PASS', flush=True)

def without_native_debug(block, suffix):
	# Remove only the exact terminal sequence produced by MW's native
	# diagnostic stage on this actual ParserOutput. No generic comment
	# stripping or normalization of user-visible markup is allowed.
	assert suffix and re.fullmatch(r'(?:[\t\r\n ]*<!--(?:(?!-->)[\s\S])*-->)+[\t\r\n ]*', suffix), repr(suffix)
	end = suffix + '</div>'
	assert block.endswith(end), (repr(block[-4096:]), repr(suffix))
	return block[:-len(end)] + '</div>'

# Independent regression controls for two fresh renders of the same
# content, including timestamp/CPU variation and negative controls.
test_body = '<div class="mw-parser-output">é\n<div>nested</div><!-- authored comment -->'
test_a = '\n<!-- \nNewPP limit report\nCached time: 20261215001655\nCPU time usage: 0.003 seconds\n-->\n\n<!-- Saved in parser cache with key x and timestamp 20261215001655 and revision id 2. Rendering was triggered because: page-view\n -->\n'
test_b = test_a.replace('20261215001655', '20261215001705').replace('0.003', '0.004')
test_left, test_right = test_body + test_a + '</div>', test_body + test_b + '</div>'
assert hashlib.sha256(test_left.encode()).digest() != hashlib.sha256(test_right.encode()).digest()
assert without_native_debug(test_left, test_a) == without_native_debug(test_right, test_b) == test_body + '</div>'
assert without_native_debug(test_right.replace('nested', 'changed'), test_b) != without_native_debug(test_left, test_a)
assert without_native_debug(test_right.replace('authored comment', 'changed comment'), test_b) != without_native_debug(test_left, test_a)
for block, suffix in [(test_left, test_b), (test_left, ''), (test_left, '<p>not debug</p>'), (test_left+'x', test_a), (test_body+test_a+'<b>extra</b></div>', test_a)]:
	try:
		without_native_debug(block, suffix)
	except AssertionError:
		pass
	else:
		raise AssertionError('unexpected acceptance')
print('WD_INTERLANGUAGE_NATIVE_DEBUG_OBSERVER=PASS', flush=True)

# Same exact request identity for publication and the actual HTTP replay.
def boundary_request(lang, name, skin, native_graph=False):
	params = {'title': name.replace('_', ' ')}
	headers = {}
	if native_graph:
		assert lang in ('fr', 'en') and skin in ('vector', 'minerva')
		headers = {'Accept-Language': lang, 'User-Agent': (
			'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36'
			if skin == 'minerva' else
			'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36'
		)}
	else:
		params['useskin'] = skin
	url = f'http://127.0.0.1:{ports[lang]}/index.php?' + urllib.parse.urlencode(params)
	return urllib.request.Request(url, headers=headers)

boundary_traces = ('boundary-output.json', 'boundary-parser.log', 'boundary-parses.log',
	'boundary-disk-input.log', 'boundary-final-output.json')
def boundary_http(lang, name, skin, native_graph=False, extra_headers=None):
	directory = root / lang
	for file in boundary_traces:
		(directory / file).unlink(missing_ok=True)
	request = boundary_request(lang, name, skin, native_graph)
	for name, value in (extra_headers or {}).items():
		request.add_header(name, value)
	with urllib.request.urlopen(request, timeout=30) as response:
		body = response.read()
		graph_http = {'cache_control': response.headers.get_all('Cache-Control'),
			'diagnostic': response.headers.get('X-Wikidebates-Graph-HTML-Cache'),
			'body_sha256': hashlib.sha256(body).hexdigest(),
			'status': response.status}
	return body, graph_http

def observe(lang, name, skin, native_graph=False):
	directory = root / lang
	body, graph_http = boundary_http(lang, name, skin, native_graph)
	html = body.decode()
	assert 'mw-parser-output' in html and 'errorbox' not in html, (lang, name, skin)
	facts = json.loads((directory / 'boundary-output.json').read_text())
	if native_graph:
		facts['graph_http'] = graph_http
		assert graph_http['cache_control'] == ['private, no-store, max-age=0'], graph_http
	assert facts['title'] == name and facts['skin'] == skin, facts
	assert facts['outputs'], facts
	head = Head(html)
	head.feed(html)
	head.close()
	assert head.content_hashes and not head.div_depth, (lang, name, skin)
	log = directory / 'boundary-parser.log'
	parses = directory / 'boundary-parses.log'
	facts['native_hit_logged'] = log.exists() and 'ParserOutput cache found' in log.read_text()
	records = [json.loads(line) for line in parses.read_text().splitlines()] if parses.exists() else []
	input_log = directory / 'boundary-disk-input.log'
	facts['disk_inputs'] = [json.loads(line) for line in input_log.read_text().splitlines()] if input_log.exists() else []
	facts['subject_parse_reasons'] = sorted({
		str(row['reason']) for row in records if row['title'] == name
	})
	facts['subject_page_view_parsed'] = any(
		row['title'] == name and row['reason'] == 'page-view'
		and any(p['revision'] == row['revision'] for p in facts['outputs'])
		for row in records
	)
	facts['hreflang'] = sorted(x for x in head.alternates if x)
	facts['alternate_urls'] = sorted(head.alternate_urls)
	facts['central_anchors'] = sorted(head.central_anchors)
	facts['disk_anchors'] = sorted(head.disk_anchors)
	facts['content_hashes'] = head.content_hashes
	facts['content_blocks'] = head.content_blocks
	final_path = directory / 'boundary-final-output.json'
	if final_path.is_file():
		facts['final_output'] = json.loads(final_path.read_text())
		assert facts['final_output']['body_sha256'] == hashlib.sha256(html.encode()).hexdigest(), facts['final_output']
	return facts

def sql(wiki, query):
	return subprocess.check_output([
		'mysql', '--protocol=TCP', '--host=127.0.0.1', '--user=root',
		'--batch', '--skip-column-names', 'ill_ci_' + wiki, '-e', query
	], text=True).strip()

def mapping_rows():
	return sql('fr', 'SELECT ill_from,HEX(ill_lang),HEX(ill_title) FROM interlanguage_links ORDER BY ill_from,ill_lang')

def inspect(name):
	before = mapping_rows()
	result = subprocess.run([
		'php', 'maintenance/run.php', 'eval'
	], input="require getenv('WD_INSPECTION_FILE');\n", text=True,
		env=dict(os.environ, MW_CONFIG_FILE=str(root / 'en' / 'LocalSettings.php'),
			WD_INSPECTION_FILE=str(root / 'en' / 'inspect-fixture.php'),
			WD_INSPECTION_SUBJECT=name), capture_output=True, check=True, timeout=30)
	lines = [line.removeprefix('WD_INSPECTION_RESULT ') for line in result.stdout.splitlines()
		if line.startswith('WD_INSPECTION_RESULT ')]
	assert len(lines) == 1, (name, result.stdout, result.stderr)
	facts = json.loads(lines[0])
	assert before == mapping_rows(), 'Read-only inspection changed supplemental mappings'
	observation = facts.pop('observation')
	print('WD_INTERLANGUAGE_INSPECTION ' + json.dumps({
		'subject': name, 'state': observation['state'], 'mapping_rows_unchanged': True,
		**facts,
	}, separators=(',', ':')), flush=True)
	return observation

def structured_links(observation):
	return [row['lang'] + ':' + row['*'] for row in observation.get('links', [])]

# A lookup alone must not create the missing supplemental row, even when
# the same-title producer would register it on a subsequent normal parse.
unregistered = inspect('unregistered')
assert unregistered == {'state': 'same-title-unregistered'}, unregistered

# The origin is a producer observation, not an admission witness.
# Validate the actual shape exposed after native serialization, never
# reconstruct it from current mappings or classify a missing key as absence.
def origin_state(facts, allowed, magic=False):
	row, = facts['outputs']
	origin = row['origin']
	assert isinstance(origin, list) and len(origin) == len(set(origin)), facts
	assert ('magic' in origin) == magic, facts
	automatic = [re.fullmatch(r'automatic:([a-z-]+):([0-9a-f]{64})', token)
		for token in origin if token != 'magic']
	assert len(automatic) == 1 and automatic[0] and automatic[0][1] in allowed, facts
	return origin

def assert_origin_retained(first, warm):
	a, = first['outputs']
	b, = warm['outputs']
	assert a['origin'] == b['origin'], (first, warm)
	assert a['ui_binding'] == b['ui_binding'] and a['ui_binding_state'] == b['ui_binding_state'], (first, warm)
	assert a['render_id'] and a['render_id'] == b['render_id'] and a['revision'] == b['revision'], (first, warm)
	assert warm['native_hit_logged'] and not warm['subject_page_view_parsed'], warm

def assert_binding(facts, allowed):
	row, = facts['outputs']
	assert row['ui_binding_state'] in allowed, facts
	if row['ui_binding_state'] is not None:
		assert isinstance(row['ui_binding'], list) and len(row['ui_binding']) == 1, facts
		assert re.fullmatch(r'[0-9a-f]{64}', row['ui_binding'][0]), facts
		assert row['ui_binding_controls'] == {
			'legacy-origin-only': True, 'changed-ui-property': True,
			'changed-edit-property': True, 'mixed-magic': True,
			'native-language-link': True, 'wrong-subject': True,
		}, facts
	else:
		assert not row['ui_binding_controls'], facts

cases = [
	('en', 'dependent', 'automatic'),
	('en', 'fallback', 'automatic'),
	('en', 'magic', 'magic'),
	('en', 'unlinked', 'none'),
	('fr', 'central', 'native'),
	('fr', 'fallback', 'supplemental'),
]
for lang, subject, kind in cases:
	for skin in ('vector', 'minerva'):
		name = 'WD_cache_boundary_' + subject
		first = observe(lang, name, skin)
		warm = observe(lang, name, skin)
		if lang == 'en':
			allowed = {'dependent': {'native'}, 'fallback': {'same-title', 'supplemental'},
				'magic': {'no-match'}, 'unlinked': {'no-match'}}[subject]
			origin_state(first, allowed, kind == 'magic')
			origin_state(warm, allowed, kind == 'magic')
		else:
			assert all(row['origin'] is None for facts in (first, warm) for row in facts['outputs']), (first, warm)
		assert_origin_retained(first, warm)
		expected_binding = allowed if lang == 'en' and kind != 'magic' else {None}
		assert_binding(first, expected_binding)
		assert_binding(warm, expected_binding)
		print('WD_INTERLANGUAGE_UI_BINDING_CACHE ' + json.dumps({
			'wiki': lang, 'subject': subject, 'skin': skin,
			'coherent_original': warm['outputs'][0]['ui_binding_state'],
			'negative_controls': len(warm['outputs'][0]['ui_binding_controls']),
			'native_hit': True, 'admission_authorized': False,
		}, separators=(',', ':')), flush=True)
		print('WD_INTERLANGUAGE_ORIGIN_CACHE ' + json.dumps({
			'wiki': lang, 'subject': subject, 'skin': skin,
			'origin_persisted': True, 'same_render': True,
			'marker_present': warm['outputs'][0]['origin'] is not None,
			'magic': kind == 'magic',
		}, separators=(',', ':')), flush=True)
		# Distinguish a real native hit from a second successful parse.
		for label, facts in (('first', first), ('warm', warm)):
			rows = facts['outputs']
			main = [row for row in rows if type(row['revision']) is int and row['revision'] > 0]
			assert main, (lang, subject, skin, label, facts)
			if kind in ('automatic', 'magic'):
				assert any(row['module'] and not row['capture'] for row in main), facts
			if kind == 'none':
				assert any(row['capture'] and row['output_boundary'] for row in main), facts
			if kind == 'supplemental':
				assert any(not row['output_boundary'] for row in main), facts
			print('WD_INTERLANGUAGE_BOUNDARY ' + json.dumps({
				'wiki': lang, 'case': kind, 'skin': skin, 'phase': label,
				'outputs': len(rows), 'native_hit_logged': facts['native_hit_logged'],
				'subject_parse_reasons': facts['subject_parse_reasons'],
				'subject_page_view_parsed': facts['subject_page_view_parsed'],
				'module': any(row['module'] for row in main),
				'capture_refused': any(not row['capture'] for row in main),
				'boundary_refused': any(not row['output_boundary'] for row in main),
				'hreflang': facts['hreflang'],
			}, separators=(',', ':')), flush=True)
		# Native link UI and SEO are independently observed, not inferred
		# from the module flag. A cache miss is never reported as a native hit.
		assert any(warm['final_links']) if kind in ('automatic', 'native', 'supplemental') else True, warm
		if lang == 'en' and skin == 'vector':
			current = inspect(subject)
			if kind == 'automatic':
				assert current['state'] in ('native', 'supplemental', 'same-title'), current
				assert structured_links(current) == warm['final_links'], (current, warm)
			else:
				assert current == {'state': 'no-match'}, current
# One real ParserOutput may contain both magic and automatic mapping
# observations. The latter must not overwrite the former.
for skin in ('vector', 'minerva'):
	first = observe('en', 'WD_cache_boundary_mixed', skin)
	warm = observe('en', 'WD_cache_boundary_mixed', skin)
	origin_state(first, {'native'}, True)
	origin_state(warm, {'native'}, True)
	assert_origin_retained(first, warm)
	assert_binding(first, {None})
	assert_binding(warm, {None})
	assert all(row['module'] and not row['capture'] for row in warm['outputs']), warm
	print('WD_INTERLANGUAGE_ORIGIN_MIXED ' + json.dumps({
		'skin': skin, 'automatic_and_magic_retained': True,
		'native_render_reused': True, 'existing_veto_preserved': True,
	}, separators=(',', ':')), flush=True)
# Automatic and native language links can coexist in a real output.
# The binding may still exist, but this mixed boundary must refuse.
for skin in ('vector', 'minerva'):
	first = observe('en', 'WD_cache_boundary_native_mixed', skin)
	warm = observe('en', 'WD_cache_boundary_native_mixed', skin)
	origin_state(first, {'native'})
	origin_state(warm, {'native'})
	assert_origin_retained(first, warm)
	assert_binding(first, {None})
	assert_binding(warm, {None})
	assert warm['outputs'][0]['ui_binding'] and warm['outputs'][0]['links'], warm
	assert any(link.startswith('de:') for link in warm['outputs'][0]['links']), warm
	print('WD_INTERLANGUAGE_UI_BINDING_NATIVE_MIXED ' + json.dumps({
		'skin': skin, 'refused': True, 'native_hit': True,
	}, separators=(',', ':')), flush=True)
# Change only the central mapping through a real native edit. The
# existing fixture keeps JobRunRate=0 and does not drain remote purge jobs.
# Observe rather than presume what the dependent ParserCache/HTML retains.
subject = 'WD_cache_boundary_dependent'
identity_query = "SELECT CONCAT(page_latest, ':', page_touched) FROM page WHERE page_namespace=0 AND page_title='" + subject + "'"
before_identity = sql('en', identity_query)
assert before_identity
before = observe('en', subject, 'vector')
new_subject = 'WD_cache_boundary_replacement'
new_before = observe('en', new_subject, 'vector')
assert any(row['module'] and not row['capture'] for row in before['outputs']), before
assert all(not row['module'] and row['capture'] for row in new_before['outputs']), new_before
assert not new_before['final_links'], new_before
subprocess.run([
	'php', 'maintenance/run.php', 'edit', '--user', 'Admin',
	'--summary', 'Disposable central mapping mutation', 'WD cache boundary central'
], input='French source remapped [[en:WD cache boundary replacement]]\n', text=True,
	env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True)
mapping = sql('fr', "SELECT REPLACE(ll_title,'_',' ') FROM langlinks JOIN page ON page_id=ll_from WHERE page_title='WD_cache_boundary_central' AND ll_lang='en'")
assert mapping == 'WD cache boundary replacement', mapping
after = observe('en', subject, 'vector')
new_after = observe('en', new_subject, 'vector')
old_current = inspect('dependent')
new_current = inspect('replacement')
assert old_current == {'state': 'no-match'}, old_current
assert new_current['state'] == 'native' and any(link.startswith('fr:') for link in structured_links(new_current)), new_current
print('WD_INTERLANGUAGE_INSPECTION_REMAP=PASS', flush=True)
def same_render(left, right):
	# A matching body hash or one generic HIT log is insufficient.
	a, = left['outputs']
	b, = right['outputs']
	return bool(a['render_id']) and a['render_id'] == b['render_id'] and a == b

same_source = same_render(before, after)
same_new_source = same_render(new_before, new_after)
assert same_source and same_new_source, (before, after, new_before, new_after)
origin_state(before, {'native'})
origin_state(after, {'native'})
origin_state(new_before, {'no-match'})
origin_state(new_after, {'no-match'})
for facts, expected in ((before, 'native'), (after, 'native'),
	(new_before, 'no-match'), (new_after, 'no-match')):
	assert_binding(facts, {expected})
unchanged_identity = before_identity == sql('en', identity_query)
assert unchanged_identity, 'Dependent subject changed before any local refresh'
print('WD_INTERLANGUAGE_REMAP_BEFORE_PURGE ' + json.dumps({
	'central_mapping_changed': True,
	'dependent_identity_unchanged': unchanged_identity,
	'old_target_same_render': same_source,
	'old_target_has_link': any(link.startswith('fr:') for link in after['final_links']),
	'old_target_has_hreflang': 'fr' in after['hreflang'],
	'new_target_same_render': same_new_source,
	'new_target_has_link': any(link.startswith('fr:') for link in new_after['final_links']),
	'new_target_has_hreflang': 'fr' in new_after['hreflang'],
	'new_target_capture_admitted': all(row['capture'] and row['output_boundary'] for row in new_after['outputs']),
	'old_target_parse_reasons': after['subject_parse_reasons'],
	'new_target_parse_reasons': new_after['subject_parse_reasons'],
}, separators=(',', ':')), flush=True)

# Can we compose current automatic links into the same cached page body
# before the skins and WikiSEO run? Test only on known synthetic subjects.
skins = ('vector', 'minerva')
subjects = (subject, new_subject)
baseline = {(name, skin): observe('en', name, skin) for name in subjects for skin in skins}
magic_name = 'WD_cache_boundary_magic'
magic_baseline = {skin: observe('en', magic_name, skin) for skin in skins}
mapping_before_compose = mapping_rows()
identities_before_compose = {name: sql('en', "SELECT CONCAT(page_latest, ':', page_touched) FROM page WHERE page_namespace=0 AND page_title='" + name + "'") for name in subjects}
flag = root / 'en' / 'boundary-compose'
composed = {}
flag.touch()
try:
	for name in subjects:
		for skin in skins:
			old = baseline[name, skin]
			current = observe('en', name, skin)
			composed[name, skin] = current
			assert same_render(old, current), (old, current)
			assert old['content_hashes'] == current['content_hashes'], (old, current)
			assert old['content_blocks'] == current['content_blocks'], (old, current)
			assert current['composition']['body_unchanged'], current
			assert not current['subject_page_view_parsed'], current
			if name == subject:
				assert current['composition']['state'] == 'no-match', current
				assert current['final_links'] == [] and 'fr' not in current['hreflang'], current
			else:
				assert current['composition']['state'] == 'native', current
				assert current['final_links'] == structured_links(new_current), current
				assert 'fr' in current['hreflang'], current
			print('WD_INTERLANGUAGE_ORIGINAL_COMPOSITION ' + json.dumps({
				'subject': 'old' if name == subject else 'new', 'skin': skin,
				'exact_original_body_retained': True, 'same_parser_render': True,
				'no_subject_page_view_parse': True, 'current_language_links': current['final_links'],
				'current_hreflang': current['hreflang'],
			}, separators=(',', ':')), flush=True)
	for skin in skins:
		magic = observe('en', magic_name, skin)
		assert magic['composition'] == {'state': 'outside-experiment'}, magic
		assert same_render(magic_baseline[skin], magic), magic
		assert any(not row['capture'] for row in magic['outputs']), magic
finally:
	flag.unlink()
assert mapping_rows() == mapping_before_compose
assert all(identity == sql('en', "SELECT CONCAT(page_latest, ':', page_touched) FROM page WHERE page_namespace=0 AND page_title='" + name + "'") for name, identity in identities_before_compose.items())

# Only the two synthetic subjects in this disposable local wiki. Do not
# consume any cross-wiki purge jobs: this is a separate native control.
request = urllib.request.Request(
	'http://127.0.0.1:18781/api.php',
	data=urllib.parse.urlencode({
		'action': 'purge', 'format': 'json',
		'titles': '|'.join(s.replace('_', ' ') for s in (subject, new_subject)),
	}).encode(),
)
with urllib.request.urlopen(request, timeout=30) as response:
	result = json.load(response)
assert len(result.get('purge', [])) == 2 and all('purged' in row for row in result['purge']), result
old_refreshed = observe('en', subject, 'vector')
new_refreshed = observe('en', new_subject, 'vector')
assert all(not row['module'] and row['capture'] and row['output_boundary'] for row in old_refreshed['outputs']), old_refreshed
assert not any(link.startswith('fr:') for link in old_refreshed['final_links']), old_refreshed
assert any(row['module'] and not row['capture'] and not row['output_boundary'] for row in new_refreshed['outputs']), new_refreshed
assert any(link.startswith('fr:') for link in new_refreshed['final_links']), new_refreshed
assert not same_render(new_before, new_refreshed), new_refreshed
# Only a genuine new parse records the new producer observation.
assert origin_state(old_refreshed, {'no-match'}) != origin_state(before, {'native'})
assert origin_state(new_refreshed, {'native'}) != origin_state(new_before, {'no-match'})
assert_binding(old_refreshed, {'no-match'})
assert_binding(new_refreshed, {'native'})
assert old_refreshed['outputs'][0]['ui_binding'] != before['outputs'][0]['ui_binding']
assert new_refreshed['outputs'][0]['ui_binding'] != new_before['outputs'][0]['ui_binding']
print('WD_INTERLANGUAGE_UI_BINDING_NATIVE=PASS', flush=True)
print('WD_INTERLANGUAGE_ORIGIN_NATIVE_CACHE=PASS', flush=True)
assert structured_links(new_current) == new_refreshed['final_links'], (new_current, new_refreshed)
assert structured_links(old_current) == old_refreshed['final_links'], (old_current, old_refreshed)
# Compare actual skin anchors and actual SEO URLs to a normally refreshed
# request, not just to the in-memory link list. A skin without legacy
# server-rendered anchors is explicitly reported, not called a UI success.
for name in subjects:
	for skin in skins:
		current = composed[name, skin]
		fresh = observe('en', name, skin)
		assert current['final_links'] == fresh['final_links'], (current, fresh)
		assert current['alternate_urls'] == fresh['alternate_urls'], (current, fresh)
		assert current['central_anchors'] == fresh['central_anchors'], (current, fresh)
		# Across an intentionally new parse, timestamps/CPU/cache comments
		# can differ. The exact original-body assertion above remains intact.
		assert [row['body_sha256'] for row in current['outputs']] == [row['body_sha256'] for row in fresh['outputs']], (current, fresh)
		assert len(current['content_blocks']) == len(fresh['content_blocks']) == 1, (current, fresh)
		assert len(current['debug_suffixes']) == len(fresh['debug_suffixes']) == 1, (current, fresh)
		old_body = without_native_debug(current['content_blocks'][0], current['debug_suffixes'][0])
		fresh_body = without_native_debug(fresh['content_blocks'][0], fresh['debug_suffixes'][0])
		assert old_body == fresh_body, (old_body, fresh_body)
		fresh_bytes_equal = current['content_blocks'] == fresh['content_blocks']
		print('WD_INTERLANGUAGE_COMPOSITION ' + json.dumps({
			'subject': 'old' if name == subject else 'new', 'skin': skin,
			'original_render_reused': True, 'body_bytes_equal': True,
			'fresh_raw_parser_body_equal': True,
			'fresh_full_body_bytes_equal': fresh_bytes_equal,
			'fresh_body_equal_excluding_exact_native_debug': True,
			'no_subject_page_view_parse': True, 'mapping_rows_unchanged': True,
			'language_links_match_refresh': True, 'seo_urls_match_refresh': True,
			'central_anchors_match_refresh': True,
			'central_view_anchors': current['central_anchors'].count('view'),
			'central_formedit_anchors': current['central_anchors'].count('formedit'),
			'resolve_us': current['composition']['resolve_us'],
		}, separators=(',', ':')), flush=True)
print('WD_INTERLANGUAGE_COMPOSITION=PASS', flush=True)
print('WD_INTERLANGUAGE_REMAP ' + json.dumps({
	'central_mapping_changed': True,
	'dependent_identity_unchanged': before_identity == sql('en', identity_query),
	'dependent_output_facts_unchanged': same_source,
	'dependent_page_view_parsed': after['subject_page_view_parsed'],
	'dependent_native_hit_logged': after['native_hit_logged'],
	'old_link_still_present': any(link.startswith('fr:') for link in after['final_links']),
	'old_hreflang_still_present': 'fr' in after['hreflang'],
	'new_target_old_render_retained': same_new_source,
	'new_target_pre_purge_link_present': any(link.startswith('fr:') for link in new_after['final_links']),
	'local_native_refresh_old_link_removed': True,
	'local_native_refresh_new_link_present': True,
	'new_target_veto_preserved': True,
}, separators=(',', ':')), flush=True)
# Compare the same live mapping with independently observed native access
# in the receiving wiki. Denying FR read access must not be inferred from
# the EN SQL mapping; this is precisely the missing security boundary.
def visibility(lang):
	result = subprocess.run(
		['php', 'maintenance/run.php', 'eval'],
		input="require getenv('WD_CI_VISIBILITY_FILE');\n", text=True,
		env=dict(os.environ, MW_CONFIG_FILE=str(root / lang / 'LocalSettings.php'),
			WD_CI_VISIBILITY_FILE=str(root / 'visibility-fixture.php')),
		capture_output=True, check=True, timeout=30)
	lines = [line.removeprefix('WD_LOCAL_VISIBILITY_RESULT ') for line in result.stdout.splitlines()
		if line.startswith('WD_LOCAL_VISIBILITY_RESULT ')]
	assert len(lines) == 1, (lang, result.stdout, result.stderr)
	facts = json.loads(lines[0])
	assert facts['wiki'] == 'ill_ci_' + lang, facts
	return facts

mapping_before_visibility = inspect('replacement')
assert mapping_before_visibility['state'] == 'native', mapping_before_visibility
central_public = visibility('fr')
dependent_public = visibility('en')
assert central_public['state'] == dependent_public['state'] == 'observed-public', (central_public, dependent_public)
assert central_public['pageid'] == mapping_before_visibility['central']['pageid'], central_public
# Keep FR's restriction active across independent CLI and HTTP requests.
# Do not request EN composition while FR is private: it has no admission
# gate yet. Observe only its internal read-only SQL resolver.
deny_flag = root / 'fr' / 'boundary-read-denied'
deny_flag.touch()
try:
	central_denied = visibility('fr')
	assert central_denied['state'] == 'refused' and not central_denied['permission'], central_denied
	assert central_denied['stable_local_identity'], central_denied
	assert {k: v for k, v in central_denied.items() if k not in ('state', 'permission')} == {
		k: v for k, v in central_public.items() if k not in ('state', 'permission')}, (central_public, central_denied)
	assert inspect('replacement') == mapping_before_visibility, 'SQL mapping changed during read-policy experiment'
	assert visibility('en') == dependent_public, 'Dependent local observation changed'
	assert visibility('fr') == central_denied, 'FR denial not stable during EN observation'
finally:
	deny_flag.unlink()
assert visibility('fr') == central_public, 'Public control not restored'
print('WD_INTERLANGUAGE_VISIBILITY_BOUNDARY ' + json.dumps({
	'central_public_observed': True, 'dependent_public_observed': True,
	'central_permission_denied_in_own_runtime': True,
	'central_primary_identity_unchanged': True,
	'dependent_sql_mapping_unchanged': True,
	'public_control_restored': True,
	'local_observation_only': True,
	'cross_wiki_admission_authorized': False,
}, separators=(',', ':')), flush=True)
print('WD_INTERLANGUAGE_VISIBILITY_BOUNDARY=PASS', flush=True)
# A current-page visibility observation cannot authorize a historical
# source revision. Make the previously observed source historical while
# preserving the mapping, then hide its text using native RevDel.
source_revision = central_public['revision']
subprocess.run([
	'php', 'maintenance/run.php', 'edit', '--user', 'Admin',
	'--summary', 'Disposable new source revision', 'WD cache boundary central'
], input='French source new revision [[en:WD cache boundary replacement]]\n', text=True,
	env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True)
live_public = visibility('fr')
assert live_public['state'] == 'observed-public' and live_public['revision'] != source_revision, live_public
assert live_public['pageid'] == central_public['pageid']
assert inspect('replacement') == mapping_before_visibility
historical_query = (
	'SELECT rev_deleted FROM revision WHERE rev_id=' + str(source_revision) +
	' AND rev_page=' + str(live_public['pageid'])
)
assert sql('fr', historical_query) == '0'

def revdel(action):
	result = subprocess.run(
		['php', 'maintenance/run.php', 'eval'],
		input="require getenv('WD_CI_REVDEL_FILE');\n", text=True,
		env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php'),
			WD_CI_REVDEL_FILE=str(root / 'fr' / 'revdel-fixture.php'),
			WD_CI_REVDEL_ACTION=action, WD_CI_REVDEL_ID=str(source_revision)),
		capture_output=True, timeout=30)
	assert result.returncode == 0 and 'WD_NATIVE_REVDEL=PASS' in result.stdout, (action, result.stdout, result.stderr)

revdel('hide')
try:
	assert sql('fr', historical_query) == '1', 'Native RevDel did not hide historical text'
	assert visibility('fr') == live_public, 'Latest public revision unexpectedly changed'
	assert inspect('replacement') == mapping_before_visibility, 'Mapping changed on historical RevDel'
finally:
	revdel('show')
assert sql('fr', historical_query) == '0'
assert visibility('fr') == live_public
assert inspect('replacement') == mapping_before_visibility
print('WD_INTERLANGUAGE_HISTORICAL_REVOCATION ' + json.dumps({
	'native_revdel': True, 'historical_source_hidden_then_restored': True,
	'latest_public_observation_unchanged': True, 'mapping_unchanged': True,
	'original_producer_revision_witness_available': False,
	'cross_wiki_admission_authorized': False,
}, separators=(',', ':')), flush=True)
print('WD_INTERLANGUAGE_HISTORICAL_REVOCATION=PASS', flush=True)

# The fresh resolver must track the actual source page identity and title,
# not a historical title. Do not drain remote purge jobs.
new_title = 'WD cache boundary moved'
subprocess.run([
	'php', 'maintenance/run.php', 'moveBatch', '--u', 'Admin', '--noredirects'
], input='WD cache boundary central|' + new_title + '\n', text=True,
	env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True)
moved = inspect('replacement')
assert moved['state'] == 'native' and moved['central']['pageid'] == live_public['pageid'], moved
assert moved['central']['title'] == 'WD_cache_boundary_moved', moved
assert moved['centralTitle'].replace(' ', '_') == 'WD_cache_boundary_moved', moved
assert visibility('fr')['state'] == 'refused', 'Old source title still admitted'
subprocess.run([
	'php', 'maintenance/run.php', 'deleteBatch', '--u', 'Admin'
], input=new_title + '\n', text=True,
	env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True)
assert sql('fr', 'SELECT COUNT(*) FROM page WHERE page_id=' + str(live_public['pageid'])) == '0'
assert inspect('replacement') == {'state': 'no-match'}
assert visibility('en') == dependent_public
print('WD_INTERLANGUAGE_SOURCE_LIFECYCLE=PASS', flush=True)

# Separate test: native metadata + exact already-transformed body on disk.
# No production cache reader, old file migration, or V3 admission.
def edit_disk(lang, name, text):
	subprocess.run([
		'php', 'maintenance/run.php', 'edit', '--user', 'Admin',
		'--summary', 'Disposable disk composition fixture', name.replace('_', ' ')
	], input=text+'\n', text=True,
		env=dict(os.environ, MW_CONFIG_FILE=str(root / lang / 'LocalSettings.php')), check=True)

disk_subjects = ('WD_cache_boundary_disk_old', 'WD_cache_boundary_disk_new')
disk_central = 'WD_cache_boundary_disk_central'
edit_disk('fr', disk_central, 'French disk source [[en:WD cache boundary disk old]]')
for name in disk_subjects:
	edit_disk('en', name, 'Original public fixture content for ' + name)
key = root / 'en' / 'disk-fixture-key'
with key.open('x') as out:
	os.chmod(key, 0o600)
	out.write(secrets.token_hex(32))
disk_files = {}
original = {}
for name in disk_subjects:
	for skin in skins:
		# edit.php may have already populated the native ParserCache
		# (render reason edit-page). Do not require a cold HTTP parse here.
		# The mandatory positive control below is the genuinely cold HTTP
		# render AFTER the captured entry's natural expiry and disk tests.
		observe('en', name, skin)
		warm = observe('en', name, skin)
		assert warm['native_hit_logged'] and not warm['subject_page_view_parsed'], warm
		capture_flag = root / 'en' / 'boundary-disk-capture'
		capture_flag.touch()
		try:
			saved = observe('en', name, skin)
		finally:
			capture_flag.unlink()
		assert same_render(warm, saved) and saved['native_hit_logged'], (warm, saved)
		assert saved['content_blocks'] == warm['content_blocks'], (warm, saved)
		info = saved['disk_capture']
		assert info and saved['disk_replay'] is None, saved
		assert_binding(saved, {'native'} if name == disk_subjects[0] else {'no-match'})
		path = root / 'en' / f'disk-{name}-{skin}.json'
		digest = hashlib.sha256(path.read_bytes()).hexdigest()
		assert info['file_sha256'] == digest
		disk_files[name, skin] = (path, digest)
		original[name, skin] = saved
edit_disk('fr', disk_central, 'French disk remap [[en:WD cache boundary disk new]]')
# No purge: wait for the real, original native TTL to pass.
deadline = max(facts['disk_capture']['source_deadline'] for facts in original.values())
delay = max(0, deadline - time.time() + 2)
assert delay <= 32, delay
time.sleep(delay)
# Preserve exact original producer observations; the final OutputPage
# boundary intentionally changes and is never represented as historical.
def original_disk_row(facts):
	row, = facts['outputs']
	return {key: value for key, value in row.items() if key != 'output_boundary'}

replayed = {}
disk_flag = root / 'en' / 'boundary-disk-replay'
disk_flag.touch()
flag.touch()
try:
	for name in disk_subjects:
		for skin in skins:
			old = original[name, skin]
			current = observe('en', name, skin)
			assert original_disk_row(old) == original_disk_row(current), (old, current)
			assert old['content_blocks'] == current['content_blocks'], (old, current)
			assert old['content_hashes'] == current['content_hashes'], (old, current)
			projection = current['disk_projection']
			assert current['disk_projection_observed'] and projection, current
			assert projection['original_unchanged'] and projection['non_ui_metadata_unchanged'], current
			assert not projection['has_original_authority'], current
			assert projection['state'] == ('native' if name == disk_subjects[1] else 'no-match'), current
			assert projection['module'] == (name == disk_subjects[1]), current
			assert projection['module'] == ('ext.Interlanguage' in current['effective_modules']), current
			assert not current['subject_page_view_parsed'], current
			assert not any(row['contains_subject_body'] or row['reason'] == 'page-view'
				for row in current['disk_inputs']), current
			assert current['disk_capture'] is None and current['disk_replay'], current
			receipt = current['disk_replay']
			assert receipt['native_cache_miss'] and receipt['original_expired'], current
			assert receipt['replayed_at'] > receipt['source_deadline'], current
			assert receipt['file_sha256'] == old['disk_capture']['file_sha256'], current
			assert receipt['content_sha256'] == old['disk_capture']['content_sha256'], current
			assert current['composition']['body_unchanged'], current
			if name == disk_subjects[0]:
				assert current['final_links'] == [] and 'fr' not in current['hreflang'], current
			else:
				assert current['final_links'] == ['fr:' + disk_central] and 'fr' in current['hreflang'], current
			replayed[name, skin] = current
finally:
	flag.unlink()
	disk_flag.unlink()
# Refusal experiments happen before any fresh parse of the subjects.
# Keep the original file and its proof untouched; only feed test copies.
def expect_disk_refusal(name, skin, reason):
	directory = root / 'en'
	for file in ('boundary-output.json', 'boundary-parser.log', 'boundary-parses.log', 'boundary-disk-input.log'):
		(directory / file).unlink(missing_ok=True)
	url = f'http://127.0.0.1:{ports["en"]}/index.php?' + urllib.parse.urlencode({
		'title': name.replace('_', ' '), 'useskin': skin
	})
	try:
		with urllib.request.urlopen(url, timeout=30):
			raise AssertionError('Refused disk replay unexpectedly succeeded')
	except urllib.error.HTTPError as error:
		html = error.read().decode()
		assert error.code == 409, (reason, error.code, html[:2000])
		assert 'WD_DISK_REPLAY_REFUSED' in html, reason
		assert 'Original public fixture content for' not in html, reason
		assert 'WD_UNAUTHENTICATED_PAYLOAD_SENTINEL' not in html, reason
	facts = json.loads((directory / 'boundary-output.json').read_text())
	assert facts['title'] == name and facts['skin'] == skin, facts
	assert facts['disk_refusal'] == reason and facts['disk_replay'] is None, facts
	assert facts['disk_projection'] is None and facts['outputs'] == [], facts
	parses = directory / 'boundary-parses.log'
	after_records = [json.loads(line) for line in parses.read_text().splitlines()
		if json.loads(line)['title'] == name] if parses.exists() else []
	input_log = directory / 'boundary-disk-input.log'
	inputs = [json.loads(line) for line in input_log.read_text().splitlines()
		if json.loads(line)['title'] == name] if input_log.exists() else []
	# A reason of "unknown" is NOT by itself evidence of an auxiliary
	# parse. Require actual interface mode and an interface parsing
	# call frame, as well as absence of the synthetic revision text.
	# Every after-parse event must have an observed input with the
	# same title/reason/revision; unknown non-interface paths refuse.
	print('WD_INTERLANGUAGE_DISK_REFUSAL_PARSE ' + json.dumps({
		'reason': reason, 'skin': skin, 'after_records': after_records,
		'inputs': inputs,
	}, separators=(',', ':')), flush=True)
	for row in inputs:
		assert not row['contains_subject_body'] and row['reason'] != 'page-view', row
		frames = row['frames']
		# Message::parseText is the actual namespaced native route for
		# FORMAT_PARSE and FORMAT_BLOCK_PARSE, through MessageCache.
		# Do not match by a loose substring or by render reason alone.
		native_interface_path = (
			'MediaWiki\\Output\\OutputPage::parseAsInterface' in frames or
			'OutputPage::parseAsInterface' in frames or
			('MediaWiki\\Message\\Message::parseText' in frames and
				'MessageCache::parse' in frames)
		)
		assert row['interface'] and native_interface_path, row
	for row in after_records:
		assert any(all(entry[k] == row[k] for k in ('title', 'reason', 'revision'))
			for entry in inputs), (row, inputs)
	print('WD_INTERLANGUAGE_DISK_REFUSAL ' + json.dumps({
		'subject': name, 'skin': skin, 'reason': reason,
		'no_replay': True, 'no_subject_body_parse': True, 'no_original_body': True,
		'interface_parse_count': len(after_records),
	}, separators=(',', ':')), flush=True)

disk_flag.touch()
negative_flag = root / 'en' / 'boundary-disk-negative'
negative_flag.touch()
try:
	for skin in skins:
		name = disk_subjects[0]
		path, digest = disk_files[name, skin]
		wire = path.read_bytes()
		copy = path.with_suffix('.negative.json')
		envelope = json.loads(wire)
		data = json.loads(envelope['payload'])
		changed = dict(data, content='WD_UNAUTHENTICATED_PAYLOAD_SENTINEL')
		invalid_mac = dict(envelope, payload=json.dumps(changed, separators=(',', ':')))
		# A valid MAC is insufficient for the wrong subject/skin or
		# inconsistent source metadata. Simulate producer bugs with the
		# disposable key, never manufacture a production proof.
		bad_source = dict(data, raw_sha256='0'*64)
		payload = json.dumps(bad_source, separators=(',', ':'))
		bad_metadata = json.dumps({
			'payload': payload,
			'mac': hmac.new(key.read_bytes(), payload.encode(), hashlib.sha256).hexdigest(),
		}).encode()
		other_skin = next(s for s in skins if s != skin)
		controls = [
			(b'{', 'invalid-envelope'),
			(json.dumps(invalid_mac).encode(), 'authentication-failed'),
			(disk_files[disk_subjects[1], skin][0].read_bytes(), 'identity-content-or-deadline'),
			(disk_files[name, other_skin][0].read_bytes(), 'identity-content-or-deadline'),
			(bad_metadata, 'original-metadata-mismatch'),
		]
		for raw, reason in controls:
			with copy.open('xb') as out:
				os.chmod(copy, 0o600)
				out.write(raw)
			try:
				expect_disk_refusal(name, skin, reason)
			finally:
				copy.unlink()
			assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
finally:
	negative_flag.unlink()
	disk_flag.unlink()
for name in disk_subjects:
	for skin in skins:
		current = replayed[name, skin]
		path, digest = disk_files[name, skin]
		assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
		# Normal native rendering without the disk experiment. Compare
		# language UI and SEO independently of diagnostic/cache comments.
		fresh = observe('en', name, skin)
		assert fresh['disk_replay'] is None and fresh['disk_capture'] is None
		assert not same_render(current, fresh), (current, fresh)
		if skin == skins[0]:
			# The original cache missed during replay, and the negative
			# controls were forbidden to parse/publish the subject. This
			# first ordinary post-expiry request must really parse it.
			revision = fresh['outputs'][0]['revision']
			assert fresh['subject_page_view_parsed'], fresh
			assert any(row['title'] == name and row['contains_subject_body'] and
				row['reason'] == 'page-view' and not row['interface'] and
				row['revision'] == revision for row in fresh['disk_inputs']), fresh
			print('WD_INTERLANGUAGE_DISK_INPUT_POSITIVE ' + json.dumps({
				'subject': name, 'skin': skin, 'revision_input_detected': True,
				'page_view_parse': True, 'after_natural_expiry': True,
			}, separators=(',', ':')), flush=True)
		for field in ('final_links', 'alternate_urls', 'disk_anchors'):
			assert current[field] == fresh[field], (field, current, fresh)
		for field in ('effective_modules', 'effective_styles'):
			assert sorted(current[field]) == sorted(fresh[field]), (field, current, fresh)
		assert current['disk_projection']['module'] == fresh['outputs'][0]['module'], (current, fresh)
		assert current['outputs'][0]['module'] != fresh['outputs'][0]['module'], (current, fresh)
		print('WD_INTERLANGUAGE_DISK_REPLAY ' + json.dumps({
			'subject': 'old' if name == disk_subjects[0] else 'new', 'skin': skin,
			'original_file_unchanged': True, 'native_parser_cache_expired': True,
			'body_bytes_exact': True, 'original_render_id_retained': True,
			'no_subject_parse': True, 'no_transform_pipeline_replay': True,
			'fresh_links_and_seo_match': True,
			'historical_module_preserved': True,
			'effective_modules_and_styles_match_fresh': True,
			'projection_has_no_original_authority': True,
			'projection_us': current['disk_projection']['projection_us'],
			'file_bytes': current['disk_replay']['file_bytes'],
			'metadata_bytes': current['disk_replay']['metadata_bytes'],
			'fixture_only': True, 'v3_admission_authorized': False,
		}, separators=(',', ':')), flush=True)
# A genuine new revision must invalidate the old authenticated subject.
# Test after the positive comparisons; no old file is modified.
edit_disk('en', disk_subjects[0], 'New public fixture revision')
disk_flag.touch()
try:
	for skin in skins:
		expect_disk_refusal(disk_subjects[0], skin, 'identity-content-or-deadline')
finally:
	disk_flag.unlink()
for (name, skin), (path, digest) in disk_files.items():
	assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
for skin in skins:
	fresh = observe('en', disk_subjects[0], skin)
	assert any('New public fixture revision' in block for block in fresh['content_blocks']), fresh
	assert fresh['disk_replay'] is None and fresh['disk_refusal'] is None
print('WD_INTERLANGUAGE_DISK_LOCAL_REFUSAL=PASS', flush=True)

# Native producer identity, independent of the current page_latest.
# The special hook only holds one synthetic page's actual LinksUpdate
# in this disposable database; it never edits revision or link rows.
producer_name = 'WD_cache_boundary_producer_central'
producer_log = root / 'fr' / 'boundary-native-producer.log'
hold_flag = root / 'fr' / 'boundary-hold-native-links'

def producer_identity():
	value = sql('fr', "SELECT CONCAT(page_id,':',page_latest) FROM page WHERE page_namespace=0 AND page_title='" + producer_name + "'")
	assert re.fullmatch(r'[1-9][0-9]*:[1-9][0-9]*', value), value
	return tuple(map(int, value.split(':')))

def native_producer_rows(pageid):
	return sql('fr', 'SELECT ll_lang, ll_title FROM langlinks WHERE ll_from=' + str(pageid) + ' ORDER BY ll_lang')

def producer_capture(held):
	pageid, revision = producer_identity()
	records = [json.loads(line) for line in producer_log.read_text().splitlines()]
	matches = [row for row in records if row['pageid'] == pageid and row['revision'] == revision and row['held'] == held]
	assert matches, records
	assert all(row['native_updates'] == 1 and row['output_same_object'] and row['witness'] is not None
		for row in matches), matches
	witness = matches[-1]['witness']
	assert witness['wiki'] == 'ill_ci_fr' and witness['pageid'] == pageid and witness['revision'] == revision, witness
	assert witness['title'] == producer_name and witness['namespace'] == 0, witness
	assert witness['version'] == 2 and isinstance(witness['sources'], list), witness
	assert re.fullmatch(r'[0-9a-f]{64}', witness['native_sha256']), witness
	assert all(row['witness']['native_sha256'] == witness['native_sha256'] for row in matches), matches
	print('WD_INTERLANGUAGE_NATIVE_PRODUCER ' + json.dumps({
		'held': held, 'pageid': pageid, 'revision': revision,
		'actual_materialized_output': True,
		'has_cache_revision': witness['cache_revision'] is not None,
		'has_render_id': witness['render_id'] is not None,
	}, separators=(',', ':')), flush=True)
	return witness

def producer_current(witness):
	result = subprocess.run(
		['php', 'maintenance/run.php', 'eval'],
		input=("$witness = json_decode( getenv( 'WD_CI_NATIVE_PRODUCER' ), true, 16, JSON_THROW_ON_ERROR );\n"
			"echo 'WD_NATIVE_PRODUCER_CURRENT ' . json_encode( InterlanguageNativeMappingWitness::observesCurrentNativeRows( $witness ), JSON_THROW_ON_ERROR ) . \"\\n\";\n"),
		env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php'),
			WD_CI_NATIVE_PRODUCER=json.dumps(witness, separators=(',', ':'))),
		text=True, capture_output=True, check=True, timeout=30)
	lines = [line.removeprefix('WD_NATIVE_PRODUCER_CURRENT ') for line in result.stdout.splitlines()
		if line.startswith('WD_NATIVE_PRODUCER_CURRENT ')]
	assert len(lines) == 1 and lines[0] in ('true', 'false'), (result.stdout, result.stderr)
	return lines[0] == 'true'

# The preceding fixture used broad read grants on the central database.
# Narrow ONLY the disposable EN account before creating a private table.
# No production privilege changes or production migration are authorized.
sql('fr', "REVOKE SELECT ON ill_ci_fr.* FROM 'ill_client_en'@'%'")
for table in ('page', 'redirect', 'langlinks', 'interlanguage_links'):
	sql('fr', "GRANT SELECT ON ill_ci_fr." + table + " TO 'ill_client_en'@'%'")
assert inspect('disk new')['state'] == 'native'
schema = pathlib.Path('extensions/Interlanguage/sql/mysql/tables-generated-native-witness.sql')
sql('fr', schema.read_text())
denied = subprocess.run([
	'mysql', '--protocol=TCP', '--host=127.0.0.1', '--user=ill_client_en',
	'--batch', 'ill_ci_fr', '-e', 'SELECT COUNT(*) FROM interlanguage_native_witness',
], env=dict(os.environ, MYSQL_PWD='ci-only-ill-client'), capture_output=True, text=True)
assert denied.returncode != 0 and '1142' in denied.stderr, (denied.returncode, denied.stderr)
print('WD_INTERLANGUAGE_NATIVE_REGISTER_PRIVATE=PASS', flush=True)

def register_call(pageid, generation=None):
	if generation is None:
		code = "InterlanguageNativeWitnessStore::readObserved( (int)getenv( 'WD_CI_REGISTER_PAGE' ) )"
	else:
		code = "InterlanguageNativeWitnessStore::complete( (int)getenv( 'WD_CI_REGISTER_PAGE' ), getenv( 'WD_CI_REGISTER_GENERATION' ) )"
	result = subprocess.run(
		['php', 'maintenance/run.php', 'eval'],
		input="echo 'WD_NATIVE_REGISTER_RESULT ' . json_encode( " + code + ", JSON_THROW_ON_ERROR ) . \"\\n\";\n",
		env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php'),
			WD_CI_REGISTER_PAGE=str(pageid), WD_CI_REGISTER_GENERATION=generation or ''),
		text=True, capture_output=True, check=True, timeout=30)
	lines = [line.removeprefix('WD_NATIVE_REGISTER_RESULT ') for line in result.stdout.splitlines()
		if line.startswith('WD_NATIVE_REGISTER_RESULT ')]
	assert len(lines) == 1, (result.stdout, result.stderr)
	return json.loads(lines[0])

def register_row(pageid):
	raw = sql('fr', 'SELECT inw_state, inw_generation FROM interlanguage_native_witness WHERE inw_page=' + str(pageid))
	assert re.fullmatch(r'[01]\t[a-f0-9]{32}', raw), raw
	state, token = raw.split('\t')
	return int(state), token

def assert_stored_witness(witness):
	stored = register_call(witness['pageid'])
	assert stored is not None, witness
	for key in ('version', 'wiki', 'pageid', 'revision', 'namespace', 'title', 'native_sha256', 'sources'):
		assert stored[key] == witness[key], (stored, witness)
	records = [json.loads(line) for line in producer_log.read_text().splitlines()]
	assert any(row['witness'] == stored and not row['held'] for row in records), stored
	return stored

edit_disk('fr', producer_name, 'Original central producer [[en:WD cache boundary producer peer old]]')
old_witness = producer_capture(False)
assert old_witness['sources'] == [], old_witness
legacy_witness = {key: value for key, value in old_witness.items() if key != 'sources'}
legacy_witness['version'] = 1
assert not producer_current(legacy_witness), 'Legacy source-free witness must refuse'
old_rows = native_producer_rows(old_witness['pageid'])
assert old_rows.replace('_', ' ') == 'en\tWD cache boundary producer peer old', old_rows
assert producer_current(old_witness)
assert_stored_witness(old_witness)
first_register_row = register_row(old_witness['pageid'])
assert first_register_row[0] == 1
deny_flag = root / 'fr' / 'boundary-read-denied'
deny_flag.touch()
try:
	assert not producer_current(old_witness), 'Central native permission denial did not refuse producer'
	assert register_call(old_witness['pageid']) is None
	assert register_row(old_witness['pageid']) == first_register_row
	assert producer_identity() == (old_witness['pageid'], old_witness['revision'])
	assert native_producer_rows(old_witness['pageid']) == old_rows
finally:
	deny_flag.unlink()
assert producer_current(old_witness)
print('WD_INTERLANGUAGE_NATIVE_PRODUCER_PERMISSION=PASS', flush=True)

# Real native save, but withhold the native secondary data update for
# this one disposable page. The old SQL rows must remain unchanged.
hold_flag.touch()
try:
	edit_disk('fr', producer_name, 'New central producer [[en:WD cache boundary producer peer new]]')
finally:
	hold_flag.unlink()
new_witness = producer_capture(True)
assert new_witness['pageid'] == old_witness['pageid'] and new_witness['revision'] != old_witness['revision']
assert new_witness['native_sha256'] != old_witness['native_sha256']
assert native_producer_rows(old_witness['pageid']) == old_rows, 'The fixture did not create an actual mapping lag'
assert not producer_current(old_witness), 'Old producer must refuse even with identical old SQL mapping'
assert not producer_current(new_witness), 'New producer must refuse before its SQL mapping is present'
assert register_call(old_witness['pageid']) is None
assert register_row(old_witness['pageid']) == first_register_row
print('WD_INTERLANGUAGE_NATIVE_PRODUCER_GAP ' + json.dumps({
	'latest_revision_changed': True, 'old_native_rows_unchanged': True,
	'old_producer_refused': True, 'new_producer_refused': True,
	'held_native_update_fixture_only': True,
}, separators=(',', ':')), flush=True)
pageid = new_witness['pageid']
# Restore the normal native secondary data update for exactly this
# synthetic page, through MediaWiki's own maintenance entry point.
subprocess.run([
	'php', 'maintenance/run.php', 'refreshLinks', '--namespace=0', '--e='+str(pageid), str(pageid)
], env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True, timeout=30)
refreshed = producer_capture(False)
assert refreshed['revision'] == new_witness['revision']
assert refreshed['native_sha256'] == new_witness['native_sha256']
new_rows = native_producer_rows(pageid)
assert new_rows.replace('_', ' ') == 'en\tWD cache boundary producer peer new', new_rows
assert not producer_current(old_witness)
assert producer_current(new_witness) and producer_current(refreshed)
print('WD_INTERLANGUAGE_NATIVE_PRODUCER_GAP=PASS', flush=True)
print('WD_INTERLANGUAGE_NATIVE_PRODUCER_WITNESS=PASS', flush=True)
assert_stored_witness(refreshed)
current_register_row = register_row(pageid)
assert current_register_row[0] == 1 and current_register_row[1] != first_register_row[1]

def refresh_producer():
	subprocess.run([
		'php', 'maintenance/run.php', 'refreshLinks', '--namespace=0', '--e='+str(pageid), str(pageid)
	], env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True, timeout=30)

# Hold the register completion after two actual native post-commit
# callbacks, with the SAME revision and native row set. These are
# sequential independent processes, not a simultaneous DB race.
completion_log = root / 'fr' / 'boundary-native-register.log'
completion_flag = root / 'fr' / 'boundary-hold-native-completion'
completion_flag.touch()
try:
	refresh_producer()
	pending1 = register_row(pageid)
	assert pending1[0] == 0 and register_call(pageid) is None
	refresh_producer()
	pending2 = register_row(pageid)
	assert pending2[0] == 0 and pending1[1] != pending2[1] and register_call(pageid) is None
finally:
	completion_flag.unlink()
receipts = [json.loads(line) for line in completion_log.read_text().splitlines()]
for token in (pending1[1], pending2[1]):
	assert any(row['pageid'] == pageid and row['generation'] == token and row['held'] and
		not row['completed'] for row in receipts), receipts
assert native_producer_rows(pageid) == new_rows
assert register_call(pageid, pending1[1]) is False
assert register_row(pageid) == pending2 and register_call(pageid) is None
# The latest token corresponds to an actual completed native update.
assert register_call(pageid, pending2[1]) is True
assert register_call(pageid, pending2[1]) is False
assert register_row(pageid) == (1, pending2[1])
assert_stored_witness(producer_capture(False))
print('WD_INTERLANGUAGE_NATIVE_REGISTER_STALE_COMPLETION=PASS', flush=True)

# An update with no recorded producer invalidates, even though its
# exact native rows and revision are unchanged.
unwitnessed_flag = root / 'fr' / 'boundary-unwitnessed-native-update'
unwitnessed_flag.touch()
try:
	refresh_producer()
finally:
	unwitnessed_flag.unlink()
unknown = register_row(pageid)
assert unknown[0] == 0 and register_call(pageid) is None
assert register_call(pageid, unknown[1]) is False
assert native_producer_rows(pageid) == new_rows
refresh_producer()
assert_stored_witness(producer_capture(False))
assert register_row(pageid)[0] == 1
print('WD_INTERLANGUAGE_NATIVE_REGISTER_UNWITNESSED=PASS', flush=True)
print('WD_INTERLANGUAGE_NATIVE_WITNESS_REGISTER=PASS', flush=True)

# The actual database, not a mock, must demonstrate an old snapshot
# while the observation session sees a separately committed change.
result = subprocess.run(
	['php', 'maintenance/run.php', 'eval'],
	input="require getenv('WD_CI_REGISTER_TRANSACTION_FILE');\n",
	env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php'),
		WD_CI_REGISTER_PAGE=str(pageid),
		WD_CI_REGISTER_TRANSACTION_FILE=str(pathlib.Path('tests/ci/interlanguage-register-transaction.php').resolve())),
	text=True, capture_output=True, check=True, timeout=30)
assert 'WD_INTERLANGUAGE_NATIVE_REGISTER_AUTOCOMMIT=PASS' in result.stdout, (result.stdout, result.stderr)
print('WD_INTERLANGUAGE_NATIVE_REGISTER_AUTOCOMMIT=PASS', flush=True)
assert register_row(pageid)[0] == 0 and register_call(pageid) is None
# Restore exclusively through a genuine native update, never re-sign.
refresh_producer()
assert_stored_witness(producer_capture(False))
assert register_row(pageid)[0] == 1
assert native_producer_rows(pageid) == new_rows

# Reuse Core's historical transclusion witnesses on an actual native
# language-link producer, not a fabricated ParserOutput or source list.
template_key = 'WD_cache_boundary_producer_template'
template_name = 'Template:' + template_key

def template_identity():
	value = sql('fr', "SELECT CONCAT(page_id,':',page_latest) FROM page WHERE page_namespace=10 AND page_title='" + template_key + "'")
	assert re.fullmatch(r'[1-9][0-9]*:[1-9][0-9]*', value), value
	return tuple(map(int, value.split(':')))

edit_disk('fr', template_name, '<includeonly>[[en:WD cache boundary producer peer new]]</includeonly>')
template_id, historical_id = template_identity()
# The link occurs ONLY in the template. The native LinksUpdate for the
# central source must get it from the real transcluded revision.
edit_disk('fr', producer_name, 'Central producer using {{WD cache boundary producer template}}')
historical_witness = producer_capture(False)
expected_source = {'pageid': template_id, 'revision': historical_id,
	'namespace': 10, 'title': template_key}
assert historical_witness['sources'] == [expected_source], historical_witness
assert historical_witness['pageid'] == pageid
assert native_producer_rows(pageid) == new_rows
assert producer_current(historical_witness)
assert assert_stored_witness(historical_witness) == historical_witness
stable_identity = producer_identity()
stable_register = register_row(pageid)
stable_payload = sql('fr', 'SELECT HEX(inw_payload) FROM interlanguage_native_witness WHERE inw_page=' + str(pageid))
assert stable_register[0] == 1 and stable_payload

# Change the model without changing its language link. Do not refresh
# the central producer, drain jobs, or rebuild its saved source witness.
edit_disk('fr', template_name, '<includeonly>New public template revision [[en:WD cache boundary producer peer new]]</includeonly>')
live_template_id, live_template_revision = template_identity()
assert live_template_id == template_id and live_template_revision != historical_id
assert producer_identity() == stable_identity
assert native_producer_rows(pageid) == new_rows
assert register_row(pageid) == stable_register
assert producer_current(historical_witness)
assert register_call(pageid) == historical_witness
query = 'SELECT rev_deleted FROM revision WHERE rev_page=' + str(template_id) + ' AND rev_id=' + str(historical_id)
assert sql('fr', query) == '0'

def dependency_revdel(action):
	result = subprocess.run(
		['php', 'maintenance/run.php', 'eval'],
		input="require getenv('WD_CI_REVDEL_FILE');\n", text=True,
		env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php'),
			WD_CI_REVDEL_FILE=str(root / 'fr' / 'revdel-fixture.php'),
			WD_CI_REVDEL_ACTION=action, WD_CI_REVDEL_ID=str(historical_id),
			WD_CI_REVDEL_DEPENDENCY='1'), capture_output=True, timeout=30)
	assert result.returncode == 0 and 'WD_NATIVE_REVDEL=PASS' in result.stdout, (action, result.stdout, result.stderr)

# Minimal source observation is transferred only through this private
# CI process. EN has no SQL read grants on the FR register or revisions.
peer_name = 'WD_cache_boundary_producer_peer_new'
peer_title = peer_name.replace('_', ' ')
edit_disk('en', peer_name, 'Public peer of the native source')

def pair_eval(lang, code, **values):
	result = subprocess.run(
		['php', 'maintenance/run.php', 'eval'],
		input="echo 'WD_DIRECT_PAIR ' . json_encode( " + code + ", JSON_THROW_ON_ERROR ) . \"\\n\";\n",
		env=dict(os.environ, MW_CONFIG_FILE=str(root / lang / 'LocalSettings.php'),
			**values), text=True, capture_output=True, check=False, timeout=30)
	if result.returncode != 0:
		raise AssertionError(('pair_eval failed', lang, result.returncode, result.stdout[-4000:], result.stderr[-4000:]))
	lines = [line.removeprefix('WD_DIRECT_PAIR ') for line in result.stdout.splitlines()
		if line.startswith('WD_DIRECT_PAIR ')]
	assert len(lines) == 1, (result.stdout, result.stderr)
	return json.loads(lines[0])

def pair_source(target=peer_title):
	return pair_eval('fr',
		"InterlanguageDirectPairObservation::source( (int)getenv( 'WD_CI_PAIR_PAGE' ), 'en', getenv( 'WD_CI_PAIR_TARGET' ) )",
		WD_CI_PAIR_PAGE=str(pageid), WD_CI_PAIR_TARGET=target)

def pair_dependent(source, subject=peer_title):
	return pair_eval('en',
		"InterlanguageDirectPairObservation::dependent( json_decode( getenv( 'WD_CI_PAIR_SOURCE' ), true, 16, JSON_THROW_ON_ERROR ), \\MediaWiki\\Title\\Title::newFromText( getenv( 'WD_CI_PAIR_SUBJECT' ) ) )",
		WD_CI_PAIR_SOURCE=json.dumps(source, separators=(',', ':')), WD_CI_PAIR_SUBJECT=subject)

# Assert the real distinct bootstraps before testing the observer.
# In particular, never inject fake central interwiki settings or
# require the dependent classes manually in order to pass this test.
for lang in ('fr', 'en'):
	bootstrap = pair_eval(lang,
		"[ 'registered_central' => \\MediaWiki\\Registration\\ExtensionRegistry::getInstance()->isLoaded( 'Interlanguage' ), "
		"'shared_observer' => class_exists( InterlanguageDirectPairObservation::class ), "
		"'shared_witness' => class_exists( InterlanguageNativeMappingWitness::class ), "
		"'private_store' => class_exists( InterlanguageNativeWitnessStore::class ), "
		"'has_foreign_database' => !empty( $GLOBALS['wgInterlanguageExtensionDB'] ), "
		"'has_dependent_prefix' => !empty( $GLOBALS['wgInterlanguageExtensionInterwiki'] ) ]")
	assert bootstrap == {
		'registered_central': lang == 'fr', 'shared_observer': True,
		'shared_witness': True, 'private_store': lang == 'fr',
		'has_foreign_database': lang == 'en', 'has_dependent_prefix': lang == 'en',
	}, (lang, bootstrap)
	print('WD_INTERLANGUAGE_DIRECT_PAIR_BOOTSTRAP ' + json.dumps({
		'wiki': lang, **bootstrap,
	}, separators=(',', ':')), flush=True)
# Production writer acceptance: fresh source/peer, original native lifecycle
# only. The disposable delayed-update hooks are not registered in this phase.
writer_flag = root / 'fr' / 'boundary-production-writer'
writer_flag.touch()
try:
	assert pair_eval('fr', 'InterlanguageNativeWitnessProducer::enabled()') is True
	assert pair_eval('en', 'class_exists( InterlanguageNativeWitnessProducer::class )') is False
	live_source = 'WD_cache_boundary_live_writer'
	live_peer = 'WD_cache_boundary_live_writer_peer'
	live_peer_title = live_peer.replace('_', ' ')
	link = ' [[en:' + live_peer_title + ']]'
	edit_disk('fr', live_source, 'Production hook source' + link)
	edit_disk('en', live_peer, 'Production hook dependent')
	def live_identity(title):
		value = sql('fr', "SELECT CONCAT(page_id,':',page_latest) FROM page WHERE page_namespace=0 AND page_title='" + title + "'")
		assert re.fullmatch(r'[1-9][0-9]*:[1-9][0-9]*', value), value
		return tuple(map(int, value.split(':')))
	live_id, live_rev = live_identity(live_source)
	def live_observation():
		return pair_eval('fr',
			"InterlanguageDirectPairObservation::source( (int)getenv( 'WD_CI_PAIR_PAGE' ), 'en', getenv( 'WD_CI_PAIR_TARGET' ) )",
			WD_CI_PAIR_PAGE=str(live_id), WD_CI_PAIR_TARGET=live_peer_title)
	def live_refresh():
		subprocess.run([
			'php', 'maintenance/run.php', 'refreshLinks', '--namespace=0', '--e='+str(live_id), str(live_id)
		], env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True, timeout=30)
	initial = register_call(live_id)
	assert initial is not None and initial['pageid'] == live_id and initial['revision'] == live_rev, initial
	assert initial['title'] == live_source and initial['sources'] == [], initial
	initial_token = register_row(live_id)
	assert initial_token[0] == 1, initial_token
	source = live_observation()
	assert source is not None and source['revision'] == live_rev, source
	assert pair_dependent(source, live_peer_title) is not None
	live_refresh()
	refreshed = register_call(live_id)
	assert refreshed is not None and refreshed['revision'] == live_rev, refreshed
	refreshed_token = register_row(live_id)
	assert refreshed_token[0] == 1 and refreshed_token[1] != initial_token[1], refreshed_token
	edit_disk('fr', live_source, 'Revised production hook source' + link)
	same_id, revised = live_identity(live_source)
	assert same_id == live_id and revised != live_rev
	assert not producer_current(initial)
	current = register_call(live_id)
	assert current is not None and current['revision'] == revised, current
	assert live_observation()['revision'] == revised
	print('WD_INTERLANGUAGE_PRODUCTION_WRITER_EDIT_REFRESH=PASS', flush=True)
	edit_disk('fr', live_source, 'Removed original translation')
	assert live_observation() is None
	assert not producer_current(current)
	edit_disk('fr', live_source, 'Restored original translation' + link)
	assert live_observation() is not None
	pre_move = register_call(live_id)
	moved_source = live_source + '_moved'
	subprocess.run(['php', 'maintenance/run.php', 'moveBatch', '--u', 'Admin', '--noredirects'],
		input=live_source.replace('_', ' ')+'|'+moved_source.replace('_', ' ')+'\n', text=True,
		env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True, timeout=30)
	assert live_identity(moved_source)[0] == live_id
	assert not producer_current(pre_move)
	live_refresh()
	moved = live_observation()
	assert moved is not None and moved['title'] == moved_source, moved
	subprocess.run(['php', 'maintenance/run.php', 'deleteBatch', '--u', 'Admin'],
		input=moved_source.replace('_', ' ')+'\n', text=True,
		env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True, timeout=30)
	assert sql('fr', 'SELECT COUNT(*) FROM page WHERE page_id=' + str(live_id)) == '0'
	assert register_call(live_id) is None and live_observation() is None
	removed_generation = register_row(live_id)
	assert removed_generation[0] == 0
	# Restore through the real native path, not through an INSERT or
	# copied register payload. A restored page can reuse its former ID.
	subprocess.run(['php', 'maintenance/run.php', 'undelete', '--user', 'Admin',
		moved_source.replace('_', ' ')],
		env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True, timeout=30)
	restored_id, restored_revision = live_identity(moved_source)
	assert restored_revision == moved['revision'], (restored_id, restored_revision)
	# If the restoration already materialized a valid witness, its
	# generation must be new. Otherwise use the ordinary native refresh.
	if restored_id == live_id:
		assert register_call(restored_id, removed_generation[1]) is False
	restored = register_call(restored_id)
	if restored is not None:
		assert restored['pageid'] == restored_id and restored['revision'] == restored_revision
		assert register_row(restored_id)[0] == 1
		assert register_row(restored_id)[1] != removed_generation[1]
	live_id = restored_id
	live_refresh()
	restored = live_observation()
	assert restored is not None and restored['pageid'] == restored_id
	assert restored['revision'] == restored_revision and restored['title'] == moved_source
	assert register_row(restored_id)[0] == 1
	assert register_row(restored_id)[1] != removed_generation[1]
	assert pair_dependent(restored, live_peer_title) is not None
	print('WD_INTERLANGUAGE_PRODUCTION_WRITER_RESTORE=PASS', flush=True)
	print('WD_INTERLANGUAGE_PRODUCTION_WRITER_LIFECYCLE=PASS', flush=True)
finally:
	writer_flag.unlink()
assert pair_eval('fr', 'InterlanguageNativeWitnessProducer::enabled()') is False

source_observation = pair_source()
assert source_observation == {
	'version': 1, 'wiki': 'ill_ci_fr', 'language': 'fr',
	'pageid': pageid, 'revision': historical_witness['revision'],
	'title': producer_name, 'peer_language': 'en', 'peer_title': peer_title,
}, source_observation
peer_identity = sql('en', "SELECT CONCAT(page_id,':',page_latest) FROM page WHERE page_namespace=0 AND page_title='" + peer_name + "'")
assert re.fullmatch(r'[1-9][0-9]*:[1-9][0-9]*', peer_identity), peer_identity
peer_id, peer_revision = map(int, peer_identity.split(':'))
peer_observation = pair_dependent(source_observation)
assert peer_observation == {
	'wiki': 'ill_ci_en', 'pageid': peer_id, 'revision': peer_revision,
	'namespace': 0, 'title': peer_name, 'source': source_observation,
}, peer_observation
assert pair_source('Other subject') is None
assert pair_dependent(source_observation, 'Other subject') is None
assert pair_dependent(dict(source_observation, revision=source_observation['revision'] + 1)) is None
assert pair_dependent(dict(source_observation, sources=[])) is None
peer_flag = root / 'en' / 'boundary-peer-read-denied'
peer_flag.touch()
try:
	assert pair_source() == source_observation
	assert pair_dependent(source_observation) is None
finally:
	peer_flag.unlink()
assert pair_dependent(source_observation) == peer_observation
deny_flag.touch()
try:
	assert pair_source() is None
	# Do not attempt to serve with the old receipt. EN alone cannot
	# establish current FR rights. An authenticated live revocation
	# fence will still be needed to coordinate the two runtimes.
finally:
	deny_flag.unlink()
assert pair_source() == source_observation
print('WD_INTERLANGUAGE_DIRECT_PAIR_PERMISSIONS=PASS', flush=True)

dependency_revdel('hide')
try:
	assert sql('fr', query) == '1'
	assert producer_identity() == stable_identity and template_identity() == (template_id, live_template_revision)
	assert native_producer_rows(pageid) == new_rows
	assert register_row(pageid) == stable_register
	assert not producer_current(historical_witness), 'Hidden historical template revision must refuse'
	assert register_call(pageid) is None, 'Committed register must not bypass historical source visibility'
	assert pair_source() is None, 'No source observation while historical dependency is hidden'
	assert sql('fr', 'SELECT HEX(inw_payload) FROM interlanguage_native_witness WHERE inw_page=' + str(pageid)) == stable_payload
finally:
	dependency_revdel('show')
assert sql('fr', query) == '0'
assert producer_identity() == stable_identity and native_producer_rows(pageid) == new_rows
assert register_row(pageid) == stable_register
assert producer_current(historical_witness)
assert register_call(pageid) == historical_witness
assert sql('fr', 'SELECT HEX(inw_payload) FROM interlanguage_native_witness WHERE inw_page=' + str(pageid)) == stable_payload
print('WD_INTERLANGUAGE_NATIVE_HISTORICAL_SOURCES ' + json.dumps({
	'actual_template_produced_native_mapping': True,
	'original_template_revision_bound': True,
	'live_template_revision_changed': True,
	'root_revision_and_native_rows_unchanged': True,
	'original_register_payload_unchanged': True,
	'hidden_original_refused': True, 'public_control_restored': True,
	'cross_wiki_admission_authorized': False,
}, separators=(',', ':')), flush=True)
print('WD_INTERLANGUAGE_NATIVE_HISTORICAL_SOURCES=PASS', flush=True)
assert pair_source() == source_observation
assert pair_dependent(source_observation) == peer_observation
# A native remap after observation must invalidate the old identity,
# without allowing the target to consult the source's private register.
old_peer_name = 'WD_cache_boundary_producer_peer_old'
edit_disk('fr', producer_name, 'Direct replacement [[en:WD cache boundary producer peer old]]')
assert producer_identity()[1] != source_observation['revision']
assert pair_source() is None and pair_dependent(source_observation) is None
local_template_key = 'WD_cache_boundary_peer_template'
local_template_name = 'Template:' + local_template_key
edit_disk('en', local_template_name, '<includeonly>Public original local source</includeonly>')
def local_template_identity():
	raw = sql('en', "SELECT CONCAT(page_id,':',page_latest) FROM page WHERE page_namespace=10 AND page_title='" + local_template_key + "'")
	assert re.fullmatch(r'[1-9][0-9]*:[1-9][0-9]*', raw), raw
	return tuple(map(int, raw.split(':')))
local_template_id, local_historical_id = local_template_identity()
edit_disk('en', old_peer_name, 'Public replacement peer using {{WD cache boundary peer template}}')
replacement = pair_source(old_peer_name.replace('_', ' '))
assert replacement is not None and replacement['revision'] != source_observation['revision']
assert pair_dependent(replacement, old_peer_name.replace('_', ' ')) is not None
print('WD_INTERLANGUAGE_DIRECT_PAIR_OBSERVATION ' + json.dumps({
	'source_and_target_checked_in_own_runtime': True,
	'private_manifest_not_transferred': True,
	'wrong_subject_and_revision_refused': True,
	'both_local_permissions_checked': True,
	'historical_dependency_revocation_refused': True,
	'native_remap_invalidates_old_observation': True,
	'production_transport_or_fence_present': False,
	'cross_wiki_admission_authorized': False,
}, separators=(',', ':')), flush=True)
print('WD_INTERLANGUAGE_DIRECT_PAIR_OBSERVATION=PASS', flush=True)

# Explicit independent opt-in, ONLY for the remaining disposable tests.
# Test the real native mutation paths with the actual Core pair lease in
# another PHP process. Do not change any existing local V3 marker.
pair_root = root / 'boundary-pair-fence'
pair_root.mkdir(mode=0o700)
pair_config_path = root / 'boundary-pair-fence.json'
pair_config = {'version': 1, 'directory': str(pair_root),
	'epochs': {wiki: secrets.token_hex(32) for wiki in ('ill_ci_fr', 'ill_ci_en')}}
def write_pair_config():
	with pair_config_path.open('w') as stream:
		os.chmod(pair_config_path, 0o600)
		json.dump(pair_config, stream)
write_pair_config()
pair_helper = str(pathlib.Path('tests/ci/interlanguage-pair-native.php').resolve())
def pair_env(lang, action, **values):
	return dict(os.environ, MW_CONFIG_FILE=str(root / lang / 'LocalSettings.php'),
		WD_CI_PAIR_NATIVE_FILE=pair_helper, WD_CI_PAIR_NATIVE_ACTION=action, **values)
def pair_native(lang, action, **values):
	result = subprocess.run(['php', 'maintenance/run.php', 'eval'],
		input="require getenv('WD_CI_PAIR_NATIVE_FILE');\n", text=True,
		env=pair_env(lang, action, **values), capture_output=True, timeout=30)
	assert result.returncode == 0, (lang, action, result.stdout, result.stderr)
	lines = [line.removeprefix('WD_PAIR_NATIVE ') for line in result.stdout.splitlines()
		if line.startswith('WD_PAIR_NATIVE ')]
	assert len(lines) == 1, (action, result.stdout, result.stderr)
	return json.loads(lines[0])
def configuration_withdraw(lang, expected_wiki=None, expected_epoch=None):
	wiki = 'ill_ci_' + lang
	return pair_native(lang, 'withdraw',
		WD_CI_PAIR_EXPECTED_WIKI=wiki if expected_wiki is None else expected_wiki,
		WD_CI_PAIR_EXPECTED_EPOCH=pair_config['epochs'][wiki] if expected_epoch is None else expected_epoch)
def restrict_read(lang, flag, expected_wiki=None, expected_epoch=None):
	# Actual test configuration writer: failure must prevent the change.
	# This is intentionally NOT an automatic guard for production writers.
	assert flag == (deny_flag if lang == 'fr' else peer_flag)
	assert not flag.exists()
	if configuration_withdraw(lang, expected_wiki, expected_epoch) is not True:
		return False
	flag.touch()
	return True
def pair_marker(wiki):
	key = 'interlanguage-replay-v1:' + wiki
	return pair_root / ('.wd-file-security-' + hashlib.sha256(key.encode()).hexdigest() + '.lock')
def assert_approved():
	for wiki, epoch in pair_config['epochs'].items():
		assert pair_marker(wiki).read_text() == epoch + '\n'
	assert pair_native('fr', 'observe') is True and pair_native('en', 'observe') is True
def assert_withdrawn(lang):
	wiki = 'ill_ci_' + lang
	other = 'ill_ci_en' if lang == 'fr' else 'ill_ci_fr'
	assert pair_marker(wiki).read_text() == 'revoked\n'
	assert pair_marker(other).read_text() == pair_config['epochs'][other] + '\n'
	assert pair_native('fr', 'observe') is False and pair_native('en', 'observe') is False
	assert_local_markers()
def rotate_pair(lang):
	wiki = 'ill_ci_' + lang
	epoch = secrets.token_hex(32)
	assert pair_native(lang, 'rotate', WD_CI_PAIR_NEXT_EPOCH=epoch) is True
	pair_config['epochs'][wiki] = epoch
	write_pair_config()
	assert_approved()

assert pair_native('fr', 'init') is True
local_markers = [pair_root / ('.wd-file-security-' + hashlib.sha256(wiki.encode()).hexdigest() + '.lock')
	for wiki in ('ill_ci_fr', 'ill_ci_en')]
def local_marker_snapshot():
	return [(path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns) for path in local_markers]
local_marker_baseline = local_marker_snapshot()
assert all(item[0] == b'd' * 64 + b'\n' for item in local_marker_baseline)
def assert_local_markers():
	assert local_marker_snapshot() == local_marker_baseline, 'Independent local marker changed'
assert_approved()
# Wrong runtime, epoch or missing expected parameters cannot mutate ACL.
for lang, flag in (('fr', deny_flag), ('en', peer_flag)):
	other = 'ill_ci_en' if lang == 'fr' else 'ill_ci_fr'
	assert restrict_read(lang, flag, expected_wiki=other) is False
	assert restrict_read(lang, flag, expected_epoch=pair_config['epochs'][other]) is False
	assert restrict_read(lang, flag, expected_epoch='') is False
	assert not flag.exists()
	assert_approved()
	assert_local_markers()
edit_disk('fr', 'WD_cache_boundary_fence_move', 'Disposable move source')
edit_disk('en', 'WD_cache_boundary_fence_delete', 'Disposable delete target')
# The two history-merge fixtures now use the production writer, not the
# delayed callback fixture. Keep that writer enabled through the merge.
writer_flag.touch()
assert pair_eval('fr', 'InterlanguageNativeWitnessProducer::enabled()') is True
merge_peer_source = 'WD cache boundary merge peer source'
merge_peer_destination = 'WD cache boundary merge peer destination'
edit_disk('en', merge_peer_source, 'Disposable source peer')
edit_disk('en', merge_peer_destination, 'Disposable destination peer')
edit_disk('fr', 'WD_cache_boundary_fence_merge_source', 'Disposable earlier history [[en:' + merge_peer_source + ']]')
time.sleep(1.1)
edit_disk('fr', 'WD_cache_boundary_fence_merge_destination', 'Disposable later history [[en:' + merge_peer_destination + ']]')

def native_pageid(lang, name):
	raw = sql(lang, "SELECT page_id FROM page WHERE page_namespace=0 AND page_title='" + name + "'")
	return int(raw) if raw else None

move_id = native_pageid('fr', 'WD_cache_boundary_fence_move')
delete_id = native_pageid('en', 'WD_cache_boundary_fence_delete')
merge_source_id = native_pageid('fr', 'WD_cache_boundary_fence_merge_source')
merge_destination_id = native_pageid('fr', 'WD_cache_boundary_fence_merge_destination')
assert all((move_id, delete_id, merge_source_id, merge_destination_id))
merge_revision = sql('fr', 'SELECT page_latest FROM page WHERE page_id=' + str(merge_source_id))
merge_query = 'SELECT rev_page FROM revision WHERE rev_id=' + merge_revision
merge_source_witness = register_call(merge_source_id)
merge_destination_witness = register_call(merge_destination_id)
assert merge_source_witness is not None and merge_destination_witness is not None
assert merge_source_witness['revision'] == int(merge_revision)
assert merge_source_witness['sources'] == [] and merge_destination_witness['sources'] == []
merge_source_generation = register_row(merge_source_id)
merge_destination_generation = register_row(merge_destination_id)

def observe_live(page, peer):
	return pair_eval('fr',
		"InterlanguageDirectPairObservation::source( (int)getenv( 'WD_CI_PAIR_PAGE' ), 'en', getenv( 'WD_CI_PAIR_TARGET' ) )",
		WD_CI_PAIR_PAGE=str(page), WD_CI_PAIR_TARGET=peer)
assert observe_live(merge_source_id, merge_peer_source) is not None
assert observe_live(merge_destination_id, merge_peer_destination) is not None

def refresh_live(page):
	subprocess.run([
		'php', 'maintenance/run.php', 'refreshLinks', '--namespace=0', '--e='+str(page), str(page)
	], env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php')), check=True, timeout=30)

def guarded_revdel(action, refused=False):
	env = dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php'),
		WD_CI_REVDEL_FILE=str(root / 'fr' / 'revdel-fixture.php'),
		WD_CI_REVDEL_ACTION=action, WD_CI_REVDEL_ID=str(historical_id),
		WD_CI_REVDEL_DEPENDENCY='1', WD_CI_REVDEL_EXPECT_FENCE_REFUSAL='1' if refused else '0')
	result = subprocess.run(['php', 'maintenance/run.php', 'eval'],
		input="require getenv('WD_CI_REVDEL_FILE');\n", text=True, env=env,
		capture_output=True, timeout=30)
	assert result.returncode == 0 and (
		'WD_NATIVE_REVDEL_FENCE_REFUSED' if refused else 'WD_NATIVE_REVDEL=PASS'
	) in result.stdout, (action, refused, result.stdout, result.stderr)

ready = pair_root / 'holder-ready'
release = pair_root / 'holder-release'
holder = subprocess.Popen(['php', 'maintenance/run.php', 'eval'],
	env=pair_env('en', 'hold'), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
	stderr=subprocess.PIPE, text=True)
try:
	holder.stdin.write("require getenv('WD_CI_PAIR_NATIVE_FILE');\n")
	holder.stdin.close()
	holder.stdin = None
	deadline = time.monotonic() + 15
	while not ready.is_file():
		assert holder.poll() is None and time.monotonic() < deadline, 'Pair holder did not acquire'
		time.sleep(0.02)
	guarded_revdel('hide', refused=True)
	assert sql('fr', query) == '0'
	for lang, action in (('fr', 'move'), ('en', 'delete'), ('fr', 'merge')):
		assert pair_native(lang, action, WD_CI_PAIR_EXPECT_REFUSAL='1') == 'refused'
	assert native_pageid('fr', 'WD_cache_boundary_fence_move') == move_id
	assert native_pageid('fr', 'WD_cache_boundary_fence_moved') is None
	assert native_pageid('en', 'WD_cache_boundary_fence_delete') == delete_id
	assert sql('fr', merge_query) == str(merge_source_id)
	assert register_row(merge_source_id) == merge_source_generation
	assert register_row(merge_destination_id) == merge_destination_generation
	assert register_call(merge_source_id) == merge_source_witness
	assert register_call(merge_destination_id) == merge_destination_witness
	# Ordinary edits are NOT visibility-reduction events; they remain
	# available while the pair is held and do not withdraw its approvals.
	edit_disk('en', 'WD_cache_boundary_fence_ordinary', 'Ordinary edit while pair held')
	assert native_pageid('en', 'WD_cache_boundary_fence_ordinary')
	for wiki, epoch in pair_config['epochs'].items():
		assert pair_marker(wiki).read_text() == epoch + '\n'
	# Explicit pre-configuration withdrawal cannot cross a live pair lease.
	# Do not change either read policy when withdrawal is refused.
	for lang, flag in (('fr', deny_flag), ('en', peer_flag)):
		assert restrict_read(lang, flag) is False
	assert not deny_flag.exists() and not peer_flag.exists()
	assert pair_source(old_peer_name.replace('_', ' ')) == replacement
	assert pair_dependent(replacement, old_peer_name.replace('_', ' ')) is not None
	for wiki, epoch in pair_config['epochs'].items():
		assert pair_marker(wiki).read_text() == epoch + '\n'
	assert_local_markers()
finally:
	release.touch()
	try:
		stdout, stderr = holder.communicate(timeout=10)
	except subprocess.TimeoutExpired:
		holder.kill()
		stdout, stderr = holder.communicate()
		raise
	assert holder.returncode == 0 and 'WD_PAIR_NATIVE true' in stdout, (stdout, stderr)
assert_approved()
print('WD_INTERLANGUAGE_PAIR_NATIVE_CONTENTION=PASS', flush=True)

# After the shared lease is released, native operations must succeed,
# withdrawing only their own marker. Reapproval is explicit in the
# disposable lab; nothing in the reader or mutation hook rotates it.
guarded_revdel('hide')
try:
	assert sql('fr', query) == '1'
	assert_withdrawn('fr')
finally:
	guarded_revdel('show')
assert sql('fr', query) == '0'
assert_withdrawn('fr')
print('WD_INTERLANGUAGE_PAIR_NATIVE_REVDEL=PASS', flush=True)
rotate_pair('fr')
assert pair_native('fr', 'move') == 'committed'
assert native_pageid('fr', 'WD_cache_boundary_fence_move') is None
assert native_pageid('fr', 'WD_cache_boundary_fence_moved') == move_id
assert_withdrawn('fr')
print('WD_INTERLANGUAGE_PAIR_NATIVE_MOVE=PASS', flush=True)
rotate_pair('fr')
assert pair_native('en', 'delete') == 'committed'
assert native_pageid('en', 'WD_cache_boundary_fence_delete') is None
assert_withdrawn('en')
print('WD_INTERLANGUAGE_PAIR_NATIVE_DELETE=PASS', flush=True)
rotate_pair('en')
assert pair_native('fr', 'merge') == 'committed'
assert sql('fr', merge_query) == str(merge_destination_id)
assert_withdrawn('fr')
assert not producer_current(merge_source_witness)
assert register_call(merge_source_id) is None
assert observe_live(merge_source_id, merge_peer_source) is None
# The old source token cannot publish against the moved revision.
assert register_call(merge_source_id, merge_source_generation[1]) is False
refresh_live(merge_destination_id)
merge_new_witness = register_call(merge_destination_id)
assert merge_new_witness is not None and merge_new_witness['revision'] == merge_destination_witness['revision']
assert register_row(merge_destination_id)[1] != merge_destination_generation[1]
assert observe_live(merge_destination_id, merge_peer_destination) is not None
assert_withdrawn('fr')
print('WD_INTERLANGUAGE_PRODUCTION_WRITER_MERGE=PASS', flush=True)
print('WD_INTERLANGUAGE_PAIR_NATIVE_MERGE=PASS', flush=True)
rotate_pair('fr')

# A historical transclusion produced by the real writer must not become
# readable while hidden, even if the native mapping is unchanged.
try:
	visibility_template = 'WD_cache_boundary_live_visibility_template'
	visibility_source = 'WD_cache_boundary_live_visibility_source'
	visibility_peer = 'WD cache boundary live visibility peer'
	edit_disk('en', visibility_peer, 'Public peer of real writer visibility fixture')
	edit_disk('fr', 'Template:' + visibility_template,
		'<includeonly>[[en:' + visibility_peer + ']]</includeonly>')
	template_row = sql('fr', "SELECT CONCAT(page_id,':',page_latest) FROM page WHERE page_namespace=10 AND page_title='" + visibility_template + "'")
	assert re.fullmatch(r'[1-9][0-9]*:[1-9][0-9]*', template_row), template_row
	visibility_template_id, visibility_revision = map(int, template_row.split(':'))
	edit_disk('fr', visibility_source, 'Source with {{WD cache boundary live visibility template}}')
	visibility_page = native_pageid('fr', visibility_source)
	original = register_call(visibility_page)
	assert original is not None and original['sources'] == [{
		'pageid': visibility_template_id, 'revision': visibility_revision,
		'namespace': 10, 'title': visibility_template,
	}], original
	original_generation = register_row(visibility_page)
	assert observe_live(visibility_page, visibility_peer) is not None
	edit_disk('fr', 'Template:' + visibility_template,
		'<includeonly>Revised public source [[en:' + visibility_peer + ']]</includeonly>')
	assert register_call(visibility_page) == original
	assert register_row(visibility_page) == original_generation
	assert_approved()
	def live_revdel(action):
		result = subprocess.run(['php', 'maintenance/run.php', 'eval'],
			input="require getenv('WD_CI_REVDEL_FILE');\n", text=True,
			env=dict(os.environ, MW_CONFIG_FILE=str(root / 'fr' / 'LocalSettings.php'),
				WD_CI_REVDEL_FILE=str(root / 'fr' / 'revdel-fixture.php'),
				WD_CI_REVDEL_ACTION=action, WD_CI_REVDEL_ID=str(visibility_revision),
				WD_CI_REVDEL_DEPENDENCY='3'), capture_output=True, timeout=30)
		assert result.returncode == 0 and 'WD_NATIVE_REVDEL=PASS' in result.stdout, (action, result.stdout, result.stderr)
	visibility_query = 'SELECT rev_deleted FROM revision WHERE rev_page=' + str(visibility_template_id) + ' AND rev_id=' + str(visibility_revision)
	live_revdel('hide')
	try:
		assert sql('fr', visibility_query) == '1'
		assert not producer_current(original)
		assert register_call(visibility_page) is None
		assert observe_live(visibility_page, visibility_peer) is None
		assert_withdrawn('fr')
	finally:
		live_revdel('show')
	assert sql('fr', visibility_query) == '0'
	assert_withdrawn('fr')
	refresh_live(visibility_page)
	fresh = register_call(visibility_page)
	assert fresh is not None and fresh['revision'] == original['revision']
	assert len(fresh['sources']) == 1 and fresh['sources'][0]['revision'] != visibility_revision
	assert register_row(visibility_page)[1] != original_generation[1]
	assert observe_live(visibility_page, visibility_peer) is not None
	assert_withdrawn('fr')
	print('WD_INTERLANGUAGE_PRODUCTION_WRITER_VISIBILITY=PASS', flush=True)
	# Reapproval here is ONLY the explicit disposable fixture rotation.
	rotate_pair('fr')
finally:
	writer_flag.unlink()
assert pair_eval('fr', 'InterlanguageNativeWitnessProducer::enabled()') is False

# Configuration/ACL changes are NOT covered by the four native mutation
# guards. Exercise the explicit withdrawal-before-change protocol in the
# disposable runtimes, using their actual anonymous read checks. No new
# production automation, and no claim that arbitrary ACL writers comply.
replacement_title = old_peer_name.replace('_', ' ')
assert pair_source(replacement_title) == replacement
replacement_peer = pair_dependent(replacement, replacement_title)
assert replacement_peer is not None
for lang, flag in (('fr', deny_flag), ('en', peer_flag)):
	assert not flag.exists()
	old_epoch = pair_config['epochs']['ill_ci_' + lang]
	assert restrict_read(lang, flag) is True
	try:
		assert_withdrawn(lang)
		if lang == 'fr':
			assert pair_source(replacement_title) is None
		else:
			assert pair_source(replacement_title) == replacement
			assert pair_dependent(replacement, replacement_title) is None
		assert_withdrawn(lang)
	finally:
		flag.unlink()
	# Restoring permissions must not implicitly restore replay approval.
	assert pair_source(replacement_title) == replacement
	assert pair_dependent(replacement, replacement_title) == replacement_peer
	assert_withdrawn(lang)
	rotate_pair(lang)
	assert restrict_read(lang, flag, expected_epoch=old_epoch) is False
	assert not flag.exists()
	assert_approved()
	assert_local_markers()
print('WD_INTERLANGUAGE_PAIR_NATIVE_STRICT_CONFIG_WITHDRAWAL=PASS', flush=True)
print('WD_INTERLANGUAGE_PAIR_NATIVE_ACL_PROTOCOL=PASS', flush=True)

# Real two-runtime authentication over bounded anonymous pipes. This
# is a disposable transport experiment, not an installed serving path.
# The separate secret is never passed via arguments or environment.
key_path = pair_root / 'transport-key'
fd = os.open(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
try:
	assert os.write(fd, secrets.token_bytes(32)) == 32
finally:
	os.close(fd)
transport_helper = str(pathlib.Path('tests/ci/interlanguage-authenticated-pair.php').resolve())
def transport_case(case, private=False):
	env = dict(os.environ, MW_CONFIG_FILE=str(root / 'en' / 'LocalSettings.php'),
		WD_CI_AUTH_PAIR_FILE=transport_helper, WD_CI_AUTH_PAIR_ROLE='dependent',
		WD_CI_AUTH_PAIR_CASE=('socket-' + case if private else case), WD_CI_AUTH_PAIR_PAGE=str(pageid),
		WD_CI_AUTH_PAIR_TITLE=replacement_title)
	result = subprocess.run(['php', 'maintenance/run.php', 'eval'],
		input="require getenv('WD_CI_AUTH_PAIR_FILE');\n", text=True, env=env,
		capture_output=True, timeout=15)
	# Only the final observation (synthetic public identity), not the
	# secret, challenge or signed response, leaves the private pipes.
	assert result.returncode == 0, (case, result.returncode)
	lines = [line.removeprefix('WD_AUTH_PAIR ') for line in result.stdout.splitlines()
		if line.startswith('WD_AUTH_PAIR ')]
	assert len(lines) == 1, (case, 'missing result')
	if case == 'store':
		assert result.stdout.splitlines().count('WD_AUTH_PAIR_STORE_ENVELOPE=PASS') == 1
		print('WD_INTERLANGUAGE_NATIVE_STORAGE_ENVELOPE=PASS', flush=True)
	if case == 'real-store':
		assert result.stdout.splitlines().count('WD_AUTH_PAIR_REAL_GRAPH_STORE=PASS') == 1
		print('WD_INTERLANGUAGE_ACTUAL_GRAPH_ATOMIC_STORE=PASS', flush=True)
	return json.loads(lines[0])
# Actual private gateway + dedicated static FPM pool. Provision the copy
# outside the MediaWiki installation. Never forward a client-selected
# script, wiki config, FastCGI parameter, header, or request URI.
private_processes = []
private_root = root / 'private-pair-http'
private_root.mkdir(mode=0o700)
def start_private_source():
	install = pathlib.Path.cwd().resolve()
	entry = private_root / 'source.php'
	shutil.copyfile(install / 'ops/interlanguage/privatePairSource.php', entry)
	entry.chmod(0o600)
	descriptor = private_root / 'source.json'
	descriptor.write_text(json.dumps({
		'install': str(install), 'settings': str(root / 'fr' / 'LocalSettings.php'),
		'source_wiki': 'ill_ci_fr', 'source_language': 'fr',
		'dependent_wiki': 'ill_ci_en', 'dependent_language': 'en',
		'key_path': str(key_path),
	}, separators=(',', ':')))
	descriptor.chmod(0o600)
	fpm_socket = private_root / 'fpm.sock'
	http_socket = private_root / 'pair.sock'
	fpm = private_root / 'fpm.conf'
	fpm.write_text(f'''[global]
pid = {private_root}/fpm.pid
error_log = {private_root}/fpm.log
daemonize = no
[source]
listen = {fpm_socket}
listen.mode = 0600
listen.backlog = 4
pm = static
pm.max_children = 2
pm.max_requests = 100
request_terminate_timeout = 2s
clear_env = yes
env[WD_INTERLANGUAGE_SOURCE_CONFIG] = {descriptor}
env[CI] = "true"
env[GITHUB_ACTIONS] = "true"
env[WD_INTERLANGUAGE_CACHE_BOUNDARY] = "1"
env[WD_CI_PAIR_SOURCE_TEST] = "fixture-v1"
php_admin_value[output_buffering] = 0
php_admin_flag[display_errors] = off
php_admin_flag[log_errors] = on
php_admin_value[error_log] = {private_root}/php.log
php_admin_flag[opcache.validate_timestamps] = on
php_admin_value[opcache.revalidate_freq] = 0
''')
	nginx = private_root / 'nginx.conf'
	nginx.write_text(f'''worker_processes 1;
master_process off;
daemon off;
pid {private_root}/nginx.pid;
error_log {private_root}/nginx.log error;
events {{ worker_connections 16; }}
http {{
	access_log off;
	limit_conn_zone $server_name zone=private_source:64k;
	client_body_temp_path {private_root}/body;
	proxy_temp_path {private_root}/proxy;
	fastcgi_temp_path {private_root}/fastcgi;
	uwsgi_temp_path {private_root}/uwsgi;
	scgi_temp_path {private_root}/scgi;
	server {{
		listen unix:{http_socket};
		server_name localhost;
		client_max_body_size 4k;
		client_body_buffer_size 4k;
		client_body_timeout 1s;
		client_header_timeout 1s;
		keepalive_timeout 0;
		limit_conn private_source 2;
		location = /wd-interlanguage-pair-v1 {{
			if ($request_method != POST) {{ return 405; }}
			if ($args != "") {{ return 404; }}
			if ($http_transfer_encoding != "") {{ return 400; }}
			if ($http_cookie != "") {{ return 400; }}
			if ($http_authorization != "") {{ return 400; }}
			fastcgi_next_upstream off;
			fastcgi_pass_request_headers off;
			fastcgi_pass_request_body on;
			fastcgi_param SCRIPT_FILENAME {entry};
			fastcgi_param SCRIPT_NAME /wd-interlanguage-pair-v1;
			fastcgi_param REQUEST_URI /wd-interlanguage-pair-v1;
			fastcgi_param REQUEST_METHOD POST;
			fastcgi_param QUERY_STRING "";
			fastcgi_param CONTENT_TYPE $content_type;
			fastcgi_param CONTENT_LENGTH $content_length;
			fastcgi_param SERVER_PROTOCOL HTTP/1.1;
			fastcgi_param SERVER_NAME 127.0.0.1;
			fastcgi_param HTTP_HOST 127.0.0.1:18782;
			fastcgi_param SERVER_PORT 18782;
			fastcgi_param REMOTE_ADDR 127.0.0.1;
			fastcgi_param SERVER_ADDR 127.0.0.1;
			fastcgi_param REDIRECT_STATUS 200;
			fastcgi_connect_timeout 100ms;
			fastcgi_send_timeout 1s;
			fastcgi_read_timeout 1s;
			fastcgi_pass unix:{fpm_socket};
		}}
		location / {{ return 404; }}
	}}
}}
''')
	def start(command, path, log_name):
		with (private_root / log_name).open('wb') as log:
			proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
		private_processes.append(proc)
		deadline = time.monotonic() + 10
		while not path.exists():
			assert proc.poll() is None and time.monotonic() < deadline, 'Private service did not start: ' + log_name
			time.sleep(0.02)
		assert stat.S_ISSOCK(path.stat().st_mode)
		path.chmod(0o600)
		assert proc.poll() is None
	start([os.environ['WD_CI_PRIVATE_FPM'], '-F', '-y', str(fpm)],
		fpm_socket, 'fpm-start.log')
	start([shutil.which('nginx') or '/usr/sbin/nginx', '-p', str(private_root) + '/', '-c', str(nginx)],
		http_socket, 'nginx-start.log')

try:
	# The remaining HTTP/CLI/FPM recipe uses the real production writer.
	# Replace the source's earlier laboratory generation with a new native
	# one; do not claim a row produced during a disabled interval is current.
	writer_flag.touch()
	old_token = register_row(pageid)
	refresh_producer()
	assert register_row(pageid)[0] == 1 and register_row(pageid)[1] != old_token[1]
	assert pair_source(replacement_title) == replacement
	start_private_source()
	assert transport_case('valid', private=True) == replacement_peer, 'Actual private source FPM observation'
	guard_token = register_row(pageid)
	# Exercise the role/config guard independently of register contents and
	# security epoch. No writes occur while this disposable setting is off.
	writer_flag.unlink()
	try:
		assert transport_case('valid', private=True) is None, 'Disabled writer must refuse private source'
		assert register_row(pageid) == guard_token
		assert_approved()
	finally:
		writer_flag.touch()
	assert transport_case('valid', private=True) == replacement_peer
	print('WD_INTERLANGUAGE_PRIVATE_SOURCE_WRITER_GUARD=PASS', flush=True)
	for case in ('wrong-title', 'wrong-key', 'stale-epoch'):
		assert transport_case(case, private=True) is None, case
	assert configuration_withdraw('fr') is True
	assert_withdrawn('fr')
	assert transport_case('valid', private=True) is None
	rotate_pair('fr')
	assert transport_case('valid', private=True) == replacement_peer
	assert all(proc.poll() is None for proc in private_processes)
	print('WD_INTERLANGUAGE_PRIVATE_SOURCE_FPM=PASS', flush=True)
	# Keep earlier wire-level negatives on the independent pipe transport.
	assert transport_case('valid') == replacement_peer
	for case in ('tampered-request', 'duplicate-request', 'tampered-response', 'wrong-title', 'stale-epoch'):
		assert transport_case(case) is None, case
	assert_approved()
	assert configuration_withdraw('fr') is True
	assert_withdrawn('fr')
	assert transport_case('valid') is None, 'Revoked pair must not start transport'
	rotate_pair('fr')
	assert transport_case('valid') == replacement_peer
	assert transport_case('store', private=True) == replacement_peer
	# The authenticated observation is not a lease on the following HTTP
	# request. Test projection correspondence only, never replay authority.
	projection_path = root / 'en' / 'boundary-original-direct-pair.json'
	fd = os.open(projection_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
	with os.fdopen(fd, 'w') as stream:
		json.dump(replacement_peer, stream)
	try:
		for skin in ('vector', 'minerva'):
			facts = observe('en', old_peer_name, skin)
			row, = facts['outputs']
			assert row['pair_projection'] and all(row['pair_projection'].values()), facts
			assert row['ui_binding_state'] == 'native' and row['revision'] == replacement_peer['revision'], facts
			assert row['capture'] is False and row['output_boundary'] is False, facts
			assert row['pair_local_sources'] == [{'pageid': local_template_id, 'revision': local_historical_id,
				'namespace': 10, 'title': local_template_key}], facts
			assert 'Public original local source' in ''.join(facts['content_blocks']), facts
			captured_local_sources = row['pair_local_sources']
			assert facts['final_links'] == ['fr:' + producer_name] and 'fr' in facts['hreflang'], facts
			final = facts['final_output']
			assert final['complete'] and final['mixed_refused'] and final['single_use'] and final['mode'] == 'valid', final
			assert final['witness'] == {'body_sha256': final['body_sha256'],
				'local_sources': row['pair_local_sources']}, (skin, final, facts['alternate_urls'])
			assert facts['hreflang'] == ['en', 'fr'], facts['alternate_urls']
		print('WD_INTERLANGUAGE_ORIGINAL_DIRECT_PAIR_PROJECTION=PASS', flush=True)
		mode_path = root / 'en' / 'boundary-final-output-mode'
		try:
			for mode in ('late-html', 'late-metadata'):
				mode_path.write_text(mode)
				facts = observe('en', old_peer_name, 'vector')
				final = facts['final_output']
				assert final['complete'] and final['mode'] == mode and final['witness'] is None, final
				assert final['mixed_refused'] and final['single_use'], final
				assert facts['hreflang'] == (['de', 'en', 'fr'] if mode == 'late-html' else ['en', 'fr']), facts
		finally:
			mode_path.unlink(missing_ok=True)
		print('WD_INTERLANGUAGE_FINAL_OUTPUT_WITNESS=PASS', flush=True)
		# Unlike the preceding correspondence-only test, retain a real pair
		# lease across authenticated observations BEFORE and AFTER the HTTP
		# render. The HTTP scope itself owns an additional real lease.
		# Private disposable CLI fixture only; not a per-request transport.
		ready.unlink(missing_ok=True)
		release.unlink(missing_ok=True)
		holder = subprocess.Popen(['php', 'maintenance/run.php', 'eval'],
			env=pair_env('en', 'hold'), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
			stderr=subprocess.PIPE, text=True)
		try:
			holder.stdin.write("require getenv('WD_CI_PAIR_NATIVE_FILE');\n")
			holder.stdin.close()
			holder.stdin = None
			deadline = time.monotonic() + 15
			while not ready.is_file():
				assert holder.poll() is None and time.monotonic() < deadline, 'Fresh render holder did not acquire'
				time.sleep(0.02)
			assert configuration_withdraw('fr') is False
			assert configuration_withdraw('en') is False
			for skin, mode in (('vector', 'fresh'), ('minerva', 'fresh'), ('vector', 'fresh-late-html')):
				assert holder.poll() is None
				before = transport_case('valid')
				assert before == replacement_peer
				mode_path.write_text(mode)
				facts = observe('en', old_peer_name, skin)
				after = transport_case('valid')
				assert after == before and holder.poll() is None
				final = facts['final_output']
				assert final['complete'] and final['scope_started'] and final['scope_composed'], (skin, mode, final)
				assert final['scope_closed'] and final['stale_refused'], final
				assert all(facts['outputs'][0]['pair_projection'].values()), facts
				if mode == 'fresh':
					assert final['scope_result'] == {
						'body_sha256': final['body_sha256'], 'local_sources': captured_local_sources,
						'observation': before,
					}, (skin, final)
					assert facts['hreflang'] == ['en', 'fr'], facts
				else:
					assert final['scope_result'] is None and facts['hreflang'] == ['de', 'en', 'fr'], final
			assert_approved()
		finally:
			mode_path.unlink(missing_ok=True)
			release.touch()
			try:
				stdout, stderr = holder.communicate(timeout=10)
			except subprocess.TimeoutExpired:
				holder.kill()
				stdout, stderr = holder.communicate()
				raise
			assert holder.returncode == 0 and 'WD_PAIR_NATIVE true' in stdout, (stdout, stderr)
		# After real revocation, even an identical original output may not
		# start a fresh projection. Do not repair or rotate it in the reader.
		assert configuration_withdraw('fr') is True
		try:
			mode_path.write_text('fresh')
			facts = observe('en', old_peer_name, 'vector')
			final = facts['final_output']
			assert final['complete'] and final['witness'] is not None, final
			assert not final['scope_started'] and not final['scope_composed'] and final['scope_result'] is None, final
			assert transport_case('valid') is None
		finally:
			mode_path.unlink(missing_ok=True)
		assert_withdrawn('fr')
		rotate_pair('fr')
		print('WD_INTERLANGUAGE_CURRENT_PROJECTION_RENDER=PASS', flush=True)
	finally:
		projection_path.unlink()
	# Check the actual original local manifest, not a reconstruction from a
	# later ParserOutput. Real RevDel on the disposable EN historical model.
	def captured_local_public():
		return pair_eval('en',
			"\\MediaWiki\\Extension\\Wikidebates\\Reading\\FileTransclusionWitness::stillPublic( json_decode( getenv( 'WD_CI_LOCAL_SOURCES' ), true, 16, JSON_THROW_ON_ERROR ) )",
			WD_CI_LOCAL_SOURCES=json.dumps(captured_local_sources, separators=(',', ':')))
	assert captured_local_public() is True
	edit_disk('en', local_template_name, '<includeonly>New local source revision</includeonly>')
	live_id, live_revision = local_template_identity()
	assert live_id == local_template_id and live_revision != local_historical_id
	assert captured_local_public() is True
	assert_approved()
	def local_revdel(action):
		result = subprocess.run(['php', 'maintenance/run.php', 'eval'],
			input="require getenv('WD_CI_REVDEL_FILE');\n", text=True,
			env=dict(os.environ, MW_CONFIG_FILE=str(root / 'en' / 'LocalSettings.php'),
				WD_CI_REVDEL_FILE=str(root / 'fr' / 'revdel-fixture.php'),
				WD_CI_REVDEL_ACTION=action, WD_CI_REVDEL_ID=str(local_historical_id),
				WD_CI_REVDEL_DEPENDENCY='2'), capture_output=True, timeout=30)
		assert result.returncode == 0 and 'WD_NATIVE_REVDEL=PASS' in result.stdout, (action, result.stdout, result.stderr)
	local_query = 'SELECT rev_deleted FROM revision WHERE rev_page=' + str(local_template_id) + ' AND rev_id=' + str(local_historical_id)
	local_revdel('hide')
	try:
		assert sql('en', local_query) == '1' and captured_local_public() is False
		assert_withdrawn('en')
	finally:
		local_revdel('show')
	assert sql('en', local_query) == '0' and captured_local_public() is True
	assert_withdrawn('en')
	assert_local_markers()
	print('WD_INTERLANGUAGE_ORIGINAL_LOCAL_SOURCES=PASS', flush=True)
	# Convergence phase: load the complete Core in the actual dependent
	# runtime, with its native ParserAfterParse producer. First use a real
	# graph-independent (neutral) stamp; do not forge a nonempty graph proof
	# or issue a global checkpoint over the unrelated fixture pages.
	rotate_pair('en')
	full_core = root / 'en' / 'boundary-full-core'
	for cache_name in ('boundary-ordinary-graph-cache', 'boundary-native-file-cache'):
		(root / 'en' / cache_name).mkdir(mode=0o700)
	full_core.touch()
	subprocess.run(['php', 'maintenance/run.php', 'update', '--quick'],
		env=dict(os.environ, MW_CONFIG_FILE=str(root / 'en' / 'LocalSettings.php')),
		check=True, timeout=120)
	edit_disk('en', old_peer_name, 'Public full Core neutral source using {{WD cache boundary peer template}}')
	assert pair_eval('en', "\\MediaWiki\\Registration\\ExtensionRegistry::getInstance()->isLoaded( 'Wikidebates' ) && \\MediaWiki\\Extension\\Wikidebates\\ArgumentGraph\\GraphRenderCache::enabled()") is True
	# Real Store and local marker, shared with the native Article reader
	# and all normal invalidation paths. No fixture-specific seal domain.
	real_store = root / 'en' / 'boundary-ordinary-graph-cache'
	assert pair_eval('en', "\\MediaWiki\\Extension\\Wikidebates\\Reading\\FileSecurityFence::rotate( "
		+ "MediaWiki\\MediaWikiServices::getInstance()->getMainConfig()->get('MinervaFileCacheDirectory'), "
		+ "'ill_ci_en', null, str_repeat('d', 64) )") is True
	assert pair_eval('en', "(function () { \\MediaWiki\\Extension\\Wikidebates\\Reading\\ReviewedCacheCoverage::verifyRelease(); return true; })()") is True
	print('WD_INTERLANGUAGE_EXACT_COVERAGE_VALIDATOR_PAIR=PASS', flush=True)
	serve_flag = root / 'en' / 'boundary-serve-pair'
	produce_flag = root / 'en' / 'boundary-produce-pair'
	durable_flag = root / 'en' / 'boundary-durable-pair'
	standard_flag = root / 'en' / 'boundary-standard-pair'
	profile_review = root / 'en' / 'boundary-pair-profile-review'
	publication_veto = root / 'en' / 'boundary-pair-publication-veto'
	reading_flag = root / 'en' / 'boundary-reading-review'
	reading_race = root / 'en' / 'boundary-reading-race'
	reading_root = root / 'en' / 'boundary-reading-cache'
	reading_root.mkdir(mode=0o700, exist_ok=True)
	actual_candidates = {}
	def original_pair_files():
		# Compare the actual compressed payloads and immutable file facts,
		# not an artificial body supplied by a test caller.
		return {str(path): (path.stat().st_ino, path.stat().st_mtime_ns,
			hashlib.sha256(path.read_bytes()).hexdigest())
			for path in real_store.rglob('*.interlanguage.reviewed.cache')}
	def assert_real_hit(skin, candidate, extra_headers=None):
		mode_path.unlink(missing_ok=True)
		projection_path.unlink(missing_ok=True)
		files = original_pair_files()
		assert files, 'Missing atomic source file'
		serve_flag.touch()
		try:
			body, http = boundary_http('en', old_peer_name, skin, native_graph=True, extra_headers=extra_headers)
			assert http['diagnostic'] == 'HIT; source=interlanguage', (skin, http)
			assert http['status'] == 200 and http['cache_control'] == ['private, no-store, max-age=0'], http
			assert http['body_sha256'] == candidate['body_sha256'], (skin, http)
			assert not (root / 'en' / 'boundary-output.json').exists()
			assert not (root / 'en' / 'boundary-final-output.json').exists()
			assert not (root / 'en' / 'real-graph-candidate.json').exists()
			parse_log = root / 'en' / 'boundary-parses.log'
			assert not parse_log.exists() or not any(json.loads(line)['title'] == old_peer_name
				for line in parse_log.read_text().splitlines()), 'Subject parsed on direct HIT'
			assert original_pair_files() == files, 'Original files changed on HIT'
			print('WD_INTERLANGUAGE_ACTUAL_HTTP_HIT=' + skin + ':PASS', flush=True)
		finally:
			serve_flag.unlink(missing_ok=True)
	def assert_pair_refused(reason, extra_headers=None):
		assert not mode_path.exists() and not projection_path.exists()
		files = original_pair_files()
		assert files
		serve_flag.touch()
		try:
			for skin in ('vector', 'minerva'):
				_, http = boundary_http('en', old_peer_name, skin, native_graph=True,
					extra_headers=extra_headers)
				assert http['status'] == 200 and http['cache_control'] == ['private, no-store, max-age=0'], (reason, skin, http)
				assert http['diagnostic'] != 'HIT; source=interlanguage', (reason, skin, http)
				assert not (root / 'en' / 'real-graph-candidate.json').exists()
				assert original_pair_files() == files, (reason, skin, 'refusal rewrote original')
		finally:
			serve_flag.unlink(missing_ok=True)
		print('WD_INTERLANGUAGE_HTTP_REFUSAL=' + reason + ':PASS', flush=True)
	def assert_pair_recovered():
		for skin, candidate in actual_candidates.items():
			assert_real_hit(skin, candidate)
	def assert_autonomous_publication(graph=None, durable=False, shared=False):
		assert not mode_path.exists() and not projection_path.exists()
		assert not (root / 'en' / 'real-graph-candidate.json').exists()
		produce_flag.touch()
		try:
			# A failed transport and a real late output veto may not
			# publish either a new pair or an ordinary copy of its UI.
			files = original_pair_files()
			socket = private_root / 'pair.sock'
			socket.chmod(0o666)
			try:
				assert_pair_refused('automatic-writer-socket')
			finally:
				socket.chmod(0o600)
			assert original_pair_files() == files
			publication_veto.touch()
			try:
				assert_pair_refused('automatic-writer-native-veto')
			finally:
				publication_veto.unlink(missing_ok=True)
			assert original_pair_files() == files
			for skin in ('vector', 'minerva'):
				# This one GET must render and publish. No externally
				# held lease, projection JSON, manual composition mode,
				# CLI publication, test capture or artificial seal.
				before_files = original_pair_files()
				serve_flag.touch()
				try:
					body, http = boundary_http('en', old_peer_name, skin, native_graph=True)
					assert http['status'] == 200 and http['cache_control'] == ['private, no-store, max-age=0'], http
					assert http['diagnostic'] == 'MISS; source=interlanguage', (skin, http)
					assert (root / 'en' / 'boundary-output.json').is_file(), 'No actual original ParserOutput'
					assert not (root / 'en' / 'real-graph-candidate.json').exists()
					assert not (root / 'en' / 'boundary-final-output.json').exists()
					after_files = original_pair_files()
					changed = [path for path, facts in after_files.items() if before_files.get(path) != facts]
					assert len(changed) == 1, (skin, changed)
					entry = json.loads(gzip.decompress(pathlib.Path(changed[0]).read_bytes()))
					assert entry['identity']['skin'] == skin and entry['body'].encode() == body
					key = json.loads(entry['variant'])
					assert key[0] == 'WikidebatesInterlanguageGraphHTML-1' and key[1] == skin and len(key) == 10
					if shared:
						domain = 'minerva-standard-mobile-v1' if skin == 'minerva' else 'wikidebates-standard-vector-v1'
						assert key[7] == [domain] and key[8] == ['effective-language', 'en'], key
					else:
						assert isinstance(key[7], str) and key[8] == 'en', key
					assert entry['retention']['version'] == 3
					assert entry['reviewed_proof']['body_sha256'] == http['body_sha256']
					stamp = entry['reviewed_proof']['stamp']
					assert stamp['epoch'] == (None if graph is None else graph['epoch'])
					if graph is not None:
						deadline = entry['publication_source_expires'] if durable else entry['expires']
						assert deadline <= stamp['valid_until'] <= graph['until'], (deadline, stamp, graph)
						assert {parent_key, debate_key, old_peer_name}.issubset({n['title'] for n in stamp['nodes']})
					if durable:
						assert stamp['version'] == 3 and entry['created'] < entry['publication_source_expires'] < entry['expires']
						assert re.fullmatch(r'[0-9a-f]{32}', entry['retained_generation'])
					else:
						assert 'publication_source_expires' not in entry and 'retained_generation' not in entry
					assert entry['expires'] > time.time()
					candidate = {'body_sha256': http['body_sha256'], 'path': changed[0]}
				finally:
					serve_flag.unlink(missing_ok=True)
				# Same GET with writer still enabled: no new render and
				# no rewrite. The real reader verifies the native MAC.
				assert_real_hit(skin, candidate)
				actual_candidates[skin] = candidate
				print('WD_INTERLANGUAGE_AUTONOMOUS_PUBLICATION=' + skin + ':' +
					('shared-durable' if shared and durable else ('durable' if durable else
						('neutral' if graph is None else 'graph'))) + ':PASS', flush=True)
		finally:
			produce_flag.unlink(missing_ok=True)
			serve_flag.unlink(missing_ok=True)
			publication_veto.unlink(missing_ok=True)
	def real_graph_phase(graph=None):
		ready.unlink(missing_ok=True)
		release.unlink(missing_ok=True)
		holder = subprocess.Popen(['php', 'maintenance/run.php', 'eval'],
			env=pair_env('en', 'hold'), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
			stderr=subprocess.PIPE, text=True)
		try:
			holder.stdin.write("require getenv('WD_CI_PAIR_NATIVE_FILE');\n")
			holder.stdin.close()
			holder.stdin = None
			deadline = time.monotonic() + 15
			while not ready.is_file():
				assert holder.poll() is None and time.monotonic() < deadline, 'Full Core holder did not acquire'
				time.sleep(0.02)
			before = transport_case('valid', private=True)
			assert before is not None and before['source'] == replacement_peer['source'] and before['revision'] != replacement_peer['revision']
			projection_path.write_text(json.dumps(before))
			mode_path.write_text('fresh-graph')
			try:
				if graph is None:
					# Preserve the earlier actual negative admission test.
					mode_path.write_text('fresh-graph-veto')
					veto = observe('en', old_peer_name, 'vector', native_graph=True)
					veto_final = veto['final_output']
					assert veto_final['complete'] and veto_final['scope_composed'], veto_final
					assert veto_final['graph_capture_error'] == 'Real graph store fixture: native public cache veto', veto_final
					assert veto_final['scope_result'] is None and not (root / 'en' / 'real-graph-candidate.json').exists()
					assert veto['graph_http']['diagnostic'] == 'BYPASS; reason=not-public', veto['graph_http']
					assert transport_case('valid', private=True) == before and holder.poll() is None
					print('WD_INTERLANGUAGE_NATIVE_LOCAL_CACHE_VETO=PASS', flush=True)
					mode_path.write_text('fresh-graph')
				for skin in ('vector', 'minerva'):
					assert transport_case('valid', private=True) == before and holder.poll() is None
					facts = observe('en', old_peer_name, skin, native_graph=True)
					assert 'final_output' in facts, (skin, 'missing final buffer', facts['outputs'])
					final = facts['final_output']
					assert final['graph_capture_error'] is None, (skin, final['graph_capture_error'])
					assert facts['graph_http']['diagnostic'] == 'BYPASS; reason=interlanguage-projection', facts['graph_http']
					assert final['complete'] and final['scope_started'] and final['scope_composed'] and final['scope_closed'], final
					candidate = final['scope_result']
					assert candidate is not None and candidate['observation'] == before, (skin, final)
					assert candidate['identity']['skin'] == skin and candidate['identity']['revision'] == before['revision'], candidate
					stamp = candidate['stamp']
					assert stamp['reason'] == 'page-view', candidate
					if graph is None:
						assert stamp['epoch'] is None and stamp['nodes'] == [], candidate
						assert candidate['local_sources'] == [{'pageid': local_template_id, 'revision': live_revision,
							'namespace': 10, 'title': local_template_key}], candidate
						assert 'New local source revision' in ''.join(facts['content_blocks']), facts
					else:
						assert stamp['epoch'] == graph['epoch'] and 0 < stamp['valid_until'] <= graph['until'], candidate
						assert candidate['source_expires'] <= stamp['valid_until'], candidate
						assert {parent_key, debate_key, old_peer_name}.issubset({n['title'] for n in stamp['nodes']}), candidate
						assert 'Argument' in {source['title'] for source in candidate['local_sources']}, candidate
						assert 'WD graph readable summary' in ''.join(facts['content_blocks']), facts
						assert 'wk-graph-navigation-unavailable' not in ''.join(facts['content_blocks']), facts
					assert facts['hreflang'] == ['en', 'fr'], facts
					# Authenticate the source again AND publish under the same
					# continuously held external bilateral lease. The transport
					# helper owns its own additional pair lease through writing.
					assert transport_case('real-store', private=True) == before and holder.poll() is None
					assert_real_hit(skin, candidate)
					actual_candidates[skin] = candidate
					assert holder.poll() is None
					# Restore only the producer fixture for the next fresh skin.
					projection_path.write_text(json.dumps(before))
					mode_path.write_text('fresh-graph')
				print('WD_INTERLANGUAGE_FULL_CORE_ORIGINAL_GRAPH_STAMP=PASS' if graph is None else
					'WD_INTERLANGUAGE_FULL_CORE_NON_NEUTRAL_GRAPH_STAMP=PASS', flush=True)
			finally:
				projection_path.unlink(missing_ok=True)
				mode_path.unlink(missing_ok=True)
		finally:
			release.touch()
			try:
				stdout, stderr = holder.communicate(timeout=10)
			except subprocess.TimeoutExpired:
				holder.kill()
				stdout, stderr = holder.communicate()
				raise
			assert holder.returncode == 0 and 'WD_PAIR_NATIVE true' in stdout, (stdout, stderr)
	try:
		real_graph_phase()
		# A generation-only invalidation while the pair and graph are still
		# eligible must fence both candidates. Do not remove or re-seal them.
		files = original_pair_files()
		assert pair_eval('en', "(function () { wdRealGraphStore()->invalidateIndirect( '" + old_peer_name + "' ); return true; })()") is True
		assert original_pair_files() == files
		assert_pair_refused('indirect-generation')
		assert_autonomous_publication()
		# Author the same reviewed literal models and actual parent chain as
		# Core's argumentGraphRecentDebates native lab. No graph table writes
		# from Python, no reuse of the previous neutral HTML or its stamp.
		wrap = lambda body: '<noinclude>Fixture</noinclude><includeonly>' + body + '</includeonly>'
		edit_disk('en', 'Template:Argument', wrap('{{#argument:render|justifications={{{justifications|}}}|objections={{{objections|}}}|summary={{{summary|}}}}}'))
		edit_disk('en', 'Template:Debate', wrap('{{#debate:render|pro-arguments={{{pro-arguments|}}}|con-arguments={{{con-arguments|}}}}}'))
		for model in ('Pro argument', 'Con argument', 'Justification', 'Objection'):
			edit_disk('en', 'Template:' + model, wrap('{{{page|}}}⟬{{{displayed-title|}}}⟬{{{warnings|}}}⟭'))
		parent_key = 'WD_cache_boundary_graph_parent'
		debate_key = 'WD_cache_boundary_graph_debate'
		edit_disk('en', old_peer_name, '{{Argument|summary=WD graph readable summary}}')
		edit_disk('en', parent_key, '{{Argument|justifications={{Justification|page=' + old_peer_name.replace('_', ' ') + '}}}}')
		edit_disk('en', debate_key, '{{Debate|pro-arguments={{Pro argument|page=' + parent_key.replace('_', ' ') + '}}}}')
		graph = pair_eval('en', 'wdTestPrepareRealGraph()')
		assert graph['inventory'] >= graph['sources'] >= 3 and graph['edges'] >= 2, graph
		print('WD_INTERLANGUAGE_FULL_DISPOSABLE_GRAPH_AUDIT=PASS', flush=True)
		real_graph_phase(graph)
		# Actual HTTP refusal and re-admission of the very same originals:
		# use stable kernel locks without changing any approved epoch.
		local_marker = real_store / ('.wd-file-security-' + hashlib.sha256(b'ill_ci_en').hexdigest() + '.lock')
		for marker, reason in ((pair_marker('ill_ci_fr'), 'source-lease-busy'),
			(pair_marker('ill_ci_en'), 'dependent-lease-busy'), (local_marker, 'local-lease-busy')):
			with marker.open('r+b') as held:
				fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
				assert_pair_refused(reason)
			assert_pair_recovered()
		socket = private_root / 'pair.sock'
		socket.chmod(0o666)
		try:
			assert_pair_refused('socket-permission')
		finally:
			socket.chmod(0o600)
		assert_pair_recovered()
		assert_pair_refused('request-veto', {'X-Requested-With': 'XMLHttpRequest'})
		assert_pair_recovered()
		# Ordinary source edit with unchanged positive native mapping.
		# Both leases/epochs are still approved; it is the authenticated
		# source revision that must reject the old original, not a local
		# generation bump or a fabricated source failure.
		previous = transport_case('valid', private=True)
		assert previous is not None
		files = original_pair_files()
		edit_disk('fr', producer_name, 'New source revision, same direct pair [[en:WD cache boundary producer peer old]]')
		current = transport_case('valid', private=True)
		assert current is not None and current['source']['revision'] != previous['source']['revision']
		assert current['pageid'] == previous['pageid'] and current['revision'] == previous['revision']
		assert_approved()
		assert original_pair_files() == files
		assert_pair_refused('source-revision')
		assert_autonomous_publication(graph)
		# Newly published durable originals only. Do not edit the existing
		# cache files, MAC, source expiry, graph stamp or graph epoch.
		short = pair_eval('en', "wdTestShortenRealGraph( '" + old_peer_name + "', " +
			str(graph['epoch']) + ', ' + str(graph['until']) + ' )')
		assert time.time() < short <= graph['until']
		durable_graph = dict(graph, until=short)
		durable_flag.touch()
		try:
			assert_autonomous_publication(durable_graph, durable=True)
			exact_candidates = dict(actual_candidates)
			exact_files = original_pair_files()
			# Independently approved standard profiles have their own keys.
			# The exact files never become aliases or get re-signed.
			standard_flag.touch()
			profile_review.touch()
			assert_autonomous_publication(durable_graph, durable=True, shared=True)
			shared_candidates = dict(actual_candidates)
			files = original_pair_files()
			assert len(files) == 4 and all(files.get(path) == facts for path, facts in exact_files.items())
			entries = [json.loads(gzip.decompress(pathlib.Path(path).read_bytes())) for path in files]
			assert {entry['identity']['skin'] for entry in entries} == {'vector', 'minerva'}
			assert all(entry['publication_source_expires'] <= short for entry in entries)
			alternate = {
				'vector': {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Gecko/20100101 Firefox/133.0',
					'Accept-Language': 'en-US,en;q=0.9'},
				'minerva': {'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 Version/17.6 Mobile/15E148 Safari/604.1',
					'Accept-Language': 'en-US,en;q=0.9'},
			}
			def assert_both_profiles():
				standard_flag.unlink(missing_ok=True)
				try:
					for skin, candidate in exact_candidates.items():
						assert_real_hit(skin, candidate)
				finally:
					standard_flag.touch()
				for skin, candidate in shared_candidates.items():
					assert_real_hit(skin, candidate)
					assert_real_hit(skin, candidate, alternate[skin])
				assert original_pair_files() == files
			assert_both_profiles()
			print('WD_INTERLANGUAGE_STANDARD_SHARED_KEYS=PASS', flush=True)
			def assert_maintenance_hits(expected):
				# Actual canonical maintenance path, not a synthetic HTTP
				# request or a special fixture reader. Neither its selection
				# nor its refusal may initialize or rewrite any pair file.
				before_files = original_pair_files()
				serve_flag.touch()
				produce_flag.touch()
				try:
					result = pair_eval('en', ' '.join(r"""(function () {
						$t = \MediaWiki\Title\Title::makeTitle( NS_MAIN, 'WD_cache_boundary_producer_peer_old' );
						$p = \MediaWiki\Extension\Wikidebates\Reading\AnonymousCacheSafety::forTitle( $t );
						if ( !$p ) { throw new RuntimeException( 'No canonical subject' ); }
						$lookup = static fn ( string $skin, string $ua ): bool =>
							\MediaWiki\Extension\Wikidebates\Reading\GraphHtmlCache::prewarmLocalHit(
								$t, $p['pageId'], $p['revisionId'], $p['touched'], $skin, $t->getFullURL(), $ua );
						return [
							'vector' => $lookup( 'vector', \MediaWiki\Extension\Wikidebates\Reading\VectorCacheEligibility::REVIEWED_DESKTOP_UA ),
							'android' => $lookup( 'minerva', \MediaWiki\Extension\MinervaFileCache\Prewarm::userAgent( 'android' ) ),
							'iphone' => $lookup( 'minerva', \MediaWiki\Extension\MinervaFileCache\Prewarm::userAgent( 'iphone' ) ),
						];
					})()""".splitlines()))
					assert result == dict.fromkeys(('vector', 'android', 'iphone'), expected), result
					assert original_pair_files() == before_files
				finally:
					produce_flag.unlink(missing_ok=True)
					serve_flag.unlink(missing_ok=True)
			assert_maintenance_hits(True)
			# Ordinary standard profile approval alone cannot authorize
			# a foreign-bearing response or an exact predecessor alias.
			profile_review.unlink()
			produce_flag.touch()
			try:
				assert_pair_refused('shared-profile-review-withdrawn')
			finally:
				produce_flag.unlink(missing_ok=True)
				profile_review.touch()
			assert_pair_refused('shared-profile-device-override', {'X-Device-Type': 'unreviewed'})
			profile_review.unlink()
			try:
				assert_maintenance_hits(False)
			finally:
				profile_review.touch()
			assert_both_profiles()
			print('WD_INTERLANGUAGE_STANDARD_PROFILE_REFUSALS=PASS', flush=True)
			# Temporary withdrawal of the independent approval: no serving
			# and no overwrite even with the ordinary publisher still enabled.
			durable_flag.unlink()
			produce_flag.touch()
			try:
				assert_pair_refused('durable-approval-withdrawn-shared')
				standard_flag.unlink()
				try:
					assert_pair_refused('durable-approval-withdrawn')
				finally:
					standard_flag.touch()
			finally:
				produce_flag.unlink(missing_ok=True)
				durable_flag.touch()
			assert original_pair_files() == files
			assert_both_profiles()
			# Natural lapse of the actual original native proof. No forged
			# timestamps, re-signing or artificial modification of payloads.
			delay = max(0, short - time.time() + 1)
			assert delay <= 21, delay
			time.sleep(delay)
			assert all(entry['publication_source_expires'] < time.time() < entry['expires'] for entry in entries)
			assert pair_eval('en', "\\MediaWiki\\Extension\\Wikidebates\\ArgumentGraph\\GraphReadReview::currentEpochMatches( '" +
				entries[0]['identity']['contract'] + "', " + str(graph['epoch']) + ', ' + str(short) + ' )') is False
			assert_both_profiles()
			assert original_pair_files() == files
			assert_maintenance_hits(True)
			print('WD_INTERLANGUAGE_DURABLE_SHARED_SOURCE_DEADLINE=PASS', flush=True)
			print('WD_INTERLANGUAGE_DURABLE_SOURCE_DEADLINE=PASS', flush=True)
			# Native JSON MISS then HIT after the original source deadline.
			# Neither request may use an API parser fallback to get its fragment.
			def reading_facts():
				return {str(path): (path.stat().st_ino, path.stat().st_mtime_ns,
					hashlib.sha256(path.read_bytes()).hexdigest())
					for path in reading_root.rglob('*.interlanguage.cache')}
			def reading_http(expected=None, *, reject=False):
				for trace in boundary_traces:
					(root / 'en' / trace).unlink(missing_ok=True)
				params = {'action': 'wikidebatesreading', 'page': old_peer_name.replace('_', ' '),
					'format': 'json', 'formatversion': '2', 'uselang': 'en'}
				request = urllib.request.Request(f'http://127.0.0.1:{ports["en"]}/api.php?' +
					urllib.parse.urlencode(params), headers={'Accept-Language': 'en'})
				serve_flag.touch()
				try:
					with urllib.request.urlopen(request, timeout=30) as response:
						body = response.read()
						diagnostic = response.headers.get('X-Wikidebates-Reading-Cache')
						cache = response.headers.get('Cache-Control', '')
					data = json.loads(body)
					assert diagnostic == expected, (diagnostic, expected, list(data), data.get('error', {}).get('code'))
					if reject:
						assert 'wikidebatesreading' not in data and ('error' in data or 'errors' in data), list(data)
						return None
					if expected is None:
						return data.get('wikidebatesreading')
					assert 'private' in cache and ('max-age=0' in cache or 'no-store' in cache), cache
					result = data['wikidebatesreading']
					assert set(result) == {'title', 'pageid', 'revid', 'html', 'source'}, list(result)
					assert result['title'] == old_peer_name.replace('_', ' ') and result['pageid'] > 0 and result['revid'] > 0
					assert 'WD graph readable summary' in result['html'], 'Wrong extracted argument'
					assert result['source'] == ('fragment-cache' if expected.startswith('HIT') else 'vector-file')
					parse_log = root / 'en' / 'boundary-parses.log'
					assert not parse_log.exists() or not any(json.loads(line)['title'] == old_peer_name
						for line in parse_log.read_text().splitlines()), 'Reading reparsed subject'
					return result
				finally:
					serve_flag.unlink(missing_ok=True)
			reading_flag.touch()
			assert not reading_facts()
			reading_first = reading_http('MISS; source=interlanguage')
			reading_original = reading_facts()
			assert len(reading_original) == 1
			reading_entry = json.loads(gzip.decompress(pathlib.Path(next(iter(reading_original))).read_bytes()))
			assert reading_entry['body'] == reading_first['html'] and reading_entry['expires'] <= reading_entry['metadata']['_interlanguage_html']['file_expires']
			assert reading_entry['metadata']['_interlanguage_html']['source_expires'] < time.time()
			# The original HTML file may be absent entirely on a fragment HIT.
			# Move, do not rewrite, the disposable originals and restore them.
			moved = []
			try:
				for path in files:
					original = pathlib.Path(path)
					hidden = original.with_name(original.name + '.reading-hit-control')
					original.rename(hidden)
					moved.append((hidden, original))
				assert not original_pair_files()
				reading_hit = reading_http('HIT; source=interlanguage')
				assert reading_hit['html'] == reading_first['html']
				assert reading_facts() == reading_original
			finally:
				for hidden, original in moved:
					hidden.rename(original)
			assert original_pair_files() == files
			print('WD_INTERLANGUAGE_READING_NATIVE_MISS_HIT=PASS', flush=True)
			# Separate disposable store for the actual nightly CLI job. The
			# native API original remains untouched throughout this control.
			cli_flag = root / 'en' / 'boundary-reading-cli-store'
			cli_root = root / 'en' / 'boundary-reading-cli-cache'
			cli_root.mkdir(mode=0o700, exist_ok=True)
			def cli_facts():
				return {str(path): (path.stat().st_ino, path.stat().st_mtime_ns,
					hashlib.sha256(path.read_bytes()).hexdigest())
					for path in cli_root.rglob('*.interlanguage.cache')}
			def reading_job(expected):
				for trace in boundary_traces:
					(root / 'en' / trace).unlink(missing_ok=True)
				serve_flag.touch()
				try:
					result = pair_eval('en', r"(function () { $t = \MediaWiki\Title\Title::newFromText( 'WD cache boundary producer peer old' ); $job = new \MediaWiki\Extension\Wikidebates\Reading\WarmFragmentsJob( $t ); return ['ok' => $job->run(), 'preparation' => $job->getPreparation()]; })()")
					assert result == {'ok': True, 'preparation': expected}, result
					parse_log = root / 'en' / 'boundary-parses.log'
					assert not parse_log.exists() or not any(json.loads(line)['title'] == old_peer_name
						for line in parse_log.read_text().splitlines()), 'Reading CLI reparsed subject'
				finally:
					serve_flag.unlink(missing_ok=True)
			cli_flag.touch()
			try:
				assert not cli_facts()
				reading_job({'status': 'created', 'source': 'vector-file'})
				cli_original = cli_facts()
				assert len(cli_original) == 1
				assert reading_http('HIT; source=interlanguage')['html'] == reading_first['html']
				moved = []
				try:
					for path in files:
						original = pathlib.Path(path)
						hidden = original.with_name(original.name + '.reading-cli-hit-control')
						original.rename(hidden)
						moved.append((hidden, original))
					reading_job({'status': 'already-valid', 'source': 'fragment-cache'})
					assert cli_facts() == cli_original
				finally:
					for hidden, original in moved:
						hidden.rename(original)
				assert original_pair_files() == files
			finally:
				cli_flag.unlink(missing_ok=True)
			assert reading_facts() == reading_original
			print('WD_INTERLANGUAGE_READING_CLI_PREWARM=PASS', flush=True)
			# Passive measurement must agree with the actual native readers,
			# count only joint admission, and never prepare missing files.
			def coverage_probe(sample=False):
				for trace in boundary_traces:
					(root / 'en' / trace).unlink(missing_ok=True)
				serve_flag.touch()
				produce_flag.touch()
				try:
					result = pair_eval('en', 'wdTestObservePairCoverage(' + ('true' if sample else 'false') + ')')
					assert original_pair_files() == files and reading_facts() == reading_original
					parse_log = root / 'en' / 'boundary-parses.log'
					assert not parse_log.exists() or not parse_log.read_text(), 'Passive coverage parsed a page'
					return result
				finally:
					produce_flag.unlink(missing_ok=True)
					serve_flag.unlink(missing_ok=True)
			def assert_joint_coverage(result):
				assert result['states'] == dict.fromkeys(('vector', 'minerva', 'reading'), 'admitted'), result
				assert result['durability'] == {'vector': 'independent-elapsed', 'minerva': 'independent-elapsed',
					'reading': 'derived-after-source'}, result
				assert result['joint'] == 'all-admitted' and result['durable_joint'] == {
					'all-durable': True, 'all-durable-source-elapsed': True}, result
			coverage = coverage_probe(sample=True)
			assert_joint_coverage(coverage)
			assert coverage['sample']['complete'] and coverage['sample']['mobile_profile'] == 'standard', coverage
			group = coverage['sample']['groups']['arguments']
			assert group['durable_joint']['all-durable-source-elapsed'] >= 1, coverage
			# A held Reading generation lock is uncertain, not a durable HIT.
			reading_path = pathlib.Path(next(iter(reading_original)))
			with (reading_path.parent / 'page.lock').open('rb') as held:
				fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
				blocked = coverage_probe()
				assert blocked['states']['reading'] == 'unavailable' and blocked['joint'] == 'uncertain', blocked
				assert not blocked['durable_joint']['all-durable'], blocked
			assert_joint_coverage(coverage_probe())
			print('WD_INTERLANGUAGE_PASSIVE_JOINT_COVERAGE=PASS', flush=True)
			# Use the actual MediaWiki purge and deferred-update path; the
			# independently approved policy makes this an indirect touch.
			query = "SELECT CONCAT(page_latest,':',page_touched) FROM page WHERE page_namespace=0 AND page_title='" + old_peer_name + "'"
			before_touch = sql('en', query)
			assert pair_eval('en', "(function () { $s = \\MediaWiki\\MediaWikiServices::getInstance(); " +
				"$p = $s->getWikiPageFactory()->newFromTitle( \\MediaWiki\\Title\\Title::makeTitle( NS_MAIN, '" + old_peer_name + "' ) ); " +
				"$ok = $p->doPurge(); \\DeferredUpdates::doUpdates(); " +
				"$s->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ ); return $ok; })()") is True
			after_touch = sql('en', query)
			assert before_touch != after_touch and before_touch.split(':')[0] == after_touch.split(':')[0]
			assert original_pair_files() == files
			assert_both_profiles()
			assert_maintenance_hits(True)
			print('WD_INTERLANGUAGE_DURABLE_SHARED_INDIRECT_TOUCH=PASS', flush=True)
			# Purge must retain the exact fragment. Temporary socket or profile
			# refusal cannot rewrite it; restore and re-admit the same bytes.
			assert reading_http('HIT; source=interlanguage')['html'] == reading_first['html']
			assert reading_facts() == reading_original
			reading_race.touch()
			try:
				reading_http(None, reject=True)
			finally:
				reading_race.unlink(missing_ok=True)
			assert reading_facts() == reading_original
			assert reading_http('HIT; source=interlanguage')['html'] == reading_first['html']
			print('WD_INTERLANGUAGE_READING_NATIVE_SERIALIZATION_RACE=PASS', flush=True)
			socket.chmod(0o666)
			try:
				reading_http()
			finally:
				socket.chmod(0o600)
			assert reading_facts() == reading_original
			assert reading_http('HIT; source=interlanguage')['html'] == reading_first['html']
			profile_review.unlink()
			try:
				reading_http()
			finally:
				profile_review.touch()
			assert reading_facts() == reading_original
			assert reading_http('HIT; source=interlanguage')['html'] == reading_first['html']
			print('WD_INTERLANGUAGE_READING_NATIVE_DURABILITY=PASS', flush=True)
			assert_joint_coverage(coverage_probe())
			socket.chmod(0o666)
			try:
				assert_maintenance_hits(False)
				assert not coverage_probe()['durable_joint']['all-durable']
			finally:
				socket.chmod(0o600)
			assert_maintenance_hits(True)
			print('WD_INTERLANGUAGE_CANONICAL_PREWARM=PASS', flush=True)
			print('WD_INTERLANGUAGE_DURABLE_NATIVE_INDIRECT_TOUCH=PASS', flush=True)
			# A live global graph quarantine must still refuse both original
			# graph-bearing files, even though their file deadlines are live.
			assert pair_eval('en', 'wdTestQuarantineRealGraph()') is True
			assert_pair_refused('durable-graph-quarantine-shared')
			assert_maintenance_hits(False)
			reading_http()
			assert reading_facts() == reading_original
			assert not coverage_probe()['durable_joint']['all-durable']
			print('WD_INTERLANGUAGE_PASSIVE_COVERAGE_REFUSALS=PASS', flush=True)
			print('WD_INTERLANGUAGE_READING_NATIVE_QUARANTINE=PASS', flush=True)
			standard_flag.unlink()
			assert_pair_refused('durable-graph-quarantine')
			assert original_pair_files() == files
		finally:
			reading_flag.unlink(missing_ok=True)
			reading_race.unlink(missing_ok=True)
			standard_flag.unlink(missing_ok=True)
			profile_review.unlink(missing_ok=True)
			durable_flag.unlink(missing_ok=True)
		print('WD_INTERLANGUAGE_ORDINARY_PUBLICATION_ISOLATION=PASS', flush=True)
	finally:
		serve_flag.unlink(missing_ok=True)
		produce_flag.unlink(missing_ok=True)
		durable_flag.unlink(missing_ok=True)
		standard_flag.unlink(missing_ok=True)
		profile_review.unlink(missing_ok=True)
		publication_veto.unlink(missing_ok=True)

	# Exercise the central role with full Core AFTER the dependent tests.
	# Explicit native links in the local ParserOutput are not foreign DB
	# payloads. Do not force them through the dependent positive-pair format.
	# Supplemental additions from the actual central LanguageLinks hook must
	# still prevent ordinary V3 publication; no blanket module exemption.
	fr_root = root / 'fr'
	fr_full = fr_root / 'boundary-full-core'
	for cache_name in ('boundary-ordinary-graph-cache', 'boundary-native-file-cache',
		'boundary-reading-cache'):
		(fr_root / cache_name).mkdir(mode=0o700, exist_ok=True)
	fr_full.touch()
	fr_standard = fr_root / 'boundary-standard-pair'
	fr_standard.touch()
	fr_short_parser = fr_root / 'boundary-fr-short-parser'
	try:
		subprocess.run(['php', 'maintenance/run.php', 'update', '--quick'],
			env=dict(os.environ, MW_CONFIG_FILE=str(fr_root / 'LocalSettings.php')),
			check=True, timeout=120)
		assert pair_eval('fr', r"\MediaWiki\Registration\ExtensionRegistry::getInstance()->isLoaded( 'Interlanguage' ) && \MediaWiki\Registration\ExtensionRegistry::getInstance()->isLoaded( 'Wikidebates' ) && \MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphRenderCache::enabled()") is True
		assert pair_eval('fr', r"\MediaWiki\Extension\Wikidebates\Reading\FileSecurityFence::rotate( \MediaWiki\MediaWikiServices::getInstance()->getMainConfig()->get('MinervaFileCacheDirectory'), 'ill_ci_fr', null, str_repeat('d', 64) )") is True
		assert pair_eval('fr', r"(function () { \MediaWiki\Extension\Wikidebates\Reading\ReviewedCacheCoverage::verifyRelease(); return true; })()") is True
		fr_store = fr_root / 'boundary-ordinary-graph-cache'
		def central_files(subject):
			digest = hashlib.sha256(subject.encode()).hexdigest()
			return {str(path): (path.stat().st_ino, path.stat().st_mtime_ns,
				hashlib.sha256(path.read_bytes()).hexdigest())
				for path in fr_store.glob('*/' + digest[:2] + '/' + digest + '/*.reviewed.cache')}
		def central_http(subject, skin, expected):
			body, http = boundary_http('fr', subject, skin, native_graph=True)
			assert http['status'] == 200 and http['cache_control'] == ['private, no-store, max-age=0'], http
			assert http['diagnostic'] == expected, (subject, skin, http)
			assert b'WD central public fixture' in body
			if expected == 'HIT':
				log = fr_root / 'boundary-parses.log'
				assert not log.exists() or not any(json.loads(line)['title'] == subject
					for line in log.read_text().splitlines()), 'Central HIT parsed subject'
			return body
		fr_subjects = {
			'WD_cache_boundary_fr_native_none': '',
			'WD_cache_boundary_fr_native_one': '[[en:WD central native peer]]',
			'WD_cache_boundary_fr_native_multiple': '[[en:WD central native peer]][[de:WD central native peer]]',
		}
		fr_originals = {}
		for subject, links in fr_subjects.items():
			edit_disk('fr', subject, 'WD central public fixture\n\n== Summary ==\nText\n\n== Parent debates ==\n' + links)
			assert not central_files(subject)
			for skin in ('vector', 'minerva'):
				central_http(subject, skin, 'MISS')
				facts = json.loads((fr_root / 'boundary-output.json').read_text())
				assert len(facts['outputs']) == 1 and facts['outputs'][0]['output_boundary'] is True, facts
				assert not facts['outputs'][0]['module'], facts
			original = central_files(subject)
			assert len(original) == 2, original
			for path in original:
				entry = json.loads(gzip.decompress(pathlib.Path(path).read_bytes()))
				assert entry['identity']['format'] == 'WikidebatesReviewedGraphHTML-1', entry['identity']
				assert entry['retention']['version'] == 3 and entry['expires'] > entry['publication_source_expires'], subject
				assert entry['reviewed_proof']['stamp']['epoch'] is None, subject
			for skin in ('vector', 'minerva'):
				central_http(subject, skin, 'HIT')
			assert central_files(subject) == original
			fr_originals[subject] = original
		print('WD_INTERLANGUAGE_CENTRAL_NATIVE_DURABLE=PASS', flush=True)
		# This is a deliberately different source: a real central supplemental
		# row added in the disposable DB, not a native link in ParserOutput.
		supplemental = 'WD_cache_boundary_fr_supplemental'
		edit_disk('fr', supplemental, 'WD central public fixture supplemental')
		pid = int(sql('fr', "SELECT page_id FROM page WHERE page_namespace=0 AND page_title='" + supplemental + "'"))
		assert pid > 0
		sql('fr', "INSERT INTO interlanguage_links (ill_from,ill_lang,ill_title) VALUES (" +
			str(pid) + ",'en','WD central supplemental peer')")
		try:
			for skin in ('vector', 'minerva'):
				body, http = boundary_http('fr', supplemental, skin, native_graph=True)
				assert http['status'] == 200 and http['diagnostic'] != 'HIT', http
				facts = json.loads((fr_root / 'boundary-output.json').read_text())
				assert len(facts['outputs']) == 1 and facts['outputs'][0]['links'] == [] and facts['outputs'][0]['output_boundary'] is False, facts
			for path in central_files(supplemental):
				entry = json.loads(gzip.decompress(pathlib.Path(path).read_bytes()))
				assert 'retention' not in entry and 'publication_source_expires' not in entry, 'Unwitnessed supplemental output acquired durable seal'
			for subject, original in fr_originals.items():
				assert central_files(subject) == original
			print('WD_INTERLANGUAGE_CENTRAL_SUPPLEMENTAL_REFUSAL=PASS', flush=True)
		finally:
			sql('fr', 'DELETE FROM interlanguage_links WHERE ill_from=' + str(pid))

		# Extend the ordinary central path to a graph-dependent argument and
		# its real Reading fragment. Reuse the audited native graph builder,
		# not an invented neutral stamp or copied EN proof.
		edit_disk('fr', 'Template:Argument', wrap('{{#argument:render|justifications={{{justifications|}}}|objections={{{objections|}}}|summary={{{summary|}}}}}'))
		edit_disk('fr', 'Template:Débat', wrap('{{#debate:render|pro-arguments={{{arguments-pour|}}}|con-arguments={{{arguments-contre|}}}}}'))
		for model in ('Argument pour', 'Argument contre', 'Justification', 'Objection'):
			edit_disk('fr', 'Template:' + model, wrap('{{{page|}}}⟬{{{titre-affiché|}}}⟬{{{avertissements|}}}⟭'))
		fr_argument = 'WD_cache_boundary_fr_graph_argument'
		fr_parent = 'WD_cache_boundary_fr_graph_parent'
		fr_debate = 'WD_cache_boundary_fr_graph_debate'
		edit_disk('fr', fr_argument, '{{Argument|summary=WD central public fixture graph summary}}\n[[en:WD central native graph peer]]')
		edit_disk('fr', fr_parent, '{{Argument|justifications={{Justification|page=' + fr_argument.replace('_', ' ') + '}}}}')
		edit_disk('fr', fr_debate, '{{Débat|arguments-pour={{Argument pour|page=' + fr_parent.replace('_', ' ') + '}}}}')
		fr_graph = pair_eval('fr', 'wdTestPrepareRealGraph()')
		assert fr_graph['inventory'] >= fr_graph['sources'] >= 3 and fr_graph['edges'] >= 2, fr_graph
		fr_short_parser.touch()
		fr_short = pair_eval('fr', "wdTestShortenRealGraph('" + fr_argument + "'," +
			str(fr_graph['epoch']) + ',' + str(fr_graph['until']) + ')')
		assert time.time() < fr_short <= fr_graph['until']
		for skin in ('vector', 'minerva'):
			central_http(fr_argument, skin, 'MISS')
		fr_html = central_files(fr_argument)
		assert len(fr_html) == 2, fr_html
		fr_entries = [json.loads(gzip.decompress(pathlib.Path(path).read_bytes())) for path in fr_html]
		for entry in fr_entries:
			assert entry['retention']['version'] == 3 and entry['expires'] > fr_short, fr_argument
			assert entry['reviewed_proof']['stamp']['epoch'] == fr_graph['epoch']
			assert entry['created'] < entry['publication_source_expires'] < entry['expires'], fr_argument
		# Two independent clocks: native ParserOutput expiry and graph
		# checkpoint. Prove BOTH really elapsed, with bounded native TTL.
		fr_native_deadline = max(entry['publication_source_expires'] for entry in fr_entries)
		fr_graph_deadline = max(entry['reviewed_proof']['stamp']['valid_until'] for entry in fr_entries)
		fr_last = max(fr_native_deadline, fr_graph_deadline, fr_short)
		delay = max(0, fr_last - time.time() + 1)
		assert delay <= 40, (delay, fr_native_deadline, fr_graph_deadline, fr_short)
		time.sleep(delay)
		assert all(entry['publication_source_expires'] < time.time() < entry['expires'] for entry in fr_entries)
		assert pair_eval('fr', "\\MediaWiki\\Extension\\Wikidebates\\ArgumentGraph\\GraphReadReview::currentEpochMatches('" +
			fr_entries[0]['identity']['contract'] + "'," + str(fr_graph['epoch']) + "," + str(fr_short) + ")") is False
		for skin in ('vector', 'minerva'):
			central_http(fr_argument, skin, 'HIT')
		assert central_files(fr_argument) == fr_html
		fr_reading_root = fr_root / 'boundary-reading-cache'
		def central_reading_facts():
			digest = hashlib.sha256(fr_argument.encode()).hexdigest()
			return {str(path): (path.stat().st_ino, path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
				for path in fr_reading_root.glob('*/' + digest[:2] + '/' + digest + '/*.cache')}
		def central_reading(expected):
			for trace in boundary_traces:
				(fr_root / trace).unlink(missing_ok=True)
			params = {'action': 'wikidebatesreading', 'page': fr_argument.replace('_', ' '),
				'format': 'json', 'formatversion': '2', 'uselang': 'fr'}
			req = urllib.request.Request(f'http://127.0.0.1:{ports["fr"]}/api.php?' +
				urllib.parse.urlencode(params), headers={'Accept-Language': 'fr'})
			with urllib.request.urlopen(req, timeout=30) as response:
				data = json.loads(response.read())
				assert 'private' in response.headers.get('Cache-Control', ''), response.headers.get('Cache-Control')
			result = data['wikidebatesreading']
			assert set(result) == {'title', 'pageid', 'revid', 'html', 'source'}, list(result)
			assert result['source'] == expected and 'WD central public fixture graph summary' in result['html'], result['source']
			log = fr_root / 'boundary-parses.log'
			assert not log.exists() or not any(json.loads(line)['title'] == fr_argument
				for line in log.read_text().splitlines()), 'Central Reading parsed subject'
			return result
		assert not central_reading_facts()
		fr_first = central_reading('vector-file')
		fr_reading = central_reading_facts()
		assert len(fr_reading) == 1
		fr_fragment = json.loads(gzip.decompress(pathlib.Path(next(iter(fr_reading))).read_bytes()))
		assert fr_fragment['retention']['version'] == 3 and fr_fragment['body'] == fr_first['html']
		fr_source = next(entry for entry in fr_entries if entry['identity']['skin'] == 'vector')
		fr_proof = fr_fragment['metadata']['_graph_html']
		assert fr_proof['retained_html']['source_expires'] == fr_source['publication_source_expires'] < fr_fragment['created']
		assert fr_proof['retained_html']['source_mac'] == fr_source['retention']['mac']
		assert fr_proof['source_sha256'] == fr_source['reviewed_proof']['body_sha256']
		assert fr_proof['expires'] == fr_source['expires'] and fr_fragment['expires'] <= fr_proof['expires']
		# Independent actual API replay with all source HTML files absent.
		fr_moved = []
		try:
			for path in fr_html:
				original = pathlib.Path(path)
				hidden = original.with_name(original.name + '.fr-reading-control')
				original.rename(hidden)
				fr_moved.append((hidden, original))
			assert not central_files(fr_argument)
			assert central_reading('fragment-cache')['html'] == fr_first['html']
		finally:
			for hidden, original in fr_moved:
				hidden.rename(original)
		assert central_files(fr_argument) == fr_html and central_reading_facts() == fr_reading
		fr_coverage = pair_eval('fr', "wdTestObservePairCoverage(false,'" + fr_argument + "')")
		assert fr_coverage['states'] == dict.fromkeys(('vector', 'minerva', 'reading'), 'admitted'), fr_coverage
		assert fr_coverage['durability'] == {'vector': 'independent-elapsed', 'minerva': 'independent-elapsed',
			'reading': 'derived-after-source'}, fr_coverage
		assert fr_coverage['durable_joint'] == {'all-durable': True, 'all-durable-source-elapsed': True}, fr_coverage
		assert central_files(fr_argument) == fr_html and central_reading_facts() == fr_reading
		print('WD_INTERLANGUAGE_CENTRAL_GRAPH_READING_JOINT=PASS', flush=True)
	finally:
		fr_short_parser.unlink(missing_ok=True)
		fr_standard.unlink(missing_ok=True)
		fr_full.unlink(missing_ok=True)

	# Exercise the exact existing dependent policies for three mapping shapes.
	# These are neutral pages, independent of the earlier quarantined graph.
	# No-match/ambiguity contain no foreign bytes: ordinary historical file
	# admission is not a claim that the current mapping remains absent.
	# A positive multi-language group is outside the direct-pair proof.
	no_match = 'WD_cache_boundary_durable_absent'
	ambiguous = 'WD_cache_boundary_durable_ambiguous'
	group = 'WD_cache_boundary_durable_group'
	group_source = 'WD_cache_boundary_durable_group_source'
	for suffix in ('one', 'two'):
		edit_disk('fr', 'WD_cache_boundary_durable_ambiguous_' + suffix,
			'Central candidate [[en:WD cache boundary durable ambiguous]]')
	edit_disk('fr', group_source,
		'Central group [[en:WD cache boundary durable group]][[de:WD cache boundary durable group german]]')
	for subject in (no_match, ambiguous, group):
		edit_disk('en', subject, 'WD dependent public fixture')
	assert inspect('durable absent') == {'state': 'no-match'}
	assert inspect('durable ambiguous') == {'state': 'ambiguous-native'}
	mapping = inspect('durable group')
	assert mapping['state'] == 'native' and sorted(row['lang'] for row in mapping['links']) == ['de', 'fr'], mapping
	group_id = int(sql('fr', "SELECT page_id FROM page WHERE page_namespace=0 AND page_title='" + group_source + "'"))
	assert group_id > 0
	assert pair_eval('fr', "InterlanguageDirectPairObservation::source(" + str(group_id) +
		", 'en', '" + group + "')") is None
	def dependent_files(subject):
		digest = hashlib.sha256(subject.encode()).hexdigest()
		return {str(path): (path.stat().st_ino, path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
			for path in real_store.glob('*/' + digest[:2] + '/' + digest + '/*.reviewed.cache')}
	for flag in (serve_flag, produce_flag, durable_flag, standard_flag, profile_review):
		flag.touch()
	try:
		for subject, state in ((no_match, 'no-match'), (ambiguous, 'ambiguous-native')):
			assert not dependent_files(subject)
			for skin in ('vector', 'minerva'):
				facts = observe('en', subject, skin, native_graph=True)
				origin_state(facts, {state})
				assert_binding(facts, {'no-match'} if state == 'no-match' else {None})
				row, = facts['outputs']
				assert row['capture'] and row['output_boundary'] and not row['module'], facts
				assert not row['links'] and not facts['final_links'], facts
				assert facts['graph_http']['diagnostic'] == 'MISS', facts['graph_http']
			original = dependent_files(subject)
			assert len(original) == 2, original
			for path in original:
				entry = json.loads(gzip.decompress(pathlib.Path(path).read_bytes()))
				assert entry['identity']['format'] == 'WikidebatesReviewedGraphHTML-1', entry['identity']
				assert entry['retention']['version'] == 3 and entry['expires'] > entry['publication_source_expires']
				assert entry['reviewed_proof']['stamp']['epoch'] is None
				assert 'interlanguage' not in entry['reviewed_proof']
			for skin in ('vector', 'minerva'):
				body, http = boundary_http('en', subject, skin, native_graph=True)
				assert http['diagnostic'] == 'HIT' and b'WD dependent public fixture' in body, http
				log = root / 'en' / 'boundary-parses.log'
				assert not log.exists() or not any(json.loads(line)['title'] == subject
					for line in log.read_text().splitlines()), 'Dependent ordinary HIT parsed subject'
			assert dependent_files(subject) == original
		print('WD_INTERLANGUAGE_DEPENDENT_EMPTY_UI_DURABLE=PASS', flush=True)
		for skin in ('vector', 'minerva'):
			facts = observe('en', group, skin, native_graph=True)
			origin_state(facts, {'native'})
			assert_binding(facts, {'native'})
			row, = facts['outputs']
			assert row['module'] and not row['capture'], facts
			assert sorted(facts['final_links']) == sorted(structured_links(mapping)), facts
			assert facts['graph_http']['diagnostic'] not in ('HIT', 'MISS', 'HIT; source=interlanguage',
				'MISS; source=interlanguage'), facts['graph_http']
			assert not dependent_files(group), 'Multi-group projection published outside reviewed pair scope'
		print('WD_INTERLANGUAGE_DEPENDENT_MULTIGROUP_REFUSAL=PASS', flush=True)
		# A retained no-match HTML is historical, not a proof of current
		# absence. Observe a real central edit that introduces a mapping
		# without editing the dependent subject or draining remote jobs.
		absent_original = dependent_files(no_match)
		absent_entries = [json.loads(gzip.decompress(pathlib.Path(path).read_bytes()))
			for path in absent_original]
		absent_bodies = {entry['identity']['skin']: hashlib.sha256(entry['body'].encode()).hexdigest()
			for entry in absent_entries}
		absent_revision = int(sql('en', "SELECT page_latest FROM page WHERE page_namespace=0 AND page_title='" + no_match + "'"))
		new_source = 'WD_cache_boundary_durable_absent_new_source'
		edit_disk('fr', new_source, 'New central translation [[en:WD cache boundary durable absent]]')
		new_mapping = inspect('durable absent')
		assert new_mapping['state'] == 'native' and sorted(row['lang'] for row in new_mapping['links']) == ['fr'], new_mapping
		assert int(sql('en', "SELECT page_latest FROM page WHERE page_namespace=0 AND page_title='" + no_match + "'")) == absent_revision
		for skin in ('vector', 'minerva'):
			body, http = boundary_http('en', no_match, skin, native_graph=True)
			# The existing P2 ordinary retention policy intentionally
			# preserves original bytes on foreign editorial changes. This
			# does NOT attest a current menu or a positive pair.
			original_skin = next(entry['identity']['skin'] for entry in absent_entries
				if (entry['identity']['skin'] == 'minerva') == (skin == 'minerva'))
			assert http['diagnostic'] == 'HIT' and http['body_sha256'] == absent_bodies[original_skin], http
			head = Head(body.decode())
			head.feed(body.decode())
			head.close()
			assert 'fr' not in head.alternates, 'Historical response unexpectedly rewrote language projection'
		assert dependent_files(no_match) == absent_original
		print('WD_INTERLANGUAGE_HISTORICAL_EMPTY_UI_AFTER_MAPPING=PASS', flush=True)
		# A real subject edit must fence these historical files. The new
		# native response is now expected to contain the current mapping.
		edit_disk('en', no_match, 'WD dependent public fixture, revised subject')
		assert int(sql('en', "SELECT page_latest FROM page WHERE page_namespace=0 AND page_title='" + no_match + "'")) != absent_revision
		assert not dependent_files(no_match), 'Own edit did not remove old HTML variants'
		for skin in ('vector', 'minerva'):
			facts = observe('en', no_match, skin, native_graph=True)
			assert sorted(facts['final_links']) == sorted(structured_links(new_mapping)), facts
			assert 'fr' in facts['hreflang'], facts
			assert facts['graph_http']['body_sha256'] not in absent_bodies.values()
		print('WD_INTERLANGUAGE_CURRENT_UI_AFTER_SUBJECT_EDIT=PASS', flush=True)
	finally:
		for flag in (serve_flag, produce_flag, durable_flag, standard_flag, profile_review):
			flag.unlink(missing_ok=True)
finally:
	writer_flag.unlink(missing_ok=True)
	# Bounded fixed diagnostic codes, never raw request/response or logs.
	php_log = private_root / 'php.log'
	if php_log.is_file():
		with php_log.open('rb') as diagnostic:
			diagnostic.seek(max(0, php_log.stat().st_size - 32768))
			tail = diagnostic.read(32768).decode('utf-8', errors='replace')
		for code in re.findall(r'WD_PRIVATE_PAIR_SOURCE_FAILURE phase=(?:bootstrap|configuration|lease|observation|response)|WD_PRIVATE_PAIR_CI_ENV ci=[01] actions=[01] boundary=[01]|WD_PRIVATE_PAIR_CI_EXCEPTION (?:[A-Za-z0-9_./-]{1,220}\.php|private-entrypoint|fixture-settings|other):[0-9]{1,6} [A-Za-z_][A-Za-z0-9_.]{0,180}', tail)[-12:]:
			print(code, flush=True)
	for proc in reversed(private_processes):
		if proc.poll() is None:
			proc.terminate()
			try:
				proc.wait(timeout=5)
			except subprocess.TimeoutExpired:
				proc.kill()
				proc.wait(timeout=5)
	key_path.unlink()
print('WD_INTERLANGUAGE_PRIVATE_AUTHENTICATED_TRANSPORT=PASS', flush=True)
print('WD_INTERLANGUAGE_PAIR_NATIVE_FENCE=PASS', flush=True)
print('WD_INTERLANGUAGE_DISK_UI_PROJECTION=PASS', flush=True)
print('WD_INTERLANGUAGE_DISK_REPLAY=PASS', flush=True)
print('WD_INTERLANGUAGE_BOUNDARY=PASS')
PY
