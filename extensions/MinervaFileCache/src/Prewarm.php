<?php

namespace MediaWiki\Extension\MinervaFileCache;

/** Small, MediaWiki-independent helpers for the prewarming maintenance command. */
class Prewarm {
	private const USER_AGENTS = [
		'android' => 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36',
		'iphone' => 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 Version/17.6 Mobile/15E148 Safari/604.1',
	];

	/**
	 * SMW 7.3 uses its own ArticleFromTitle handler for Property and Concept
	 * pages. That handler supplies SMW\MediaWiki\Page\Page before our cache
	 * adapter can be installed, so an anonymous GET legitimately has no
	 * X-Minerva-File-Cache diagnostic header. These dynamic semantic lists
	 * must not be mistaken for a reusable mobile HTML file.
	 *
	 * Resolve numeric namespace IDs through SMW constants: aliases/localized
	 * namespace names and relocated IDs are deliberately not hard-coded.
	 */
	public static function hasSmwCustomArticle(int $namespace): bool {
		foreach (['SMW_NS_PROPERTY', 'SMW_NS_CONCEPT'] as $name) {
			if (defined($name) && constant($name) === $namespace) {
				return true;
			}
		}
		return false;
	}

	/**
	 * Flow board pages are dynamic: BoardContentHandler deliberately sets
	 * ParserOutput cache expiry to zero. They must not be persisted as anonymous
	 * Minerva HTML files. Only the explicit Flow content model qualifies; the
	 * namespace alone is not sufficient (ordinary talk pages stay eligible).
	 */
	public static function hasFlowBoardContentModel(?string $model): bool {
		return defined('CONTENT_MODEL_FLOW_BOARD') &&
			$model === constant('CONTENT_MODEL_FLOW_BOARD');
	}

	public static function userAgent(string $device): string {
		if (!isset(self::USER_AGENTS[$device])) {
			throw new \InvalidArgumentException('Device must be android or iphone');
		}
		return self::USER_AGENTS[$device];
	}


	/**
	 * Reproduce CacheView's exact eight-element variant for a canonical
	 * cookie-free prewarm HTTP request. MediaWiki getRequestURL() returns the
	 * relative request URI, and getHeader() returns false for missing headers.
	 * A mismatch simply results in an ordinary HTTP request, never a false HIT.
	 */
	public static function targetVariant(
		string $url, string $server, string $language, string $userAgent
	): string {
		$parts = parse_url($url);
		if (!is_array($parts) || !isset($parts['scheme'], $parts['host'], $parts['path'])) {
			throw new \InvalidArgumentException('A canonical full page URL is required');
		}
		$uri = $parts['path'] . (isset($parts['query']) ? '?' . $parts['query'] : '');
		$host = $parts['host'] . (isset($parts['port']) ? ':' . $parts['port'] : '');
		return json_encode([
			$uri, $parts['scheme'], $server, $language,
			$host, $userAgent, $language, false
		], JSON_THROW_ON_ERROR);
	}

	public static function number($value, string $option, int $min, int $max): int {
		if (!is_scalar($value) || !preg_match('/^[0-9]+$/D', (string)$value)) {
			throw new \InvalidArgumentException("$option must be an integer between $min and $max");
		}
		$value = filter_var((string)$value, FILTER_VALIDATE_INT);
		if ($value === false || $value < $min || $value > $max) {
			throw new \InvalidArgumentException("$option must be an integer between $min and $max");
		}
		return $value;
	}

	/** A checkpoint is bound to a wiki, origin, language, device and namespace filter. */
	public static function checkpointPath(
		string $directory, string $wiki, string $origin, string $language, string $device, ?int $namespace,
		?string $category = null, bool $recursive = false, ?string $domain = null
	): string {
		$identity = [$wiki, $origin, $language, $device, $namespace];
		if ($category !== null) {
			$identity[] = $category;
			$identity[] = $recursive;
		}
		if ($domain !== null) { $identity[] = ['domain' => $domain]; }
		$key = hash('sha256', json_encode($identity));
		return rtrim($directory, '/') . '/prewarm-' . $key . '.checkpoint';
	}

	public static function readCheckpoint(string $path): int {
		if (!is_file($path)) {
			return 0;
		}
		$data = @file_get_contents($path);
		if ($data === false || !preg_match('/^(0|[1-9][0-9]*)\n?$/D', $data)) {
			throw new \RuntimeException('Malformed prewarm checkpoint: ' . $path);
		}
		return self::number(trim($data), 'checkpoint', 0, PHP_INT_MAX);
	}

	/** Atomic replacement prevents a half-written checkpoint after an interruption. */
	public static function saveCheckpoint(string $path, int $lastId): void {
		if ($lastId < 0) {
			throw new \InvalidArgumentException('A checkpoint ID cannot be negative');
		}
		$dir = dirname($path);
		$temp = @tempnam($dir, '.prewarm-');
		if ($temp === false || dirname($temp) !== $dir) {
			throw new \RuntimeException('Cannot create temporary prewarm checkpoint');
		}
		try {
			$value = $lastId . "\n";
			if (@file_put_contents($temp, $value) !== strlen($value) ||
				!@chmod($temp, 0600) || !@rename($temp, $path)) {
				throw new \RuntimeException('Cannot save prewarm checkpoint');
			}
		} finally {
			if (is_file($temp)) {
				@unlink($temp);
			}
		}
	}

	/** Never interpret an upstream page as a cache success without our own header. */
	public static function responseState(int $httpStatus, ?string $header): string {
		if ($httpStatus !== 200) {
			return 'HTTP_' . $httpStatus;
		}
		if ($header === null || trim($header) === '') {
			return 'NO_HEADER';
		}
		$state = trim(explode(';', $header, 2)[0]);
		return in_array($state, ['MISS', 'HIT', 'BYPASS'], true) ? $state : 'UNKNOWN_HEADER';
	}

	/** Extract only a safe diagnostic reason from an actual BYPASS response. */
	public static function bypassReason(int $httpStatus, ?string $header): ?string {
		if (self::responseState($httpStatus, $header) !== 'BYPASS') {
			return null;
		}
		if (preg_match('/(?:^|;)\\s*reason=([a-z][a-z0-9-]*)\\s*(?:;|$)/D', (string)$header, $matches)) {
			return $matches[1];
		}
		return 'unspecified';
	}

	/**
	 * Calculate a bounded retry delay for transient HTTP failures.
	 * Never retry a Retry-After longer than two minutes: stop and let the
	 * operator resume later instead of disobeying the origin's rate limit.
	 */
	public static function retryDelaySeconds(string $state, ?string $retryAfter, int $attempt): ?int {
		if ($attempt < 1 || $attempt > 3 ||
			!in_array($state, ['HTTP_429', 'HTTP_500', 'HTTP_502', 'HTTP_503',
				'HTTP_504', 'TRANSPORT_ERROR'], true)) {
			return null;
		}
		if (($state === 'HTTP_429' || $state === 'HTTP_503') && $retryAfter !== null) {
			$value = trim($retryAfter);
			if ($value !== '') {
				if (preg_match('/^[0-9]+$/D', $value)) {
					$delay = filter_var($value, FILTER_VALIDATE_INT);
					return $delay !== false && $delay <= 120 ? $delay : null;
				}
				$timestamp = strtotime($value);
				if ($timestamp !== false) {
					$delay = max(0, $timestamp - time());
					return $delay <= 120 ? $delay : null;
				}
			}
		}
		return $state === 'HTTP_429' ? 5 * $attempt : 1 << ($attempt - 1);
	}

	/**
	 * Resolve subcategories breadth-first. A visited set prevents cycles.
	 * The categorylinks cl_to keys and page_title values exclude the namespace.
	 *
	 * @return string[] Category DB keys including the root.
	 */
	public static function categories($dbr, string $root, bool $recursive): array {
		$seen = [$root => true];
		if (!$recursive) {
			return [$root];
		}
		$queue = [$root];
		for ($index = 0; $index < count($queue); $index++) {
			$parent = $queue[$index];
			$afterId = 0;
			do {
				$rows = $dbr->select(
					['categorylinks', 'page'],
					['page_id', 'page_title'],
					[
						'cl_to' => $parent,
						'cl_type' => 'subcat',
						'page_namespace' => NS_CATEGORY,
						'page_id > ' . $afterId,
					],
					__METHOD__,
					['ORDER BY' => 'page_id ASC', 'LIMIT' => 100],
					['page' => ['INNER JOIN', 'page_id = cl_from']]
				);
				$count = 0;
				foreach ($rows as $row) {
					$count++;
					$afterId = (int)$row->page_id;
					$key = (string)$row->page_title;
					if (!isset($seen[$key])) {
						$seen[$key] = true;
						$queue[] = $key;
						if (count($queue) > 100000) {
							throw new \RuntimeException('Too many subcategories (>100000); narrow the category selection');
						}
					}
				}
			} while ($count === 100);
		}
		return $queue;
	}

	/**
	 * Return the next page-id-ordered batch, deduplicated across categories.
	 * Chunking avoids very large SQL IN clauses in large category trees.
	 *
	 * @return object[] Page records
	 */
	public static function categoryPageBatch(
		$dbr, array $categories, int $afterId, ?int $namespace, int $limit
	): array {
		$pages = [];
		foreach (array_chunk($categories, 200) as $chunk) {
			$conditions = [
				'cl_to' => $chunk,
				'page_is_redirect' => 0,
				'page_id > ' . $afterId,
			];
			if ($namespace !== null) {
				$conditions['page_namespace'] = $namespace;
			}
			$rows = $dbr->select(
				['categorylinks', 'page'],
				['page_id', 'page_namespace', 'page_title', 'page_content_model'],
				$conditions,
				__METHOD__,
				['DISTINCT', 'ORDER BY' => 'page_id ASC', 'LIMIT' => $limit],
				['page' => ['INNER JOIN', 'page_id = cl_from']]
			);
			foreach ($rows as $row) {
				$pages[(int)$row->page_id] = $row;
			}
		}
		ksort($pages, SORT_NUMERIC);
		return array_slice(array_values($pages), 0, $limit);
	}

}
