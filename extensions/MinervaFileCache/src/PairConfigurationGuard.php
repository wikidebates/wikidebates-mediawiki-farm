<?php

namespace MediaWiki\Extension\MinervaFileCache;

use MediaWiki\Config\Config;

/**
 * Optional CLI-only configuration freshness witness for device pairs.
 * This is a scheduling guard, not a file admission or publication authority.
 * The private settings reader must use the actual authoritative sources,
 * and refuse if the remaining renderer settings or deployment lease drift.
 */
final class PairConfigurationGuard {
	public const CONFIG = 'MinervaFileCachePairConfigurationReader';
	public const VERSION = 1;

	private const POLICY_KEYS = [
		'WikidebatesNativeGraphReadReview',
		'WikidebatesNativeGraphCacheReuse',
		'WikidebatesNativeGraphHtmlCacheReuse',
		'WikidebatesNativeGraphParentFileRetention',
		'WikidebatesNativeGraphFileReplayReview',
		'WikidebatesNativeGraphIndirectFileRetention',
		'WikidebatesNativeGraphHtmlProfileReview',
		'MinervaFileCacheEpoch',
		'CacheEpoch'
	];

	/** No reader, incomplete witness, change or read error means no pair. */
	public static function open(Config $config): ?\Closure {
		try {
			$reader = $config->get(self::CONFIG);
			if (!$reader instanceof \Closure) { return null; }
			$keys = self::POLICY_KEYS;
			// A newer Core may install this additional independent authority.
			// An older private reader cannot silently ignore it.
			if ($config->has('WikidebatesNativeGraphLiteralFileClassReview')) {
				$keys[] = 'WikidebatesNativeGraphLiteralFileClassReview';
			}
			$loaded = [];
			foreach ($keys as $key) {
				$loaded[$key] = $config->get($key);
			}
			$current = static function () use ($reader, $config, $loaded): bool {
				try {
					$actual = $reader();
					if (!is_array($actual) || count($actual) !== count($loaded) ||
						array_diff_key($loaded, $actual) !== []) {
						return false;
					}
					foreach ($loaded as $key => $value) {
						if ($actual[$key] !== $value || $config->get($key) !== $value) {
							return false;
						}
					}
					return true;
				} catch (\Throwable $error) {
					return false;
				}
			};
			return $current() ? $current : null;
		} catch (\Throwable $error) {
			return null;
		}
	}
}
