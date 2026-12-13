"""Instrument only a disposable Actions checkout and reuse the exact Core HTTP lab."""
import os
import pathlib
import sys

assert os.environ.get("CI") == "true" and os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("WD_TEST_DISPOSABLE_MARIADB") == "1"
root = pathlib.Path(sys.argv[1]).resolve()
assert not (root / "LocalSettings.php").exists()

def replace(path, old, new):
	file = root / path
	source = file.read_text()
	assert source.count(old) == 1, (path, old)
	file.write_text(source.replace(old, new))

core = "extensions/Wikidebates/tests/"
# Preserve the existing guarded bootstrap and all earlier graph assertions.
replace(core + "argumentGraphRecentDebates.php",
	"if ( $httpEnabled && getenv( 'WD_TEST_TARGETED_REPLAY' ) !== '1' &&",
	"if ( $httpEnabled && getenv( 'WD_TEST_ORIGINAL_RENDER_OBSERVATIONS' ) !== '1' &&\n"
	"\tgetenv( 'WD_TEST_TARGETED_REPLAY' ) !== '1' &&")
# Seed all source pages before the existing graph installation/initial
# certification. Creating even an independent template after publication
# can close the graph fence; never force a checkpoint over dirty state.
replace(core + "argumentGraphRecentDebates.php",
	"fsFlush();\nsame( 'compatible-models', GraphLiteralEvidence::inspectModels( $language )['status'],",
	"""if ( getenv( 'WD_TEST_ORIGINAL_RENDER_OBSERVATIONS' ) === '1' ) {
	fsSave( 'MediaWiki:Sidebar', "* navigation\\n** Main_Page|WD_RENDER_SIDEBAR_ORIGINAL" );
	fsSave( 'Template:Wd-render-notice-source', 'WD_RENDER_NOTICE_ORIGINAL' );
	fsSave( 'MediaWiki:Anonnotice', '{{Wd-render-notice-source}}' );
}
fsFlush();
same( 'compatible-models', GraphLiteralEvidence::inspectModels( $language )['status'],""")
replace(core + "argumentGraphRecentDebates.php",
	"\t\tif (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {",
	"""		if ( getenv( 'WD_TEST_ORIGINAL_RENDER_OBSERVATIONS' ) === '1' ) {
			$expected = [];
			foreach ( [
				'model' => 'Template:' . $config['argumentTemplate'],
				'sidebar' => 'MediaWiki:Sidebar',
				'notice' => 'MediaWiki:Anonnotice',
				'notice_template' => 'Template:Wd-render-notice-source',
			] as $label => $name ) {
				$sourceTitle = Title::newFromText( $name );
				check( $sourceTitle !== null, 'Valid saved source title ' . $label );
				$record = $services->getRevisionLookup()->getRevisionByTitle( $sourceTitle, 0,
					\\Wikimedia\\Rdbms\\IDBAccessObject::READ_LATEST );
				check( $record !== null, 'Real saved source ' . $label );
				same( $sourceTitle->getLatestRevID( \\Wikimedia\\Rdbms\\IDBAccessObject::READ_LATEST ),
					$record->getId(), 'Expected source is the actual saved latest revision: ' . $label );
				$expected[$label] = $record->getId();
			}
			same( [], Journal::pending( $db ), 'Source setup leaves the certified graph clean' );
			$commit();
			$publish();
			$httpLab->probeOriginalRenderObservations( $b, $expected );
			return;
		}
		if (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {""")
replace(core + "argumentGraphHttpLab.php",
	"\t/** Install actual legacy view/history filenames without using the reviewed store. */",
	"\t/** Disposable integrated HTTP observation; never a publication approval. */\n\tpublic function probeOriginalRenderObservations( string $title, array $expected ): void {\n\t\t$this->setFlag( 'disable-html', true );\n\t\t$reportPath = $this->state . '/original-render.json';\n\t\t$rows = [];\n\t\t$warm = false;\n\t\tfor ( $i = 0; $i < 4; $i++ ) {\n\t\t\tif ( is_file( $reportPath ) ) {\n\t\t\t\tunlink( $reportPath );\n\t\t\t}\n\t\t\t$response = $this->request( $title, 'vector' );\n\t\t\t$this->content( $response, [\n\t\t\t\t'WD graph readable summary', 'WD_RENDER_SIDEBAR_ORIGINAL', 'WD_RENDER_NOTICE_ORIGINAL',\n\t\t\t], [] );\n\t\t\tcheck( !in_array( $response['cache'], [ 'HIT', 'MISS' ], true ),\n\t\t\t\t'Full-file publication/replay is disabled for this study' );\n\t\t\tfor ( $attempt = 0; $attempt < 50 && !is_file( $reportPath ); $attempt++ ) {\n\t\t\t\tusleep( 20000 );\n\t\t\t}\n\t\t\tcheck( is_file( $reportPath ), 'Native request observation was emitted' );\n\t\t\t$row = json_decode( file_get_contents( $reportPath ), true, 64, JSON_THROW_ON_ERROR );\n\t\t\t$trace = $row['trace'];\n\t\t\techo 'WD_ORIGINAL_RENDER_RAW=' . json_encode( $row, JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t\tcheck( $trace['final_output'] === 1, 'Real final OutputPage boundary executed' );\n\t\t\tcheck( $trace['imports'] !== [], 'Actual ParserOutput was consumed' );\n\t\t\tcheck( $trace['sidebar'] !== [], 'Actual native sidebar value was used' );\n\t\t\tcheck( isset( $trace['notices']['anonnotice'] ), 'Actual anonymous notice value was used' );\n\t\t\t$ids = array_column( $row['observations']['sources'], 'revision' );\n\t\t\tforeach ( $expected as $label => $revision ) {\n\t\t\t\tcheck( in_array( $revision, $ids, true ), 'Full request retains historical source: ' . $label );\n\t\t\t}\n\t\t\t$parser = false;\n\t\t\tforeach ( $trace['imports'] as $import ) {\n\t\t\t\tforeach ( $trace['parser_hits'] as $hit ) {\n\t\t\t\t\tif ( $import['revision'] === $hit['revision'] &&\n\t\t\t\t\t\t$import['raw_sha256'] === $hit['raw_sha256'] &&\n\t\t\t\t\t\t$import['observations'] === $hit['observations'] &&\n\t\t\t\t\t\t$import['graph_reason'] === 'page-view' ) {\n\t\t\t\t\t\t$parser = true;\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t\t$sidebar = $trace['sidebar_generations'] === 0;\n\t\t\t$notice = $trace['notice_generations'] === 0;\n\t\t\t$row['actual_parser_hit_consumed'] = $parser;\n\t\t\t$row['actual_sidebar_wan_hit'] = $sidebar;\n\t\t\t$row['actual_notice_wan_hit'] = $notice;\n\t\t\t$row['http_iteration'] = $i + 1;\n\t\t\t$row['publication_authorized'] = false;\n\t\t\t$row['replay_authorized'] = false;\n\t\t\t$row['complete_sources_proved'] = false;\n\t\t\t$rows[] = $row;\n\t\t\techo 'WD_ORIGINAL_RENDER_SAMPLE=' . json_encode( $row, JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t\tif ( $i > 0 && $parser && $sidebar && $notice ) {\n\t\t\t\t$warm = true;\n\t\t\t\tbreak;\n\t\t\t}\n\t\t\t// Existing native WAN holdoffs may defer the first usable hit.\n\t\t\tif ( $i < 3 ) {\n\t\t\t\tsleep( 4 );\n\t\t\t}\n\t\t}\n\t\tcheck( $warm, 'A real request consumed ParserCache, sidebar WAN and notice WAN together' );\n\t\techo 'WD_ORIGINAL_RENDER_HTTP=PASS' . \"\\n\";\n\t}\n\n" + "\t/** Install actual legacy view/history filenames without using the reviewed store. */")
# Persistent native caches only; disable all full HTML files in this fixture.
replace(core + "argumentGraphHttpSettings.php",
	"\t\t'MainCacheType' => CACHE_NONE, 'MessageCacheType' => CACHE_DB, 'ParserCacheType' => CACHE_DB,",
	"""		'MainCacheType' => CACHE_DB, 'MessageCacheType' => CACHE_DB, 'ParserCacheType' => CACHE_DB,
		'EnableSidebarCache' => true, 'SidebarCacheExpiry' => 3600,
		'AdaptiveMessageCache' => false,""")
replace(core + "argumentGraphHttpSettings.php",
	"'UseFileCache' => true,",
	"'UseFileCache' => false,")
replace(core + "argumentGraphHttpSettings.php",
	"'MinervaFileCacheEnabled' => true,",
	"'MinervaFileCacheEnabled' => false,")
# A request scope starts BEFORE native action execution, not only before skin
# rendering. It intentionally excludes bootstrap and post-send code. Never
# interpret this trace as a proof of completeness.
replace("includes/MediaWikiEntryPoint.php",
	"\t\t\t$this->execute();",
	"""			$wdState = getenv( 'WD_GRAPH_HTTP_STATE' );
			if ( PHP_SAPI === 'cli-server' && getenv( 'WD_TEST_ORIGINAL_RENDER_OBSERVATIONS' ) === '1' &&
				getenv( 'WD_TEST_DISPOSABLE_MARIADB' ) === '1' && is_string( $wdState ) &&
				preg_match( '~^/tmp/wikidebates-[a-f0-9]{16}/graph-http$~D', $wdState ) &&
				( $_SERVER['REMOTE_ADDR'] ?? '' ) === '127.0.0.1' &&
				$this instanceof \\MediaWiki\\Actions\\ActionEntryPoint ) {
				$GLOBALS['wdOriginalRenderTrace'] = [
					'parser_hits' => [], 'imports' => [], 'sidebar' => [], 'notices' => [],
					'sidebar_generations' => 0, 'notice_generations' => 0, 'final_output' => 0,
					'software_selections' => [], 'registered_output_hooks' => [],
				];
				try {
					$wdResult = \\MessageCache::captureRevisionObservations( function () {
						$this->execute();
					} );
					$wdTrace = $GLOBALS['wdOriginalRenderTrace'];
					$wdTmp = $wdState . '/original-render.tmp';
					file_put_contents( $wdTmp, json_encode( [
						'observations' => $wdResult['observations'], 'trace' => $wdTrace,
					], JSON_THROW_ON_ERROR ) );
					rename( $wdTmp, $wdState . '/original-render.json' );
				} finally {
					unset( $GLOBALS['wdOriginalRenderTrace'] );
				}
			} else {
				$this->execute();
			}""")
replace("includes/parser/ParserCache.php",
	"\t\t$this->incrementStats( $page, 'hit' );\n\t\treturn $value;",
	"""		$this->incrementStats( $page, 'hit' );
		if ( isset( $GLOBALS['wdOriginalRenderTrace'] ) ) {
			$GLOBALS['wdOriginalRenderTrace']['parser_hits'][] = [
				'revision' => $value->getCacheRevisionId(),
				'raw_sha256' => hash( 'sha256', $value->getRawText() ),
				'observations' => $value->getExtensionData( \\MessageCache::PARSER_OBSERVATION_DATA ),
			];
		}
		return $value;""")
replace("includes/Output/OutputPage.php",
	"\tpublic function addParserOutputMetadata( ParserOutput $parserOutput ) {\n\t\t\\MessageCache::restoreParserOutputRevisionObservations( $parserOutput );",
	"""	public function addParserOutputMetadata( ParserOutput $parserOutput ) {
		\\MessageCache::restoreParserOutputRevisionObservations( $parserOutput );
		if ( isset( $GLOBALS['wdOriginalRenderTrace'] ) ) {
			$wdStamp = $parserOutput->getExtensionData( 'wikidebates-graph-render-cache-v1' );
			$GLOBALS['wdOriginalRenderTrace']['imports'][] = [
				'revision' => $parserOutput->getCacheRevisionId(),
				'raw_sha256' => hash( 'sha256', $parserOutput->getRawText() ),
				'observations' => $parserOutput->getExtensionData( \\MessageCache::PARSER_OBSERVATION_DATA ),
				'graph_reason' => $wdStamp['reason'] ?? null,
			];
		}""")
replace("includes/Output/OutputPage.php",
	"\t\t\t$this->getHookRunner()->onAfterFinalPageOutput( $this );",
	"""			$this->getHookRunner()->onAfterFinalPageOutput( $this );
			if ( isset( $GLOBALS['wdOriginalRenderTrace'] ) ) {
				$GLOBALS['wdOriginalRenderTrace']['final_output']++;
				$wdHooks = MediaWikiServices::getInstance()->getHookContainer();
				foreach ( [ 'LanguageLinks', 'OutputPageParserOutput', 'BeforePageDisplay',
					'AfterFinalPageOutput' ] as $wdHook ) {
					if ( $wdHooks->isRegistered( $wdHook ) ) {
						$GLOBALS['wdOriginalRenderTrace']['registered_output_hooks'][] = $wdHook;
					}
				}
			}""")
replace("includes/skins/Skin.php",
	"\t\t$callback = function ( $old = null, &$ttl = null ) {\n\t\t\t$result = MessageCache::captureRevisionObservations( function () {",
	"""		$callback = function ( $old = null, &$ttl = null ) {
			if ( isset( $GLOBALS['wdOriginalRenderTrace'] ) ) {
				$GLOBALS['wdOriginalRenderTrace']['sidebar_generations']++;
			}
			$result = MessageCache::captureRevisionObservations( function () {""")
replace("includes/skins/Skin.php",
	"\t\t$sidebar = $cached['value'];\n\t\tMessageCache::restoreRevisionObservationSet( $cached['observations'] ?? null );",
	"""		$sidebar = $cached['value'];
		MessageCache::restoreRevisionObservationSet( $cached['observations'] ?? null );
		if ( isset( $GLOBALS['wdOriginalRenderTrace'] ) ) {
			$GLOBALS['wdOriginalRenderTrace']['sidebar'][] = $cached['observations'] ?? null;
		}""")
replace("includes/skins/Skin.php",
	"\t\t\tfunction () use ( $notice, $selection ) {\n\t\t\t\t$result = MessageCache::captureRevisionObservations(",
	"""			function () use ( $notice, $selection ) {
				if ( isset( $GLOBALS['wdOriginalRenderTrace'] ) ) {
					$GLOBALS['wdOriginalRenderTrace']['notice_generations']++;
				}
				$result = MessageCache::captureRevisionObservations(""")
replace("includes/skins/Skin.php",
	"\t\t$parsed = $cached['value'];\n\t\tMessageCache::restoreRevisionObservationSet( $cached['observations'] ?? null );",
	"""		$parsed = $cached['value'];
		MessageCache::restoreRevisionObservationSet( $cached['observations'] ?? null );
		if ( isset( $GLOBALS['wdOriginalRenderTrace'] ) ) {
			$GLOBALS['wdOriginalRenderTrace']['notices'][$name] = $cached['observations'] ?? null;
		}""")
# Count selected raw software strings at their actual native selection.
# This is a key/reason frequency diagnostic, not a coverage proof.
replace("includes/language/MessageCache.php",
	"\t\tself::recordObservationReason(\n"
	"\t\t\t$this->localisationCache->getObservedJsonMessageOrigin( $code, $key, $message )\n"
	"\t\t\t\t?? 'localisation-origin-unproved'\n\t\t);",
	"""		$wdOrigin = $this->localisationCache->getObservedJsonMessageOrigin( $code, $key, $message )
			?? 'localisation-origin-unproved';
		if ( isset( $GLOBALS['wdOriginalRenderTrace'] ) ) {
			$wdKey = $code . ':' . $key;
			$GLOBALS['wdOriginalRenderTrace']['software_selections'][$wdKey][$wdOrigin] =
				( $GLOBALS['wdOriginalRenderTrace']['software_selections'][$wdKey][$wdOrigin] ?? 0 ) + 1;
		}
		self::recordObservationReason( $wdOrigin );""")
# Ensure the originals are present IN their own native cache value, not
# merely somewhere else in the request's union of observed sources.
replace(core + "argumentGraphHttpLab.php",
	"\t\t\t$ids = array_column( $row['observations']['sources'], 'revision' );",
	"""			$sidebarIds = [];
			foreach ( $trace['sidebar'] as $set ) {
				$sidebarIds = array_merge( $sidebarIds, array_column( $set['sources'] ?? [], 'revision' ) );
			}
			check( in_array( $expected['sidebar'], $sidebarIds, true ), 'Sidebar envelope has its actual source' );
			$noticeIds = array_column( $trace['notices']['anonnotice']['sources'] ?? [], 'revision' );
			check( in_array( $expected['notice'], $noticeIds, true ), 'Notice envelope has its actual source' );
			check( in_array( $expected['notice_template'], $noticeIds, true ), 'Notice envelope has its actual template' );
			$modelObserved = false;
			foreach ( $trace['imports'] as $import ) {
				if ( $import['graph_reason'] === 'page-view' &&
					in_array( $expected['model'], array_column( $import['observations']['sources'] ?? [], 'revision' ), true ) ) {
					$modelObserved = true;
				}
			}
			check( $modelObserved, 'Actual graph ParserOutput has its original model' );
			$ids = array_column( $row['observations']['sources'], 'revision' );""")

# The warm request now needs to exercise the newly qualified actual
# non-preloaded subitems, not just the previously proven preload.
replace(core + "argumentGraphHttpLab.php",
	"\t\t\tif ( $i > 0 && $parser && $sidebar && $notice ) {",
	"""			if ( $i > 0 && $parser && $sidebar && $notice ) {
				$wdCdbSelected = 0;
				foreach ( $trace['software_selections'] as $origins ) {
					$wdCdbSelected += $origins['localisation-json-persisted-cdb'] ?? 0;
				}
				check( $wdCdbSelected > 0, 'Warm HTTP render selected an original CDB non-preload message' );""")
