#!/usr/bin/env python3
"""CI-only real bilingual updater/SQL/ParserCache test.

Build a local disposable Farm with exact available runtime components.
The three production path/account constants are relocated in the copied
coordinators only. Native PHP, Composer, SQL and updater logic are real.
Canary curl URLs are redirected exclusively to the loopback test server.
Never execute the fixture against an existing installation or database.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[2]
LANGS = ("fr", "en")
CORE = "extensions/Wikidebates"
TARGET_FILE = "tests/ci/testRunCacheMaintenance.py"

CONFIG = r'''<?php
$home = getenv('HOME');
$socket = getenv('WD_TEST_MARIADB_SOCKET');
if (getenv('CI') !== 'true' || getenv('GITHUB_ACTIONS') !== 'true' ||
	getenv('WD_TEST_DISPOSABLE_MARIADB') !== '1' ||
	!is_string($home) || !is_file($home . '/native-lab.json') ||
	!preg_match('~\A/tmp/wikidebates-lab-[A-Za-z0-9]{8}/mariadb\.sock\z~D', $socket) ||
	is_link($socket) || filetype($socket) !== 'socket') {
	throw new RuntimeException('Guarded native updater fixture required');
}
$lab = json_decode(file_get_contents($home . '/native-lab.json'), true, 32, JSON_THROW_ON_ERROR);
if ($lab['socket'] !== $socket || !str_starts_with(basename(dirname($home)), 'wd-native-updater-')) {
	throw new RuntimeException('Unexpected fixture binding');
}
$host = $_SERVER['HTTP_HOST'] ?? getenv('WD_GRAPH_SERVER');
$language = match ($host) {
	'fr.fixture.invalid' => 'fr',
	'en.fixture.invalid' => 'en',
	default => throw new RuntimeException('Unexpected fixture selector'),
};
$wgServer = $lab['origin'];
$wgScriptPath = '';
$wgArticlePath = '/index.php?title=$1';
$wgSitename = 'Native updater fixture';
$wgLanguageCode = $language;
$wgDBtype = 'mysql';
$wgDBserver = 'localhost:' . $socket;
$wgDBuser = 'root';
$wgDBpassword = '';
$wgDBname = $language . 'wikidebates';
$wgSecretKey = 'disposable-native-updater-fixture-only';
$wgCacheDirectory = $home . '/cache-' . $language;
$wgCachePrefix = 'wd-native-updater-' . $language;
$wgMainCacheType = CACHE_NONE;
$wgMessageCacheType = CACHE_DB;
$wgParserCacheType = CACHE_DB;
$wgSessionCacheType = CACHE_DB;
$wgUseDatabaseMessages = true;
$wgEnableParserLimitReporting = true;
// The CLI --conf wrapper is materialized in a separate staged tree.
// MediaWiki's default derives CacheEpoch from its mtime. Deliberately
// configure a stable explicit epoch here, as on a reviewed high-traffic wiki.
// The production updater still compares the complete observed epoch.
$wgInvalidateCacheOnLocalSettingsChange = false;
$wgCacheEpoch = is_file($home . '/runtime-drift') ? '20210101000000' : '20200101000000';
$wgJobRunRate = 0;
$wgShowExceptionDetails = true;
$wgDefaultSkin = 'vector';
$wgWikidebatesNativeGraphCacheReuse = true;
$wgWikidebatesNativeGraphHtmlCacheReuse = true;
$wgWikidebatesReadingFragments = true;
$wgWikidebatesReadingCacheDirectory = $home . '/reading-' . $language;
$wgWikidebatesCachePreparationDirectory = $home . '/cache-' . $language;
$wgMinervaFileCacheEnabled = true;
$wgMinervaFileCacheDirectory = $home . '/html-' . $language;
$wgUseFileCache = true;
$wgFileCacheDirectory = $home . '/legacy-' . $language;
$wgFileCacheDepth = 0;
$wgUseGzip = false;
$review = $home . '/files/wikidebates-graph-reviews/' . $language . '-review.json';
$wgWikidebatesNativeGraphReadReview = false;
if (is_file($review)) {
	$wgWikidebatesNativeGraphReadReview = json_decode(file_get_contents($review), true, 32, JSON_THROW_ON_ERROR);
	define('WD_GRAPH_READ_REVIEW_SOURCE_SHA256', hash('sha256', $review));
}
wfLoadSkin('Vector');
wfLoadSkin('MinervaNeue');
wfLoadExtension('MobileFrontend');
wfLoadExtension('MinervaFileCache');
wfLoadExtension('Wikidebates');
'''

DATABASES = r'''
$s = getenv('WD_TEST_MARIADB_SOCKET');
if (getenv('CI') !== 'true' || getenv('GITHUB_ACTIONS') !== 'true' ||
	getenv('WD_TEST_DISPOSABLE_MARIADB') !== '1' ||
	!preg_match('~\A/tmp/wikidebates-lab-[A-Za-z0-9]{8}/mariadb\.sock\z~D', $s) ||
	is_link($s) || filetype($s) !== 'socket') { exit(91); }
$db = new mysqli('localhost', 'root', '', '', 0, $s);
if ((int)$db->query('SELECT @@skip_networking')->fetch_row()[0] !== 1 ||
	$db->query('SELECT @@socket')->fetch_row()[0] !== '/run/mysqld/mariadb.sock' ||
	array_diff(array_column($db->query('SHOW DATABASES')->fetch_all(), 0),
		['information_schema', 'mysql', 'performance_schema', 'sys'])) { exit(92); }
foreach (['frwikidebates', 'enwikidebates'] as $name) {
	$db->query('CREATE DATABASE ' . $name . ' CHARACTER SET binary');
	$db->select_db($name);
	$db->multi_query(file_get_contents($argv[1]));
	do {
		$result = $db->store_result();
		if ($result) { $result->free(); }
	} while ($db->more_results() && $db->next_result());
}
$db->close();
'''

PHP_PROBE = r'''<?php
use MediaWiki\Context\RequestContext;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphChangeJournal as Journal;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphRenderCache;
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphStore;
use MediaWiki\Extension\Wikidebates\AutoParentLink;
use MediaWiki\Parser\ParserOptions;
use MediaWiki\Parser\ParserOutput;
use MediaWiki\Request\FauxRequest;
use MediaWiki\Title\Title;

if (getenv('CI') !== 'true' || getenv('WD_TEST_DISPOSABLE_MARIADB') !== '1' ||
	!is_file(getenv('HOME') . '/native-lab.json')) {
	throw new RuntimeException('Native updater lab only');
}
function check($value, string $message): void {
	if (!$value) { throw new RuntimeException($message); }
}
require_once MW_INSTALL_PATH . '/extensions/Wikidebates/tests/fullstackSupport.php';

final class WDNativeUpdaterProbe extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->addOption('action', 'Fixture action', true, true);
	}
	public function execute() {
		global $fsUser;
		$services = $this->getServiceContainer();
		$lang = $services->getContentLanguage()->getCode();
		$db = GraphStore::database();
		check(in_array($lang, ['fr', 'en'], true) && $db->getDBname() === $lang . 'wikidebates',
			'Exact fixture wiki');
		$commit = static fn() => $services->getDBLoadBalancerFactory()->commitPrimaryChanges(__METHOD__);
		$action = $this->getOption('action');
		$child = 'WD native updater child';
		if ($action === 'seed') {
			$fsUser = \MediaWiki\User\User::newSystemUser('WD native updater editor', ['steal' => false]);
			check($fsUser !== null, 'Fixture editor');
			RequestContext::getMain()->setUser($fsUser);
			$config = AutoParentLink::supportedConfig($lang);
			$wrap = static fn(string $body): string => '<noinclude>Fixture</noinclude><includeonly>' . $body . '</includeonly>';
			$pro = $lang === 'fr' ? 'arguments-pour' : 'pro-arguments';
			$con = $lang === 'fr' ? 'arguments-contre' : 'con-arguments';
			fsSave('Template:' . $config['argumentTemplate'], $wrap(
				'{{#argument:render|justifications={{{justifications|}}}|objections={{{objections|}}}|summary={{{summary|}}}}}'));
			fsSave('Template:' . $config['debateTemplate'], $wrap(
				'{{#debate:render|pro-arguments={{{' . $pro . '|}}}|con-arguments={{{' . $con . '|}}}}}'));
			$model = $wrap('{{{page|}}}⟬{{{' . $config['childDisplayTitleParam'] . '|}}}⟬{{{' .
				$config['childWarningsParam'] . '|}}}⟭');
			foreach ($config['types'] as $type) { fsSave('Template:' . $type['template'], $model); }
			fsFlush();
			fsSave($child, '{{' . $config['argumentTemplate'] . '|summary=WD graph readable summary}}');
			$role = reset($config['types']);
			$title = $lang === 'fr' ? "L'espéranto doit-il devenir la langue universelle ?" : 'WD native updater debate';
			fsSave($title, '{{' . $config['debateTemplate'] . '|' . $role['parameter'] .
				'={{' . $role['template'] . '|page=' . $child . '}}}}');
			fsFlush();
			$commit();
			$this->output("WD_NATIVE_SEED=PASS\n");
			return;
		}
		check(in_array($action, ['warm', 'observe'], true), 'Known cache probe action');
		$contract = GraphReadReview::configuredContract($lang);
		check(is_string($contract), 'Actual configured reader contract');
		$epoch = Journal::epoch($db);
		$fence = Journal::matchesFence($db, $contract, time());
		$commit();
		$title = Title::newFromText($child);
		$page = $services->getPageStore()->getPageByName(NS_MAIN, $title->getDBkey(),
			\Wikimedia\Rdbms\IDBAccessObject::READ_LATEST);
		$context = RequestContext::getMain();
		$context->setTitle($title);
		$context->setUser($services->getUserFactory()->newAnonymous());
		$context->setRequest(new FauxRequest());
		$options = ParserOptions::newFromAnon();
		$options->setRenderReason('page-view');
		$cache = $services->getParserCache();
		if ($action === 'warm') {
			check($fence, 'Real certified graph before warming');
			$revision = $services->getRevisionLookup()->getRevisionById($page->getLatest());
			$output = $services->getParserFactory()->create()->parse(
				$revision->getContent(\MediaWiki\Revision\SlotRecord::MAIN)->serialize(),
				$title, $options, true, true, $page->getLatest());
			check(is_array($output->getExtensionData(GraphRenderCache::DATA_KEY)), 'Actual graph cache proof');
			$cache->save($output, $page, $options);
			$commit();
		}
		$hit = $cache->get($page, $options);
		$proof = $hit instanceof ParserOutput ? $hit->getExtensionData(GraphRenderCache::DATA_KEY) : null;
		$snapshot = $hit instanceof ParserOutput ? [
			'text_sha256' => hash('sha256', $hit->getText()),
			'proof_sha256' => hash('sha256', serialize($proof)),
			'cache_time' => $hit->getCacheTime(), 'expiry' => $hit->getCacheExpiry(),
		] : null;
		$commit();
		$this->output(json_encode(['event' => 'native-cache-probe', 'language' => $lang,
			'contract' => $contract, 'epoch' => $epoch, 'fence' => $fence, 'snapshot' => $snapshot],
			JSON_THROW_ON_ERROR) . "\n");
	}
}
$maintClass = WDNativeUpdaterProbe::class;
'''


def require(condition, message):
	if not condition:
		raise RuntimeError(message)


def guard():
	s = Path(os.environ["WD_TEST_MARIADB_SOCKET"])
	require(os.environ.get("CI") == os.environ.get("GITHUB_ACTIONS") == "true" and
		os.environ.get("WD_TEST_DISPOSABLE_MARIADB") == "1" and os.geteuid() != 0 and
		re.fullmatch(r"/tmp/wikidebates-lab-[A-Za-z0-9]{8}/mariadb\.sock", str(s)) and
		s.is_socket() and not s.is_symlink() and
		SOURCE.is_relative_to(Path(os.environ["GITHUB_WORKSPACE"]).resolve()) and
		not (SOURCE / "LocalSettings.php").exists() and (SOURCE / "vendor/autoload.php").is_file(),
		"Disposable Actions fixture required")
	return s


def replace_once(path, anchor, text):
	source = path.read_text()
	require(source.count(anchor) == 1, "Unexpected path-relocation anchor: " + path.name)
	path.write_text(source.replace(anchor, text))


def event(raw, kind):
	rows = []
	for line in raw.splitlines():
		try:
			row = json.loads(line)
		except ValueError:
			continue
		if isinstance(row, dict) and row.get("event") == kind:
			rows.append(row)
	require(len(rows) == 1, "Expected one real event: " + kind)
	return rows[0]


def digest(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def main():
	dbsocket = guard()
	with tempfile.TemporaryDirectory(prefix="wd-native-updater-", dir=os.environ["RUNNER_TEMP"]) as folder:
		root = Path(folder).resolve()
		home, mw, binpath = root / "home", root / "farm", root / "bin"
		for path in (home, mw, binpath):
			path.mkdir(mode=0o700)
		env = os.environ.copy()
		for key in ("WD_FARM_DEPLOY_LOCK_FD", "WD_FARM_DEPLOY_LOCK_MODE", "WD_GRAPH_BASE_SETTINGS",
				"WD_GRAPH_SERVER", "MW_INSTALL_PATH", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
			env.pop(key, None)
		env.update(HOME=str(home), LC_ALL="C", GIT_CONFIG_NOSYSTEM="1",
			GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0", PYTHONDONTWRITEBYTECODE="1")
		php = shutil.which("php")
		curl = shutil.which("curl")
		require(php and curl and shutil.which("composer"), "Real PHP, curl and Composer required")

		def run(args, cwd=mw, custom=None, ok=True, show=False):
			p = subprocess.run([str(x) for x in args], cwd=cwd, env=env if custom is None else custom,
				stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=360)
			if show or (ok and p.returncode):
				print(p.stdout[-18000:], flush=True)
			if ok and p.returncode:
				# Native commands deliberately keep diagnostic text private. In
				# this synthetic lab, preserve the last few bounded logs before
				# temporary-directory cleanup, rather than hide the first error.
				logs = sorted(home.rglob("*.log"), key=lambda f: f.stat().st_mtime, reverse=True)
				for f in logs[:4]:
					if f.is_file() and not f.is_symlink():
						print(str(f.relative_to(home)) + "\n" + f.read_text(errors="replace")[-6000:], flush=True)
				raise RuntimeError("Real fixture command failed: " + str(args[0]))
			return p

		def git(cwd, *args):
			return run(["git", *args], cwd).stdout.strip()

		def clone(source, dest, revision, branch=None):
			dest.mkdir(parents=True, exist_ok=True)
			git(dest, "init", "-b", "main")
			git(dest, "config", "user.name", "Disposable updater fixture")
			git(dest, "config", "user.email", "fixture@example.invalid")
			git(dest, "fetch", "--no-tags", "--depth=1", str(source), revision)
			git(dest, "checkout", *(["-B", branch] if branch else ["--detach"]), "FETCH_HEAD")
			require(git(dest, "rev-parse", "HEAD") == revision, "Exact fixture checkout")

		farm_sha = git(SOURCE, "rev-parse", "HEAD")
		clone(SOURCE, mw, farm_sha, "main")
		pins = {}
		raw = subprocess.check_output(["git", "-C", str(mw), "ls-tree", "-r", "-z", "HEAD"], env=env)
		for entry in raw.split(b"\0"):
			if not entry or not entry.startswith(b"160000 "):
				continue
			meta, name = entry.split(b"\t", 1)
			pin = meta.split()[2].decode()
			name = os.fsdecode(name)
			source = SOURCE / name
			if (source / ".git").exists():
				actual = git(source, "rev-parse", "HEAD")
				require(actual == pin or name == "skins/MinervaNeue", "Unexpected component pin " + name)
				clone(source, mw / name, actual, "fixture" if name == CORE else None)
				pins[name] = actual
				git(mw, "add", "-f", "--", name)
			else:
				# This is a reduced laboratory tree, not the production
				# Farm. Never fake an installed component or skip a check.
				git(mw, "update-index", "--force-remove", "--", name)
		require(set((CORE, "skins/Vector", "skins/MinervaNeue", "extensions/MobileFrontend",
			"extensions/Interlanguage")) <= set(pins), "Required exact runtime/inspector components")
		core = mw / CORE
		launcher = core / "maintenance/runArgumentGraphCampaign.py"
		replace_once(launcher, 'PRODUCTION_MW = Path("/home/users/webmaster/www/farm.wikidebates.org/w")',
			"PRODUCTION_MW = Path(" + repr(str(mw)) + ")")
		# Diagnostic only, in the disposable maintenance copy. Preserve the
		# real observation and all admission predicates. Log per-setting
		# hashes from its exact initialized configuration, not a second CLI.
		replace_once(core / "maintenance/RunArgumentGraphCampaign.php",
			"\t\t\t$this->emit( 'preflight', $this->installation->readiness(",
			'''			$fixtureConfig = MediaWikiServices::getInstance()->getMainConfig();
			$fixtureSettings = [];
			foreach ((new ReflectionClass(GraphValidationContext::class))->getConstant('SETTINGS') as $key) {
				$fixtureSettings[$key] = $fixtureConfig->has($key) ?
					hash('sha256', serialize($fixtureConfig->get($key))) : null;
			}
			$this->output(json_encode(['event' => 'wd-fixture-settings',
				'settings' => $fixtureSettings, 'cache_epoch' => $fixtureConfig->get('CacheEpoch')],
				JSON_THROW_ON_ERROR) . "\\n");
			$this->emit( 'preflight', $this->installation->readiness(''')
		git(core, "add", "maintenance/runArgumentGraphCampaign.py", "maintenance/RunArgumentGraphCampaign.php")
		git(core, "commit", "-m", "TEST ONLY relocate native launcher and observe exact configuration hashes")
		core_pin = git(core, "rev-parse", "HEAD")
		git(mw, "add", "-f", "--", CORE)
		replace_once(mw / "maintenance/deployCompatibleGraphRelease.py",
			'PRODUCTION = Path("/home/users/webmaster/www/farm.wikidebates.org/w")',
			"PRODUCTION = Path(" + repr(str(mw)) + ")")
		lock = mw / "maintenance/withFarmDeploymentLock.py"
		replace_once(lock, 'CACHE = Path("/home/users/webmaster/.cache")',
			"CACHE = Path(" + repr(str(home / ".cache")) + ")")
		replace_once(lock, 'pwd.getpwuid(os.geteuid()).pw_name != "webmaster"',
			"Path.home() != Path(" + repr(str(home)) + ")")
		git(mw, "add", "--", "maintenance/deployCompatibleGraphRelease.py",
			"maintenance/withFarmDeploymentLock.py")
		git(mw, "commit", "-m", "TEST ONLY isolated reduced Farm baseline")
		old = git(mw, "rev-parse", "HEAD")
		remote = root / "remote.git"
		git(root, "init", "--bare", str(remote))
		# The local disposable origin receives the exact shallow source tree.
		# Only this isolated bare repository may accept a shallow boundary.
		git(remote, "config", "receive.shallowUpdate", "true")
		git(mw, "remote", "add", "origin", str(remote))
		git(mw, "push", "-u", "origin", "main")
		shutil.copytree(SOURCE / "vendor", mw / "vendor", symlinks=True)
		for name in (".cache", ".cache/wikidebates-deploy-staging", "files",
				"files/wikidebates-updates", "files/wikidebates-graph-reviews",
				"wd-graph-experiment-7e7eba0", "wd-graph-experiment-7e7eba0/state",
				*(prefix + lang for lang in LANGS for prefix in ("cache-", "html-", "reading-", "legacy-"))):
			(home / name).mkdir(mode=0o700)
		state = home / "wd-graph-experiment-7e7eba0/state"
		reviews = home / "files/wikidebates-graph-reviews"
		updates = home / "files/wikidebates-updates"
		with socket.socket() as sock:
			sock.bind(("127.0.0.1", 0))
			port = sock.getsockname()[1]
		origin = "http://127.0.0.1:" + str(port)
		(home / "native-lab.json").write_text(json.dumps({"socket": str(dbsocket), "origin": origin}))
		(mw / "LocalSettings.php").write_text(CONFIG)
		for lang in ("fr", "en", "de", "es", "it", "pt"):
			(mw / ("LocalSettings_" + lang + ".php")).write_text("<?php\n// Disposable fixture\n")
		probe = home / "nativeProbe.php"
		probe.write_text(PHP_PROBE)
		# Preserve real curl and every real API response. Never connect to
		# the two production canary URLs or any other external endpoint.
		stub = binpath / "curl"
		stub.write_text("#!" + sys.executable + "\nimport os,sys\n"
			"args=sys.argv[1:]\n"
			"urls=[i for i,x in enumerate(args) if x.startswith(('http://','https://'))]\n"
			"assert len(urls)==1 and args[urls[0]] in ('https://fr.wikidebates.org/w/api.php','https://en.wikidebates.org/w/api.php')\n"
			"i=urls[0];lang=args[i][8:10];args[i]=" + repr(origin + "/api.php") + "\n"
			"assert args[args.index('--proto')+1]=='=https'\n"
			"args[args.index('--proto')+1]='=http'\n"
			"args+=['--noproxy','*','--header','Host: '+lang+'.fixture.invalid']\n"
			"os.execv(" + repr(curl) + ",[" + repr(curl) + ",*args])\n")
		stub.chmod(0o700)
		env["PATH"] = str(binpath) + ":" + env["PATH"]
		env["MW_INSTALL_PATH"] = str(mw)
		run([php, "-r", DATABASES, mw / "maintenance/tables-generated.sql"])
		settings = mw / "LocalSettings.php"
		def php_env(lang):
			return env | {"WD_GRAPH_BASE_SETTINGS": str(settings), "WD_GRAPH_SERVER": lang + ".fixture.invalid"}

		def probe_php(lang, action):
			raw = run([php, mw / "maintenance/run.php", probe, "--conf",
				core / "maintenance/ArgumentGraphSettings.php", "--action", action],
				custom=php_env(lang)).stdout
			return raw if action == "seed" else event(raw, "native-cache-probe")

		for lang in LANGS:
			require("WD_NATIVE_SEED=PASS" in probe_php(lang, "seed"), "Actual fixture pages saved")
		base = [sys.executable, launcher, "--mediawiki", mw, "--directory", state, "--php", php]
		for lang in LANGS:
			base += ["--" + lang + "-config", settings, "--" + lang + "-server", lang + ".fixture.invalid"]
		run(base + ["--mode", "run", "--confirm", "install-experiment"], show=True)
		run(base + ["--mode", "migrate", "--confirm", "migrate-experiment"], show=True)
		api = runpy.run_path(str(launcher))
		plan = api["load"](state / "campaign.json")
		for lang in LANGS:
			saved = api["load"](state / (lang + ".json"))
			raw = run([php, "-d", "opcache.enable_cli=0", core / "maintenance/RunArgumentGraphCampaign.php",
				"--conf", core / "maintenance/ArgumentGraphSettings.php", "--language", lang,
				"--campaign-id", plan["tokens"][lang], "--mode", "preflight",
				"--observe-review-installation", "--server", lang + ".fixture.invalid"],
				custom=php_env(lang)).stdout
			obs = event(raw, "preflight")
			installed = obs["reviewed_installation"]
			require(obs["ready"] is True and installed["schema_sha256"] == saved["schema_sha256"] and
				installed["capture_sha256"] == saved["capture_sha256"], "Real installed capture and schema")
			approval = {key: saved[key] for key in ("language", "campaign_id", "database_sha256",
				"capture_sha256", "schema_sha256")}
			approval.update(producer_runtime_sha256=saved["runtime_sha256"],
				maintenance_runtime_sha256=obs["runtime_sha256"],
				maintenance_compatibility_sha256=obs["maintenance_compatibility_sha256"])
			for name in ("review_sha256", "web_deployment_sha256", "reader_review_sha256"):
				approval[name] = digest(["DISPOSABLE ONLY", name, lang, obs])
			api["save"](reviews / (lang + "-review.json"), approval)
			api["validate_review"](approval, lang, state, plan)
		review_before = {lang: (reviews / (lang + "-review.json")).read_bytes() for lang in LANGS}
		maintain = base + ["--mode", "maintain-reviewed", "--reviewed-checkpoint-seconds", "300",
			"--confirm", "maintain-reviewed-graph", "--renew-limit", "0"]
		for lang in LANGS:
			maintain += ["--" + lang + "-review", reviews / (lang + "-review.json")]
		run(maintain, show=True)
		original = {lang: probe_php(lang, "warm") for lang in LANGS}
		require(all(x["fence"] and x["snapshot"] for x in original.values()), "Real initial ParserCache HITs")
		print("WD_NATIVE_UPDATER_BOOTSTRAP=PASS", flush=True)
		server_log = (root / "http.log").open("w")
		server = subprocess.Popen([php, "-d", "opcache.enable_cli=0", "-S", "127.0.0.1:" + str(port),
			"-t", str(mw)], cwd=mw, env=env, stdout=server_log, stderr=subprocess.STDOUT)
		try:
			def assert_original(revoked=None, recovered=None):
				observations = {}
				for lang in LANGS:
					observed = probe_php(lang, "observe")
					# Ordinary neutral deployment must retain the exact epoch.
					# After explicit revocation the real renewal/repair pass may
					# advance it further. Require a live fence, no regression
					# and every original ParserCache field unchanged.
					expected = original[lang] if recovered is None else recovered[lang]
					observations[lang] = observed
					if revoked is not None:
						require(observed["epoch"] >= revoked[lang]["epoch"],
							"Resumed epoch must not regress: " + lang)
						expected = expected | {"epoch": observed["epoch"]}
						print(json.dumps({"language": lang, "initial_epoch": original[lang]["epoch"],
							"revoked_epoch": revoked[lang]["epoch"], "resumed_epoch": observed["epoch"],
							"original_snapshot_matches": observed["snapshot"] == original[lang]["snapshot"]}), flush=True)
					if observed != expected:
						print(json.dumps({"language": lang, "expected": expected,
							"observed": observed}), flush=True)
					require(observed == expected,
						"Original ParserCache and contract with a valid generation: " + lang)
					require((reviews / (lang + "-review.json")).read_bytes() == review_before[lang],
						"Configured reader descriptor unchanged")
				require(git(core, "rev-parse", "HEAD") == core_pin, "Core remains identical")
				return observations

			def successor(label):
				prior = git(mw, "rev-parse", "HEAD")
				with (mw / TARGET_FILE).open("a") as out:
					out.write("\n# Disposable native updater " + label + "\n")
				git(mw, "add", "--", TARGET_FILE)
				git(mw, "commit", "-m", "Disposable neutral " + label)
				target = git(mw, "rev-parse", "HEAD")
				git(mw, "push", "origin", "main")
				git(mw, "reset", "--hard", prior)
				return prior, target

			updater = [sys.executable, mw / "maintenance/updateWikidebates.py", "--yes", "--no-cron-check"]
			_, target = successor("normal")
			# Assert the genuine static decision before applying anything.
			# A different staged configuration must never be treated as
			# neutral or lead to the ordinary reviewed fallback in this lab.
			p = run([sys.executable, lock, "--shared", "--", *updater, "--prepare", "--target", target], show=True)
			if "PLAN=COMPATIBLE_STATIC_RELEASE" not in p.stdout:
				for lang in LANGS:
					pairs = []
					for label in ("before-1", "candidate-1"):
						files = list(updates.glob("run-*/*-" + label + "-" + lang + ".log"))
						require(len(files) == 1, "Exact fixture observation log")
						pairs.append(event(files[0].read_text(), "wd-fixture-settings"))
					print(json.dumps({"language": lang, "changed_settings": [
						key for key in pairs[0]["settings"] if pairs[0]["settings"][key] != pairs[1]["settings"][key]],
						"cache_epoch": [row["cache_epoch"] for row in pairs]}), flush=True)
				raise RuntimeError("Neutral staging differs; did not apply fallback")
			p = run(updater + ["--target", target], show=True)
			require("PLAN=COMPATIBLE_STATIC_RELEASE" in p.stdout and "DEPLOYMENT=COMPLETE" in p.stdout,
				"Real neutral updater selected and completed")
			require(git(mw, "rev-parse", "HEAD") == target and not (updates / "pending.json").exists(),
				"Exact installed neutral target")
			assert_original()
			print("WD_NATIVE_UPDATER_NEUTRAL=PASS", flush=True)
			_, target = successor("resume")
			p = run([sys.executable, lock, "--shared", "--", *updater, "--prepare", "--target", target], show=True)
			require("PLAN=COMPATIBLE_STATIC_RELEASE" in p.stdout and (updates / "pending.json").is_file(),
				"Real frozen neutral journal")
			# Model an interrupted Farm-first checkout using the same real
			# exclusive lock, then introduce an external runtime-only drift.
			run([sys.executable, lock, "--", "git", "-c", "core.hooksPath=/dev/null", "-c",
				"submodule.recurse=false", "merge", "--ff-only", target], show=True)
			(home / "runtime-drift").touch()
			p = run(updater + ["--target", target], ok=False, show=True)
			require(p.returncode != 0 and "Exact neutral runtime differs" in p.stdout and
				"CHECKPOINTS=REVOKED" in p.stdout and (updates / "pending.json").exists(),
				"Real drift refusal and exact native revocation")
			revoked = {}
			for lang in LANGS:
				closed = probe_php(lang, "observe")
				revoked[lang] = closed
				require(not closed["fence"] and closed["snapshot"] is None and
					closed["contract"] == original[lang]["contract"] and
					closed["epoch"] == original[lang]["epoch"] + 1,
					"Actual SQL fence closed, old ParserCache refused and generation advanced: " + lang)
			(home / "runtime-drift").unlink()
			p = run(updater + ["--target", target], show=True)
			require("DEPLOYMENT=COMPLETE" in p.stdout and not (updates / "pending.json").exists(),
				"Real frozen updater resumed")
			recovered = assert_original(revoked=revoked)
			print("WD_NATIVE_UPDATER_DRIFT_RESUME=PASS", flush=True)
			# An inverse neutral release is a new descendant, never a
			# history rewrite or resurrection of an old deployment receipt.
			# Restore the entire original tracked tree via the two exact
			# inverse commits, then use the real preparation and updater.
			prior = git(mw, "rev-parse", "HEAD")
			first = git(mw, "rev-parse", "HEAD^")
			require(prior == target and git(mw, "rev-parse", "HEAD^^") == old,
				"Exact two disposable successors")
			git(mw, "revert", "--no-edit", prior, first)
			inverse = git(mw, "rev-parse", "HEAD")
			require(git(mw, "rev-parse", inverse + "^{tree}") == git(mw, "rev-parse", old + "^{tree}") and
				git(mw, "diff", "--name-only", prior, inverse) == TARGET_FILE,
				"Inverse release restores the original exact tree")
			git(mw, "push", "origin", "main")
			git(mw, "reset", "--hard", prior)
			p = run([sys.executable, lock, "--shared", "--", *updater, "--prepare", "--target", inverse], show=True)
			require("PLAN=COMPATIBLE_STATIC_RELEASE" in p.stdout and (updates / "pending.json").is_file(),
				"Real inverse neutral preparation")
			p = run(updater + ["--target", inverse], show=True)
			require("PLAN=COMPATIBLE_STATIC_RELEASE" in p.stdout and "DEPLOYMENT=COMPLETE" in p.stdout and
				not (updates / "pending.json").exists() and git(mw, "rev-parse", "HEAD") == inverse,
				"Real inverse neutral deployment complete")
			assert_original(recovered=recovered)
			print("WD_NATIVE_UPDATER_INVERSE_NEUTRAL=PASS", flush=True)
		finally:
			server.terminate()
			server.wait(timeout=10)
			server_log.close()
			print((root / "http.log").read_text()[-6000:], flush=True)


if __name__ == "__main__":
	main()
