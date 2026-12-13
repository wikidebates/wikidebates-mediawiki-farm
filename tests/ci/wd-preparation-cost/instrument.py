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
	"if ( $httpEnabled && getenv( 'WD_TEST_PREPARATION_COST' ) !== '1' &&\n"
	"\tgetenv( 'WD_TEST_TARGETED_REPLAY' ) !== '1' &&")
replace(core + "argumentGraphRecentDebates.php",
	"\t\tif (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {",
	"""		if ( getenv( 'WD_TEST_PREPARATION_COST' ) === '1' ) {
			$category = \\MediaWiki\\Extension\\Wikidebates\\Reading\\ArgumentCategory::dbKey( $services->getMainConfig() );
			$isArgument = \\MediaWiki\\Extension\\Wikidebates\\Reading\\ArgumentCategory::containsPage(
				$db, Title::newFromText( $b )->getArticleID(), $category );
			$commit();
			$publish();
			$httpLab->probePreparationCost( $b, $isArgument );
			return;
		}
		if (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {""")
replace(core + "argumentGraphHttpLab.php",
	"\t/** Install actual legacy view/history filenames without using the reviewed store. */",
	"\t/** Attribute the installed maintenance phases, not visitor render overhead. */\n\tpublic function probePreparationCost( string $name, bool $isArgument ): void {\n\t\t$title = \\MediaWiki\\Title\\Title::newFromText( $name );\n\t\t$id = $title->getArticleID();\n\t\tcheck( $id > 0, 'Real saved target' );\n\t\t$target = '--page-id=' . $id;\n\t\t$commands = [\n\t\t\t'vector' => [ 'Wikidebates:prepareVectorViewCache', $target, '--json' ],\n\t\t\t'android' => [ 'MinervaFileCache:prewarm', $target, '--device=android', '--skip-valid', '--delay-ms=1500' ],\n\t\t\t'iphone' => [ 'MinervaFileCache:prewarm', $target, '--device=iphone', '--skip-valid', '--delay-ms=1500' ],\n\t\t];\n\t\tif ( $isArgument ) {\n\t\t\t$commands['reading'] = [ 'Wikidebates:prepareReadingCache', $target, '--json' ];\n\t\t}\n\t\t$original = null;\n\t\t$readingFiles = [];\n\t\t$renderBefore = $this->renderCount();\n\t\tfor ( $round = 0; $round < 6; $round++ ) {\n\t\t\tforeach ( $commands as $phase => $command ) {\n\t\t\t\t$path = $this->state . '/maintenance-resources.json';\n\t\t\t\tif ( is_file( $path ) ) {\n\t\t\t\t\tunlink( $path );\n\t\t\t\t}\n\t\t\t\t// Same pacing rule as the installed coordinator: a prior\n\t\t\t\t// actual mobile GET requires a paced second local miss.\n\t\t\t\tif ( $phase === 'iphone' && $round === 0 ) {\n\t\t\t\t\t$command[] = '--pace-before-http';\n\t\t\t\t}\n\t\t\t\t$before = $this->renderCount();\n\t\t\t\t$start = hrtime( true );\n\t\t\t\t$out = $this->profileMaintenance( $command );\n\t\t\t\t$parentMs = ( hrtime( true ) - $start ) / 1e6;\n\t\t\t\tcheck( is_file( $path ), 'Guarded CLI emitted resource sample' );\n\t\t\t\t$resources = json_decode( file_get_contents( $path ), true, 32, JSON_THROW_ON_ERROR );\n\t\t\t\tcheck( $resources['bootstrap_ms'] > 0 && $resources['cpu_us'] > 0, 'Measured real CLI bootstrap' );\n\t\t\t\tsame( $command[0], $resources['command'], 'Resources belong to exact maintenance command' );\n\t\t\t\t$kind = in_array( $phase, [ 'android', 'iphone' ], true ) ? 'minerva' : $phase;\n\t\t\t\t$outcome = \\MediaWiki\\Extension\\Wikidebates\\Reading\\CachePreparationResults::interpret( $kind, $id, 0, $out );\n\t\t\t\tcheck( $outcome['ok'], 'Installed coordinator accepts actual child outcome: ' . $out );\n\t\t\t\t$expected = match ( $phase ) {\n\t\t\t\t\t'vector' => $round === 0 ? 'CREATED' : 'LOCAL_HIT',\n\t\t\t\t\t'android', 'iphone' => $round === 0 ? 'MISS' : 'LOCAL_HIT',\n\t\t\t\t\t'reading' => $round === 0 ? 'created' : 'already-valid',\n\t\t\t\t};\n\t\t\t\tsame( $expected, $outcome['status'], 'Expected actual ' . $phase . ' state' );\n\t\t\t\t$rendered = $this->renderCount() - $before;\n\t\t\t\tsame( $round === 0 && $phase !== 'reading' ? 1 : 0, $rendered, 'Actual new skin render count' );\n\t\t\t\t$sample = $resources + [\n\t\t\t\t\t'language' => $this->language, 'phase' => $phase, 'round' => $round,\n\t\t\t\t\t'status' => $outcome['status'], 'parent_ms' => $parentMs,\n\t\t\t\t\t'renders' => $rendered, 'paced' => $phase === 'iphone' && $round === 0,\n\t\t\t\t];\n\t\t\t\tif ( $phase === 'reading' ) {\n\t\t\t\t\t$r = json_decode( trim( $out ), true, 32, JSON_THROW_ON_ERROR );\n\t\t\t\t\t$sample['sources'] = $r['sources'];\n\t\t\t\t}\n\t\t\t\techo 'WD_PREPARATION_COST_SAMPLE=' . json_encode( $sample, JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t\t}\n\t\t\tif ( $round === 0 ) {\n\t\t\t\tsame( $renderBefore + 3, $this->renderCount(), 'Three independently prepared native HTML variants' );\n\t\t\t\t$original = $this->parentRetentionSnapshot( $name );\n\t\t\t\tif ( $isArgument ) {\n\t\t\t\t\t$readingFiles = $this->targetedFragmentFiles( $name );\n\t\t\t\t\tcheck( $readingFiles !== [], 'Real derived Reading payload' );\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t\tsame( $original, $this->parentRetentionSnapshot( $name ), 'Warm CLI never replaces original files' );\n\t\tif ( $isArgument ) {\n\t\t\tsame( $readingFiles, $this->targetedFragmentFiles( $name ), 'Reading files unchanged' );\n\t\t}\n\t\tsame( $renderBefore + 3, $this->renderCount(), 'All later maintenance hits are local' );\n\t\techo 'WD_PREPARATION_COST=PASS' . \"\\n\";\n\t}\n\n" + "\t/** Install actual legacy view/history filenames without using the reviewed store. */")
# Existing guarded CLI wrapper has already checked the private state,
# actual installed checkout, socket, allowed commands and arguments.
replace(core + "argumentGraphHttpMaintenance.php",
	"require $cfg['install'] . '/maintenance/run.php';",
	"""if ( getenv( 'WD_TEST_PREPARATION_COST' ) === '1' ) {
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
