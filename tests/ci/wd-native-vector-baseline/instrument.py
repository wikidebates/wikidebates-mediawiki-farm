"""Benchmark the real native Vector path only in a guarded disposable Actions checkout."""
import os
import pathlib
import sys

assert os.environ.get("CI") == "true" and os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("WD_TEST_NATIVE_VECTOR_BASELINE") == "1"
assert os.environ.get("WD_TEST_DISPOSABLE_MARIADB") == "1"
root = pathlib.Path(sys.argv[1]).resolve()
assert not (root / "LocalSettings.php").exists()
assert root == pathlib.Path(os.environ["GITHUB_WORKSPACE"]).resolve()

def replace(path, old, new):
	file = root / path
	source = file.read_text()
	assert source.count(old) == 1, (path, old)
	file.write_text(source.replace(old, new))

core = "extensions/Wikidebates/"
tests = core + "tests/"
# These three opt-in exceptions are NEVER committed to production PHP.
# Actual native early lookup, eligibility, saveToFileCache and loadFromFileCache
# implementations stay intact. The fixture router alone can set this constant,
# after its existing marked MariaDB, CI and loopback guards have passed.
flag = "WD_DISPOSABLE_NATIVE_VECTOR_COMPARATOR"
review = r"\MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview::enabled()"
replace("includes/cache/HTMLFileCache.php", review + " ) {",
	review + " && !( $mode === self::MODE_NORMAL && defined( '" + flag + "' ) ) ) {")
replace("includes/page/Article.php", review + " ) {",
	review + " && !defined( '" + flag + "' ) ) {")
replace(core + "src/Reading/ReadingHooks.php",
	"&& !GraphHtmlCache::checking($article) ) {",
	"&& !GraphHtmlCache::checking($article) && !defined( '" + flag + "' ) ) {")
# Actual native file-read observation; no synthetic readfile or cache seed.
replace("includes/cache/HTMLFileCache.php",
	"\t\t$filename = $this->cachePath();\n",
	"""\t\t$filename = $this->cachePath();
		if ( isset( $GLOBALS['wdNativeVectorBench'] ) ) {
			$GLOBALS['wdNativeVectorBench']['native_loads']++;
			$GLOBALS['wdNativeVectorBench']['native_path'] = $filename;
		}
""")
replace("includes/parser/ParserCache.php",
	"\t\t$this->incrementStats( $page, 'hit' );\n\t\treturn $value;",
	"""\t\t$this->incrementStats( $page, 'hit' );
		if ( isset( $GLOBALS['wdNativeVectorBench'] ) ) {
			$GLOBALS['wdNativeVectorBench']['parser_hits'][] = $value->getCacheRevisionId();
		}
		return $value;""")
replace("includes/libs/rdbms/database/Database.php",
	"\t\t$status = $this->doSingleStatementQuery( $cStatement );",
	"""\t\tif ( isset( $GLOBALS['wdNativeVectorBench'] ) ) {
			$GLOBALS['wdNativeVectorBench']['sql_attempts']++;
		}
		$status = $this->doSingleStatementQuery( $cStatement );""")
replace(tests + "argumentGraphHttpRouter.php",
	"define( 'MW_INSTALL_PATH', $cfg['install'] );",
	"""if ($path === '/index.php' && getenv('CI') === 'true' && getenv('GITHUB_ACTIONS') === 'true' &&
	getenv('WD_TEST_NATIVE_VECTOR_BASELINE') === '1' && getenv('WD_TEST_DISPOSABLE_MARIADB') === '1') {
	if (is_file($state . '/native-vector-baseline')) {
		$allowed = json_decode(file_get_contents($state . '/native-vector-targets.json'), true, 32, JSON_THROW_ON_ERROR);
		if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET' || array_keys($_GET) !== ['title'] ||
			!in_array($_GET['title'], $allowed, true) ||
			!empty($_SERVER['HTTP_COOKIE']) || !empty($_SERVER['HTTP_AUTHORIZATION'])) {
			throw new RuntimeException('Invalid native comparator request');
		}
		define('WD_DISPOSABLE_NATIVE_VECTOR_COMPARATOR', true);
	}
	$GLOBALS['wdNativeVectorBench'] = ['native_loads' => 0, 'native_path' => null, 'parser_hits' => [], 'sql_attempts' => 0];
	$begin = hrtime(true);
	$cpuNow = static function (): int {
		$r = getrusage();
		return 1000000 * ($r['ru_utime.tv_sec'] + $r['ru_stime.tv_sec']) +
			$r['ru_utime.tv_usec'] + $r['ru_stime.tv_usec'];
	};
	$cpuBefore = $cpuNow();
	register_shutdown_function(static function () use ($state, $begin, $cpuNow, $cpuBefore): void {
		$data = $GLOBALS['wdNativeVectorBench'] + [
			'wall_ms' => (hrtime(true) - $begin) / 1e6,
			'cpu_us' => $cpuNow() - $cpuBefore, 'peak_bytes' => memory_get_peak_usage(true)
		];
		$p = $state . '/view-resources.json';
		file_put_contents($p . '.tmp', json_encode($data, JSON_THROW_ON_ERROR));
		rename($p . '.tmp', $p);
	});
}
define( 'MW_INSTALL_PATH', $cfg['install'] );""")
# Reuse same real graph and saved revisions. All caches use the same MariaDB
# backend, instrumentation and request context. No simulated ParserCache.
replace(tests + "argumentGraphHttpSettings.php",
	"'MainCacheType' => $sourceGeneration === null ? CACHE_NONE : CACHE_DB,",
	"'MainCacheType' => CACHE_DB,\n\t\t'EnableSidebarCache' => true, 'SidebarCacheExpiry' => 3600,\n\t\t'AdaptiveMessageCache' => false,")
replace(tests + "argumentGraphRecentDebates.php",
	"\t\tif (getenv('WD_TEST_SHARED_READING') === '1') {",
	"""\t\tif (getenv('WD_TEST_NATIVE_VECTOR_BASELINE') === '1') {
			check(getenv('CI') === 'true' && getenv('GITHUB_ACTIONS') === 'true',
				'Disposable native comparator only');
			$targets = [];
			foreach ([
				['nested-argument', $b, 'WD graph readable summary'],
				['parent-argument', $a, 'Robot edit'],
				['debate', $alpha, $a],
				['ordinary', $neutralName, 'Ordinary content independent of the graph']
			] as [$kind, $name, $required]) {
				$record = $services->getRevisionLookup()->getRevisionByTitle(Title::newFromText($name));
				check($record !== null, 'Actual saved target revision');
				$targets[] = [$kind, $name, $record->getId(), $required];
			}
			same([], Journal::pending($db), 'Clean certified fixture');
			$commit();
			$publish();
			$httpLab->benchmarkNativeVector($targets);
			return;
		}
		if (getenv('WD_TEST_SHARED_READING') === '1') {""")
method = (root / "tests/ci/wd-native-vector-baseline/method.php.txt").read_text()
anchor = "\t/** Install actual legacy view/history filenames without using the reviewed store. */"
replace(tests + "argumentGraphHttpLab.php", anchor, method + anchor)
