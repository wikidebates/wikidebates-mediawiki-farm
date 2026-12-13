"""Exact installed baseline, disposable CLI attribution. No HTTP instrumentation."""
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
replace(core + "argumentGraphRecentDebates.php",
	"if ( $httpEnabled && getenv( 'WD_TEST_TARGETED_REPLAY' ) !== '1' &&",
	"if ( $httpEnabled && getenv( 'WD_TEST_MOBILE_PAIR' ) !== '1' &&\n"
	"\tgetenv( 'WD_TEST_TARGETED_REPLAY' ) !== '1' &&")
replace(core + "argumentGraphRecentDebates.php",
	"\t\tif (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {",
	"""		if ( getenv( 'WD_TEST_MOBILE_PAIR' ) === '1' ) {
			$commit();
			$publish();
			$httpLab->probeMobilePair( $b, $a );
			return;
		}
		if (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {""")
replace(core + "argumentGraphHttpLab.php",
	"\t/** Install actual legacy view/history filenames without using the reviewed store. */",
	"\t/** Actual two-device preparation, same files and alternating warm pairs. */\n\tpublic function probeMobilePair( string $name, string $partial ): void {\n\t\t$id = \\MediaWiki\\Title\\Title::newFromText( $name )->getArticleID();\n\t\t$target = '--page-id=' . $id;\n\t\t$command = [ 'MinervaFileCache:prewarm', $target, '--skip-valid', '--delay-ms=1500' ];\n\t\t$run = function ( array $args ): array {\n\t\t\t$path = $this->state . '/maintenance-resources.json';\n\t\t\tif ( is_file( $path ) ) { unlink( $path ); }\n\t\t\t$before = $this->renderCount();\n\t\t\t$start = hrtime( true );\n\t\t\t$out = $this->profileMaintenance( $args );\n\t\t\t$wall = ( hrtime( true ) - $start ) / 1e6;\n\t\t\tcheck( is_file( $path ), 'CLI measurement produced' );\n\t\t\t$row = json_decode( file_get_contents( $path ), true, 32, JSON_THROW_ON_ERROR );\n\t\t\t$row['parent_ms'] = $wall;\n\t\t\t$row['renders'] = $this->renderCount() - $before;\n\t\t\treturn [ $out, $row ];\n\t\t};\n\t\t$pair = function ( array $args, int $pageId, array $expected ) use ( $run ): array {\n\t\t\t[ $out, $row ] = $run( [ ...$args, '--device-pair' ] );\n\t\t\tcheck( preg_match( '/^WD_MOBILE_PAIR_RESULT=(\\{[^\\r\\n]+\\})$/mD', $out, $match ) === 1,\n\t\t\t\t'Exactly reported pair result' );\n\t\t\tsame( [ 'page_id' => $pageId, 'devices' => $expected ],\n\t\t\t\tjson_decode( $match[1], true, 32, JSON_THROW_ON_ERROR ), 'Actual pair statuses' );\n\t\t\treturn $row;\n\t\t};\n\t\t[ $out, $vector ] = $run( [ 'Wikidebates:prepareVectorViewCache', $target, '--json' ] );\n\t\tcheck( str_contains( $out, '\"state\":\"CREATED\"' ), 'Vector prepared first' );\n\t\t$cold = $pair( $command, $id, [ 'android' => 'MISS', 'iphone' => 'MISS' ] );\n\t\tsame( 2, $cold['renders'], 'Two independent cold mobile renders' );\n\t\tsame( 2, $cold['http_requests'], 'Two actual mobile GETs' );\n\t\tsame( 1, $cold['pace_calls'], 'Pace before the real second GET' );\n\t\tcheck( $cold['pace_ms'] >= 1500, 'Full requested delay preserved' );\n\t\techo 'WD_MOBILE_PAIR_COLD=' . json_encode( $cold, JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t$original = $this->parentRetentionSnapshot( $name );\n\t\t$beforeWarm = $this->renderCount();\n\t\tfor ( $i = 0; $i < 6; $i++ ) {\n\t\t\t$measures = [];\n\t\t\tforeach ( $i % 2 === 0 ? [ 'separate', 'grouped' ] : [ 'grouped', 'separate' ] as $side ) {\n\t\t\t\tif ( $side === 'grouped' ) {\n\t\t\t\t\t$measures[$side] = $pair( $command, $id, [ 'android' => 'LOCAL_HIT', 'iphone' => 'LOCAL_HIT' ] );\n\t\t\t\t} else {\n\t\t\t\t\t$rows = [];\n\t\t\t\t\tforeach ( [ 'android', 'iphone' ] as $device ) {\n\t\t\t\t\t\t[ $out, $row ] = $run( [ ...$command, '--device=' . $device ] );\n\t\t\t\t\t\t$result = \\MediaWiki\\Extension\\Wikidebates\\Reading\\CachePreparationResults::interpret(\n\t\t\t\t\t\t\t'minerva', $id, 0, $out );\n\t\t\t\t\t\tsame( [ 'ok' => true, 'status' => 'LOCAL_HIT' ], $result, 'Original single device hit' );\n\t\t\t\t\t\t$rows[] = $row;\n\t\t\t\t\t}\n\t\t\t\t\t$measures[$side] = [];\n\t\t\t\t\tforeach ( [ 'parent_ms', 'bootstrap_ms', 'wall_ms', 'cpu_us', 'renders', 'http_requests', 'pace_calls', 'pace_ms' ] as $key ) {\n\t\t\t\t\t\t$measures[$side][$key] = array_sum( array_column( $rows, $key ) );\n\t\t\t\t\t}\n\t\t\t\t\t$measures[$side]['peak_bytes'] = max( array_column( $rows, 'peak_bytes' ) );\n\t\t\t\t}\n\t\t\t\tsame( 0, $measures[$side]['renders'], 'Warm phase has no render' );\n\t\t\t\tsame( 0, $measures[$side]['http_requests'], 'Warm phase has no GET' );\n\t\t\t\tsame( 0, $measures[$side]['pace_calls'], 'Warm phase has no pacing wait' );\n\t\t\t}\n\t\t\techo 'WD_MOBILE_PAIR_SAMPLE=' . json_encode( [\n\t\t\t\t'language' => $this->language, 'pair' => $i + 1, 'measures' => $measures,\n\t\t\t], JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t}\n\t\tsame( $original, $this->parentRetentionSnapshot( $name ), 'Warm pair preserves all original files' );\n\t\tsame( $beforeWarm, $this->renderCount(), 'Warm pair never renders' );\n\n\t\t// Different saved argument: only the Android file is initially present.\n\t\t$partialId = \\MediaWiki\\Title\\Title::newFromText( $partial )->getArticleID();\n\t\t$partialCommand = [ 'MinervaFileCache:prewarm', '--page-id=' . $partialId, '--skip-valid', '--delay-ms=1500' ];\n\t\t[ $out, $row ] = $run( [ ...$partialCommand, '--device=android' ] );\n\t\tsame( [ 'ok' => true, 'status' => 'MISS' ],\n\t\t\t\\MediaWiki\\Extension\\Wikidebates\\Reading\\CachePreparationResults::interpret( 'minerva', $partialId, 0, $out ),\n\t\t\t'Only Android initially created' );\n\t\t$mixed = $pair( $partialCommand, $partialId, [ 'android' => 'LOCAL_HIT', 'iphone' => 'MISS' ] );\n\t\tsame( 1, $mixed['renders'], 'Only missing variant renders' );\n\t\tsame( 1, $mixed['http_requests'], 'Only missing variant requests' );\n\t\tsame( 0, $mixed['pace_calls'], 'No preceding GET requires pacing' );\n\t\techo 'WD_MOBILE_PAIR_MIXED=' . json_encode( $mixed, JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\techo \"WD_MOBILE_PAIR=PASS\\n\";\n\t}\n\n" + "\t/** Install actual legacy view/history filenames without using the reviewed store. */")
replace(core + "argumentGraphHttpMaintenance.php",
	"$mobilePacingOption = $argv[1] === 'MinervaFileCache:prewarm' &&",
	"""$mobilePacingOption = $argv[1] === 'MinervaFileCache:prewarm' &&
		$arg === '--device-pair' && getenv('WD_TEST_MOBILE_PAIR') === '1';
	$mobilePacingOption = $mobilePacingOption || $argv[1] === 'MinervaFileCache:prewarm' &&""")
# Existing guarded CLI wrapper has already checked the private state,
# actual installed checkout, socket, allowed commands and arguments.
replace(core + "argumentGraphHttpMaintenance.php",
	"require $cfg['install'] . '/maintenance/run.php';",
	"""if ( getenv( 'WD_TEST_MOBILE_PAIR' ) === '1' ) {
	$command = $argv[1];
	$started = hrtime( true );
	$cpuNow = static function (): int {
		$r = getrusage();
		return 1000000 * ( $r['ru_utime.tv_sec'] + $r['ru_stime.tv_sec'] ) +
			$r['ru_utime.tv_usec'] + $r['ru_stime.tv_usec'];
	};
	$cpu = $cpuNow();
	$GLOBALS['wdPreparationCostStarted'] = $started;
	register_shutdown_function( static function () use ( $state, $command, $started, $cpu, $cpuNow ) {
		$entry = $GLOBALS['wdPreparationCostExecute'] ?? null;
		if ( !is_int( $entry ) ) {
			return;
		}
		$end = hrtime( true );
		$report = [
			'command' => $command, 'bootstrap_ms' => ( $entry - $started ) / 1e6,
			'execute_to_shutdown_ms' => ( $end - $entry ) / 1e6,
			'wall_ms' => ( $end - $started ) / 1e6,
			'cpu_us' => $cpuNow() - $cpu, 'peak_bytes' => memory_get_peak_usage( false ),
			'http_requests' => $GLOBALS['wdPairHttp'] ?? 0,
			'pace_calls' => $GLOBALS['wdPairPaceCalls'] ?? 0,
			'pace_ms' => $GLOBALS['wdPairPaceMs'] ?? 0,
		];
		file_put_contents( $state . '/maintenance-resources.tmp', json_encode( $report, JSON_THROW_ON_ERROR ) );
		rename( $state . '/maintenance-resources.tmp', $state . '/maintenance-resources.json' );
	} );
}
require $cfg['install'] . '/maintenance/run.php';""")
for path in (
	"extensions/MinervaFileCache/maintenance/prewarm.php",
	"extensions/Wikidebates/maintenance/prepareVectorViewCache.php",
	"extensions/Wikidebates/maintenance/prepareReadingCache.php",
):
	replace(path, "\tpublic function execute() {",
		"""	public function execute() {
		if ( isset( $GLOBALS['wdPreparationCostStarted'] ) ) {
			$GLOBALS['wdPreparationCostExecute'] = hrtime( true );
		}""")

# Count actual native CLI HTTP attempts and elapsed native pacing. No web hook.
replace("extensions/MinervaFileCache/maintenance/prewarm.php",
	"\t\t\t\t\t\t\t\t\t$result = $request->execute();",
	"""									$GLOBALS['wdPairHttp'] = ( $GLOBALS['wdPairHttp'] ?? 0 ) + 1;
									$result = $request->execute();""")
replace("extensions/MinervaFileCache/src/TargetedHttpPacing.php",
	"\t\t$deadline = hrtime(true) + $delayMs * 1000000;",
	"""		$GLOBALS['wdPairPaceCalls'] = ($GLOBALS['wdPairPaceCalls'] ?? 0) + 1;
		$wdStarted = hrtime(true);
		$deadline = hrtime(true) + $delayMs * 1000000;""")
replace("extensions/MinervaFileCache/src/TargetedHttpPacing.php",
	"\t\t$after = $primary->selectRow(",
	"""		$GLOBALS['wdPairPaceMs'] = ($GLOBALS['wdPairPaceMs'] ?? 0) + (hrtime(true) - $wdStarted) / 1e6;
		$after = $primary->selectRow(""")
