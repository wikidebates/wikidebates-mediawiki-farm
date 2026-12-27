<?php
// Isolated smoke test of actual extension hook with lightweight doubles.
// Not a MediaWiki session or HTTP integration test.
namespace MediaWiki\Hook { interface MediaWikiPerformActionHook {} }
namespace MediaWiki\SpecialPage\Hook { interface SpecialPageBeforeExecuteHook {} }
namespace MediaWiki {
	class MediaWikiServices {
		public static $instance;
		public static function getInstance() { return self::$instance; }
		public function getMainConfig() { return $this; }
		public function getHookContainer() { return $this; }
		public function getSpecialPageFactory() { return $this; }
		public array $config = [];
		public bool $custom = false;
		public $service;
		public int $serviceLoads = 0;
		public function getService( $name ) {
			if ( $name !== 'CrawlerProtection.CrawlerProtectionService' ) { throw new \RuntimeException( 'Unexpected service' ); }
			$this->serviceLoads++;
			return $this->service;
		}
		public string $canonical = 'Recentchanges';
		public function get( $key ) { return $this->config[$key]; }
		public function isRegistered( $hook ) { return $this->custom; }
		public function resolveAlias( $title ) { return [ $this->canonical, null ]; }
	}
}
namespace MediaWiki\Extension\CrawlerProtection {
	class CrawlerProtectionService {
		public array $calls = [];
		public function checkSpecialPage( ...$args ) { $this->calls[] = $args; return true; }
	}
}
namespace {
	use MediaWiki\MediaWikiServices;
	use MediaWiki\Extension\CrawlerProtection\EarlyHooks;
	use MediaWiki\Extension\CrawlerProtection\CrawlerProtectionService;
	define( 'MW_VERSION', '1.44.0' ); // Avoid unrelated legacy class aliases in this isolated harness.
	require __DIR__ . '/../../extensions/CrawlerProtection/includes/EarlyHooks.php';
	$manifest = json_decode( file_get_contents( __DIR__ . '/../../extensions/CrawlerProtection/extension.json' ), true, 512, JSON_THROW_ON_ERROR );
	if ( $manifest['config']['CrawlerProtectionEarlyRecentChanges']['value'] !== false
		|| $manifest['Hooks']['BeforeInitialize'] !== 'early'
		|| isset( $manifest['HookHandlers']['early']['services'] )
		|| $manifest['Hooks']['SpecialPageBeforeExecute'] !== 'main' ) {
		throw new \RuntimeException( 'Manifest regression' );
	}
	$cases = [
		// name, enabled, raw, custom hook, registered, method, special, external, canonical, calls
		[ 'eligible', true, true, false, false, 'GET', true, false, 'Recentchanges', 1 ],
		[ 'disabled', false, true, false, false, 'GET', true, false, 'Recentchanges', 0 ],
		[ 'pretty denial', true, false, false, false, 'GET', true, false, 'Recentchanges', 0 ],
		[ 'custom hook', true, true, true, false, 'GET', true, false, 'Recentchanges', 0 ],
		[ 'registered', true, true, false, true, 'GET', true, false, 'Recentchanges', 0 ],
		[ 'POST', true, true, false, false, 'POST', true, false, 'Recentchanges', 0 ],
		[ 'article', true, true, false, false, 'GET', false, false, 'Recentchanges', 0 ],
		[ 'external', true, true, false, false, 'GET', true, true, 'Recentchanges', 0 ],
		[ 'other special', true, true, false, false, 'GET', true, false, 'Whatlinkshere', 0 ],
	];
	foreach ( $cases as [ $label, $enabled, $raw, $custom, $registered, $method, $special, $external, $canonical, $expected ] ) {
		$mw = MediaWikiServices::$instance = new MediaWikiServices();
		$mw->config = [ 'CrawlerProtectionEarlyRecentChanges' => $enabled, 'CrawlerProtectionRawDenial' => $raw ];
		$mw->custom = $custom;
		$mw->canonical = $canonical;
		$title = new class( $special, $external ) {
			public function __construct( private bool $special, private bool $external ) {}
			public function isSpecialPage() { return $this->special; }
			public function isExternal() { return $this->external; }
			public function getDBkey() { return 'Modifications_récentes'; }
		};
		$user = new class( $registered ) {
			public function __construct( private bool $registered ) {}
			public function isRegistered() { return $this->registered; }
		};
		$request = new class( $method ) {
			public function __construct( private string $method ) {}
			public function getMethod() { return $this->method; }
		};
		$service = new CrawlerProtectionService();
		$mw->service = $service;
		$hooks = new EarlyHooks();
		$output = new \stdClass();
		$hooks->onBeforeInitialize( $title, null, $output, $user, $request, null );
		if ( $mw->serviceLoads !== $expected || count( $service->calls ) !== $expected
			|| ( $expected && $service->calls[0] !== [ 'Recentchanges', $output, $user, $request ] ) ) {
			throw new \RuntimeException( "Failed: $label" );
		}
		echo "PASS: $label\n";
	}
}
