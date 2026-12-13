<?php

/**
 * Test a single-page anonymous prewarm through a disposable local HTTP server.
 * This script refuses unmarked production directories and never uses live URLs.
 */
$root = getenv('MINERVA_TEST_ROOT');
if (!$root || !is_file($root . '/.minerva-file-cache-lab') ||
	!is_file($root . '/state/minerva_file_cache_test.sqlite')) {
	throw new RuntimeException('A marked, initialized disposable Minerva laboratory is required');
}
$state = $root . '/state';
if (is_file($state . '/extension-enabled')) {
	throw new RuntimeException('Targeted HTTP integration requires fresh lab state');
}
require dirname(__DIR__) . '/src/Prewarm.php';
require dirname(__DIR__) . '/src/MobileProfile.php';
$shared = $argv === [$argv[0], '--shared'];
if (!$shared && count($argv) !== 1) { throw new RuntimeException('Unexpected fixture option'); }
if ($shared && !touch($state . '/shared-mobile-profile')) { throw new RuntimeException('Cannot enable shared profile'); }

use MediaWiki\Extension\MinervaFileCache\Prewarm;

if (!touch($state . '/consistent-cache-epoch')) {
	throw new RuntimeException('Cannot pin the synthetic cache identity');
}
$database = new PDO('sqlite:' . $state . '/minerva_file_cache_test.sqlite');
$targetId = (int)$database->query("SELECT page_id FROM page WHERE page_title = 'Cache_study_argument'")->fetchColumn();
if ($targetId < 1) { throw new RuntimeException('Missing prepared test page'); }

$server = proc_open([PHP_BINARY, '-d', 'auto_prepend_file=' . __DIR__ . '/bootstrap.php',
	'-d', 'output_buffering=0', '-S', '127.0.0.1:8080', '-t', $root . '/mediawiki'],
	[['pipe', 'r'], ['file', $state . '/targeted-prewarm-server.log', 'a'],
		['file', $state . '/targeted-prewarm-server.log', 'a']], $pipes);
if (!is_resource($server)) { throw new RuntimeException('Cannot start isolated HTTP server'); }
fclose($pipes[0]);

try {
	$ready = false;
	for ($i = 0; $i < 50; $i++) {
		$socket = @fsockopen('127.0.0.1', 8080, $errno, $error, 0.1);
		if ($socket) { fclose($socket); $ready = true; break; }
		usleep(100000);
	}
	if (!$ready) { throw new RuntimeException('Loopback server was not ready'); }
	if (!touch($state . '/extension-enabled')) {
		throw new RuntimeException('Cannot enable disposable extension');
	}
	putenv('MW_INSTALL_PATH=' . $root . '/mediawiki');
	// CLI maintenance insists on a readable config file. The lab's marked
	// bootstrap callback supplies its actual isolated SQLite configuration.
	// Use one LocalSettings.php for both the HTTP process and maintenance.
	// MediaWiki incorporates its mtime into CacheEpoch, so separate config
	// paths would intentionally invalidate the otherwise identical HTML.
	$localSettings = $root . '/mediawiki/LocalSettings.php';
	file_put_contents($localSettings, "<?php\n");
	chmod($localSettings, 0600);

	$command = [PHP_BINARY, '-d', 'auto_prepend_file=' . __DIR__ . '/bootstrap.php',
		dirname(__DIR__) . '/maintenance/prewarm.php', '--conf=' . $localSettings, '--page-id=' . $targetId, '--delay-ms=250'];
	$process = proc_open($command, [['pipe', 'r'], ['pipe', 'w'], ['pipe', 'w']], $pipes);
	if (!is_resource($process)) { throw new RuntimeException('Cannot start single-page prewarm'); }
	fclose($pipes[0]);
	$stdout = stream_get_contents($pipes[1]);
	$stderr = stream_get_contents($pipes[2]);
	fclose($pipes[1]); fclose($pipes[2]);
	if (proc_close($process) !== 0) {
		throw new RuntimeException('Single-page prewarm failed: ' . substr($stdout . $stderr, -1500));
	}
	if (!str_contains($stdout, 'Completed 1 pages')) {
		throw new RuntimeException('Single-page prewarm did not prepare exactly one record: ' . $stdout);
	}

	$url = 'http://127.0.0.1:8080/index.php?title=Cache_study_argument';
	$context = stream_context_create(['http' => [
		'method' => 'GET', 'ignore_errors' => true, 'follow_location' => 0,
		'timeout' => 20,
		'header' => ['User-Agent: ' . Prewarm::userAgent('android'),
			'Accept-Language: en', 'Accept-Encoding: identity']
	]]);
	$html = file_get_contents($url, false, $context);
	$headers = [];
	foreach ($http_response_header ?? [] as $header) {
		if (!str_contains($header, ':')) { continue; }
		[$name, $value] = explode(':', $header, 2);
		$headers[strtolower($name)][] = trim($value);
	}
	if (!is_string($html) || !str_contains($html, 'ARGUMENT_VERSION_ONE') ||
		!str_contains($html, 'skin-minerva') ||
		($headers['x-minerva-file-cache'][0] ?? '') !== 'HIT') {
		throw new RuntimeException('Targeted prewarm did not produce a reusable anonymous Minerva file');
	}
	$files = glob($state . '/mobile-cache/*/*/*/*.cache') ?: [];
	if (count($files) !== 1) {
		throw new RuntimeException('Single-page prewarm unexpectedly created ' . count($files) . ' cache files');
	}
	$invokeSkip = static function (string $device, bool $pace = false) use ($localSettings, $targetId): array {
		$args = [PHP_BINARY, '-d', 'auto_prepend_file=' . __DIR__ . '/bootstrap.php',
			dirname(__DIR__) . '/maintenance/prewarm.php', '--conf=' . $localSettings,
			'--page-id=' . $targetId, '--device=' . $device,
			'--skip-valid', '--delay-ms=250', ...($pace ? ['--pace-before-http'] : [])];
		$started = hrtime(true);
		$child = proc_open($args, [['pipe', 'r'], ['pipe', 'w'], ['pipe', 'w']], $childPipes);
		if (!is_resource($child)) { throw new RuntimeException('Cannot start selective prewarm'); }
		fclose($childPipes[0]);
		$out = stream_get_contents($childPipes[1]);
		$err = stream_get_contents($childPipes[2]);
		fclose($childPipes[1]);
		fclose($childPipes[2]);
		$exit = proc_close($child);
		return ['exit' => $exit, 'output' => $out, 'error' => $err,
			'duration_ms' => (hrtime(true) - $started) / 1000000];
	};
	$beforeHash = hash_file('sha256', $files[0]);
	$beforeInode = fileinode($files[0]);
	$beforeMtime = filemtime($files[0]);
	$beforeRenders = count(file($state . '/render.log'));
	$local = $invokeSkip('android', true);
	if ($local['exit'] !== 0 || !str_contains($local['output'], '"LOCAL_HIT":1') ||
		hash_file('sha256', $files[0]) !== $beforeHash ||
		count(glob($state . '/mobile-cache/*/*/*/*.cache') ?: []) !== 1) {
		$storedEntry = json_decode((string)gzdecode((string)file_get_contents($files[0])), true);
		$variantActual = (string)($storedEntry['variant'] ?? '');
		$variantExpected = Prewarm::targetVariant(
			'http://127.0.0.1:8080/index.php?title=Cache_study_argument',
			'http://127.0.0.1:8080', 'en', Prewarm::userAgent('android')
		);
		throw new RuntimeException('Selective Android prewarm did not reuse identical HTML without HTTP: ' .
			substr($local['output'] . $local['error'], -1100) .
			' identity=' . json_encode($storedEntry['identity'] ?? null) .
			' variant_equal=' . ($variantActual === $variantExpected ? 'yes' : 'no') .
			' hash_actual=' . hash('sha256', $variantActual) .
			' hash_expected=' . hash('sha256', $variantExpected));
	}
	if ($shared) {
		$iphone = $invokeSkip('iphone', true);
		if ($iphone['exit'] !== 0 || !str_contains($iphone['output'], '"LOCAL_HIT":1')) {
			throw new RuntimeException('Shared iPhone prewarm failed: ' . substr($iphone['output'] . $iphone['error'], -1200));
		}
		foreach ([Prewarm::userAgent('iphone'),
			'Mozilla/5.0 (Android 14; Mobile; rv:132.0) Gecko/132.0 Firefox/132.0'] as $agent) {
			$ctx = stream_context_create(['http' => ['method' => 'GET', 'ignore_errors' => true,
				'follow_location' => 0, 'timeout' => 20, 'header' =>
				['User-Agent: ' . $agent, 'Accept-Language: en-US,en;q=0.9', 'Accept-Encoding: identity']]]);
			$body = file_get_contents($url, false, $ctx);
			$hit = preg_grep('/^X-Minerva-File-Cache: HIT$/i', $http_response_header ?? []);
			if ($body !== $html || !$hit) { throw new RuntimeException('Cross-browser HTTP HIT required'); }
		}
		clearstatcache();
		if (count(glob($state . '/mobile-cache/*/*/*/*.cache') ?: []) !== 1 ||
			hash_file('sha256', $files[0]) !== $beforeHash || fileinode($files[0]) !== $beforeInode ||
			filemtime($files[0]) !== $beforeMtime || count(file($state . '/render.log')) !== $beforeRenders) {
			throw new RuntimeException('Cross-device hits must preserve one original file without rendering');
		}
		echo "WD_MINERVA_SHARED_PROFILE_HTTP=PASS\n";
	} else {
		$iphone = $invokeSkip('iphone', true);
		if ($iphone['exit'] !== 0 || !str_contains($iphone['output'], '"MISS":1') ||
			$iphone['duration_ms'] < 250 ||
			count(glob($state . '/mobile-cache/*/*/*/*.cache') ?: []) !== 2) {
			throw new RuntimeException('Missing iPhone variant must be generated independently: ' .
				substr($iphone['output'] . $iphone['error'], -1000));
		}
		$iphoneLocal = $invokeSkip('iphone', true);
		if ($iphoneLocal['exit'] !== 0 || !str_contains($iphoneLocal['output'], '"LOCAL_HIT":1')) {
			throw new RuntimeException('Already-valid iPhone remains a local HIT with pacing enabled');
		}
		echo json_encode(['type' => 'targeted_http_pacing_lab',
			'android_local_ms' => round($local['duration_ms'], 2),
			'iphone_miss_ms' => round($iphone['duration_ms'], 2),
			'iphone_local_ms' => round($iphoneLocal['duration_ms'], 2),
			'configured_delay_ms' => 250], JSON_THROW_ON_ERROR) . "\n";
		echo json_encode(['result' => 'PASS', 'pageId' => $targetId,
			'cachedFiles' => 2, 'httpCache' => 'HIT', 'localAndroid' => 'LOCAL_HIT', 'iphone' => 'MISS'], JSON_THROW_ON_ERROR) . "\n";
	}
} finally {
	if (is_file($state . '/extension-enabled')) { unlink($state . '/extension-enabled'); }
	if (is_file($state . '/consistent-cache-epoch')) { unlink($state . '/consistent-cache-epoch'); }
	if (is_file($state . '/shared-mobile-profile')) { unlink($state . '/shared-mobile-profile'); }
	proc_terminate($server);
	proc_close($server);
}
