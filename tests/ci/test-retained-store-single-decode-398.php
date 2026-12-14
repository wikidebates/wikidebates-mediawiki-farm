<?php
/**
 * TEST ONLY: compare the existing two-lock retained lookup against a one-decode
 * structural snapshot of the same installed Store. No Core authorization changes.
 * This experiment must never be merged or installed on a real wiki.
 */
declare(strict_types=1);

use MediaWiki\Extension\MinervaFileCache\Store;
use MediaWiki\Extension\Wikidebates\Reading\FilePublicationSeal;

function need(bool $ok, string $message): void {
	if (!$ok) { throw new RuntimeException($message); }
}
function replaceOnce(string $text, string $from, string $to): string {
	need(substr_count($text, $from) === 1, 'Unexpected source anchor');
	return str_replace($from, $to, $text);
}
function rangeSource(string $text, string $start, string $end): string {
	$a = strpos($text, $start);
	$b = $a === false ? false : strpos($text, $end, $a + strlen($start));
	need($a !== false && $b !== false, 'Unexpected source range');
	return substr($text, $a, $b - $a);
}
function facts(string $file): array {
	clearstatcache(true, $file);
	return [hash_file('sha256', $file), fileinode($file), filemtime($file), filesize($file)];
}
function summarize(array $values): array {
	sort($values, SORT_NUMERIC);
	$n = count($values);
	return ['p50_us' => ($values[intdiv($n - 1, 2)] + $values[intdiv($n, 2)]) / 2,
		'p95_us' => $values[(int)ceil($n * .95) - 1]];
}

$root = realpath(dirname(__DIR__, 2));
need(getenv('CI') === 'true' && getenv('GITHUB_ACTIONS') === 'true' &&
	getenv('WD_TEST_RETAINED_STORE') === '1' && $root === realpath((string)getenv('GITHUB_WORKSPACE')) &&
	!file_exists($root . '/LocalSettings.php'), 'Disposable Actions checkout required');
$original = file_get_contents($root . '/extensions/MinervaFileCache/src/Store.php');
need(is_string($original), 'Read exact Store');
$read = rangeSource($original, "\tpublic function read(string", "\t/** Structural check only;");
$peek = rangeSource($original, "\tpublic function readIfPresent(string", "\t/** @return array{generation:string,entry:?array} */");
$peek = replaceOnce($peek, 'public function readIfPresent(string $page, string $variant, array $identity): array {',
	'public function fixtureReadReplayIfPresent(string $page, string $variant, array $identity, bool $indirect): array {');
$peek = replaceOnce($peek, "'entry' => null,\n", "'entry' => null,\n\t\t\t\t'candidate' => null,\n");
$peek = replaceOnce($peek, '$this->read($page, $variant, $identity)',
	'$this->fixtureReadReplay($page, $variant, $identity, $indirect)');
$read = replaceOnce($read, 'public function read(string $page, string $variant, array $identity): array {',
	'private function fixtureReadReplay(string $page, string $variant, array $identity, bool $indirect): array {');
$read = replaceOnce($read, <<<'OLD'
			return ['generation' => $generation,
				'entry' => $this->validEntry($entry, $generation, $identity) ? $entry : null];
OLD, <<<'NEW'
			// Identity equality is already mandatory in validEntry. Do not
			// hash a known non-exact body only to repeat the same proof check
			// for its original identity below.
			$exact = $entry !== null && ($entry['identity'] ?? null) === $identity &&
				$this->validEntry($entry, $generation, $identity);
			$candidate = null;
			if (!$exact && ($identity['format'] ?? null) === 'WikidebatesReviewedGraphHTML-1' &&
				preg_match('/\A[a-f0-9]{32}\z/D', $generation)) {
				$candidate = $this->validatedSealedCandidate($entry, $generation, $variant,
					$indirect ? $this->retainedGeneration($dir, $generation) : null);
			}
			// Separate exact identity from structurally retained candidate.
			// No promotion, MAC check or replay authority is added here.
			return ['generation' => $generation, 'entry' => $exact ? $entry : null, 'candidate' => $candidate];
NEW);
$copy = replaceOnce($original, "\tprivate function decode(string \$path): ?array {",
	$peek . $read . "\tpublic int \$fixtureDecodes = 0;\n\n\tprivate function decode(string \$path): ?array {\n\t\t\$this->fixtureDecodes++;");

umask(0077);
$tmp = sys_get_temp_dir() . '/wd-single-decode-' . bin2hex(random_bytes(12));
need(mkdir($tmp, 0700), 'Create private disposable root');
try {
	need(file_put_contents($tmp . '/Store.php', $copy) === strlen($copy), 'Write test-only copy');
	require $tmp . '/Store.php';
	require $root . '/extensions/Wikidebates/src/Reading/FileTransclusionWitness.php';
	require $root . '/extensions/Wikidebates/src/Reading/FilePublicationSeal.php';
	$store = new Store($tmp, 'fixture', 0, 1048576);
	$identity = ['format' => 'WikidebatesReviewedGraphHTML-1', 'pageid' => 17, 'revision' => 42,
		'touched' => '20260101000000', 'epoch' => '1', 'coreEpoch' => '20260101000000',
		'contract' => str_repeat('a', 64), 'skin' => 'vector-2022'];
	$changed = array_replace($identity, ['contract' => str_repeat('b', 64), 'touched' => '20260102000000']);
	$epoch = str_repeat('e', 64);
	$secret = str_repeat('fixture-only-secret-', 4);
	$variant = 'vector-fixture';
	$seal = static fn(array $e, string $page, int $version): ?array =>
		FilePublicationSeal::create($e, 'html', 'fixture', $page, $variant, $secret, $epoch,
			$version === 3 ? [] : null);
	$baseline = static function (string $page, array $id, bool $indirect, string $v = '') use ($store, $variant): array {
		$v = $v === '' ? $variant : $v;
		$s = $store->readIfPresent($page, $v, $id);
		$s['candidate'] = $s['entry'] === null ? $store->readSealedCandidate($page, $v, $indirect) : null;
		return $s;
	};
	$check = static function (string $page, array $id, bool $indirect, string $expected, string $v = '') use (
		$store, $baseline, $variant
	): array {
		$v = $v === '' ? $variant : $v;
		$old = $baseline($page, $id, $indirect, $v);
		$new = $store->fixtureReadReplayIfPresent($page, $v, $id, $indirect);
		need($old['fresh'] === $new['fresh'] && ($old['fresh'] || $old['generation'] === $new['generation']) &&
			$old['entry'] === $new['entry'] && $old['candidate'] === $new['candidate'], 'Snapshot mismatch: ' . $expected);
		$actual = $new['entry'] !== null ? 'exact' : ($new['candidate'] !== null ? 'candidate' : 'miss');
		need($actual === $expected, 'Wrong structural result: ' . $expected);
		return $new;
	};
	$publish = static function (string $page, string $body, int $version = 3) use (
		$store, $identity, $variant, $seal
	): array {
		$s = $store->readIfPresent($page, $variant, $identity);
		$proof = ['stamp' => ['version' => 3, 'contract' => $identity['contract']], 'body_sha256' => hash('sha256', $body)];
		need($store->publish($page, $variant, $identity, $s['generation'], $body, [],
			time() + 1800, $s['fresh'], $proof, static fn(array $e) => $seal($e, $page, $version)), 'Publish real Store fixture');
		$entry = $store->read($page, $variant, $identity)['entry'];
		need(is_array($entry), 'Read exact publication');
		return $entry;
	};
	$pathFor = static fn(string $page): string => $tmp . '/' . hash('sha256', 'fixture') . '/' .
		substr(hash('sha256', $page), 0, 2) . '/' . hash('sha256', $page) . '/' . hash('sha256', $variant) . '.reviewed.cache';
	$check('Missing', $identity, true, 'miss');
	need(!is_dir($tmp . '/' . hash('sha256', 'fixture')), 'Cold read never creates directories');
	$entry = $publish('Safety', '<html>fixture</html>');
	$file = $pathFor('Safety');
	$originalBytes = file_get_contents($file);
	$originalFacts = facts($file);
	$check('Safety', $identity, true, 'exact');
	$check('Safety', $changed, false, 'candidate');
	$check('Safety', $changed, true, 'miss', 'another-variant');
	$store->invalidateIndirect('Safety');
	$check('Safety', $changed, false, 'miss');
	$actual = $check('Safety', $changed, true, 'candidate')['candidate'];
	need($actual === $entry && FilePublicationSeal::verifies($actual, 'html', 'fixture', 'Safety', $variant, $secret) &&
		facts($file) === $originalFacts, 'Original authentic bytes, inode, mtime and expiry preserved');
	$store->invalidateIndirect('Safety');
	$check('Safety', $changed, true, 'candidate');
	// Only the new structural lookup is compared; a current live Core
	// permission or MAC failure must still refuse it.
	foreach (['body' => 'corrupted', 'expires' => time() - 1, 'variant' => 'wrong'] as $key => $value) {
		$bad = array_replace($entry, [$key => $value]);
		file_put_contents($file, gzencode(json_encode($bad, JSON_THROW_ON_ERROR)));
		$check('Safety', $changed, true, 'miss');
	}
	$bad = $entry;
	unset($bad['retention']);
	file_put_contents($file, gzencode(json_encode($bad, JSON_THROW_ON_ERROR)));
	$check('Safety', $changed, true, 'miss');
	file_put_contents($file, 'invalid gzip');
	$check('Safety', $changed, true, 'miss');
	$bad = $entry;
	$bad['retention']['mac'] = str_repeat('c', 64);
	file_put_contents($file, gzencode(json_encode($bad, JSON_THROW_ON_ERROR)));
	$badCandidate = $check('Safety', $changed, true, 'candidate')['candidate'];
	need(!FilePublicationSeal::verifies($badCandidate, 'html', 'fixture', 'Safety', $variant, $secret),
		'Structural candidate is never proof of authentication');
	file_put_contents($file, $originalBytes);
	$oldWrite = $store->read('Safety', $variant, $identity)['generation'];
	$store->invalidateIndirect('Safety');
	need(!$store->publish('Safety', $variant, $identity, $oldWrite, $entry['body'], [],
		time() + 1800, false, $entry['reviewed_proof'], static fn(array $e) => $seal($e, 'Safety', 3)),
		'Old generation cannot publish');
	$store->invalidate('Safety');
	file_put_contents($file, $originalBytes);
	$check('Safety', $changed, true, 'miss');
	$publish('LegacyV2', '<html>legacy v2</html>', 2);
	$store->invalidateIndirect('LegacyV2');
	$check('LegacyV2', $changed, true, 'miss');
	echo "WD_SINGLE_DECODE_EQUIVALENCE=PASS\n";

	foreach ([18, 44, 256] as $kib) {
		$page = 'Benchmark_' . $kib;
		$body = '';
		for ($n = 0; strlen($body) < $kib * 1024; $n++) {
			$body .= '<p id="fixture-' . $n . '">' . hash('sha256', (string)$n) .
				' Public argument, parent, conclusion, reference.</p>';
		}
		$body = substr($body, 0, $kib * 1024);
		$entry = $publish($page, $body);
		$file = $pathFor($page);
		$originalFacts = facts($file);
		foreach (['exact', 'contract-change', 'indirect'] as $mode) {
			$id = $mode === 'exact' ? $identity : $changed;
			if ($mode === 'indirect') { $store->invalidateIndirect($page); }
			$check($page, $id, true, $mode === 'exact' ? 'exact' : 'candidate');
			$times = ['old' => [], 'single' => []];
			$paired = [];
			for ($round = -10; $round < 120; $round++) {
				$order = $round % 2 === 0 ? ['old', 'single'] : ['single', 'old'];
				$pair = [];
				foreach ($order as $method) {
					$store->fixtureDecodes = 0;
					$t = hrtime(true);
					$result = $method === 'old' ? $baseline($page, $id, true) :
						$store->fixtureReadReplayIfPresent($page, $variant, $id, true);
					$elapsed = (hrtime(true) - $t) / 1000;
					$actual = $mode === 'exact' ? $result['entry'] : $result['candidate'];
					need($actual === $entry, 'Original identity and data remain unchanged');
					need($store->fixtureDecodes === ($method === 'old' && $mode !== 'exact' ? 2 : 1),
						'Actual decode count');
					if ($round >= 0) { $times[$method][] = $elapsed; $pair[$method] = $elapsed; }
				}
				if ($round >= 0) { $paired[] = $pair['old'] - $pair['single']; }
			}
			need(facts($file) === $originalFacts, 'File facts unchanged throughout benchmark');
			echo 'WD_SINGLE_DECODE_SAMPLE=' . json_encode([
				'body_bytes' => strlen($body), 'compressed_bytes' => filesize($file), 'mode' => $mode,
				'pairs' => count($paired), 'old' => summarize($times['old']), 'single' => summarize($times['single']),
				'paired_saving' => summarize($paired), 'old_decodes' => $mode === 'exact' ? 1 : 2, 'single_decodes' => 1,
				'production_authorized' => false
			], JSON_THROW_ON_ERROR) . "\n";
		}
	}
	echo "WD_SINGLE_DECODE_BENCHMARK=PASS\n";
} finally {
	$it = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($tmp, FilesystemIterator::SKIP_DOTS),
		RecursiveIteratorIterator::CHILD_FIRST);
	foreach ($it as $file) {
		if ($file->isDir() && !$file->isLink()) { rmdir($file->getPathname()); }
		else { unlink($file->getPathname()); }
	}
	rmdir($tmp);
}
