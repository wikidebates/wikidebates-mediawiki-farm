<?php

require dirname(__DIR__) . '/src/Store.php';
require dirname(__DIR__) . '/src/ResponsePolicy.php';
use MediaWiki\Extension\MinervaFileCache\Store;
use MediaWiki\Extension\MinervaFileCache\ResponsePolicy;

$assertions = 0;
function check($value, string $message): void {
	global $assertions;
	if (!$value) { throw new RuntimeException($message); }
	$assertions++;
}
$manifest = json_decode(file_get_contents(dirname(__DIR__) . '/extension.json'), true, 512, JSON_THROW_ON_ERROR);
check(($manifest['config']['MinervaFileCacheEnabled']['value'] ?? null) === true,
	'Loading the extension enables mobile file cache by default');
check(($manifest['config']['MinervaFileCacheTTL']['value'] ?? null) === 0,
	'Default Minerva cache does not expire by age');
$dir = sys_get_temp_dir() . '/minerva-store-unit-' . bin2hex(random_bytes(6));
mkdir($dir, 0700);
try {
	$store = new Store($dir, 'wiki-one', 300, 4096);
	$identity = ['revision' => 1, 'touched' => '20261022000000'];
	// A cold page that never becomes cacheable must not allocate a directory,
	// lock file or generation file simply because it was viewed.
	$lazy = new Store($dir, 'lazy-wiki', 300, 4096);
	$unpublished = $lazy->readIfPresent('Uncacheable', 'android', $identity);
	check($unpublished['entry'] === null && $unpublished['fresh'] === true,
		'Optimistic cold read misses');
	check($lazy->statistics()['pages'] === 0, 'Uncacheable cold read creates no directory');
	$firstCandidate = $lazy->readIfPresent('Cacheable', 'android', $identity);
	check($lazy->publish('Cacheable', 'android', $identity, $firstCandidate['generation'],
		'FIRST_HTML', [], PHP_INT_MAX, true), 'Cold publication initializes a generation');
	$firstHit = $lazy->readIfPresent('Cacheable', 'android', $identity);
	check($firstHit['fresh'] === false && $firstHit['entry']['body'] === 'FIRST_HTML',
		'Published cold content becomes an ordinary valid HIT');
	// A purge between the cold snapshot and the first publish must prevent
	// stale HTML from ever creating a valid cache generation.
	$race = $lazy->readIfPresent('Concurrent_purge', 'android', $identity);
	$lazy->invalidate('Concurrent_purge');
	check(!$lazy->publish('Concurrent_purge', 'android', $identity, $race['generation'],
		'STALE_HTML', [], PHP_INT_MAX, true), 'Concurrent invalidation vetoes stale first publication');
	check($lazy->readIfPresent('Concurrent_purge', 'android', $identity)['entry'] === null,
		'Purged first render leaves no cached HTML');
	// Only the first simultaneous cold renderer may initialize an untracked page.
	$winner = $lazy->readIfPresent('First_wins', 'android', $identity);
	$loser = $lazy->readIfPresent('First_wins', 'android', $identity);
	check($lazy->publish('First_wins', 'android', $identity, $winner['generation'],
		'WINNER', [], PHP_INT_MAX, true), 'First cold renderer publishes');
	check(!$lazy->publish('First_wins', 'android', $identity, $loser['generation'],
		'LOSER', [], PHP_INT_MAX, true), 'Second cold renderer cannot overwrite the first');
	check($lazy->readIfPresent('First_wins', 'android', $identity)['entry']['body'] === 'WINNER',
		'Concurrent cold publications keep the first valid content');
	// Pre-existing page generations still use the ordinary locking protocol.
	$legacy = new Store($dir, 'pre-existing-wiki', 300, 4096);
	$legacySnapshot = $legacy->read('Existing', 'android', $identity);
	$legacyPeek = $legacy->readIfPresent('Existing', 'android', $identity);
	check(!$legacyPeek['fresh'] && $legacyPeek['generation'] === $legacySnapshot['generation'],
		'Existing page generation is respected by lazy reader');
	check($legacy->publish('Existing', 'android', $identity, $legacyPeek['generation'], 'LEGACY', []),
		'Pre-existing page remains writable without first-publication mode');


	// Reviewed HTML is a separate identity domain with an exact proof
	// deadline even when ordinary files have no age-driven expiry.
	$reviewStore = new Store($dir, 'reviewed-wiki', 0, 4096);
	$reviewIdentity = ['format' => 'WikidebatesReviewedGraphHTML-1', 'revision' => 1,
		'touched' => '20261022000000', 'skin' => 'vector-2022'];
	$reviewBody = 'EXACT_REVIEWED_HTML';
	$proof = ['stamp' => ['epoch' => 7], 'body_sha256' => hash('sha256', $reviewBody)];
	$reviewSnapshot = $reviewStore->readIfPresent('Reviewed', 'vector', $reviewIdentity);
	$deadline = time() + 40;
	check(!$reviewStore->publish('Reviewed', 'vector', $reviewIdentity, $reviewSnapshot['generation'],
		$reviewBody, [], $deadline, true), 'Reviewed format refuses unproved publication');
	check(!$reviewStore->publish('Reviewed', 'vector', $identity, $reviewSnapshot['generation'],
		$reviewBody, [], $deadline, true, $proof), 'Legacy format cannot carry reviewed proof');
	check(!$reviewStore->publish('Reviewed', 'vector', $reviewIdentity, $reviewSnapshot['generation'],
		'OTHER_BYTES', [], $deadline, true, $proof), 'Proof cannot be attached to a different body');
	check($reviewStore->publish('Reviewed', 'vector', $reviewIdentity, $reviewSnapshot['generation'],
		$reviewBody, [], $deadline, true, $proof), 'Reviewed body and proof published atomically');
	$reviewHit = $reviewStore->read('Reviewed', 'vector', $reviewIdentity)['entry'];
	check($reviewHit['body'] === $reviewBody && $reviewHit['reviewed_proof'] === $proof &&
		$reviewHit['expires'] === $deadline, 'Exact body, proof and deadline round trip');
	check($reviewStore->read('Reviewed', 'vector', $identity)['entry'] === null,
		'Legacy read never replays reviewed HTML');
	check($reviewStore->read('Reviewed', 'minerva', $reviewIdentity)['entry'] === null,
		'Desktop and mobile variants stay isolated');
	$reviewPath = glob($dir . '/' . hash('sha256', 'reviewed-wiki') . '/*/*/*.cache')[0];
	$forged = $reviewHit;
	$forged['body'] = 'OTHER_BYTES';
	file_put_contents($reviewPath, gzencode(json_encode($forged), 3));
	check($reviewStore->read('Reviewed', 'vector', $reviewIdentity)['entry'] === null,
		'Corrupt stored body fails proof binding');
	$forged = $reviewHit;
	$forged['expires'] = time() - 1;
	file_put_contents($reviewPath, gzencode(json_encode($forged), 3));
	check($reviewStore->read('Reviewed', 'vector', $reviewIdentity)['entry'] === null,
		'Reviewed proof deadline remains enforced with TTL zero');
	// Cleanup at TTL zero is opt-in and must never evict a legacy variant.
	check(str_ends_with($reviewPath, '.reviewed.cache'), 'Reviewed filename domain is explicit');
	check($reviewStore->publish('Reviewed', 'legacy', $identity, $reviewSnapshot['generation'],
		'LEGACY_RETAINED', []), 'Legacy and reviewed variants share the same purge generation');
	check($reviewStore->publish('Reviewed', 'minerva', $reviewIdentity, $reviewSnapshot['generation'],
		$reviewBody, [], $deadline, false, $proof), 'Live reviewed variant exists alongside expired file');
	check($reviewStore->prune() === 0 && is_file($reviewPath), 'Default unlimited cleanup remains a no-op');
	touch($reviewPath, $deadline);
	check($reviewStore->prune(true) === 1 && !is_file($reviewPath),
		'Reviewed cleanup checks actual deadline even with misleading future mtime');
	check($reviewStore->read('Reviewed', 'legacy', $identity)['entry']['body'] === 'LEGACY_RETAINED',
		'Reviewed cleanup preserves legacy file at TTL zero');
	check($reviewStore->read('Reviewed', 'minerva', $reviewIdentity)['entry']['body'] === $reviewBody,
		'Reviewed cleanup preserves a live proof');
	$reviewStore->invalidate('Reviewed');
	check($reviewStore->read('Reviewed', 'legacy', $identity)['entry'] === null &&
		$reviewStore->read('Reviewed', 'minerva', $reviewIdentity)['entry'] === null,
		'Page invalidation covers both filename domains');
	check(!$reviewStore->publish('Reviewed', 'vector', $reviewIdentity, $reviewSnapshot['generation'],
		$reviewBody, [], $deadline, false, $proof), 'Old proof cannot override a page purge');

	$privateHeaders = ['Content-Type: text/html; charset=UTF-8', 'Cache-Control: private, no-store, max-age=0',
		'Vary: Cookie, User-Agent, Accept-Encoding'];
	foreach (['vector', 'vector-2022', 'minerva'] as $skin) {
		$html = '<html><body class="mw-page skin-' . $skin . '">' . str_repeat('x', 600) . '</body></html>';
		check(is_array(ResponsePolicy::headersForReviewedStorage($html, $privateHeaders, $skin)),
			'Reviewed exact private transport supports ' . $skin);
		$connectionHeaders = ResponsePolicy::headersForReviewedStorage($html,
			[...$privateHeaders, 'Connection: close'], $skin);
		check($connectionHeaders !== null && !isset($connectionHeaders['connection']),
			'Accept MW connection closure without storing or replaying it');
		foreach ([
			['Connection: close, Content-Type'],
			['Connection: keep-alive'],
			['Connection: close', 'Connection: close'],
			['Connection: close', 'Set-Cookie: x=1'],
			['Connection: close', 'Transfer-Encoding: chunked'],
			['Connection: close', 'X-Unknown-Policy: yes'],
			['X-Response-Substitute: true'],
			['X-Database-Lagged: true'],
		] as $unsafe) {
			check(ResponsePolicy::headersForReviewedStorage($html, [...$privateHeaders, ...$unsafe], $skin) === null,
				'Closure does not authorize other connection options or response headers');
		}
		check(ResponsePolicy::headersForReviewedStorage($html, ['Content-Type: text/html'], $skin) === null,
			'Reviewed response must explicitly forbid upstream reuse');
		check(ResponsePolicy::headersForReviewedStorage($html, [...$privateHeaders, 'Set-Cookie: x=1'], $skin) === null,
			'Reviewed response with cookie must not be stored');
		check(ResponsePolicy::headersForReviewedStorage($html, [...$privateHeaders, 'Vary: X-Unknown'], $skin) === null,
			'Unknown variation refuses reviewed storage');
		check(ResponsePolicy::headersForReviewedStorage(str_replace('<body', '<body nonce="abc"', $html),
			$privateHeaders, $skin) === null, 'Nonce-bearing reviewed HTML is never stored');
	}
	check(ResponsePolicy::headersForStorage('<html><body class="skin-minerva">' . str_repeat('x', 600) .
		'</body></html>', $privateHeaders) === null, 'Legacy Minerva still refuses no-store responses');

	$first = $store->read('A', 'android', $identity);
	check($first['entry'] === null, 'Cold read misses');
	$fill = $store->startFill('A');
	check(is_resource($fill) && $store->startFill('A') === false, 'Concurrent cache fills are excluded');
	check($store->publish('A', 'android', $identity, $first['generation'], '<html>Résumé</html>', ['content-type' => ['text/html']]), 'Atomic publication succeeds');
	fclose($fill);
	check($store->read('A', 'android', $identity)['entry']['body'] === '<html>Résumé</html>', 'Body bytes round-trip exactly');
	$cached = glob($dir . '/' . hash('sha256', 'wiki-one') . '/*/*/*.cache')[0];
	clearstatcache(true, $cached);
	check(filemtime($cached) > time(), 'New cache files store their expiry in mtime');
	check($store->prune() === 0, 'Prune preserves fresh files without decoding');
	check(touch($cached, time() - 5), 'Simulate an entry written by an older version');
	check($store->prune() === 0, 'Prune preserves a valid legacy file');
	clearstatcache(true, $cached);
	check(filemtime($cached) > time(), 'Prune migrates legacy metadata to the expiry timestamp');
	check(touch($cached, time() + 301), 'Simulate an implausible future timestamp');
	check($store->prune() === 0, 'Prune validates unexpected future timestamps');
	clearstatcache(true, $cached);
	check(filemtime($cached) <= time() + 300, 'Prune corrects unexpected future timestamps');
	check($store->read('A', 'iphone', $identity)['entry'] === null, 'User agent variants are isolated');
	$stats = $store->statistics();
	check($stats['pages'] === 1 && $stats['files'] === 1 &&
		$stats['bytes'] > 0 && $stats['maxVariantsPerPage'] === 1,
		'Statistics count stored files and variants without decoding payloads');
	check($stats['pagesWithMultipleVariants'] === 0 && $stats['variantDistribution']['one'] === 1,
		'A page with one variant is classified correctly');
	$fragmentVariant = json_encode(['https://fr.example.test/wiki/A', 'https', 'https://fr.example.test',
		'fr', 'fr.example.test', 'TestBrowser', 'fr', '']);
	check($store->publish('A', $fragmentVariant, $identity, $first['generation'], 'FRAGMENT',
		['content-type' => ['text/html']]), 'Publish a fragment-compatible variant');
	$stats = $store->statistics();
	check($stats['pagesWithMultipleVariants'] === 1 && $stats['variantDistribution']['twoToFive'] === 1 &&
		$stats['maxVariantsPerPage'] === 2, 'Two distinct variants are counted on one page');
	$audit = $store->analyzeVariants(1);
	check($audit['scannedPages'] === 1 && $audit['pagesWithMultipleFiles'] === 1 &&
		$audit['validEntries'] === 2 && $audit['divergentPages'] === 1 &&
		$audit['identicalExtraEntries'] === 0, 'Distinct mobile HTML remains distinguishable');
	$duplicateVariant = json_encode(['https://fr.example.test/wiki/A', 'https', 'https://fr.example.test',
		'fr', 'fr.example.test', 'AnotherBrowser', 'fr', '']);
	check($store->publish('A', $duplicateVariant, $identity, $first['generation'], 'FRAGMENT',
		['content-type' => ['text/html']]), 'Publish a separate but byte-identical variant');
	$audit = $store->analyzeVariants(1);
	check($audit['validEntries'] === 3 && $audit['identicalExtraEntries'] === 1 &&
		$audit['divergentPages'] === 1, 'Audit reports exactly identical duplicate cache entries');
	check($audit['comparablePages'] === 1 &&
		$audit['pagesWithIdentityDifferences'] === 0 &&
		$audit['pagesWithHtmlDifferences'] === 1 &&
		$audit['pagesWithHeaderDifferences'] === 0 &&
		$audit['sameIdentityHtmlDuplicates'] === 1 &&
		$audit['sameIdentityHeaderDuplicates'] === 2,
		'Audit separates HTML differences from identical headers within one revision');
	$headerVariant = 'browser-with-different-headers';
	check($store->publish('A', $headerVariant, $identity, $first['generation'], 'FRAGMENT',
		['content-type' => ['text/html'], 'vary' => ['User-Agent']]),
		'Publish identical HTML with different replayable headers');
	$audit = $store->analyzeVariants(1);
	check($audit['validEntries'] === 4 && $audit['identicalExtraEntries'] === 1 &&
		$audit['pagesWithHeaderDifferences'] === 1 &&
		$audit['sameIdentityHtmlDuplicates'] === 2 &&
		$audit['sameIdentityHeaderDuplicates'] === 2,
		'Audit identifies header-only differences without misclassifying repeated HTML');
	$olderIdentity = ['revision' => 0, 'touched' => '20261021000000'];
	check($store->publish('A', 'older-revision', $olderIdentity, $first['generation'],
		'FRAGMENT', ['content-type' => ['text/html']]),
		'Prepare a separate identity to test audit comparison boundaries');
	$audit = $store->analyzeVariants(1);
	check($audit['validEntries'] === 5 &&
		$audit['pagesWithIdentityDifferences'] === 1 &&
		$audit['sameIdentityHtmlDuplicates'] === 2 &&
		$audit['comparablePages'] === 1,
		'Audit never mixes differing revision identities in HTML comparison');
	check($store->analyzeVariants(30000, 250)['validEntries'] >= 5,
		'Full-wiki audit limits support large sites with over 10k directories and 200 variants');
	foreach ([[50001, 20], [100, 251]] as [$invalidPages, $invalidVariants]) {
		try {
			$store->analyzeVariants($invalidPages, $invalidVariants);
			throw new RuntimeException('Oversize audit limits accepted');
		} catch (InvalidArgumentException $e) {
			check(true, 'Unbounded audit limits are rejected');
		}
	}
	$audit = $store->analyzeVariants(1, 2);
	check($audit['truncatedPages'] === 1 && $audit['validEntries'] === 2,
		'Variant audit respects the per-page file limit');
	// A fresh MediaWiki request varies both its tracing ID and backend timing.
	// They must be ignored by diagnostics only, never by the serving cache.
	$volatileStore = new Store($dir, 'volatile-wiki', 300, 4096);
	$volatileHtml = static function (string $requestId, int $elapsed, string $content): string {
		return '<html><head><script>var RLCONF={"wgRequestId":"' . $requestId .
			'"};</script></head><body>' . $content .
			'</body><script>mw.config.set({"wgBackendResponseTime":' . $elapsed .
			'});</script></html>';
	};
	$volatileSnapshot = $volatileStore->read('Diagnostic', 'android', $identity);
	check($volatileStore->publish('Diagnostic', 'android', $identity,
		$volatileSnapshot['generation'], $volatileHtml('abc', 254, 'UNCHANGED'), []),
		'Publish HTML with per-request MediaWiki configuration');
	check($volatileStore->publish('Diagnostic', 'iphone', $identity,
		$volatileSnapshot['generation'], $volatileHtml('def', 247, 'UNCHANGED'), []),
		'Publish identical HTML except for request ID and backend time');
	$volatileAudit = $volatileStore->analyzeVariants(20, 20);
	check($volatileAudit['validEntries'] === 2 &&
		$volatileAudit['pagesWithHtmlDifferences'] === 1 &&
		$volatileAudit['volatileMetadataEntries'] === 2 &&
		$volatileAudit['volatileComparablePages'] === 1 &&
		$volatileAudit['pagesWithOnlyVolatileHtmlDifferences'] === 1 &&
		$volatileAudit['pagesWithResidualHtmlDifferences'] === 0 &&
		$volatileAudit['sameIdentityHtmlDuplicatesIgnoringVolatile'] === 1,
		'Audit explains otherwise-distinct HTML via the two request-specific config values');
	check($volatileStore->publish('Diagnostic', 'tablet', $identity,
		$volatileSnapshot['generation'], $volatileHtml('ghi', 300, 'REAL_DIFFERENCE'), []),
		'Publish HTML with a real content difference');
	$volatileAudit = $volatileStore->analyzeVariants(20, 20);
	check($volatileAudit['pagesWithOnlyVolatileHtmlDifferences'] === 0 &&
		$volatileAudit['pagesWithResidualHtmlDifferences'] === 1 &&
		$volatileAudit['pagesWithResidualOutsideScripts'] === 1 &&
		$volatileAudit['pagesWithResidualScriptOnlyDifferences'] === 0 &&
		$volatileAudit['sameIdentityHtmlDuplicatesIgnoringVolatile'] === 1,
		'Normalization cannot conceal unrelated content changes');
	check($volatileStore->publish('Diagnostic', 'unknown-metadata', $identity,
		$volatileSnapshot['generation'], '<html><body>NO_METADATA</body></html>', []),
		'Publish a variant without the expected MediaWiki configuration');
	$volatileAudit = $volatileStore->analyzeVariants(20, 20);
	check($volatileAudit['volatileMetadataEntries'] === 3 &&
		$volatileAudit['volatileComparablePages'] === 0 &&
		$volatileAudit['pagesWithOnlyVolatileHtmlDifferences'] === 0,
		'Missing config values do not lead to an unsupported equivalence claim');
	// Identify a residual HTML difference confined to an additional inline
	// script without confusing it with a difference in page markup.
	$scriptSnapshot = $volatileStore->read('Script_variation', 'android', $identity);
	foreach (['android' => 1, 'iphone' => 2] as $device => $counter) {
		$scriptHtml = $volatileHtml($device, 100 + $counter, 'SAME_MARKUP');
		$scriptHtml = str_replace('</body>', '<script>window.counter=' . $counter .
			';</script></body>', $scriptHtml);
		check($volatileStore->publish('Script_variation', $device, $identity,
			$scriptSnapshot['generation'], $scriptHtml, []),
			'Publish diagnostic HTML whose residual difference is script-only');
	}
	$volatileAudit = $volatileStore->analyzeVariants(20, 20);
	check($volatileAudit['pagesWithResidualScriptOnlyDifferences'] === 1 &&
		$volatileAudit['pagesWithResidualOutsideScripts'] === 0 &&
		$volatileAudit['sameIdentityHtmlDuplicatesIgnoringScripts'] >= 1,
		'Audit distinguishes residual script variation from actual markup differences');
	// Residual differences in full HTML are distinguished by region.
	// Request IDs and backend timings differ in every fixture, but must not
	// influence these region comparisons.
	$regionStore = new Store($dir, 'region-wiki', 300, 4096);
	$regionHtml = static function (
		string $id, int $ms, string $head, string $bodyClass, string $bodyText, string $lang = 'fr'
	): string {
		return '<!doctype html><html lang="' . $lang . '"><head><meta name="study" content="' .
			$head . '"><script>var RLCONF={"wgRequestId":"' . $id .
			'"};</script></head><body class="' . $bodyClass . '"><p>' . $bodyText .
			'</p><script>mw.config.set({"wgBackendResponseTime":' . $ms .
			'});</script></body></html>';
	};
	$regionCases = [
		'Head_change' => [
			$regionHtml('id1', 101, 'light', 'mobile', 'Same text'),
			$regionHtml('id2', 102, 'dark', 'mobile', 'Same text'),
		],
		'Body_attribute_change' => [
			$regionHtml('id3', 103, 'light', 'mobile', 'Same text'),
			$regionHtml('id4', 104, 'light', 'tablet', 'Same text'),
		],
		'Body_text_change' => [
			$regionHtml('id5', 105, 'light', 'mobile', 'Text A'),
			$regionHtml('id6', 106, 'light', 'mobile', 'Text B'),
		],
		'Document_shell_change' => [
			$regionHtml('id7', 107, 'light', 'mobile', 'Same text', 'fr'),
			$regionHtml('id8', 108, 'light', 'mobile', 'Same text', 'en'),
		],
	];
	foreach ($regionCases as $regionPage => [$html1, $html2]) {
		$regionSnapshot = $regionStore->read($regionPage, 'android', $identity);
		check($regionStore->publish($regionPage, 'android', $identity,
			$regionSnapshot['generation'], $html1, []), 'Store first regional audit variant');
		check($regionStore->publish($regionPage, 'iphone', $identity,
			$regionSnapshot['generation'], $html2, []), 'Store second regional audit variant');
	}
	$regionAudit = $regionStore->analyzeVariants(20, 20);
	check($regionAudit['regionEntries'] === 8 &&
		$regionAudit['regionComparablePages'] === 4 &&
		$regionAudit['pagesWithResidualHeadDifferences'] === 1 &&
		$regionAudit['pagesWithResidualBodyDifferences'] === 2 &&
		$regionAudit['pagesWithResidualShellDifferences'] === 1 &&
		$regionAudit['pagesWithResidualBodyTextDifferences'] === 1 &&
		$regionAudit['pagesWithResidualBodyMarkupOnlyDifferences'] === 1,
		'Regional audit correctly separates head, body text, body attributes and HTML shell');
	$fragmentContext = new class {
		public function getConfig() {
			return new class {
				public function get(string $key): string { return $key === 'Server' ? 'https://fr.example.test' : ''; }
			};
		}
		public function getRequest() {
			return new class {
				public function getHeader(string $name): string { return $name === 'Host' ? 'fr.example.test' : ''; }
				public function getProtocol(): string { return 'https'; }
			};
		}
		public function getLanguage() {
			return new class { public function getCode(): string { return 'fr'; } };
		}
	};
	$emptyFragmentStore = new Store($dir, 'fragment-only-wiki', 300, 4096);
	check($emptyFragmentStore->readForFragment('Never_cached', $identity, $fragmentContext) === null,
		'A fragment lookup safely misses without an existing page directory');
	check($emptyFragmentStore->statistics()['pages'] === 0,
		'A fragment-only MISS does not allocate cache directories or lock files');
	check($store->readForFragment('A', $identity, $fragmentContext)['body'] === 'FRAGMENT',
		'Fragment reuses a validated mobile variant');
	check($store->readForFragment('A', ['revision' => 99], $fragmentContext) === null,
		'Fragment rejects a mismatched revision');
	check($store->read('A', 'android', ['revision' => 2])['entry'] === null, 'Revision identity invalidates a file');
	$other = new Store($dir, 'wiki-two', 300, 4096);
	check($other->read('A', 'android', $identity)['entry'] === null, 'Wikis are isolated');
	$store->invalidate('A');
	check(!$store->publish('A', 'android', $identity, $first['generation'], 'STALE', []), 'Invalidation prevents an in-flight stale writer from publishing');
	check($store->read('A', 'android', $identity)['entry'] === null, 'Invalidation removes all variants');
	$new = $store->read('A', 'android', $identity);
	check(!$store->publish('A', 'android', $identity, $new['generation'], str_repeat('x', 4097), []), 'Oversize bodies are not cached');
	check($store->publish('A', 'android', $identity, $new['generation'], 'CURRENT', []), 'New generation can publish');
	$paths = glob($dir . '/' . hash('sha256', 'wiki-one') . '/*/*/*.cache');
	$path = $paths[0];
	$entry = json_decode(gzdecode(file_get_contents($path)), true);
	$entry['created'] = time() - 301;
	file_put_contents($path, gzencode(json_encode($entry)));
	check($store->read('A', 'android', $identity)['entry'] === null, 'Expired entries miss');
	check($store->prune() === 1 && !is_file($path), 'Cleanup removes expired payloads');
	$expiredPaths = [];
	foreach (['B', 'C', 'D'] as $otherPage) {
		$otherSnapshot = $store->read($otherPage, 'android', $identity);
		check($store->publish($otherPage, 'android', $identity, $otherSnapshot['generation'],
			'TO_BE_PRUNED', []), 'Publish another page for streaming prune');
		$wikiHash = hash('sha256', 'wiki-one');
		$pageHash = hash('sha256', $otherPage);
		$otherPath = $dir . '/' . $wikiHash . '/' . substr($pageHash, 0, 2) . '/' .
			$pageHash . '/' . hash('sha256', 'android') . '.cache';
		$otherEntry = json_decode(gzdecode(file_get_contents($otherPath)), true);
		$otherEntry['created'] = time() - 301;
		file_put_contents($otherPath, gzencode(json_encode($otherEntry)));
		touch($otherPath, time() - 1);
		$expiredPaths[] = $otherPath;
	}
	check($store->prune() === count($expiredPaths), 'Streaming prune removes entries across page directories');
	foreach ($expiredPaths as $expiredPath) {
		check(!is_file($expiredPath), 'Streaming prune removed an expired variant');
	}

	$store->publish('A', 'android', $identity, $new['generation'], 'CURRENT', []);
	file_put_contents($path, 'corrupt payload');
	check($store->read('A', 'android', $identity)['entry'] === null, 'Corrupt entries miss without executing data');
	$html = '<html><body class="skin-minerva">' . str_repeat('Résumé ', 100) . '</body></html>';
	$headers = ['Content-Type: text/html; charset=UTF-8', 'Vary: Cookie, User-Agent, Accept-Encoding',
		'Cache-Control: private, must-revalidate, max-age=0', 'Content-Security-Policy: default-src \'self\''];
	check(ResponsePolicy::headersForStorage($html, $headers) !== null, 'Static CSP and supported Vary can be replayed');
	foreach (['Set-Cookie: personal=yes', 'Vary: X-Personal', 'Vary: *', 'Content-Encoding: gzip',
		'Cache-Control: no-store', 'Cache-Control: no-cache', "Content-Security-Policy: script-src 'nonce-private'",
		'X-Unknown-Personal: private'] as $extra) {
		check(ResponsePolicy::headersForStorage($html, [...$headers, $extra]) === null, 'Reject unsafe response: ' . $extra);
	}
	check(ResponsePolicy::headersForStorage(str_replace('<body', '<body nonce="private"', $html), $headers) === null, 'Nonce markup is never replayed');
	check(ResponsePolicy::headersForStorage(str_replace('skin-minerva', 'skin-vector', $html), $headers) === null, 'Desktop content cannot enter mobile cache');
	// No TTL: old snapshots remain valid even when a historical payload has
	// an expired 30-day deadline or a very old creation timestamp.
	$unlimited = new Store($dir, 'unlimited-wiki', 0, 4096);
	$noAge = $unlimited->read('Old', 'android', $identity);
	check($unlimited->publish('Old', 'android', $identity, $noAge['generation'],
		'UNCHANGED_FOR_MONTHS', [], time() + 2),
		'Eligible parser output may be retained without a time limit');
	$oldPath = glob($dir . '/' . hash('sha256', 'unlimited-wiki') . '/*/*/*.cache')[0];
	$oldEntry = json_decode(gzdecode(file_get_contents($oldPath)), true, 512, JSON_THROW_ON_ERROR);
	$oldEntry['created'] = time() - 86400 * 90;
	$oldEntry['expires'] = $oldEntry['created'] + 2592000;
	file_put_contents($oldPath, gzencode(json_encode($oldEntry, JSON_THROW_ON_ERROR)));
	check($unlimited->read('Old', 'android', $identity)['entry']['body'] === 'UNCHANGED_FOR_MONTHS',
		'Legacy 30-day expiry does not invalidate an unlimited file');
	check($unlimited->prune() === 0 && is_file($oldPath),
		'Unlimited cleanup does not delete old snapshots');
	check($unlimited->publish('Old', $fragmentVariant, $identity, $noAge['generation'],
		'UNCHANGED_FRAGMENT', [], time() + 2),
		'Unlimited Minerva HTML remains a valid source for reading fragments');
	$mobileFragment = $unlimited->readForFragment('Old', $identity, $fragmentContext);
	check($mobileFragment['body'] === 'UNCHANGED_FRAGMENT' &&
		$mobileFragment['expires'] === PHP_INT_MAX,
		'Fragment fallback inherits unlimited Minerva file lifetime');
	check($unlimited->read('Old', 'android', ['revision' => 2])['entry'] === null,
		'Unlimited lifetime never bypasses page revision identity');
	$unlimited->invalidate('Old');
	check($unlimited->read('Old', 'android', $identity)['entry'] === null,
		'Direct invalidation still clears unlimited files');

	// An explicit TTL can exceed 30 days; parser expiry does not shorten it.
	$longTtl = new Store($dir, 'long-ttl-wiki', 86400 * 90, 4096);
	$longShot = $longTtl->read('Old', 'android', $identity);
	check($longTtl->publish('Old', 'android', $identity, $longShot['generation'],
		'LONG_TTL', [], time() + 2), 'Explicit TTL publishes independently of parser expiry');
	$longEntry = $longTtl->read('Old', 'android', $identity)['entry'];
	check($longEntry['expires'] === $longEntry['created'] + 86400 * 90,
		'Explicit 90-day limit is honored without a 30-day cap');
	foreach ([-1, -86400] as $badTtl) {
		try {
			new Store($dir, 'invalid-ttl', $badTtl, 4096);
			throw new RuntimeException('Negative TTL was accepted');
		} catch (RuntimeException $e) {
			check($e->getMessage() === 'Cache directory or limits are not usable',
				'Negative TTL remains invalid');
		}
	}

	$alias = new Store($dir . '/../' . basename($dir), 'wiki-one', 300, 4096);
	$snapshot = $alias->read('A', 'canonical-path', $identity);
	check($alias->publish('A', 'canonical-path', $identity, $snapshot['generation'], 'CANONICAL', []),
		'Equivalent noncanonical directory paths still publish atomically');
	// The separate candidate path must leave exact-identity readers and
	// physical storage untouched. The fixture seal is structural only;
	// authentication belongs to Core and is not implied by this result.
	$replay = new Store($dir, 'replay-wiki', 0, 16384);
	$replayRoot = $dir . '/' . hash('sha256', 'replay-wiki');
	check($replay->readSealedCandidate('Replay', 'vector') === null && !is_dir($replayRoot),
		'Cold candidate lookup creates no directory or locks');
	$replayOld = ['format' => 'WikidebatesReviewedGraphHTML-1', 'pageid' => 12, 'revision' => 34,
		'touched' => '20261212090000', 'epoch' => 'old', 'coreEpoch' => 'old',
		'contract' => str_repeat('a', 64), 'skin' => 'vector-2022'];
	$replayNew = array_replace($replayOld, ['touched' => '20261212120000',
		'epoch' => 'new', 'coreEpoch' => 'new', 'contract' => str_repeat('b', 64)]);
	$replayBody = '<html>Original reviewed HTML</html>';
	$replayProof = ['stamp' => ['version' => 3, 'contract' => $replayOld['contract']],
		'body_sha256' => hash('sha256', $replayBody)];
	$replayDeadline = time() + 300;
	$replaySnapshot = $replay->readIfPresent('Replay', 'vector', $replayOld);
	$replaySeal = static fn(array $entry): array => ['version' => 1, 'mac' => str_repeat('c', 64)];
	check($replay->publish('Replay', 'vector', $replayOld, $replaySnapshot['generation'],
		$replayBody, [], $replayDeadline, true, $replayProof, $replaySeal), 'Publish sealed fixture');
	$replayEntry = $replay->readIfPresent('Replay', 'vector', $replayOld)['entry'];
	$replayPath = glob($replayRoot . '/*/*/*.reviewed.cache')[0];
	$replayFacts = static function (string $path): array {
		clearstatcache(true, $path);
		return [hash_file('sha256', $path), fileinode($path), filemtime($path), filesize($path)];
	};
	$replayBefore = $replayFacts($replayPath);
	check($replay->readIfPresent('Replay', 'vector', $replayNew)['entry'] === null,
		'Strict reader still refuses changed contract');
	check($replay->readSealedCandidate('Replay', 'vector') === $replayEntry &&
		$replayEntry['expires'] === $replayDeadline, 'Original candidate retains identity and deadline');
	check($replayFacts($replayPath) === $replayBefore, 'File bytes, inode, mtime and size unchanged');
	check($replay->readSealedCandidate('Replay', 'iphone') === null, 'Unknown variant');
	check((new Store($dir, 'different-replay-wiki', 0, 16384))->readSealedCandidate('Replay', 'vector') === null,
		'Wiki isolation');
	$replayRaw = file_get_contents($replayPath);
	foreach (['body' => 'Changed', 'variant' => 'iphone', 'expires' => time() - 1,
		'generation' => str_repeat('d', 32), 'retention' => ['version' => 2, 'mac' => str_repeat('c', 64)]] as $field => $value) {
		file_put_contents($replayPath, gzencode(json_encode(array_replace($replayEntry, [$field => $value]), JSON_THROW_ON_ERROR)));
		check($replay->readSealedCandidate('Replay', 'vector') === null, 'Refuse malformed candidate: ' . $field);
	}
	$replayBad = $replayEntry;
	unset($replayBad['retention']);
	file_put_contents($replayPath, gzencode(json_encode($replayBad, JSON_THROW_ON_ERROR)));
	check($replay->readSealedCandidate('Replay', 'vector') === null, 'Unsealed candidate refused');
	file_put_contents($replayPath, 'corrupt');
	check($replay->readSealedCandidate('Replay', 'vector') === null, 'Corrupt payload refused');
	file_put_contents($replayPath, $replayRaw);
	check($replay->readSealedCandidate('Replay', 'vector') === $replayEntry, 'Restore original fixture');
	$replay->invalidate('Replay');
	check($replay->readSealedCandidate('Replay', 'vector') === null, 'Invalidation removes candidate');
	file_put_contents($replayPath, $replayRaw);
	check($replay->readSealedCandidate('Replay', 'vector') === null, 'Old generation cannot be restored by copying a file');
	// New publications can carry an explicitly versioned security epoch.
	$replayV2 = static fn(array $entry): array => ['version' => 2,
		'security_epoch' => str_repeat('e', 64), 'mac' => str_repeat('c', 64)];
	$replayCurrent = $replay->read('Replay', 'vector', $replayNew);
	check($replay->publish('Replay', 'vector', $replayNew, $replayCurrent['generation'],
		$replayBody, [], time() + 300, false, $replayProof, $replayV2), 'V2 publication supported');
	check($replay->readSealedCandidate('Replay', 'vector')['retention']['security_epoch'] === str_repeat('e', 64),
		'Original V2 security epoch preserved');
	check(!$replay->publish('Replay', 'vector', $replayNew, $replayCurrent['generation'],
		$replayBody, [], time() + 300, false, $replayProof,
		static fn(array $entry): array => ['version' => 2, 'security_epoch' => 'bad', 'mac' => str_repeat('c', 64)]),
		'Malformed security epoch refuses publication');
	$replayV3 = static fn(array $entry): array => ['version' => 3,
		'security_epoch' => str_repeat('e', 64), 'mac' => str_repeat('c', 64),
		'transclusions' => [['pageid' => 77, 'revision' => 88, 'namespace' => 10, 'title' => 'Model']]];
	check($replay->publish('Replay', 'vector', $replayNew, $replayCurrent['generation'],
		$replayBody, [], time() + 300, false, $replayProof, $replayV3), 'Source-bearing V3 publication supported');
	check($replay->readSealedCandidate('Replay', 'vector')['retention']['transclusions'] ===
		$replayV3([])['transclusions'], 'Original V3 source metadata preserved');
	// TTL is a publication policy for independently revocable files.
	// Use a disposable old-but-live snapshot without waiting for wall time.
	// This is a structural Store test, not authentication of the fake MAC.
	$deadlineFixture = new Store($dir, 'immutable-deadline-wiki', 300, 16384);
	$shot = $deadlineFixture->readIfPresent('A', 'vector', $replayNew);
	check($deadlineFixture->publish('A', 'vector', $replayNew, $shot['generation'],
		$replayBody, [], time() + 240, true, $replayProof, $replayV3), 'Publish reviewed deadline fixture');
	$deadlinePath = glob($dir . '/' . hash('sha256', 'immutable-deadline-wiki') . '/*/*/*.reviewed.cache')[0];
	$deadlineEntry = $deadlineFixture->readSealedCandidate('A', 'vector');
	$deadlineEntry['created'] = time() - 10;
	file_put_contents($deadlinePath, gzencode(json_encode($deadlineEntry, JSON_THROW_ON_ERROR)));
	touch($deadlinePath, time() - 100);
	$deadlineFacts = $replayFacts($deadlinePath);
	foreach ([1, 3600, 0] as $configuredTtl) {
		$changedTtl = new Store($dir, 'immutable-deadline-wiki', $configuredTtl, 16384);
		check($changedTtl->readIfPresent('A', 'vector', $replayNew)['entry'] === $deadlineEntry,
			'Exact reviewed deadline survives changed TTL');
		check($changedTtl->readSealedCandidate('A', 'vector') === $deadlineEntry,
			'Original sealed candidate deadline survives changed TTL');
		check($changedTtl->prune(true) === 0 && $replayFacts($deadlinePath) === $deadlineFacts,
			'Prune never changes live reviewed payload facts');
	}
	$strictControl = $deadlineEntry;
	unset($strictControl['retention']);
	file_put_contents($deadlinePath, gzencode(json_encode($strictControl, JSON_THROW_ON_ERROR)));
	check((new Store($dir, 'immutable-deadline-wiki', 1, 16384))
		->readIfPresent('A', 'vector', $replayNew)['entry'] === null,
		'Unsealed reviewed control retains original TTL policy');
	$deadlineEntry['expires'] = time() - 1;
	file_put_contents($deadlinePath, gzencode(json_encode($deadlineEntry, JSON_THROW_ON_ERROR)));
	touch($deadlinePath, time() + 240);
	$longerTtl = new Store($dir, 'immutable-deadline-wiki', 3600, 16384);
	check($longerTtl->readSealedCandidate('A', 'vector') === null &&
		$longerTtl->prune(true) === 1 && !is_file($deadlinePath),
		'Longer TTL cannot extend expired publication, even with misleading mtime');
	echo "HTML_IMMUTABLE_DEADLINE=PASS\n";

	// Structural tests only; the Core HTTP lab verifies the real MAC.
	$separateStore = new Store($dir, 'independent-deadline-wiki', 0, 16384);
	$sourceDeadline = time() + 120;
	$shot = $separateStore->readIfPresent('Separate', 'vector', $replayNew);
	check($separateStore->publish('Separate', 'vector', $replayNew, $shot['generation'],
		$replayBody, [], $sourceDeadline, true, $replayProof, $replayV3, true), 'Independent V3 file publication');
	$separateEntry = $separateStore->readSealedCandidate('Separate', 'vector');
	check($separateEntry['expires'] === PHP_INT_MAX &&
		$separateEntry['publication_source_expires'] === $sourceDeadline, 'Unlimited file keeps original finite source expiry');
	$g = $separateStore->read('Separate', 'strict', $replayNew)['generation'];
	check($separateStore->publish('Separate', 'strict', $replayNew, $g, $replayBody, [],
		$sourceDeadline, false, $replayProof, $replayV3), 'Opt-out V3 keeps strict lifetime');
	$strict = $separateStore->readSealedCandidate('Separate', 'strict');
	check($strict['expires'] === $sourceDeadline && !isset($strict['publication_source_expires']), 'Original policy unchanged');
	check($separateStore->publish('Separate', 'unsealed', $replayNew, $g, $replayBody, [],
		$sourceDeadline, false, $replayProof, static fn(array $entry) => null, true), 'Refused seal falls back to strict publication');
	$unsealed = $separateStore->read('Separate', 'unsealed', $replayNew)['entry'];
	check($unsealed['expires'] === $sourceDeadline && !isset($unsealed['publication_source_expires']) &&
		!isset($unsealed['retention']), 'Unsealed file cannot inherit independent deadline');
	check(!$separateStore->publish('Separate', 'v2', $replayNew, $g, $replayBody, [],
		$sourceDeadline, false, $replayProof, $replayV2, true), 'V2 cannot acquire independent deadline');
	check(!$separateStore->publish('Separate', 'expired', $replayNew, $g, $replayBody, [],
		time() - 1, false, $replayProof, $replayV3, true), 'Expired source cannot publish');
	$finite = new Store($dir, 'finite-independent-deadline-wiki', 600, 16384);
	$shot = $finite->readIfPresent('Separate', 'vector', $replayNew);
	check($finite->publish('Separate', 'vector', $replayNew, $shot['generation'],
		$replayBody, [], $sourceDeadline, true, $replayProof, $replayV3, true), 'Finite independent TTL publication');
	$finiteEntry = $finite->readSealedCandidate('Separate', 'vector');
	check($finiteEntry['expires'] === $finiteEntry['created'] + 600 &&
		$finiteEntry['publication_source_expires'] === $sourceDeadline, 'File TTL controls new V3 deadline');
	check($separateStore->prune(true) === 0, 'Independent and strict live files survive cleanup');
	echo "HTML_INDEPENDENT_DEADLINE=PASS\n";

	// Keep the physical file generation independent of the write fence.
	$sourceOriginal = $replay->readSealedCandidate('Replay', 'vector');
	$sourceFacts = $replayFacts($replayPath);
	$oldWriter = $replay->read('Replay', 'vector', $replayNew)['generation'];
	check($replay->publish('Replay', 'v2-control', $replayNew, $oldWriter,
		$replayBody, [], time() + 300, false, $replayProof, $replayV2), 'V2 control before indirect purge');
	$replay->invalidateIndirect('Replay');
	check($replay->read('Replay', 'vector', $replayNew)['entry'] === null, 'Strict lookup remains write-generation bound');
	check($replay->readSealedCandidate('Replay', 'vector') === null, 'Default candidate remains strict');
	check($replay->readSealedCandidate('Replay', 'vector', true) === $sourceOriginal, 'Source-bearing original survives indirect purge');
	check($replay->readSealedCandidate('Replay', 'v2-control', true) === null, 'Incomplete V2 witness cannot cross indirect generation');
	check($replayFacts($replayPath) === $sourceFacts, 'Indirect purge changes no payload bytes or inode');
	check(!$replay->publish('Replay', 'vector', $replayNew, $oldWriter,
		$replayBody, [], time() + 300, false, $replayProof, $replayV3), 'Concurrent old writer fenced');
	$freshWriter = $replay->read('Replay', 'other', $replayNew)['generation'];
	check($freshWriter !== $oldWriter, 'Independent write generation advanced');
	check($replay->publish('Replay', 'other', $replayNew, $freshWriter,
		$replayBody, [], time() + 300, false, $replayProof, $replayV3), 'New publication joins stable retention generation');
	$other = $replay->readSealedCandidate('Replay', 'other', true);
	check($other['retained_generation'] === $sourceOriginal['generation'], 'New immutable envelope binds retained generation');
	// Late post-publication race from a superseded generation is a no-op.
	$replay->invalidateIndirect('Replay', $oldWriter);
	check($replay->read('Replay', 'other', $replayNew)['generation'] === $freshWriter,
		'A late older writer does not advance the newer generation');
	$replay->invalidateIndirect('Replay', $freshWriter);
	check($replay->read('Replay', 'other', $replayNew)['generation'] !== $freshWriter,
		'Matching public identity race fences in-flight strict writes');
	check($replay->readSealedCandidate('Replay', 'vector', true) === $sourceOriginal &&
		$replay->readSealedCandidate('Replay', 'other', true) === $other, 'Repeated purge preserves both original publications');
	check($replayFacts($replayPath) === $sourceFacts, 'Repeated purge preserves file facts');
	$generationPath = dirname($replayPath) . '/generation';
	$savedGeneration = file_get_contents($generationPath);
	// Simulate an older binary performing a hard generation rotation.
	file_put_contents($generationPath, str_repeat('f', 32));
	check($replay->readSealedCandidate('Replay', 'vector', true) === null &&
		$replay->readSealedCandidate('Replay', 'other', true) === null, 'Mismatched retained record fails closed after old hard rotation');
	file_put_contents($generationPath, $savedGeneration);
	$sourceBytes = file_get_contents($replayPath);
	$replay->invalidate('Replay');
	file_put_contents($replayPath, $sourceBytes);
	check($replay->readSealedCandidate('Replay', 'vector', true) === null, 'Hard invalidation rejects original even if copied back');
	$cold = $replay->readIfPresent('Cold-purge', 'vector', $replayNew);
	check($cold['fresh'], 'Cold first render');
	$replay->invalidateIndirect('Cold-purge');
	check(!$replay->publish('Cold-purge', 'vector', $replayNew, $cold['generation'],
		$replayBody, [], time() + 300, true, $replayProof, $replayV3), 'Cold concurrent first writer also fenced');
	echo "HTML_INDIRECT_GENERATION=PASS\n";
	echo "HTML_SEALED_CANDIDATE=PASS\n";

	// Independent second ordinary slot: preserve the first publication
	// byte-for-byte, including its original file identity and expiry.
	$replacementStore = new Store($dir, 'replacement-wiki', 1800, 16384);
	$replacementRoot = $dir . '/' . hash('sha256', 'replacement-wiki');
	$cold = $replacementStore->readReplacementIfPresent('Target', 'vector', $replayOld);
	check($cold['fresh'] && $cold['entry'] === null && !is_dir($replacementRoot),
		'Cold replacement lookup has no filesystem side effects');
	check(!$replacementStore->publishReplacementCandidate('Target', 'vector', $replayOld, $cold['generation'],
		$replayBody, [], time() + 300, $replayProof, $replayV3), 'Replacement cannot initialize a cold generation');
	$prime = $replacementStore->readIfPresent('Target', 'vector', $replayOld);
	check($replacementStore->publish('Target', 'vector', $replayOld, $prime['generation'],
		$replayBody, [], time() + 300, true, $replayProof, $replayV3, true), 'Original fixture');
	$originalPath = glob($replacementRoot . '/*/*/*.reviewed.cache')[0];
	$originalFacts = $replayFacts($originalPath);
	$original = $replacementStore->readSealedCandidate('Target', 'vector');
	$replacementStore->invalidateIndirect('Target');
	$shot = $replacementStore->readReplacementIfPresent('Target', 'vector', $replayNew);
	check($shot['entry'] === null && !$shot['fresh'] && $shot['generation'] !== $prime['generation'],
		'Second slot shares the current write generation');
	$newBody = '<html>Independent current render</html>';
	$newProof = ['stamp' => ['version' => 3, 'contract' => $replayNew['contract']],
		'body_sha256' => hash('sha256', $newBody)];
	check(!$replacementStore->publishReplacementCandidate('Target', 'vector', $replayNew, $prime['generation'],
		$newBody, [], time() + 300, $newProof, $replayV3), 'Old writer is fenced');
	check(!$replacementStore->publishReplacementCandidate('Target', 'iphone', $replayNew, $shot['generation'],
		$newBody, [], time() + 300, $newProof, $replayV3), 'No replacement without its own original variant');
	check($replacementStore->publishReplacementCandidate('Target', 'vector', $replayNew, $shot['generation'],
		$newBody, [], time() + 300, $newProof, $replayV3, true), 'Publish independent second slot');
	$second = $replacementStore->readReplacementSealedCandidate('Target', 'vector', true);
	check($second !== null && $second['body'] === $newBody && $second['variant'] === 'vector' &&
		$replacementStore->readReplacementIfPresent('Target', 'vector', $replayNew)['entry'] === $second,
		'Explicit reader returns only the independently published variant');
	check($replacementStore->readIfPresent('Target', 'vector', $replayNew)['entry'] === null &&
		$replacementStore->readSealedCandidate('Target', 'vector', true) === $original &&
		$replayFacts($originalPath) === $originalFacts,
		'Original logical reader, deadline, inode, bytes and mtime remain unchanged');
	check(!$replacementStore->publishReplacementCandidate('Target', 'vector', $replayNew, $shot['generation'],
		$newBody, [], time() + 300, $newProof, $replayV3), 'A live second sealed file cannot be overwritten');
	$replacementStore->invalidateIndirect('Target');
	check($replacementStore->readReplacementIfPresent('Target', 'vector', $replayNew)['entry'] === null &&
		$replacementStore->readReplacementSealedCandidate('Target', 'vector', true) === $second &&
		$replacementStore->readSealedCandidate('Target', 'vector', true) === $original,
		'Both source-bearing files obey the indirect generation fence');
	check($replacementStore->prune(true) === 0, 'Live independent slots survive ordinary cleanup');
	$replacementStore->invalidate('Target');
	check($replacementStore->readReplacementSealedCandidate('Target', 'vector', true) === null &&
		$replacementStore->readSealedCandidate('Target', 'vector', true) === null,
		'Hard invalidation removes both physical slots');
	echo "HTML_REVIEWED_REPLACEMENT_SLOT=PASS\n";

	// Separate interlanguage format. Structural fake seal only: this
	// test does NOT authenticate or authorize an interlanguage replay.
	$pairStore = new Store($dir, 'pair-candidate-wiki', 0, 16384);
	$pairId = ['format' => Store::INTERLANGUAGE_FORMAT, 'revision' => 1,
		'touched' => '20261215010000', 'skin' => 'vector-2022', 'contract' => str_repeat('c', 64)];
	$oldId = array_replace($pairId, ['format' => 'WikidebatesReviewedGraphHTML-1']);
	$pairBody = '<html>Preassembled public pair fixture</html>';
	$oldBody = '<html>Original reviewed fixture</html>';
	$pairProof = ['stamp' => ['version' => 2], 'body_sha256' => hash('sha256', $pairBody),
		'interlanguage' => ['version' => 1, 'source' => ['fixture' => true], 'dependent' => ['fixture' => true]]];
	$oldProof = ['stamp' => ['version' => 3], 'body_sha256' => hash('sha256', $oldBody)];
	$pairSeal = static fn ($entry) => ['version' => 3, 'security_epoch' => str_repeat('a', 64),
		'transclusions' => [], 'mac' => str_repeat('b', 64)];
	$noSeal = static fn ($entry) => null;
	$v2Seal = static fn ($entry) => ['version' => 2, 'security_epoch' => str_repeat('a', 64), 'mac' => str_repeat('b', 64)];
	$pairDeadline = time() + 300;
	check($pairStore->readInterlanguageCandidate('Pair', 'vector', $pairId) === null &&
		$pairStore->statistics()['pages'] === 0, 'Candidate cold observation creates no storage');
	$shot = $pairStore->readIfPresent('Pair', 'vector', $oldId);
	check(!$pairStore->publish('Pair', 'vector', $pairId, $shot['generation'], $pairBody, [],
		$pairDeadline, true), 'Ordinary publish cannot write new format even as legacy');
	check(!$pairStore->publishInterlanguageCandidate('Pair', 'vector', $pairId, $shot['generation'],
		$pairBody, [], $pairDeadline, true, $pairProof, $noSeal), 'No strict-only fallback on seal refusal');
	check(!$pairStore->publishInterlanguageCandidate('Pair', 'vector', $pairId, $shot['generation'],
		$pairBody, [], $pairDeadline, true, $pairProof, $v2Seal), 'No V2 fallback');
	check(!$pairStore->publishInterlanguageCandidate('Pair', 'vector', $pairId, $shot['generation'],
		'bad body', [], $pairDeadline, true, $pairProof, $pairSeal), 'Mismatched body refused');
	check(!$pairStore->publishInterlanguageCandidate('Pair', 'vector', $pairId, $shot['generation'],
		$pairBody, [], time() - 1, true, $pairProof, $pairSeal), 'Expired source refused');
	check($pairStore->publish('Pair', 'vector', $oldId, $shot['generation'], $oldBody, [],
		$pairDeadline, true, $oldProof, $pairSeal), 'Legacy reviewed publication unchanged');
	$oldOriginal = $pairStore->readSealedCandidate('Pair', 'vector');
	check(is_array($oldOriginal) && $oldOriginal['body'] === $oldBody, 'Original legacy sealed candidate admitted structurally before new publication');
	$g = $shot['generation'];
	check($pairStore->publishInterlanguageCandidate('Pair', 'vector', $pairId, $g, $pairBody, [],
		$pairDeadline, false, $pairProof, $pairSeal), 'New distinct candidate published atomically');
	$pairOriginal = $pairStore->readInterlanguageCandidate('Pair', 'vector', $pairId);
	check($pairOriginal['body'] === $pairBody && $pairOriginal['reviewed_proof'] === $pairProof &&
		$pairOriginal['expires'] === $pairDeadline && !isset($pairOriginal['publication_source_expires']),
		'Original strict deadline and proof preserved');
	check($pairStore->read('Pair', 'vector', $pairId)['entry'] === null &&
		$pairStore->readSealedCandidate('Pair', 'vector', true) === $oldOriginal &&
		$pairStore->read('Pair', 'vector', $oldId)['entry'] === $oldOriginal,
		'Ordinary reviewed paths never see new representation');
	check($pairStore->readInterlanguageCandidate('Pair', 'minerva', $pairId) === null &&
		$pairStore->readInterlanguageCandidate('Pair', 'vector', $oldId) === null &&
		$pairStore->readInterlanguageCandidate('Pair', 'vector', array_replace($pairId, ['revision' => 2])) === null,
		'Exact identity and variant required');
	$pairPath = glob($dir . '/' . hash('sha256', 'pair-candidate-wiki') . '/*/*/*.interlanguage.reviewed.cache')[0];
	$pairFacts = static function ($path) {
		clearstatcache(true, $path);
		return [file_get_contents($path), fileinode($path), filemtime($path)];
	};
	$facts = $pairFacts($pairPath);
	$handed = 0;
	$lockPath = dirname($pairPath) . '/page.lock';
	$tryExclusive = static function () use ($lockPath): bool {
		$other = fopen($lockPath, 'r+');
		try { return flock($other, LOCK_EX | LOCK_NB); }
		finally { fclose($other); }
	};
	$handoff = static function () use (&$handed, $tryExclusive): bool {
		check(!$tryExclusive(), 'Generation lock spans synchronous handoff');
		$handed++;
		return true;
	};
	check(!$pairStore->withInterlanguageGeneration('Pair', str_repeat('0', 32), $handoff) &&
		!$pairStore->withInterlanguageGeneration('missing', $g, $handoff) &&
		!$pairStore->withInterlanguageGeneration('Pair', 'bad', $handoff) && $handed === 0,
		'Wrong, missing and malformed generation never call handoff');
	$busy = fopen($lockPath, 'r+');
	check(flock($busy, LOCK_EX | LOCK_NB), 'Disposable writer lock');
	check($pairStore->readInterlanguageCandidate('Pair', 'vector', $pairId) === null &&
		!$pairStore->withInterlanguageGeneration('Pair', $g, $handoff) && $handed === 0,
		'Busy reader refuses without waiting');
	fclose($busy);
	check($pairStore->withInterlanguageGeneration('Pair', $g, $handoff) && $handed === 1 &&
		$tryExclusive(), 'Exact handoff releases generation lock');
	try {
		$pairStore->withInterlanguageGeneration('Pair', $g, static function (): never {
			throw new LogicException('disposable handoff exception');
		});
		throw new RuntimeException('Handoff exception was swallowed');
	} catch (LogicException $error) {
		check($error->getMessage() === 'disposable handoff exception' && $tryExclusive(),
			'Exception propagates and releases lock');
	}
	check($pairFacts($pairPath) === $facts, 'No original file change on handoff');
	$shorter = new Store($dir, 'pair-candidate-wiki', 1, 16384);
	check($shorter->prune(true) === 0 && $pairStore->prune(true) === 0 &&
		$pairFacts($pairPath) === $facts, 'Cleanup preserves live candidate bytes and original deadline');
	$forged = $pairOriginal;
	$forged['body'] = 'altered';
	file_put_contents($pairPath, gzencode(json_encode($forged), 3));
	check($pairStore->readInterlanguageCandidate('Pair', 'vector', $pairId) === null, 'Body tampering fails structure');
	$forged = $pairOriginal;
	unset($forged['retention']);
	file_put_contents($pairPath, gzencode(json_encode($forged), 3));
	check($pairStore->readInterlanguageCandidate('Pair', 'vector', $pairId) === null, 'Missing seal refuses');
	file_put_contents($pairPath, $facts[0]);
	touch($pairPath, $facts[2]);
	$pairStore->invalidateIndirect('Pair');
	check(!$pairStore->withInterlanguageGeneration('Pair', $g, $handoff) && $handed === 1,
		'Indirect purge between admission and handoff refuses old generation');
	check($pairStore->readInterlanguageCandidate('Pair', 'vector', $pairId) === null &&
		$pairFacts($pairPath) === $facts, 'Indirect invalidation fences exact new candidate without rewrite');
	check(!$pairStore->publishInterlanguageCandidate('Pair', 'vector', $pairId, $g, $pairBody, [],
		$pairDeadline, false, $pairProof, $pairSeal), 'Old writer fenced');
	$g = $pairStore->readIfPresent('Pair', 'vector', $pairId)['generation'];
	check($pairStore->publishInterlanguageCandidate('Pair', 'vector', $pairId, $g, $pairBody, [],
		$pairDeadline, false, $pairProof, $pairSeal), 'New generation can publish exact new candidate');
	check(!isset($pairStore->readInterlanguageCandidate('Pair', 'vector', $pairId)['retained_generation']),
		'No indirect-generation permission attached');
	$newBytes = file_get_contents($pairPath);
	$pairStore->invalidate('Pair');
	check(!file_exists($pairPath), 'Hard invalidation removes distinct format');
	file_put_contents($pairPath, $newBytes);
	check($pairStore->readInterlanguageCandidate('Pair', 'vector', $pairId) === null,
		'Copied-back candidate cannot cross hard generation');
	$expired = $pairOriginal;
	$expired['expires'] = time() - 1;
	file_put_contents($pairPath, gzencode(json_encode($expired), 3));
	check($pairStore->prune(true) === 1 && !file_exists($pairPath), 'Expired candidate pruned with unlimited TTL');
	echo "HTML_INTERLANGUAGE_CANDIDATE_STORE=PASS\n";

	// Newly published durable bytes alone carry an explicit retained
	// generation. Old strict predecessors cannot cross an indirect purge.
	$durableStore = new Store($dir, 'pair-durable-wiki', 1800, 16384);
	$shot = $durableStore->readIfPresent('Pair', 'vector', $pairId);
	$dg = $shot['generation'];
	check(!$durableStore->publishInterlanguageCandidate('Pair', 'vector', $pairId, $dg,
		$pairBody, [], $pairDeadline, true, $pairProof, $noSeal, true),
		'Durable candidate cannot downgrade after seal refusal');
	check($durableStore->publishInterlanguageCandidate('Pair', 'vector', $pairId, $dg,
		$pairBody, [], $pairDeadline, true, $pairProof, $pairSeal, true), 'Explicit durable publication');
	$ds = $durableStore->readInterlanguageSnapshot('Pair', 'vector', $pairId, true);
	$de = $ds['entry'];
	check($ds['generation'] === $dg && $de['generation'] === $dg && $de['retained_generation'] === $dg &&
		$de['publication_source_expires'] === $pairDeadline &&
		$de['expires'] === $de['created'] + 1800, 'Both original deadlines and retained generation recorded');
	check($durableStore->readInterlanguageCandidate('Pair', 'vector', $pairId) === null &&
		$durableStore->read('Pair', 'vector', $pairId)['entry'] === null &&
		$durableStore->readSealedCandidate('Pair', 'vector', true) === null,
		'Strict and ordinary readers cannot consume durable format');
	$dpath = glob($dir . '/' . hash('sha256', 'pair-durable-wiki') . '/*/*/*.interlanguage.reviewed.cache')[0];
	$dfacts = $pairFacts($dpath);
	$durableStore->invalidateIndirect('Pair');
	$touched = array_replace($pairId, ['touched' => '20261215020000']);
	$ds2 = $durableStore->readInterlanguageSnapshot('Pair', 'vector', $touched, true);
	check($ds2['entry'] === $de && $ds2['generation'] !== $dg &&
		$pairFacts($dpath) === $dfacts, 'Indirect touch preserves original identity and bytes');
	$emit = static fn (): bool => true;
	check(!$durableStore->withInterlanguageGeneration('Pair', $dg, $emit, $dg) &&
		!$durableStore->withInterlanguageGeneration('Pair', $ds2['generation'], $emit, str_repeat('0', 32)) &&
		$durableStore->withInterlanguageGeneration('Pair', $ds2['generation'], $emit, $dg),
		'Final handoff requires both observed current write and signed retained generations');
	foreach (['revision' => 2, 'skin' => 'minerva', 'contract' => str_repeat('d', 64)] as $field => $value) {
		check($durableStore->readInterlanguageSnapshot('Pair', 'vector',
			array_replace($touched, [$field => $value]), true) === null, 'Durable lookup refuses ' . $field);
	}
	$durableStore->invalidateIndirect('Pair');
	check(!$durableStore->withInterlanguageGeneration('Pair', $ds2['generation'], $emit, $dg),
		'Second indirect purge during observation fences handoff');
	$reduced = new Store($dir, 'pair-durable-wiki', 1, 16384);
	check($reduced->prune(true) === 0 && $pairFacts($dpath) === $dfacts, 'Prune keeps original independent file lifetime');
	$durableStore->invalidate('Pair');
	file_put_contents($dpath, $dfacts[0]);
	check($durableStore->readInterlanguageSnapshot('Pair', 'vector', $touched, true) === null,
		'Copied-back durable entry cannot cross hard invalidation');
	unlink($dpath);
	echo "HTML_INTERLANGUAGE_DURABLE_STORE=PASS\n";


	echo json_encode(['assertions' => $assertions, 'result' => 'PASS']) . "\n";
} finally {
	$iterator = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($dir, FilesystemIterator::SKIP_DOTS), RecursiveIteratorIterator::CHILD_FIRST);
	foreach ($iterator as $path) { $path->isDir() ? rmdir($path->getPathname()) : unlink($path->getPathname()); }
	rmdir($dir);
}
