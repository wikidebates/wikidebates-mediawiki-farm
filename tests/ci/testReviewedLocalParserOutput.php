<?php
/** Isolated regression of the real native ParserOutputAccess local hit branch. */
namespace {
	class MapCacheLRU {
		private array $fields = [];
		public function hasField( $key, $field ): bool { return isset( $this->fields[$key][$field] ); }
		public function getField( $key, $field ) { return $this->fields[$key][$field]; }
		public function setField( $key, $field, $value ): void { $this->fields[$key][$field] = $value; }
	}
}
namespace MediaWiki\Page {
	class PageRecord {
		public function getLatest(): int { return 42; }
		public function exists(): bool { return true; }
	}
	class WikiPageFactory {
		public function newFromTitle( $page ): object {
			return new class {
				public function getTouched(): string { return '20261220000000'; }
				public function getContentHandler(): object {
					return new class {
						public function isParserCacheSupported(): bool { return true; }
					};
				}
			};
		}
	}
}
namespace MediaWiki\Parser {
	class ParserOutput {
		public function __construct(
			public ?int $revision = 42, public bool $hasTime = true,
			public bool $expired = false, public bool $proof = true
		) {}
		public function getCacheRevisionId(): ?int { return $this->revision; }
		public function hasCacheTime(): bool { return $this->hasTime; }
		public function expired( $touched ): bool { return $this->expired; }
		public function getUsedOptions(): array { return []; }
		public function getExtensionData( $key ) { return $this->proof ? ['proof' => true] : null; }
	}
	class ParserOptions {
		public function __construct( public string $reason = 'page-view', public bool $safe = true ) {}
		public function getRenderReason(): string { return $this->reason; }
		public function getUseParsoid(): bool { return false; }
		public function isSafeToCache( $options ): bool { return $this->safe; }
	}
	class ParserCache {
		public int $reads = 0;
		public function __construct( public ?ParserOutput $candidate ) {}
		public function makeParserOutputKey( $page, $options ): string { return 'key'; }
		public function get( $page, $options ): ?ParserOutput { $this->reads++; return $this->candidate; }
	}
	class ParserCacheFactory {
		public const DEFAULT_NAME = 'default';
		public const DEFAULT_RCACHE_NAME = 'revision';
		public function __construct( private ParserCache $cache ) {}
		public function getParserCache( $name ): ParserCache { return $this->cache; }
	}
}
namespace Wikimedia\Stats {
	class StatsFactory {
		public function getCounter( $name ): self { return $this; }
		public function setLabel( ...$args ): self { return $this; }
		public function copyToStatsdAt( $name ): self { return $this; }
		public function increment(): void {}
	}
}
namespace MediaWiki\Extension\Wikidebates\ArgumentGraph {
	class GraphReadReview {
		public static bool $enabled = true;
		public static function enabled(): bool { return self::$enabled; }
	}
	class GraphRenderCache { public const DATA_KEY = 'proof'; }
	class GraphNavigationCache {
		public static int $checks = 0;
		public static function onRejectParserCacheValue( $output, $page, $options ): ?bool {
			self::$checks++;
			return GraphReadReview::$enabled && $output->proof ? null : false;
		}
	}
}
namespace {
	use MediaWiki\Page\PageRecord;
	use MediaWiki\Page\ParserOutputAccess;
	use MediaWiki\Page\WikiPageFactory;
	use MediaWiki\Parser\ParserCache;
	use MediaWiki\Parser\ParserCacheFactory;
	use MediaWiki\Parser\ParserOptions;
	use MediaWiki\Parser\ParserOutput;
	use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview;
	use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphNavigationCache;
	use Wikimedia\Stats\StatsFactory;

	require dirname( __DIR__, 2 ) . '/includes/page/ParserOutputAccess.php';

	function check( bool $condition, string $message ): void {
		if ( !$condition ) { throw new \RuntimeException( $message ); }
	}
	function fixture( ParserOutput $local, ?ParserOutput $persistent ): array {
		$reflection = new \ReflectionClass( ParserOutputAccess::class );
		$access = $reflection->newInstanceWithoutConstructor();
		$cache = new ParserCache( $persistent );
		$lru = new MapCacheLRU();
		$lru->setField( 'key', 42, $local );
		foreach ( [
			'localCache' => $lru, 'parserCacheFactory' => new ParserCacheFactory( $cache ),
			'wikiPageFactory' => new WikiPageFactory(), 'statsFactory' => new StatsFactory()
		] as $property => $value ) {
			$reflection->getProperty( $property )->setValue( $access, $value );
		}
		GraphNavigationCache::$checks = 0;
		return [ $access, $cache ];
	}

	$page = new PageRecord();
	$valid = new ParserOutput();
	$options = new ParserOptions();
	[ $access, $cache ] = fixture( $valid, null );
	check( $access->getCachedParserOutput( $page, $options ) === $valid &&
		$cache->reads === 0 && GraphNavigationCache::$checks === 1,
		'A valid local reviewed output still avoids persistent IO' );
	foreach ( [
		new ParserOutput( revision: null ), new ParserOutput( revision: 41 ),
		new ParserOutput( hasTime: false ), new ParserOutput( expired: true ),
		new ParserOutput( proof: false )
	] as $invalid ) {
		[ $access, $cache ] = fixture( $invalid, $valid );
		check( $access->getCachedParserOutput( $page, $options ) === $valid &&
			$cache->reads === 1, 'A refused local output must use the native persistent lookup' );
		check( $access->getCachedParserOutput( $page, $options ) === $valid &&
			$cache->reads === 1, 'The accepted native result replaces the local candidate' );
	}
	[ $access, $cache ] = fixture( new ParserOutput( proof: false ), null );
	check( $access->getCachedParserOutput( $page, $options ) === null &&
		$cache->reads === 1, 'A persistent miss leaves the native caller free to render' );
	[ $access, $cache ] = fixture( $valid, null );
	check( $access->getCachedParserOutput( $page, new ParserOptions( safe: false ) ) === null &&
		$cache->reads === 1, 'Unsafe parser options do not receive a local exception' );
	[ $access, $cache ] = fixture( new ParserOutput( proof: false ), null );
	$local = $access->getCachedParserOutput( $page, new ParserOptions( reason: 'links-update' ) );
	check( $local !== null && $cache->reads === 0 && GraphNavigationCache::$checks === 0,
		'The existing non-view local cache path is unchanged' );
	GraphReadReview::$enabled = false;
	[ $access, $cache ] = fixture( new ParserOutput( proof: false ), null );
	check( $access->getCachedParserOutput( $page, $options ) !== null &&
		$cache->reads === 0 && GraphNavigationCache::$checks === 0,
		'Disabled review leaves ordinary unmarked local output unchanged' );
	[ $access, $cache ] = fixture( $valid, null );
	check( $access->getCachedParserOutput( $page, $options ) === null &&
		$cache->reads === 1 && GraphNavigationCache::$checks === 1,
		'An old reviewed proof is not accepted after review is disabled' );
	echo "WD_REVIEWED_LOCAL_PARSER_OUTPUT=PASS\n";
}
