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
replace(core + "argumentGraphRecentDebates.php",
	"\t\tif (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {",
	"""		if ( getenv( 'WD_TEST_COLD_RENDER_COST' ) === '1' ) {
			$targets = [];
			foreach ( [ $b => 'WD graph readable summary', $a => 'Robot edit' ] as $name => $required ) {
				$title = Title::newFromText( $name );
				$record = $services->getRevisionLookup()->getRevisionByTitle( $title, 0,
					\\Wikimedia\\Rdbms\\IDBAccessObject::READ_LATEST );
				check( $record !== null, 'Actual saved target revision' );
				$targets[] = [ $name, $record->getId(), $required ];
			}
			same( [], Journal::pending( $db ), 'Clean certified fixture before HTTP' );
			$commit();
			$publish();
			$httpLab->probeColdRenderCost( $targets );
			return;
		}
		if (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {""")
replace(core + "argumentGraphHttpLab.php",
	"\t/** Install actual legacy view/history filenames without using the reviewed store. */",
	"\t/** Compare actual page misses and hits, without the experimental observer. */\n\tpublic function probeColdRenderCost( array $targets ): void {\n\t\t$this->setFlag( 'disable-html', true );\n\t\tforeach ( $targets as $index => $target ) {\n\t\t\t[ $title, $revision, $required ] = $target;\n\t\t\tfor ( $i = 0; $i < 2; $i++ ) {\n\t\t\t\t$path = $this->state . '/view-resources.json';\n\t\t\t\t$proofPath = $this->state . '/proof-debug.log';\n\t\t\t\tforeach ( [ $path, $proofPath ] as $old ) {\n\t\t\t\t\tif ( is_file( $old ) ) {\n\t\t\t\t\t\tunlink( $old );\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t\t$response = $this->request( $title, 'vector' );\n\t\t\t\t$this->content( $response, [\n\t\t\t\t\t$required, 'WD_RENDER_SIDEBAR_ORIGINAL', 'WD_RENDER_NOTICE_ORIGINAL',\n\t\t\t\t], [ 'wk-graph-navigation-unavailable' ] );\n\t\t\t\tcheck( !in_array( $response['cache'], [ 'HIT', 'MISS' ], true ),\n\t\t\t\t\t'No full-file publication or replay in benchmark' );\n\t\t\t\t// Existing router shutdown resource report is outside client\n\t\t\t\t// timing; never count a missing or partial report as a sample.\n\t\t\t\tfor ( $attempt = 0; $attempt < 100; $attempt++ ) {\n\t\t\t\t\tclearstatcache( true, $path );\n\t\t\t\t\tif ( is_file( $path ) ) {\n\t\t\t\t\t\tbreak;\n\t\t\t\t\t}\n\t\t\t\t\tusleep( 10000 );\n\t\t\t\t}\n\t\t\t\tcheck( is_file( $path ) && is_file( $proofPath ), 'Native HTTP resource and parser proof reports' );\n\t\t\t\t$res = json_decode( file_get_contents( $path ), true, 64, JSON_THROW_ON_ERROR );\n\t\t\t\t$proofs = array_map( static fn ( string $line ) => json_decode( $line, true, 64, JSON_THROW_ON_ERROR ),\n\t\t\t\t\tfile( $proofPath, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES ) );\n\t\t\t\t$valid = false;\n\t\t\t\tforeach ( $proofs as $proof ) {\n\t\t\t\t\tif ( $proof['revision'] === $revision && $proof['cacheable'] &&\n\t\t\t\t\t\t( $proof['proof']['reason'] ?? null ) === 'page-view' ) {\n\t\t\t\t\t\t$valid = true;\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t\tcheck( $valid, 'Actual graph ParserOutput for current saved target' );\n\t\t\t\tsame( $i === 1, in_array( $revision, $res['parser_hits'], true ),\n\t\t\t\t\t'First request is a real target ParserCache miss, second a hit' );\n\t\t\t\tcheck( $res['sql_attempts'] > 0 && $res['cpu_us'] > 0, 'Calibrated request resources' );\n\t\t\t\t$m = $this->measurements[array_key_last( $this->measurements )];\n\t\t\t\t$res['http_ms'] = $m['milliseconds'];\n\t\t\t\t$res['phase'] = $index === 0\n\t\t\t\t\t? ( $i === 0 ? 'site_cold' : 'site_warm_hit' )\n\t\t\t\t\t: ( $i === 0 ? 'page_cold_shared_warm' : 'page_warm_hit' );\n\t\t\t\t$res['title'] = $title;\n\t\t\t\t$res['revision'] = $revision;\n\t\t\t\t$res['target_hit'] = $i === 1;\n\t\t\t\t$res['language'] = $this->language;\n\t\t\t\techo 'WD_COLD_RENDER_SAMPLE=' . json_encode( $res, JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t\t\tif ( $index === 0 && $i === 0 ) {\n\t\t\t\t\t// Native WAN holdoff. Both variants wait outside timing.\n\t\t\t\t\tsleep( 4 );\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t\techo 'WD_COLD_RENDER_COST=PASS' . \"\\n\";\n\t}\n\n" + "\t/** Install actual legacy view/history filenames without using the reviewed store. */")
replace(core + "argumentGraphHttpSettings.php",
	"\t\t'MainCacheType' => CACHE_NONE, 'MessageCacheType' => CACHE_DB, 'ParserCacheType' => CACHE_DB,",
	"""		'MainCacheType' => CACHE_DB, 'MessageCacheType' => CACHE_DB, 'ParserCacheType' => CACHE_DB,
		'EnableSidebarCache' => true, 'SidebarCacheExpiry' => 3600,
		'AdaptiveMessageCache' => false,""")
replace(core + "argumentGraphHttpSettings.php", "'UseFileCache' => true,", "'UseFileCache' => false,")
replace(core + "argumentGraphHttpSettings.php", "'MinervaFileCacheEnabled' => true,", "'MinervaFileCacheEnabled' => false,")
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
