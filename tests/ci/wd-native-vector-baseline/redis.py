"""Use a private Unix-socket Redis in the already validated Vector attribution lab.

Keep exactly the same SQL counters, subjects, renderers, file proofs and
counterbalanced measurement protocol. Only change the four native cache
families, as configured on production. Never point this lab at a real cache.
"""
import os
import pathlib
import sys

assert os.environ.get("CI") == "true" and os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("WD_TEST_DISPOSABLE_MARIADB") == "1"
assert os.environ.get("WD_TEST_NATIVE_VECTOR_SQL_ATTRIBUTION") == "1"
assert os.environ.get("WD_TEST_NATIVE_VECTOR_REDIS") == "1"
root = pathlib.Path(sys.argv[1]).resolve()
assert root == pathlib.Path(os.environ["GITHUB_WORKSPACE"]).resolve()
assert not (root / "LocalSettings.php").exists()
socket = pathlib.Path(os.environ["WD_TEST_REDIS_SOCKET"])
mariadb = pathlib.Path(os.environ["WD_TEST_MARIADB_SOCKET"])
assert socket.is_socket() and mariadb.is_socket()
assert socket == mariadb.parent / "redis" / "redis.sock"
assert mariadb.parent.parent == pathlib.Path("/tmp")
assert mariadb.parent.name.startswith("wikidebates-lab-")

def replace(path, old, new):
	file = root / path
	source = file.read_text()
	assert source.count(old) == 1, (path, old)
	file.write_text(source.replace(old, new))

tests = "extensions/Wikidebates/tests/"
replace(tests + "argumentGraphHttpSettings.php",
	"\t$settings->overrideConfigValues( [",
	"""\t$redisSocket = getenv('WD_TEST_REDIS_SOCKET');
	if (getenv('CI') !== 'true' || getenv('GITHUB_ACTIONS') !== 'true' ||
		getenv('WD_TEST_NATIVE_VECTOR_REDIS') !== '1' ||
		getenv('WD_TEST_DISPOSABLE_MARIADB') !== '1' ||
		!is_string($redisSocket) || $redisSocket !== dirname($cfg['socket']) . '/redis/redis.sock' ||
		!preg_match('~\\A/tmp/wikidebates-lab-[A-Za-z0-9]+/redis/redis\\.sock\\z~D', $redisSocket) ||
		filetype($redisSocket) !== 'socket') {
		throw new RuntimeException('Invalid isolated Redis socket');
	}
	$settings->overrideConfigValues( [""")
replace(tests + "argumentGraphHttpSettings.php",
	"'MainCacheType' => CACHE_DB,",
	"""'MainCacheType' => 'wd-disposable-redis',
		'ObjectCaches' => \\MediaWiki\\MainConfigSchema::ObjectCaches['default'] + [
			'wd-disposable-redis' => [
				'class' => \\Wikimedia\\ObjectCache\\RedisBagOStuff::class,
				'servers' => [$redisSocket], 'automaticFailover' => false,
				'persistent' => false, 'connectTimeout' => 1,
			],
		],
		'MainStash' => CACHE_DB, 'UseLocalMessageCache' => false,""")
replace(tests + "argumentGraphHttpSettings.php",
	"'MessageCacheType' => CACHE_DB, 'ParserCacheType' => CACHE_DB,",
	"'MessageCacheType' => 'wd-disposable-redis', 'ParserCacheType' => 'wd-disposable-redis',")
replace(tests + "argumentGraphHttpSettings.php",
	"'SessionCacheType' => CACHE_DB,",
	"'SessionCacheType' => 'wd-disposable-redis',")
# Verify effective factory instances and a real store round trip in the
# HTTP process, once before the warm-ups. Do not initialize extra services
# or run a Redis probe in any timed request.
replace(tests + "argumentGraphHttpRouter.php",
	"\t$begin = hrtime(true);",
	"""\tif (is_file($state . '/native-vector-redis-probe')) {
		register_shutdown_function(static function () use ($state): void {
			$services = \\MediaWiki\\MediaWikiServices::getInstance();
			$config = $services->getMainConfig();
			$factory = $services->getObjectCacheFactory();
			$classes = [];
			foreach (['MainCacheType', 'ParserCacheType', 'MessageCacheType', 'SessionCacheType', 'MainStash'] as $name) {
				$id = $config->get($name);
				$store = $factory->getInstance($id);
				$classes[$name] = get_class($store);
				if ($name === 'MainStash') {
					if ($id !== CACHE_DB || !($store instanceof \\SqlBagOStuff)) {
						throw new RuntimeException('Expected real native SQL stash');
					}
				} else {
					if ($id !== 'wd-disposable-redis' ||
						!($store instanceof \\Wikimedia\\ObjectCache\\RedisBagOStuff)) {
						throw new RuntimeException('Expected real Redis-backed native cache');
					}
				}
			}
			$store = $factory->getInstance('wd-disposable-redis');
			$key = $store->makeKey('wd-vector-benchmark', 'redis-backend-proof');
			if (!$store->set($key, 'isolated-backend-proof', 60) ||
				$store->get($key) !== 'isolated-backend-proof') {
				throw new RuntimeException('Redis round trip failed');
			}
			$store->delete($key);
			file_put_contents($state . '/native-vector-redis-proof.json', json_encode($classes, JSON_THROW_ON_ERROR));
		});
	}
	$begin = hrtime(true);""")
replace(tests + "argumentGraphHttpLab.php",
	"\t\t\tforeach ($targets as $target) {\n\t\t\t\t// Generate both actual file formats",
	"""\t\t\t// Check the actual effective stores through the same HTTP runtime,
			// before measuring. Do not warm the four measured subjects.
			$configure('parser');
			$probeFlag = $this->state . '/native-vector-redis-probe';
			$proofFile = $this->state . '/native-vector-redis-proof.json';
			check(touch($probeFlag), 'Disposable Redis backend probe');
			try {
				$blank = \\MediaWiki\\SpecialPage\\SpecialPage::getTitleFor('Blankpage')->getPrefixedDBkey();
				$this->request($blank, 'vector', []);
				$deadline = hrtime(true) + 2000000000;
				do {
					clearstatcache(true, $proofFile);
					if (is_file($proofFile)) { break; }
					usleep(1000);
				} while (hrtime(true) < $deadline);
				check(is_file($proofFile), 'Actual HTTP effective backend proof');
				$classes = json_decode(file_get_contents($proofFile), true, 32, JSON_THROW_ON_ERROR);
				same(5, count($classes), 'All four stores and SQL stash');
				echo 'WD_NATIVE_VECTOR_REDIS_BACKENDS=' . json_encode($classes, JSON_THROW_ON_ERROR) . "\\n";
			} finally { unlink($probeFlag); }
			foreach ($targets as $target) {
				// Generate both actual file formats""")
