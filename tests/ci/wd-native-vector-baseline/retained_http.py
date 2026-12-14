"""TEST ONLY: benchmark the same retained V3 payload using one or two Store decodes.
Runs after the already validated native-vector instrumentation. No production authorization
change, no permission caching, no new file format. Never install this checkout.
"""
import os
import pathlib
import sys

assert os.environ.get("CI") == "true" and os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("WD_TEST_DISPOSABLE_MARIADB") == "1"
assert os.environ.get("WD_TEST_RETAINED_HTTP") == "1"
root = pathlib.Path(sys.argv[1]).resolve()
assert root == pathlib.Path(os.environ["GITHUB_WORKSPACE"]).resolve()
assert not (root / "LocalSettings.php").exists()
def replace(path, old, new):
	file = root / path
	source = file.read_text()
	assert source.count(old) == 1, (path, old)
	file.write_text(source.replace(old, new))
def replace_range(path, first, last, new):
	file = root / path
	source = file.read_text()
	assert source.count(first) == 1, (path, first)
	start = source.index(first)
	end = source.index(last, start)
	file.write_text(source[:start] + new + source[end:])

replace("extensions/MinervaFileCache/src/Store.php",
	"\tprivate function decode(string $path): ?array {",
	"\tpublic function fixtureReadReplayIfPresent(string $page, string $variant, array $identity, bool $indirect): array {\n\t\t$dir = $this->pageDirectory($page, false);\n\t\tif (!is_file($dir . '/generation')) {\n\t\t\treturn [\n\t\t\t\t'generation' => bin2hex(random_bytes(16)),\n\t\t\t\t'entry' => null,\n\t\t\t\t'candidate' => null,\n\t\t\t\t'fresh' => true,\n\t\t\t];\n\t\t}\n\t\treturn $this->fixtureReadReplay($page, $variant, $identity, $indirect) + ['fresh' => false];\n\t}\n\n\tprivate function fixtureReadReplay(string $page, string $variant, array $identity, bool $indirect): array {\n\t\t$dir = $this->pageDirectory($page);\n\t\t// Ordinary hits may read in parallel; writers and invalidations remain exclusive.\n\t\t$lock = $this->lock($dir, 'page.lock', LOCK_SH);\n\t\tif (!$lock) { throw new \\RuntimeException('Cannot lock page cache'); }\n\t\ttry {\n\t\t\t$generation = @file_get_contents($dir . '/generation');\n\t\t\tif (!$generation) {\n\t\t\t\t// Never upgrade SH to EX while holding SH: two first readers could deadlock.\n\t\t\t\tfclose($lock);\n\t\t\t\t$lock = $this->lock($dir, 'page.lock', LOCK_EX);\n\t\t\t\tif (!$lock) { throw new \\RuntimeException('Cannot initialize page cache lock'); }\n\t\t\t\t$generation = @file_get_contents($dir . '/generation');\n\t\t\t\tif (!$generation) {\n\t\t\t\t\t$generation = bin2hex(random_bytes(16));\n\t\t\t\t\tif (@file_put_contents($dir . '/generation', $generation) === false) {\n\t\t\t\t\t\tthrow new \\RuntimeException('Cannot initialize cache generation');\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t\t$path = self::variantPath($dir, $variant, $identity);\n\t\t\t$entry = $this->decode($path);\n\t\t\t$exact = $entry !== null && ($entry['identity'] ?? null) === $identity &&\n\t\t\t\t$this->validEntry($entry, $generation, $identity);\n\t\t\t$candidate = null;\n\t\t\tif (!$exact && ($identity['format'] ?? null) === 'WikidebatesReviewedGraphHTML-1' &&\n\t\t\t\tpreg_match('/\\A[a-f0-9]{32}\\z/D', $generation)) {\n\t\t\t\t$candidate = $this->validatedSealedCandidate($entry, $generation, $variant,\n\t\t\t\t\t$indirect ? $this->retainedGeneration($dir, $generation) : null);\n\t\t\t}\n\t\t\treturn ['generation' => $generation, 'entry' => $exact ? $entry : null, 'candidate' => $candidate];\n\t\t} finally {\n\t\t\tif (is_resource($lock)) { fclose($lock); }\n\t\t}\n\t}\n\n\tprivate function decode(string $path): ?array {\n\t\tif (isset($GLOBALS['wdNativeVectorBench']) && str_contains($path, '/html-durable/')) {\n\t\t\t$GLOBALS['wdNativeVectorBench']['store_decodes']++;\n\t\t}")

replace("extensions/Wikidebates/src/Reading/GraphHtmlCache.php",
	"\t\t\t$snapshot = $store->readIfPresent($key, $variant, $identity);\n\t\t\t$entry = self::existingReplayCandidate($store, $key, $variant, $identity, $snapshot['entry']);",
	"\t\t\tif (defined('WD_DISPOSABLE_SINGLE_DECODE') && FileReplayPolicy::indirectEnabled() &&\n\t\t\t\tGraphFileRetention::mayReplayCandidate($config, $key, $identity)) {\n\t\t\t\t$snapshot = $store->fixtureReadReplayIfPresent($key, $variant, $identity, true);\n\t\t\t\t$entry = $snapshot['entry'] ?? $snapshot['candidate'];\n\t\t\t} else {\n\t\t\t\t$snapshot = $store->readIfPresent($key, $variant, $identity);\n\t\t\t\t$entry = self::existingReplayCandidate($store, $key, $variant, $identity, $snapshot['entry']);\n\t\t\t}")

replace("extensions/Wikidebates/tests/argumentGraphHttpRouter.php",
	"'guard_checks' => 0, 'guard_ns' => 0];",
	"'guard_checks' => 0, 'guard_ns' => 0, 'store_decodes' => 0];\n\tif (is_file($state . '/retained-http-single')) {\n\t\tif (getenv('WD_TEST_RETAINED_HTTP') !== '1' || !is_file($state . '/native-vector-durable') ||\n\t\t\t($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET' || array_keys($_GET) !== ['title'] ||\n\t\t\t!in_array($_GET['title'], json_decode(file_get_contents($state . '/native-vector-targets.json'),\n\t\t\t\ttrue, 32, JSON_THROW_ON_ERROR), true) ||\n\t\t\t!empty($_SERVER['HTTP_COOKIE']) || !empty($_SERVER['HTTP_AUTHORIZATION'])) {\n\t\t\tthrow new RuntimeException('Invalid disposable single-decode request');\n\t\t}\n\t\tdefine('WD_DISPOSABLE_SINGLE_DECODE', true);\n\t}")

replace("extensions/Wikidebates/tests/argumentGraphRecentDebates.php",
	"$httpLab->benchmarkNativeVector($targets);",
	"$httpLab->benchmarkNativeVector($targets, $human->getId());")

replace("extensions/Wikidebates/tests/argumentGraphHttpLab.php",
	"public function benchmarkNativeVector(array $targets): void {",
	"public function benchmarkNativeVector(array $targets, int $actorId): void {")

replace("extensions/Wikidebates/tests/argumentGraphHttpLab.php",
	"\t\t$curl = curl_init();",
	"\t\t$phase = 'exact';\n\t\t$singleFlag = $this->state . '/retained-http-single';\n\t\t$configPath = $this->state . '/config.json';\n\t\t$originalConfig = file_get_contents($configPath);\n\t\tcheck(is_string($originalConfig) && !is_file($singleFlag), 'Private original fixture configuration');\n\t\t$cfg = json_decode($originalConfig, true, 32, JSON_THROW_ON_ERROR);\n\t\t$originalEpoch = $cfg['fixture_replay_cache_epoch'] ?? '20200101000000';\n\t\t$rotate = static function (bool $enabled) use ($cfg, $configPath, $originalConfig, $originalEpoch): void {\n\t\t\t$candidate = $cfg;\n\t\t\t$candidate['fixture_replay_cache_epoch'] = $originalEpoch === '20230101000000' ?\n\t\t\t\t'20240101000000' : '20230101000000';\n\t\t\tcheck(file_put_contents($configPath, $enabled ?\n\t\t\t\tjson_encode($candidate, JSON_THROW_ON_ERROR) : $originalConfig) !== false, 'Actual fixture CacheEpoch setting');\n\t\t};\n\t\t$select = static function (bool $enabled) use ($singleFlag): void {\n\t\t\tif ($enabled) { check(touch($singleFlag), 'Select one-decode fixture branch'); }\n\t\t\telseif (is_file($singleFlag)) { check(unlink($singleFlag), 'Select existing two-read branch'); }\n\t\t};\n\t\t$fileFacts = static function (string $file): array {\n\t\t\tclearstatcache(true, $file);\n\t\t\treturn [hash_file('sha256', $file), fileinode($file), filemtime($file), filesize($file)];\n\t\t};\n\t\t$curl = curl_init();")

replace("extensions/Wikidebates/tests/argumentGraphHttpLab.php",
	"$configure, $resource, $curl\n\t\t): array {",
	"$configure, $resource, $curl, &$phase, $singleFlag, $originalEpoch\n\t\t): array {")

replace("extensions/Wikidebates/tests/argumentGraphHttpLab.php",
	"'guard_ns' => $res['guard_ns']];",
	"'guard_ns' => $res['guard_ns'], 'store_decodes' => $res['store_decodes'],\n\t\t\t\t'retained_phase' => $phase, 'single_decode' => is_file($singleFlag),\n\t\t\t\t'observed_core_epoch' => $res['observed_core_epoch'] ?? null];\n\t\t\t$expectedEpoch = $phase === 'epoch' ? ($originalEpoch === '20230101000000' ?\n\t\t\t\t'20240101000000' : '20230101000000') : $originalEpoch;\n\t\t\tsame($expectedEpoch, $row['observed_core_epoch'], 'Effective epoch observed at actual cache identity');\n\t\t\tif ($round >= 0) {\n\t\t\t\tsame(1, $res['guard_checks'], 'Same independent security marker check on every HIT');\n\t\t\t\tsame($phase === 'exact' || is_file($singleFlag) ? 1 : 2,\n\t\t\t\t\t$res['store_decodes'], 'Actual selected Store decode count');\n\t\t\t}")

replace_range("extensions/Wikidebates/tests/argumentGraphHttpLab.php",
	"\t\t\tforeach ($targets as $target) {\n\t\t\t\t// Generate both actual file formats",
	"\t\t\techo \"WD_NATIVE_VECTOR_SQL_ATTRIBUTION=PASS\\n\";",
	"\t\t\t$originals = [];\n\t\t\t$compare = function (array $target, array $original, string $file, array $facts) use (\n\t\t\t\t$sample, $select, $fileFacts\n\t\t\t): void {\n\t\t\t\tfor ($round = -4; $round < 40; $round++) {\n\t\t\t\t\tforeach ($round % 2 === 0 ? [false, true] : [true, false] as $single) {\n\t\t\t\t\t\t$select($single);\n\t\t\t\t\t\tsame($original, $sample($target, 'durable', false, $round),\n\t\t\t\t\t\t\t'Identical original HTTP response on both replay paths');\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t\t$select(false);\n\t\t\t\tsame($facts, $fileFacts($file), 'Both readers preserve original file bytes, inode, mtime and size');\n\t\t\t};\n\t\t\t// Publish genuine V3 files before any retained replay. Do not copy\n\t\t\t// or synthesize the payload to manufacture a HIT.\n\t\t\tforeach ($targets as $target) {\n\t\t\t\t$select(false);\n\t\t\t\t$sample($target, 'durable', true, -2);\n\t\t\t\t$original = $sample($target, 'durable', false, -1);\n\t\t\t\t$page = \\MediaWiki\\Title\\Title::newFromText($target[1])->getPrefixedDBkey();\n\t\t\t\t$key = hash('sha256', $page);\n\t\t\t\t$paths = glob($durableRoot . '/*/' . substr($key, 0, 2) . '/' . $key . '/*.reviewed.cache');\n\t\t\t\tsame(1, count($paths), 'One actual source-bearing HTML file');\n\t\t\t\t$file = $paths[0];\n\t\t\t\t$entry = json_decode(gzdecode(file_get_contents($file)), true, 512, JSON_THROW_ON_ERROR);\n\t\t\t\tsame(3, $entry['retention']['version'] ?? null, 'Genuine V3 seal');\n\t\t\t\tsame($epoch, $entry['retention']['security_epoch'] ?? null, 'Same reviewed fixture epoch');\n\t\t\t\tcheck(!array_key_exists('publication_source_expires', $entry), 'Initial policy without independent deadline');\n\t\t\t\t$originals[] = [$target, $original, $file, $fileFacts($file), $entry, $page];\n\t\t\t}\n\t\t\tforeach ($originals as [$target, $original, $file, $facts]) {\n\t\t\t\t$compare($target, $original, $file, $facts);\n\t\t\t}\n\t\t\t$phase = 'epoch';\n\t\t\t$rotate(true);\n\t\t\tforeach ($originals as [$target, $original, $file, $facts]) {\n\t\t\t\t$compare($target, $original, $file, $facts);\n\t\t\t}\n\t\t\t$rotate(false);\n\t\t\t$phase = 'indirect';\n\t\t\t// Actual Store operation for all four subjects, independent of\n\t\t\t// page touch, so the two-read difference is attributable.\n\t\t\t// The CLI driver loads Core only; the HTTP child loads MinervaFileCache.\n\t\t\t// Load the exact same instrumented Store in this disposable driver.\n\t\t\trequire_once MW_INSTALL_PATH . '/extensions/MinervaFileCache/src/Store.php';\n\t\t\t$store = new \\MediaWiki\\Extension\\MinervaFileCache\\Store(\n\t\t\t\t$durableRoot, \\MediaWiki\\WikiMap\\WikiMap::getCurrentWikiId(), 0, 4194304);\n\t\t\tforeach ($originals as [$target, $original, $file, $facts, $entry, $page]) {\n\t\t\t\t$store->invalidateIndirect($page);\n\t\t\t\tcheck(file_get_contents(dirname($file) . '/generation') !== $entry['generation'],\n\t\t\t\t\t'Actual write generation advanced');\n\t\t\t\t$compare($target, $original, $file, $facts);\n\t\t\t}\n\t\t\t// The guarded native maintenance fixture admits only this exact\n\t\t\t// child for normal purges. Use it without broadening that guard.\n\t\t\t[$target, $original, $file, $facts, $entry, $page] = $originals[0];\n\t\t\tsame('nested-argument', $target[0], 'Exact guarded native event subject');\n\t\t\t$id = $entry['identity']['pageid'];\n\t\t\t$event = json_decode($this->profileMaintenance(['native-file-event',\n\t\t\t\t'--page-id=' . $id, '--event=purge', '--actor-id=' . $actorId]), true, 32, JSON_THROW_ON_ERROR);\n\t\t\tsame('purge', $event['event'], 'Actual native purge');\n\t\t\tsame($event['before']['revision'], $event['after']['revision'], 'Own revision unchanged');\n\t\t\tcheck($event['after']['touched'] > $event['before']['touched'], 'Native purge really advances touch');\n\t\t\t$phase = 'native-purge';\n\t\t\t$compare($target, $original, $file, $facts);\n\t\t\t// Permission-only refusal, with no synthetic fill lock. The\n\t\t\t// ordinary fallback must not replay or overwrite the old file.\n\t\t\t$this->setFlag('deny-parent', true);\n\t\t\ttry {\n\t\t\t\tforeach ([false, true] as $single) {\n\t\t\t\t\t$select($single);\n\t\t\t\t\t$r = $this->request($target[1], 'vector');\n\t\t\t\t\tcheck(!in_array($r['cache'], ['HIT', 'MISS'], true), 'Both paths refuse denied historical parent');\n\t\t\t\t\tcheck(!$this->has($r['body'], 'WD native recent A parent'), 'Denied parent absent from fresh response');\n\t\t\t\t\tsame($facts, $fileFacts($file), 'Permission refusal preserves the old file');\n\t\t\t\t}\n\t\t\t} finally {\n\t\t\t\t$select(false);\n\t\t\t\t$this->setFlag('deny-parent', false);\n\t\t\t}\n\t\t\t$phase = 'native-purge';\n\t\t\tforeach ([false, true] as $single) {\n\t\t\t\t$select($single);\n\t\t\t\tsame($original, $sample($target, 'durable', false, -1), 'Restored permission readmits original');\n\t\t\t}\n\t\t\t$select(false);\n\t\t\tsame($facts, $fileFacts($file), 'Restored admission changes no file');\n\t\t\techo \"WD_RETAINED_HTTP_SINGLE_DECODE=PASS\\n\";\n")

replace("extensions/Wikidebates/tests/argumentGraphHttpLab.php",
	"\t\t} finally {\n\t\t\tcurl_close($curl);\n\t\t\t$configure('reviewed');",
	"\t\t} finally {\n\t\t\t$select(false);\n\t\t\t$rotate(false);\n\t\t\tcurl_close($curl);\n\t\t\t$configure('reviewed');")

# MediaWiki otherwise takes max(CacheEpoch, config wrapper mtime).
# Explicit epochs only in this isolated experiment; never alter a real wiki.
replace("extensions/Wikidebates/tests/argumentGraphHttpSettings.php",
	"...(isset($cfg['fixture_parser_config_test']) ? ['InvalidateCacheOnLocalSettingsChange' => false] : []),",
	"'InvalidateCacheOnLocalSettingsChange' => false,")

replace("extensions/Wikidebates/src/Reading/GraphHtmlCache.php",
	"\t\t\t$variant = $profile ?? $exact;\n\t\t\t$key = $title->getPrefixedDBkey();",
	"\t\t\tif (isset($GLOBALS['wdNativeVectorBench'])) {\n\t\t\t\t$GLOBALS['wdNativeVectorBench']['observed_core_epoch'] = $identity['coreEpoch'];\n\t\t\t}\n\t\t\t$variant = $profile ?? $exact;\n\t\t\t$key = $title->getPrefixedDBkey();")
