"""Small diagnostic run: SQL attribution and a single redundant-guard consolidation.

All transformations are applied only to the same guarded disposable Actions checkout.
Never deploy this instrumentation or the native comparator exceptions.
"""
import os
import pathlib
import sys

assert os.environ.get("CI") == "true" and os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("WD_TEST_NATIVE_VECTOR_BASELINE") == "1"
assert os.environ.get("WD_TEST_NATIVE_VECTOR_SQL_ATTRIBUTION") == "1"
assert os.environ.get("WD_TEST_DISPOSABLE_MARIADB") == "1"
root = pathlib.Path(sys.argv[1]).resolve()
assert root == pathlib.Path(os.environ["GITHUB_WORKSPACE"]).resolve()
assert not (root / "LocalSettings.php").exists()

def replace(path, old, new):
	file = root / path
	source = file.read_text()
	assert source.count(old) == 1, (path, old)
	file.write_text(source.replace(old, new))

core = "extensions/Wikidebates/"
tests = core + "tests/"
# Attribution adds instrumentation overhead. These timings must not be mixed
# with the existing 100-round, non-attributed reference benchmark.
replace("includes/libs/rdbms/database/Database.php",
	"$GLOBALS['wdNativeVectorBench']['sql_attempts']++;",
	"""$GLOBALS['wdNativeVectorBench']['sql_attempts']++;
			$caller = preg_match('/\\A[A-Za-z0-9_\\\\\\\\:.-]{1,200}\\z/D', $fname) ? $fname : 'other';
			$key = $caller . '|' . $sql->getVerb() . '|' . $this->getReferenceRole();
			$GLOBALS['wdNativeVectorBench']['sql_callers'][$key] =
				($GLOBALS['wdNativeVectorBench']['sql_callers'][$key] ?? 0) + 1;""")
replace(tests + "argumentGraphHttpRouter.php",
	"$GLOBALS['wdNativeVectorBench'] = ['native_loads' => 0, 'native_path' => null, 'parser_hits' => [], 'sql_attempts' => 0];",
	"""if (is_file($state . '/native-vector-deferred-subject')) {
		if (!is_file($state . '/native-vector-durable') ||
			($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET' || array_keys($_GET) !== ['title'] ||
			!in_array($_GET['title'], json_decode(file_get_contents($state . '/native-vector-targets.json'),
				true, 32, JSON_THROW_ON_ERROR), true) ||
			!empty($_SERVER['HTTP_COOKIE']) || !empty($_SERVER['HTTP_AUTHORIZATION'])) {
			throw new RuntimeException('Invalid disposable consolidated guard request');
		}
		define('WD_DISPOSABLE_DEFER_SUBJECT_GUARD', true);
	}
	$GLOBALS['wdNativeVectorBench'] = ['native_loads' => 0, 'native_path' => null, 'parser_hits' => [],
		'sql_attempts' => 0, 'sql_callers' => []];""")
# New files are created through the real independently reviewed publication
# path in a distinct root. The strict files and native files are unchanged.
replace(tests + "argumentGraphHttpSettings.php",
	"'WikidebatesNativeGraphFileReplayReview' => $cfg['fixture_file_replay'] ?? false,",
	"'WikidebatesNativeGraphFileReplayReview' => is_file($state . '/native-vector-durable') ?\n"
	"\t\t\t['security_epoch' => hash('sha256', 'fixture-native-vector-durable-comparator'), 'legacy_sources' => []] : false,")
replace(tests + "argumentGraphHttpSettings.php",
	"'WikidebatesNativeGraphIndirectFileRetention' => $cfg['fixture_indirect_file_retention'] ?? false,",
	"'WikidebatesNativeGraphIndirectFileRetention' => is_file($state . '/native-vector-durable') ?\n"
	"\t\t\thash('sha256', 'fixture-native-vector-durable-comparator') : false,")
replace(tests + "argumentGraphHttpSettings.php",
	"'WikidebatesNativeGraphIndependentFileDeadline' => getenv('WD_TEST_INDEPENDENT_FILE_DEADLINE') === '1' ?\n"
	"\t\t\t($cfg['fixture_independent_file_deadline'] ?? false) : false,",
	"'WikidebatesNativeGraphIndependentFileDeadline' => is_file($state . '/native-vector-durable') ?\n"
	"\t\t\thash('sha256', 'fixture-native-vector-durable-comparator') : false,")
replace(tests + "argumentGraphHttpSettings.php",
	"'WikidebatesNativeGraphParentFileRetention' => is_file( $state . '/editorial-links' ) ?\n"
	"\t\t\tis_file( $state . '/editorial-links-retention' ) : getenv( 'WD_TEST_PARENT_FILE_RETENTION' ) === '1',",
	"'WikidebatesNativeGraphParentFileRetention' => is_file($state . '/native-vector-durable'),")
replace(tests + "argumentGraphHttpSettings.php",
	"'MinervaFileCacheDirectory' => $state . '/html',",
	"'MinervaFileCacheDirectory' => $state . (is_file($state . '/native-vector-durable') ? '/html-durable' : '/html'),")
# An experimental deferral of only the duplicate subject guard. All actual
# admission checks (current subject ID/revision/touch/visibility and permissions,
# historical source visibility, before/after primary observations, fence, seal)
# stay intact. Other hooks and all native/legacy/non-HTML paths stay unchanged.
# A miss retains the original early subject check before any fill is started.
replace(core + "src/Reading/ReadingHooks.php",
	"\t\t\treturn AnonymousCacheSafety::matchesView($article->getTitle(),",
	"""\t\t\tif (defined('WD_DISPOSABLE_DEFER_SUBJECT_GUARD') && GraphHtmlCache::checking($article)) {
				return null;
			}
			return AnonymousCacheSafety::matchesView($article->getTitle(),""")
replace(core + "src/Reading/GraphHtmlCache.php",
	"\t\t\tif (!$snapshot['fresh']) {\n\t\t\t\t$fill = $store->startFill($key);",
	"""\t\t\tif (defined('WD_DISPOSABLE_DEFER_SUBJECT_GUARD') &&
				!AnonymousCacheSafety::matchesView($title, $identity['revision'], $identity['touched'])) {
				return self::bypass($context, 'extension-veto');
			}
			if (!$snapshot['fresh']) {
				$fill = $store->startFill($key);""")
lab = tests + "argumentGraphHttpLab.php"
replace(lab,
	"$native = $this->state . '/native-vector-baseline';",
	"""$native = $this->state . '/native-vector-baseline';
		$durable = $this->state . '/native-vector-durable';
		$deferred = $this->state . '/native-vector-deferred-subject';
		$durableRoot = $this->state . '/html-durable';
		$epoch = hash('sha256', 'fixture-native-vector-durable-comparator');
		check(mkdir($durableRoot, 0700) &&
			\\MediaWiki\\Extension\\Wikidebates\\Reading\\FileSecurityFence::rotate(
				$durableRoot, \\MediaWiki\\WikiMap\\WikiMap::getCurrentWikiId(), null, $epoch),
			'Actual independent security fence in separate disposable root');""")
replace(lab,
	"$configure = function (string $mode) use ($native): void {",
	"$configure = function (string $mode) use ($native, $durable, $deferred): void {")
replace(lab,
	"$this->setFlag('shared-reading', $mode === 'reviewed-shared');",
	"""$this->setFlag('shared-reading', in_array($mode, ['reviewed-shared', 'durable', 'durable-deferred'], true));
			foreach ([$durable => in_array($mode, ['durable', 'durable-deferred'], true),
				$deferred => $mode === 'durable-deferred'] as $path => $enabled) {
				if ($enabled) { check(touch($path), 'Disposable diagnostic mode'); }
				elseif (is_file($path)) { unlink($path); }
			}""")
replace(lab,
	"$reviewed = in_array($mode, ['reviewed', 'reviewed-shared'], true);",
	"$reviewed = in_array($mode, ['reviewed', 'reviewed-shared', 'durable', 'durable-deferred'], true);")
replace(lab,
	"'renders' => $renders, 'response_bytes' => strlen($body), 'file_state' => $cache];",
	"""'renders' => $renders, 'response_bytes' => strlen($body), 'file_state' => $cache,
				'sql_callers' => $res['sql_callers']];
			same($row['sql_attempts'], array_sum($row['sql_callers']), 'Every real SQL attempt attributed');""")
replace(lab,
	"$sample($target, 'reviewed-shared', false, -1);\n\t\t\t\t$base = ['native', 'reviewed', 'reviewed-shared', 'parser'];\n\t\t\t\tfor ($round = 0; $round < 100; $round++) {",
	"""$sample($target, 'reviewed-shared', false, -1);
				$sample($target, 'durable', true, -2);
				$durableOriginal = $sample($target, 'durable', false, -1);
				$subjectKey = hash('sha256', \\MediaWiki\\Title\\Title::newFromText($target[1])->getPrefixedDBkey());
				$paths = glob($durableRoot . '/*/' . substr($subjectKey, 0, 2) . '/' . $subjectKey . '/*.reviewed.cache');
				same(1, count($paths), 'One actual durable source');
				$payload = json_decode(gzdecode(file_get_contents($paths[0])), true, 512, JSON_THROW_ON_ERROR);
				same(3, $payload['retention']['version'] ?? null, 'Actual V3 publication; no strict masquerade');
				same($epoch, $payload['retention']['security_epoch'] ?? null, 'Actual independently approved fixture epoch');
				check(is_int($payload['publication_source_expires'] ?? null), 'Independent publication source deadline');
				$durableHash = hash_file('sha256', $paths[0]);
				$sample($target, 'durable-deferred', false, -1);
				$base = ['native', 'reviewed', 'reviewed-shared', 'durable', 'durable-deferred', 'parser'];
				for ($round = 0; $round < 12; $round++) {""")
replace(lab,
	"$order = $round % 8 >= 4 ? array_reverse($base) : $base;\n\t\t\t\t\t$shift = $round % 4;",
	"$order = $round >= 6 ? array_reverse($base) : $base;\n\t\t\t\t\t$shift = $round % 6;")
replace(lab,
	"} elseif ($mode !== 'parser') {\n\t\t\t\t\t\t\tsame($reviewedOriginal['hash'], $actual['hash'], 'Same reviewed file with switch on/off');",
	"""} elseif (in_array($mode, ['durable', 'durable-deferred'], true)) {
							same($durableOriginal['hash'], $actual['hash'], 'Same authenticated V3 file with both guard placements');
						} elseif ($mode !== 'parser') {
							same($reviewedOriginal['hash'], $actual['hash'], 'Same reviewed file with switch on/off');""")
replace(lab,
	"\t\t\t}\n\t\t\techo \"WD_NATIVE_VECTOR_BASELINE=PASS\\n\";",
	"\t\t\t\tsame($durableHash, hash_file('sha256', $paths[0]), 'Durable V3 file unchanged throughout diagnostic');\n\t\t\t}\n\t\t\techo \"WD_NATIVE_VECTOR_SQL_ATTRIBUTION=PASS\\n\";")
