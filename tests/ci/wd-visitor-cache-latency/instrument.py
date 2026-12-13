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
	"if ( $httpEnabled && getenv( 'WD_TEST_COLD_RENDER_COST' ) !== '1' &&\n"
	"\tgetenv( 'WD_TEST_TARGETED_REPLAY' ) !== '1' &&")
# Seed all source pages before the existing graph installation/initial
# certification. Creating even an independent template after publication
# can close the graph fence; never force a checkpoint over dirty state.
replace(core + "argumentGraphRecentDebates.php",
	"fsFlush();\nsame( 'compatible-models', GraphLiteralEvidence::inspectModels( $language )['status'],",
	"""if ( getenv( 'WD_TEST_COLD_RENDER_COST' ) === '1' ) {
	fsSave( 'MediaWiki:Sidebar', "* navigation\\n** Main_Page|WD_RENDER_SIDEBAR_ORIGINAL" );
	fsSave( 'Template:Wd-render-notice-source', 'WD_RENDER_NOTICE_ORIGINAL' );
	fsSave( 'MediaWiki:Anonnotice', '{{Wd-render-notice-source}}' );
}
fsFlush();
same( 'compatible-models', GraphLiteralEvidence::inspectModels( $language )['status'],""")
replace(core + "argumentGraphRecentDebates.php", "\t\tif (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {", "\t\tif ( getenv( 'WD_TEST_COLD_RENDER_COST' ) === '1' ) {\n\t\t\t$targets = [];\n\t\t\tforeach ( [\n\t\t\t\t[ 'nested-argument', $b, 'WD graph readable summary' ],\n\t\t\t\t[ 'parent-argument', $a, 'Robot edit' ],\n\t\t\t\t[ 'debate', $alpha, $a ],\n\t\t\t\t[ 'ordinary', $neutralName, 'Ordinary content independent of the graph' ],\n\t\t\t] as [ $kind, $name, $required ] ) {\n\t\t\t\t$title = Title::newFromText( $name );\n\t\t\t\t$record = $services->getRevisionLookup()->getRevisionByTitle( $title, 0,\n\t\t\t\t\t\\Wikimedia\\Rdbms\\IDBAccessObject::READ_LATEST );\n\t\t\t\tcheck( $record !== null, 'Actual saved target revision' );\n\t\t\t\t$targets[] = [ $kind, $name, $record->getId(), $required ];\n\t\t\t}\n\t\t\tsame( [], Journal::pending( $db ), 'Clean certified fixture before HTTP' );\n\t\t\t$commit();\n\t\t\t$publish();\n\t\t\t$httpLab->probeVisitorCacheLatency( $targets, getenv( 'WD_TEST_VISITOR_DEVICE' ) );\n\t\t\treturn;\n\t\t}\n\t\tif (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {")
replace(core + "argumentGraphHttpLab.php", "\t/** Install actual legacy view/history filenames without using the reviewed store. */", "\t/** Real HTTP page requests, paired warm paths for the same saved revision. */\n\tpublic function probeVisitorCacheLatency( array $targets, string $device ): void {\n\t\t$agents = [\n\t\t\t'vector' => VectorCacheEligibility::REVIEWED_DESKTOP_UA,\n\t\t\t'android' => 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36',\n\t\t\t'iphone' => 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 Version/17.6 Mobile/15E148 Safari/604.1',\n\t\t];\n\t\tcheck( isset( $agents[$device] ), 'Exact canonical device' );\n\t\t$skin = $device === 'vector' ? 'vector' : 'minerva';\n\t\t$ua = $agents[$device];\n\t\t$resourcePath = $this->state . '/view-resources.json';\n\t\t$proofPath = $this->state . '/proof-debug.log';\n\t\t$sample = function ( array $target, string $phase, int $round ) use ( $skin, $ua, $device, $resourcePath, $proofPath ): array {\n\t\t\t[ $kind, $title, $revision, $required ] = $target;\n\t\t\t$withFile = in_array( $phase, [ 'file-fill', 'file-hit' ], true );\n\t\t\t$this->setFlag( 'disable-html', !$withFile );\n\t\t\tforeach ( [ $resourcePath, $proofPath ] as $path ) {\n\t\t\t\tif ( is_file( $path ) ) { unlink( $path ); }\n\t\t\t}\n\t\t\t$before = $this->renderCount();\n\t\t\t$response = $this->request( $title, $skin, [], [], $ua );\n\t\t\t$this->content( $response, [ $required ], [ 'wk-graph-navigation-unavailable' ] );\n\t\t\tfor ( $attempt = 0; $attempt < 100; $attempt++ ) {\n\t\t\t\tclearstatcache( true, $resourcePath );\n\t\t\t\tif ( is_file( $resourcePath ) ) { break; }\n\t\t\t\tusleep( 10000 );\n\t\t\t}\n\t\t\tcheck( is_file( $resourcePath ), 'Atomic HTTP resource report' );\n\t\t\t$res = json_decode( file_get_contents( $resourcePath ), true, 64, JSON_THROW_ON_ERROR );\n\t\t\t$hit = in_array( $revision, $res['parser_hits'], true );\n\t\t\t$renders = $this->renderCount() - $before;\n\t\t\tif ( $withFile ) {\n\t\t\t\tsame( $phase === 'file-hit' ? 'HIT' : 'MISS', $response['cache'], 'Native file admission: ' . $kind . ' ' . $device );\n\t\t\t\t$this->transport( $response );\n\t\t\t} else {\n\t\t\t\tcheck( !in_array( $response['cache'], [ 'HIT', 'MISS' ], true ), 'File disabled, no publication/replay' );\n\t\t\t}\n\t\t\tif ( $phase === 'file-hit' ) {\n\t\t\t\tsame( 0, $renders, 'Actual file HIT skips skin render' );\n\t\t\t\tsame( false, $hit, 'Actual file HIT skips target ParserCache' );\n\t\t\t} else {\n\t\t\t\tsame( 1, $renders, 'Non-file-HIT renders actual skin' );\n\t\t\t\tsame( $phase !== 'parser-miss', $hit, 'Actual target ParserCache state' );\n\t\t\t\tcheck( is_file( $proofPath ), 'Real target parser proof observed' );\n\t\t\t\t$valid = false;\n\t\t\t\tforeach ( file( $proofPath, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES ) as $line ) {\n\t\t\t\t\t$proof = json_decode( $line, true, 64, JSON_THROW_ON_ERROR );\n\t\t\t\t\tif ( $proof['revision'] === $revision && $proof['cacheable'] &&\n\t\t\t\t\t\t( $proof['proof']['reason'] ?? null ) === 'page-view' ) {\n\t\t\t\t\t\t$valid = true;\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t\tcheck( $valid, 'Actual cacheable target ParserOutput, not a fallback' );\n\t\t\t}\n\t\t\t$m = $this->measurements[array_key_last( $this->measurements )];\n\t\t\t$row = [\n\t\t\t\t'language' => $this->language, 'device' => $device, 'kind' => $kind, 'revision' => $revision,\n\t\t\t\t'phase' => $phase, 'round' => $round, 'http_ms' => $m['milliseconds'],\n\t\t\t\t'php_wall_ms' => $res['wall_ms'], 'cpu_us' => $res['cpu_us'],\n\t\t\t\t'sql_attempts' => $res['sql_attempts'], 'peak_bytes' => $res['peak_bytes'],\n\t\t\t\t'response_bytes' => strlen( $response['body'] ), 'target_parser_hit' => $hit,\n\t\t\t\t'file_state' => $response['cache'], 'renders' => $renders,\n\t\t\t];\n\t\t\tcheck( $row['http_ms'] > 0 && $row['cpu_us'] > 0, 'Calibrated HTTP/CPU sample' );\n\t\t\techo 'WD_VISITOR_CACHE_SAMPLE=' . json_encode( $row, JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t\treturn $response;\n\t\t};\n\t\ttry {\n\t\t\tforeach ( $targets as $index => $target ) {\n\t\t\t\t$sample( $target, 'parser-miss', 0 );\n\t\t\t\tif ( $index === 0 ) { sleep( 4 ); }\n\t\t\t\t$sample( $target, 'parser-hit', 0 );\n\t\t\t\t$original = $sample( $target, 'file-fill', 0 );\n\t\t\t\tfor ( $round = 1; $round <= 8; $round++ ) {\n\t\t\t\t\tforeach ( $round % 2 === 1 ? [ 'file-hit', 'parser-hit' ] : [ 'parser-hit', 'file-hit' ] as $phase ) {\n\t\t\t\t\t\t$r = $sample( $target, $phase, $round );\n\t\t\t\t\t\tif ( $phase === 'file-hit' ) {\n\t\t\t\t\t\t\tsame( $original['body'], $r['body'], 'Original file response bytes preserved' );\n\t\t\t\t\t\t}\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t\t$this->setFlag( 'disable-html', false );\n\t\t\tif ( $device === 'vector' ) {\n\t\t\t\t$this->benchmarkReadingApi( $targets[0][1] );\n\t\t\t\tforeach ( $this->readingMeasurements as $row ) {\n\t\t\t\t\techo 'WD_VISITOR_READING_SAMPLE=' . json_encode( $row, JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t\t\t}\n\t\t\t}\n\t\t} finally {\n\t\t\t$this->setFlag( 'disable-html', false );\n\t\t}\n\t\techo \"WD_VISITOR_CACHE_LATENCY=PASS\\n\";\n\t}\n\n\t/** Install actual legacy view/history filenames without using the reviewed store. */")
replace(core + "argumentGraphHttpSettings.php", "\t\t'MainCacheType' => CACHE_NONE, 'MessageCacheType' => CACHE_DB, 'ParserCacheType' => CACHE_DB,", "\t\t'MainCacheType' => CACHE_DB, 'MessageCacheType' => CACHE_DB, 'ParserCacheType' => CACHE_DB,\n\t\t'EnableSidebarCache' => true, 'SidebarCacheExpiry' => 3600,\n\t\t'AdaptiveMessageCache' => false,")
replace(core + "argumentGraphHttpSettings.php", "'UseFileCache' => true,", "'UseFileCache' => !is_file( $state . '/disable-html' ),")
replace(core + "argumentGraphHttpSettings.php", "'MinervaFileCacheEnabled' => true,", "'MinervaFileCacheEnabled' => !is_file( $state . '/disable-html' ),")
# Same tiny counters on both variants. No revision collection is introduced
# into the installed baseline, and no diagnostic trace inside the hot path.
replace("includes/parser/ParserCache.php",
	"\t\t$this->incrementStats( $page, 'hit' );\n\t\treturn $value;",
	"""		$this->incrementStats( $page, 'hit' );
		if ( isset( $GLOBALS['wdColdBenchParserHits'] ) ) {
			$GLOBALS['wdColdBenchParserHits'][] = $value->getCacheRevisionId();
		}
		return $value;""")
replace("includes/libs/rdbms/database/Database.php",
	"\t\t$status = $this->doSingleStatementQuery( $cStatement );",
	"""		if ( isset( $GLOBALS['wdColdBenchSql'] ) ) {
			$GLOBALS['wdColdBenchSql']++;
		}
		$status = $this->doSingleStatementQuery( $cStatement );""")
# Reuse native fixture router's already guarded resource instrumentation.
replace(core + "argumentGraphHttpRouter.php",
	"if ( $path === '/api.php' ) {\n\t// Disposable server only.",
	"""if ( $path === '/api.php' || $path === '/index.php' ) {
	$GLOBALS['wdColdBenchParserHits'] = [];
	$GLOBALS['wdColdBenchSql'] = 0;
	// Disposable server only.""")
replace(core + "argumentGraphHttpRouter.php",
	"register_shutdown_function( static function () use ( $state, $started, $usage, $cpu ) {\n\t\tfile_put_contents( $state . '/api-resources.json', json_encode( [",
	"""register_shutdown_function( static function () use ( $state, $started, $usage, $cpu, $path ) {
		$target = $state . ( $path === '/index.php' ? '/view-resources.json' : '/api-resources.json' );
		file_put_contents( $target . '.tmp', json_encode( [""")
replace(core + "argumentGraphHttpRouter.php",
	"\t\t\t'peak_bytes' => memory_get_peak_usage( true ),\n\t\t], JSON_THROW_ON_ERROR ) );",
	"""			'peak_bytes' => memory_get_peak_usage( true ),
			'peak_allocated_bytes' => memory_get_peak_usage( false ),
			'sql_attempts' => $GLOBALS['wdColdBenchSql'],
			'parser_hits' => $GLOBALS['wdColdBenchParserHits'],
		], JSON_THROW_ON_ERROR ) );
		rename( $target . '.tmp', $target );""")
