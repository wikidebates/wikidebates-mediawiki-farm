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

# Additional independent boundary fixture: the previously validated warm benchmark is not repeated.
replace(core + "argumentGraphRecentDebates.php", "$httpLab->probeMobilePair( $b, $a );", "$httpLab->probeMobilePairBoundaries( $b, $a, static function () use ( $beta, $debate, $commit, $db ): void {\n\t\t\t\tfsSave( $beta, $debate() );\n\t\t\t\tfsFlush();\n\t\t\t\t$commit();\n\t\t\t\tcheck( Journal::pending( $db ) !== [], 'Actual ancestor edit closes the graph' );\n\t\t\t\tsame( null, GraphPreparationWindow::capture(), 'Dirty graph refuses new preparation' );\n\t\t\t\t$commit();\n\t\t\t} );")
replace(core + "argumentGraphHttpLab.php", "\t/** Actual two-device preparation, same files and alternating warm pairs. */", "\t/** Independent native changes after the first actual mobile outcome. */\n\tpublic function probeMobilePairBoundaries( string $child, string $deniable, callable $dirty ): void {\n\t\t$command = static function ( string $name ): array {\n\t\t\t$id = \\MediaWiki\\Title\\Title::newFromText( $name )->getArticleID();\n\t\t\tcheck( $id > 0, 'Existing fixture subject' );\n\t\t\treturn [ 'MinervaFileCache:prewarm', '--page-id=' . $id, '--skip-valid', '--delay-ms=1500', '--device-pair' ];\n\t\t};\n\t\t$runInterrupted = function ( array $args, string $first, callable $change, int $expectedRenders ): void {\n\t\t\t$entered = $this->state . '/pair-boundary-entered';\n\t\t\t$release = $this->state . '/pair-boundary-release';\n\t\t\t$resources = $this->state . '/maintenance-resources.json';\n\t\t\tforeach ( [ $entered, $release, $resources ] as $path ) {\n\t\t\t\tif ( is_file( $path ) ) { unlink( $path ); }\n\t\t\t}\n\t\t\t$log = $this->state . '/pair-boundary-' . bin2hex( random_bytes( 8 ) ) . '.log';\n\t\t\t$before = $this->renderCount();\n\t\t\t$p = proc_open( [ PHP_BINARY, __DIR__ . '/argumentGraphHttpMaintenance.php', ...$args ],\n\t\t\t\t[ [ 'pipe', 'r' ], [ 'file', $log, 'w' ], [ 'file', $log, 'a' ] ], $pipes, null,\n\t\t\t\tarray_merge( getenv(), [\n\t\t\t\t\t'WD_GRAPH_HTTP_STATE' => $this->state, 'WD_TEST_PAIR_BOUNDARY' => '1'\n\t\t\t\t] ) );\n\t\t\tcheck( is_resource( $p ), 'Actual pair child started' );\n\t\t\tfclose( $pipes[0] );\n\t\t\ttry {\n\t\t\t\t$deadline = hrtime( true ) + 20000000000;\n\t\t\t\tdo {\n\t\t\t\t\tclearstatcache( true, $entered );\n\t\t\t\t\tif ( is_file( $entered ) ) { break; }\n\t\t\t\t\tif ( !proc_get_status( $p )['running'] ) { break; }\n\t\t\t\t\tusleep( 20000 );\n\t\t\t\t} while ( hrtime( true ) < $deadline );\n\t\t\t\tcheck( is_file( $entered ), 'Pair reached first successful native outcome: ' . file_get_contents( $log ) );\n\t\t\t\tsame( $first, file_get_contents( $entered ), 'Expected first native outcome before mutation' );\n\t\t\t\t$change();\n\t\t\t\tcheck( touch( $release ), 'Release first/second variant barrier' );\n\t\t\t\t$deadline = hrtime( true ) + 20000000000;\n\t\t\t\tdo {\n\t\t\t\t\t$status = proc_get_status( $p );\n\t\t\t\t\tif ( !$status['running'] ) { break; }\n\t\t\t\t\tusleep( 20000 );\n\t\t\t\t} while ( hrtime( true ) < $deadline );\n\t\t\t\tcheck( !$status['running'], 'Pair child terminated after mutation' );\n\t\t\t\t$out = file_get_contents( $log );\n\t\t\t\tcheck( is_string( $out ) && !str_contains( $out, 'WD_MOBILE_PAIR_RESULT=' ) &&\n\t\t\t\t\tstr_contains( $out, 'Device pair boundary changed; retry independently.' ),\n\t\t\t\t\t'Mutation refuses complete pair explicitly: ' . $out );\n\t\t\t\tsame( 1, preg_match_all( '/^Completed [0-9]+;|^Completed [0-9]+ pages;/m', $out ),\n\t\t\t\t\t'Only first device completes' );\n\t\t\t\tcheck( is_file( $resources ), 'Actual child resource report' );\n\t\t\t\t$row = json_decode( file_get_contents( $resources ), true, 32, JSON_THROW_ON_ERROR );\n\t\t\t\tsame( $expectedRenders, $row['http_requests'], 'No second HTTP request after boundary refusal' );\n\t\t\t\tsame( 0, $row['pace_calls'], 'No second-device pacing after boundary refusal' );\n\t\t\t\tsame( $expectedRenders, $this->renderCount() - $before, 'No second skin render after boundary refusal' );\n\t\t\t\techo 'WD_MOBILE_PAIR_INTERRUPTED=' . json_encode( [\n\t\t\t\t\t'first' => $first, 'exit' => $status['exitcode'], 'http_requests' => $row['http_requests'],\n\t\t\t\t\t'complete_pair' => false\n\t\t\t\t], JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t\t} finally {\n\t\t\t\tif ( proc_get_status( $p )['running'] ) { proc_terminate( $p, 9 ); }\n\t\t\t\tproc_close( $p );\n\t\t\t\tforeach ( [ $entered, $release ] as $path ) {\n\t\t\t\t\tif ( is_file( $path ) ) { unlink( $path ); }\n\t\t\t\t}\n\t\t\t}\n\t\t};\n\t\t$warm = $command( $deniable );\n\t\t$first = $this->profileMaintenance( $warm );\n\t\tcheck( str_contains( $first, 'WD_MOBILE_PAIR_RESULT=' ), 'Both mobile files genuinely prepared first' );\n\t\t$before = $this->renderCount();\n\t\ttry {\n\t\t\t$runInterrupted( $warm, 'LOCAL_HIT', function (): void {\n\t\t\t\t$this->setFlag( 'deny-parent', true );\n\t\t\t}, 0 );\n\t\t} finally {\n\t\t\t$this->setFlag( 'deny-parent', false );\n\t\t}\n\t\t$restored = $this->profileMaintenance( $warm );\n\t\tcheck( preg_match( '/^WD_MOBILE_PAIR_RESULT=\\{[^\\r\\n]+\\}$/mD', $restored, $match ) === 1,\n\t\t\t'Restored permissions allow independent pair' );\n\t\t$result = json_decode( substr( $match[0], strlen( 'WD_MOBILE_PAIR_RESULT=' ) ), true, 32, JSON_THROW_ON_ERROR );\n\t\tsame( [ 'android' => 'LOCAL_HIT', 'iphone' => 'LOCAL_HIT' ], $result['devices'],\n\t\t\t'Restored permissions retain the two original files' );\n\t\tsame( $before, $this->renderCount(), 'Permission-only refusal and restoration require no render' );\n\t\techo \"WD_MOBILE_PAIR_PERMISSION_BOUNDARY=PASS\\n\";\n\n\t\t// Different, not yet warmed subject. Keep the first successful\n\t\t// Android fill but refuse a complete pair when the ancestor edit\n\t\t// closes the graph before the iPhone phase.\n\t\t$runInterrupted( $command( $child ), 'MISS', $dirty, 1 );\n\t\techo \"WD_MOBILE_PAIR_DIRTY_BOUNDARY=PASS\\n\";\n\t\techo \"WD_MOBILE_PAIR_BOUNDARIES=PASS\\n\";\n\t}\n\n\t/** Actual two-device preparation, same files and alternating warm pairs. */")
replace("extensions/MinervaFileCache/maintenance/prewarm.php", "\t\t\t$statuses[$device] = $outcome['status'];", "\t\t\t$statuses[$device] = $outcome['status'];\n\t\t\tif ( $device === 'android' && getenv( 'WD_TEST_PAIR_BOUNDARY' ) === '1' ) {\n\t\t\t\t$state = getenv( 'WD_GRAPH_HTTP_STATE' );\n\t\t\t\tif ( getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||\n\t\t\t\t\tgetenv( 'WD_TEST_DISPOSABLE_MARIADB' ) !== '1' ||\n\t\t\t\t\t!is_string( $state ) || !preg_match( '~^/tmp/wikidebates-[a-f0-9]{16}/graph-http$~D', $state ) ||\n\t\t\t\t\trealpath( $state ) !== $state ) {\n\t\t\t\t\tthrow new \\RuntimeException( 'Invalid disposable pair barrier' );\n\t\t\t\t}\n\t\t\t\tif ( file_put_contents( $state . '/pair-boundary-entered', $outcome['status'], LOCK_EX ) === false ) {\n\t\t\t\t\tthrow new \\RuntimeException( 'Cannot signal pair barrier' );\n\t\t\t\t}\n\t\t\t\t$deadline = hrtime( true ) + 20000000000;\n\t\t\t\tdo {\n\t\t\t\t\tclearstatcache( true, $state . '/pair-boundary-release' );\n\t\t\t\t\tif ( is_file( $state . '/pair-boundary-release' ) ) { break; }\n\t\t\t\t\tusleep( 20000 );\n\t\t\t\t} while ( hrtime( true ) < $deadline );\n\t\t\t\tif ( !is_file( $state . '/pair-boundary-release' ) ) {\n\t\t\t\t\tthrow new \\RuntimeException( 'Pair barrier timed out' );\n\t\t\t\t}\n\t\t\t}")
