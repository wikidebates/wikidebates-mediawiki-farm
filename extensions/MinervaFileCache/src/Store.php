<?php

namespace MediaWiki\Extension\MinervaFileCache;

/** Private local disk store. A page lock serializes publication and invalidation. */
class Store {
	public const REVIEWED_PROOF_VERSION = 1;
	public const INTERLANGUAGE_FORMAT = 'WikidebatesInterlanguageGraphHTML-1';
	public const INTERLANGUAGE_DURABLE_VERSION = 1;
	public const RETENTION_SEAL_VERSION = 1;
	public const REPLAY_SEAL_VERSION = 2;
	public const SOURCE_SEAL_VERSION = 3;
	public const INDEPENDENT_DEADLINE_VERSION = 1;
	public const SOURCE_VISIBILITY_GUARD_VERSION = 1;
	public const INDIRECT_GENERATION_VERSION = 1;
	public const REVIEWED_REPLACEMENT_VERSION = 1;
	private string $root;
	private int $ttl;
	private int $maxBytes;

	public function __construct(string $directory, string $wiki, int $ttl, int $maxBytes) {
		$directory = realpath($directory) ?: '';
		if (!is_dir($directory) || !is_writable($directory) || $ttl < 0 || $maxBytes < 512) {
			throw new \RuntimeException('Cache directory or limits are not usable');
		}
		$this->root = rtrim($directory, '/') . '/' . hash('sha256', $wiki);
		$this->ttl = $ttl;
		$this->maxBytes = $maxBytes;
	}

	/** No file expiry for TTL=0; otherwise use the entire configured lifetime. */
	private function expiresAt(int $created): int {
		return $this->ttl === 0 || $created >= PHP_INT_MAX - $this->ttl
			? PHP_INT_MAX : $created + $this->ttl;
	}

	private function pageDirectory(string $page, bool $create = true): string {
		$key = hash('sha256', $page);
		$dir = $this->root . '/' . substr($key, 0, 2) . '/' . $key;
		if ($create && !is_dir($dir) && !@mkdir($dir, 0700, true) && !is_dir($dir)) {
			throw new \RuntimeException('Cannot create a page cache directory');
		}
		return $dir;
	}

	/** Separate reviewed payload names without separating the page generation lock. */
	private static function variantPath(string $dir, string $variant, array $identity, bool $replacement = false): string {
		if ($replacement) {
			if (($identity['format'] ?? null) !== 'WikidebatesReviewedGraphHTML-1') {
				throw new \InvalidArgumentException('Replacement requires ordinary reviewed HTML');
			}
			return $dir . '/' . hash('sha256', $variant) . '.replacement.reviewed.cache';
		}
		$suffix = match ($identity['format'] ?? null) {
			'WikidebatesReviewedGraphHTML-1' => '.reviewed.cache',
			self::INTERLANGUAGE_FORMAT => '.interlanguage.reviewed.cache',
			default => '.cache',
		};
		return $dir . '/' . hash('sha256', $variant) . $suffix;
	}

	private function lock(string $dir, string $name, int $mode) {
		$handle = @fopen($dir . '/' . $name, 'c');
		if (!$handle || !@flock($handle, $mode)) {
			if ($handle) { fclose($handle); }
			return false;
		}
		return $handle;
	}

	/**
	 * V2/V3 are independently revocable publications. Their original
	 * deadline was already clamped at publication and is MAC-bound.
	 * This is only a structural disk classification: the reviewed Core
	 * admission must authenticate and authorize the original entry.
	 */
	private static function hasPublicationDeadline(?array $entry): bool {
		$seal = $entry['retention'] ?? null;
		return ($entry['identity']['format'] ?? null) === 'WikidebatesReviewedGraphHTML-1' &&
			self::supportedSeal($seal) && in_array($seal['version'], [self::REPLAY_SEAL_VERSION, self::SOURCE_SEAL_VERSION], true);
	}

	/** A separate publication deadline requires a complete original V3 seal. */
	private static function validSourceDeadline(array $entry): bool {
		if (!array_key_exists('publication_source_expires', $entry)) { return true; }
		$source = $entry['publication_source_expires'];
		return self::hasPublicationDeadline($entry) &&
			($entry['retention']['version'] ?? null) === self::SOURCE_SEAL_VERSION &&
			is_int($source) && is_int($entry['created'] ?? null) && is_int($entry['expires'] ?? null) &&
			$entry['created'] < $source && $source < $entry['expires'];
	}

	/** Validate entries consistently for ordinary reads and fragment fallback. */
	private static function proofMatches(?array $proof, mixed $body): bool {
		return is_string($body) && is_array($proof) && count($proof) === 2 &&
			is_array($proof['stamp'] ?? null) && is_string($proof['body_sha256'] ?? null) &&
			hash_equals($proof['body_sha256'], hash('sha256', $body));
	}

	private function validEntry(?array $entry, string $generation, array $identity): bool {
		// No ordinary HTML or fragment reader may consume this format,
		// even when explicitly given its identity.
		if (($identity['format'] ?? null) === self::INTERLANGUAGE_FORMAT ||
			($entry['identity']['format'] ?? null) === self::INTERLANGUAGE_FORMAT) {
			return false;
		}
		if (($identity['format'] ?? null) === 'WikidebatesReviewedGraphHTML-1') {
			if (!is_array($entry['reviewed_proof'] ?? null) ||
				!self::proofMatches($entry['reviewed_proof'], $entry['body'] ?? null) ||
				!is_int($entry['expires'] ?? null) || $entry['expires'] <= time()) {
				return false;
			}
		} elseif (array_key_exists('reviewed_proof', $entry ?? [])) {
			return false;
		}
		return $entry !== null && self::validSourceDeadline($entry) &&
			($entry['generation'] ?? null) === $generation &&
			($entry['identity'] ?? null) === $identity &&
			is_int($entry['expires'] ?? null) &&
			is_int($entry['created'] ?? null) &&
			(self::hasPublicationDeadline($entry) || $this->ttl === 0 || $this->expiresAt($entry['created']) > time()) &&
			is_string($entry['body'] ?? null) &&
			is_array($entry['headers'] ?? null);
	}

	/**
	 * The first view of a page should not create any cache files until its
	 * fully rendered response is known to be cacheable. This is an optimistic
	 * snapshot: a concurrent purge creates a real generation and causes a
	 * later first publication to fail closed.
	 *
	 * @return array{generation:string,entry:?array,fresh:bool}
	 */
	public function readIfPresent(string $page, string $variant, array $identity): array {
		return $this->readSlotIfPresent($page, $variant, $identity, false);
	}

	/** Explicit second slot; same logical variant and generation, no alias to the original. */
	public function readReplacementIfPresent(string $page, string $variant, array $identity): array {
		if (($identity['format'] ?? null) !== 'WikidebatesReviewedGraphHTML-1' || $variant === '') {
			throw new \InvalidArgumentException('Invalid reviewed replacement key');
		}
		return $this->readSlotIfPresent($page, $variant, $identity, true);
	}

	private function readSlotIfPresent(string $page, string $variant, array $identity, bool $replacement): array {
		$dir = $this->pageDirectory($page, false);
		if (!is_file($dir . '/generation')) {
			return [
				'generation' => bin2hex(random_bytes(16)),
				'entry' => null,
				'fresh' => true,
			];
		}
		return $this->readSlot($page, $variant, $identity, $replacement) + ['fresh' => false];
	}

	/** @return array{generation:string,entry:?array} */
	public function read(string $page, string $variant, array $identity): array {
		return $this->readSlot($page, $variant, $identity, false);
	}

	private function readSlot(string $page, string $variant, array $identity, bool $replacement): array {
		$dir = $this->pageDirectory($page);
		// Ordinary hits may read in parallel; writers and invalidations remain exclusive.
		$lock = $this->lock($dir, 'page.lock', LOCK_SH);
		if (!$lock) { throw new \RuntimeException('Cannot lock page cache'); }
		try {
			$generation = @file_get_contents($dir . '/generation');
			if (!$generation) {
				// Never upgrade SH to EX while holding SH: two first readers could deadlock.
				fclose($lock);
				$lock = $this->lock($dir, 'page.lock', LOCK_EX);
				if (!$lock) { throw new \RuntimeException('Cannot initialize page cache lock'); }
				$generation = @file_get_contents($dir . '/generation');
				if (!$generation) {
					$generation = bin2hex(random_bytes(16));
					if (@file_put_contents($dir . '/generation', $generation) === false) {
						throw new \RuntimeException('Cannot initialize cache generation');
					}
				}
			}
			$path = self::variantPath($dir, $variant, $identity, $replacement);
			$entry = $this->decode($path);
			return ['generation' => $generation,
				'entry' => (!$replacement || ($entry['variant'] ?? null) === $variant) &&
					$this->validEntry($entry, $generation, $identity) ? $entry : null];
		} finally {
			if (is_resource($lock)) { fclose($lock); }
		}
	}

	/** Structural check only; authentication remains the Core caller's job. */
	private static function supportedSeal(mixed $seal): bool {
		if (!is_array($seal) || !is_string($seal['mac'] ?? null) ||
			!preg_match('/\A[a-f0-9]{64}\z/D', $seal['mac'])) {
			return false;
		}
		return match ($seal['version'] ?? null) {
			self::RETENTION_SEAL_VERSION => count($seal) === 2,
			self::REPLAY_SEAL_VERSION => count($seal) === 3 &&
				is_string($seal['security_epoch'] ?? null) && preg_match('/\A[a-f0-9]{64}\z/D', $seal['security_epoch']) === 1,
			self::SOURCE_SEAL_VERSION => count($seal) === 4 &&
				is_array($seal['transclusions'] ?? null) && array_is_list($seal['transclusions']) &&
				is_string($seal['security_epoch'] ?? null) && preg_match('/\A[a-f0-9]{64}\z/D', $seal['security_epoch']) === 1,
			default => false,
		};
	}

	/**
	 * Read an original sealed reviewed HTML candidate, without initializing
	 * storage or changing the entry. This is NOT a replay authorization:
	 * the caller must verify the original MAC, current subject, permissions,
	 * dependencies, request/profile and security compatibility independently.
	 * Ordinary reads and all publication rules remain exact-identity.
	 */
	public function readSealedCandidate(string $page, string $variant, bool $allowIndirect = false): ?array {
		return $this->readSealedSlot($page, $variant, $allowIndirect, false);
	}

	public function readReplacementSealedCandidate(string $page, string $variant, bool $allowIndirect = false): ?array {
		return $variant === '' ? null : $this->readSealedSlot($page, $variant, $allowIndirect, true);
	}

	private function readSealedSlot(string $page, string $variant, bool $allowIndirect, bool $replacement): ?array {
		$dir = $this->pageDirectory($page, false);
		$lock = @fopen($dir . '/page.lock', 'r');
		if (!$lock) { return null; }
		try {
			if (!@flock($lock, LOCK_SH)) { return null; }
			$generation = @file_get_contents($dir . '/generation');
			if (!is_string($generation) || !preg_match('/\A[a-f0-9]{32}\z/D', $generation)) { return null; }
			$entry = $this->decode(self::variantPath($dir, $variant,
				['format' => 'WikidebatesReviewedGraphHTML-1'], $replacement));
			return $this->validatedSealedCandidate($entry, $generation, $variant,
				$allowIndirect ? $this->retainedGeneration($dir, $generation) : null);
		} finally { fclose($lock); }
	}

	/** Structural check only. Core owns the full binding and MAC validation. */
	private static function interlanguageProofMatches(mixed $proof, mixed $body): bool {
		return is_array($proof) && count($proof) === 3 &&
			is_array($proof['interlanguage'] ?? null) &&
			($proof['interlanguage']['version'] ?? null) === 1 &&
			is_array($proof['interlanguage']['source'] ?? null) &&
			is_array($proof['interlanguage']['dependent'] ?? null) &&
			self::proofMatches(['stamp' => $proof['stamp'] ?? null,
				'body_sha256' => $proof['body_sha256'] ?? null], $body);
	}

	private function validInterlanguageEntry(?array $entry, string $generation, array $identity,
		string $variant, ?string $retainedGeneration = null): bool {
		$seal = $entry['retention'] ?? null;
		$original = $entry['identity'] ?? null;
		if ($entry === null || ($identity['format'] ?? null) !== self::INTERLANGUAGE_FORMAT ||
			!is_array($original) || ($original['format'] ?? null) !== self::INTERLANGUAGE_FORMAT ||
			($entry['variant'] ?? null) !== $variant || $variant === '' ||
			!preg_match('/\A[a-f0-9]{32}\z/D', $generation) ||
			!is_string($entry['generation'] ?? null) || !preg_match('/\A[a-f0-9]{32}\z/D', $entry['generation']) ||
			!self::supportedSeal($seal) || $seal['version'] !== self::SOURCE_SEAL_VERSION ||
			!self::interlanguageProofMatches($entry['reviewed_proof'] ?? null, $entry['body'] ?? null) ||
			!is_array($entry['headers'] ?? null) ||
			!is_int($entry['created'] ?? null) || $entry['created'] < 1 ||
			!is_int($entry['expires'] ?? null) || $entry['expires'] <= max(time(), $entry['created'])) {
			return false;
		}
		if (!array_key_exists('retained_generation', $entry)) {
			// A strict predecessor cannot acquire new replay rights.
			return !array_key_exists('publication_source_expires', $entry) &&
				$entry['generation'] === $generation && $original === $identity;
		}
		// Explicit retained generation is mandatory even when equal to the
		// initial write generation. Do not silently promote strict files.
		if ($retainedGeneration === null || $entry['retained_generation'] !== $retainedGeneration ||
			!preg_match('/\A[a-f0-9]{32}\z/D', $retainedGeneration) ||
			!is_string($original['touched'] ?? null) || !preg_match('/\A[0-9]{14}\z/D', $original['touched']) ||
			!is_string($identity['touched'] ?? null) || !preg_match('/\A[0-9]{14}\z/D', $identity['touched']) ||
			array_replace($original, ['touched' => $identity['touched']]) !== $identity) {
			return false;
		}
		$source = $entry['publication_source_expires'] ?? null;
		return !array_key_exists('publication_source_expires', $entry) ||
			(is_int($source) && $entry['created'] < $source && $source < $entry['expires']);
	}

	/** Strict predecessor-compatible lookup. No durable authority. */
	public function readInterlanguageCandidate(string $page, string $variant, array $identity): ?array {
		return $this->readInterlanguageSnapshot($page, $variant, $identity)['entry'] ?? null;
	}

	/**
	 * Explicit structural lookup of an original, plus its observed LIVE
	 * write generation. Neither the decoded entry nor its seal is changed.
	 * The durable option is selected only by an independently approved Core
	 * caller. It allows indirect touches, not a changed contract/skin/epoch,
	 * subject or hard generation. Authentication is still mandatory.
	 * No directory creation, write, or blocking lock acquisition.
	 */
	public function readInterlanguageSnapshot(string $page, string $variant, array $identity,
		bool $allowDurable = false): ?array {
		if (($identity['format'] ?? null) !== self::INTERLANGUAGE_FORMAT) { return null; }
		$dir = $this->pageDirectory($page, false);
		$lock = @fopen($dir . '/page.lock', 'r');
		if (!$lock) { return null; }
		try {
			if (!@flock($lock, LOCK_SH | LOCK_NB)) { return null; }
			$generation = @file_get_contents($dir . '/generation');
			if (!is_string($generation) || !preg_match('/\A[a-f0-9]{32}\z/D', $generation)) { return null; }
			$retained = $allowDurable ? $this->retainedGeneration($dir, $generation) : null;
			$entry = $this->decode(self::variantPath($dir, $variant, $identity));
			return $this->validInterlanguageEntry($entry, $generation, $identity, $variant, $retained)
				? ['entry' => $entry, 'generation' => $generation] : null;
		} finally { fclose($lock); }
	}

	/**
	 * Final synchronous handoff of an already authenticated, independently
	 * admitted interlanguage candidate. Recheck only its exact write
	 * generation under a nonblocking shared lock. No payload decoding,
	 * SQL, network, write, generation initialization or new authority.
	 * The trusted consumer must complete all those checks BEFORE calling
	 * this method, retain its visibility fences through the callback, and
	 * never acquire another Store lock or run DB work in the callback.
	 * A callback exception propagates: it may have already emitted bytes.
	 */
	public function withInterlanguageGeneration(string $page, string $generation, callable $handoff,
		?string $retained = null): bool {
		if (!preg_match('/\A[a-f0-9]{32}\z/D', $generation) ||
			($retained !== null && !preg_match('/\A[a-f0-9]{32}\z/D', $retained))) { return false; }
		$dir = $this->pageDirectory($page, false);
		$lock = @fopen($dir . '/page.lock', 'r');
		if (!$lock) { return false; }
		try {
			if (!@flock($lock, LOCK_SH | LOCK_NB) ||
				@file_get_contents($dir . '/generation') !== $generation ||
				($retained !== null && $this->retainedGeneration($dir, $generation) !== $retained)) {
				return false;
			}
			return $handoff() === true;
		} finally { fclose($lock); }
	}

	/** Shared with the pinned, non-blocking passive coverage reader. */
	private function validatedSealedCandidate(?array $entry, string $generation, string $variant,
		?string $retainedGeneration = null): ?array {
		$identity = $entry['identity'] ?? null;
		$seal = $entry['retention'] ?? null;
		if (!is_array($identity) || ($identity['format'] ?? null) !== 'WikidebatesReviewedGraphHTML-1' ||
			!is_string($identity['contract'] ?? null) || ($entry['variant'] ?? null) !== $variant ||
			!self::supportedSeal($seal) ||
			(($entry['reviewed_proof']['stamp']['version'] ?? null) !== 3 &&
				!(($entry['reviewed_proof']['stamp']['version'] ?? null) === 2 &&
					($seal['version'] ?? null) === self::SOURCE_SEAL_VERSION)) ||
			!is_int($entry['created'] ?? null) || $entry['created'] < 1 ||
			!is_int($entry['expires'] ?? null) || $entry['expires'] <= max(time(), $entry['created'])) {
			return null;
		}
		// Exact readers keep the current write generation. Only a source-bearing
		// candidate may cross an indirect purge, and its original MAC and live
		// dependencies must still be verified by the caller.
		if ($retainedGeneration !== null && ($seal['version'] ?? null) === self::SOURCE_SEAL_VERSION &&
			($entry['retained_generation'] ?? $entry['generation'] ?? null) === $retainedGeneration &&
			is_string($entry['generation'] ?? null) && preg_match('/\A[a-f0-9]{32}\z/D', $entry['generation'])) {
			$generation = $entry['generation'];
		}
		return $this->validEntry($entry, $generation, $identity) ? $entry : null;
	}

	/** Reuse only validated same-origin, content-language anonymous view entries. */
	public function readForFragment(string $page, array $identity, $context): ?array {
		// Fragment lookups never initiate cache fills; do not create empty page
		// directories for entries that have never been cached.
		$dir = $this->pageDirectory($page, false);
		if (!is_dir($dir)) { return null; }
		$server = parse_url($context->getConfig()->get('Server'));
		$host = $context->getRequest()->getHeader('Host') ?: (($server['host'] ?? '') .
			(isset($server['port']) ? ':' . $server['port'] : ''));
		// One shared-lock pass: validate the decoded candidate without reading it twice.
		$lock = $this->lock($dir, 'page.lock', LOCK_SH);
		if (!$lock) { throw new \RuntimeException('Cannot lock fragment cache'); }
		try {
			$generation = @file_get_contents($dir . '/generation');
			if (!$generation) { return null; }
			foreach (glob($dir . '/*.cache') ?: [] as $path) {
				if (str_ends_with($path, '.replacement.reviewed.cache')) { continue; }
				$entry = $this->decode($path);
				if (!$this->validEntry($entry, $generation, $identity)) { continue; }
				$variant = $entry['variant'] ?? null;
				$v = is_string($variant) ? json_decode($variant, true) : null;
				if (!is_array($v) || count($v) !== 8 ||
					$v[1] !== $context->getRequest()->getProtocol() ||
					$v[2] !== $context->getConfig()->get('Server') ||
					$v[3] !== $context->getLanguage()->getCode() ||
					strtolower((string)$v[4]) !== strtolower($host) ||
					(string)$v[7] !== (string)$context->getRequest()->getHeader('X-Subdomain')) {
					continue;
				}
				$entry['expires'] = $this->expiresAt($entry['created']);
				return $entry;
			}
			return null;
		} finally { fclose($lock); }
	}

	private function decode(string $path): ?array {
		clearstatcache(true, $path);
		if (!is_file($path) || filesize($path) > $this->maxBytes * 2) { return null; }
		$compressed = @file_get_contents($path);
		$data = $compressed === false ? false : @gzdecode($compressed, $this->maxBytes * 2);
		$entry = $data === false ? null : json_decode($data, true);
		return is_array($entry) ? $entry : null;
	}

	/** Only one request per page may fill a cache. Other requests render normally. */
	public function startFill(string $page) {
		return $this->lock($this->pageDirectory($page), 'fill.lock', LOCK_EX | LOCK_NB);
	}

	public function publish(string $page, string $variant, array $identity, string $generation,
		string $body, array $headers, int $expires = PHP_INT_MAX, bool $initialize = false,
		?array $reviewedProof = null, ?callable $sealRetention = null, bool $independentDeadline = false): bool {
		if (($identity['format'] ?? null) === self::INTERLANGUAGE_FORMAT) { return false; }
		return $this->publishEntry($page, $variant, $identity, $generation, $body, $headers,
			$expires, $initialize, $reviewedProof, $sealRetention, $independentDeadline, false);
	}

	/**
	 * New candidate only; the trusted caller supplies original proven bytes
	 * and a V3 sealing callback. No strict-only fallback on seal refusal.
	 * This API is not wired to any producer or anonymous serving path.
	 */
	public function publishInterlanguageCandidate(string $page, string $variant, array $identity, string $generation,
		string $body, array $headers, int $expires, bool $initialize,
		array $proof, callable $sealRetention, bool $durable = false): bool {
		if (($identity['format'] ?? null) !== self::INTERLANGUAGE_FORMAT || $variant === '') { return false; }
		return $this->publishEntry($page, $variant, $identity, $generation, $body, $headers,
			$expires, $initialize, $proof, $sealRetention, $durable, true);
	}

	/**
	 * A bounded second ordinary reviewed slot. Neither admission nor
	 * authentication is performed here. The caller must independently
	 * validate the fresh ParserOutput and the original's retention policy.
	 * The original file is never rewritten by this API.
	 */
	public function publishReplacementCandidate(string $page, string $variant, array $identity, string $generation,
		string $body, array $headers, int $expires, array $proof, ?callable $sealRetention = null,
		bool $independentDeadline = false): bool {
		if (($identity['format'] ?? null) !== 'WikidebatesReviewedGraphHTML-1' || $variant === '') { return false; }
		return $this->publishEntry($page, $variant, $identity, $generation, $body, $headers,
			$expires, false, $proof, $sealRetention, $independentDeadline, false, true);
	}

	private function publishEntry(string $page, string $variant, array $identity, string $generation,
		string $body, array $headers, int $expires, bool $initialize,
		?array $reviewedProof, ?callable $sealRetention, bool $independentDeadline, bool $interlanguage,
		bool $replacement = false): bool {
		$reviewed = $interlanguage || ($identity['format'] ?? null) === 'WikidebatesReviewedGraphHTML-1';
		if ($reviewed !== ($reviewedProof !== null) ||
			($reviewed && !($interlanguage ? self::interlanguageProofMatches($reviewedProof, $body) :
				self::proofMatches($reviewedProof, $body)))) { return false; }
		if (strlen($body) > $this->maxBytes) { return false; }
		$dir = $this->pageDirectory($page);
		$created = time();
		// Freshness is mandatory at publication, even for independently
		// revocable files whose lifetime is set by the configured file TTL.
		$sourceExpires = $expires;
		if ($sourceExpires <= $created) { return false; }
		$fileExpires = $this->expiresAt($created);
		$strictExpires = $reviewed ? min($sourceExpires, $fileExpires) : $fileExpires;
		$separate = $reviewed && $independentDeadline && $sealRetention !== null && $fileExpires > $sourceExpires;
		$entry = ['generation' => $generation, 'identity' => $identity, 'created' => $created,
			'expires' => $separate ? $fileExpires : $strictExpires, 'variant' => $variant, 'body' => $body, 'headers' => $headers];
		if ($separate) { $entry['publication_source_expires'] = $sourceExpires; }
		$retainedGeneration = $this->retainedGeneration($dir, $generation);
		if ($reviewed) { $entry['reviewed_proof'] = $reviewedProof; }
		if ($interlanguage && $independentDeadline) {
			// Always authenticate this explicit approval, even in the first
			// write generation or when the file TTL is shorter than source.
			$entry['retained_generation'] = $retainedGeneration;
		} elseif (!$interlanguage && $reviewed && $sealRetention !== null && $retainedGeneration !== $generation) {
			// Bind the independent retention generation in the original MAC.
			$entry['retained_generation'] = $retainedGeneration;
		}
		if ($sealRetention !== null) {
			if (!$reviewed) { return false; }
			// Sign the actual original deadline and original source expiry.
			// If V3 publication is refused, retain only the strict lifetime.
			// Never sign a second envelope or extend an unsealed entry.
			$seal = $sealRetention($entry);
			if ($interlanguage && (!self::supportedSeal($seal) || $seal['version'] !== self::SOURCE_SEAL_VERSION)) {
				return false;
			}
			if ($seal !== null) {
				if (!self::supportedSeal($seal)) { return false; }
				$entry['retention'] = $seal;
			} elseif ($separate) {
				unset($entry['publication_source_expires']);
				$entry['expires'] = $strictExpires;
			}
		}
		if ($interlanguage
			? !$this->validInterlanguageEntry($entry, $generation, $identity, $variant,
				$independentDeadline ? $retainedGeneration : null)
			: !self::validSourceDeadline($entry)) { return false; }
		$expires = $entry['expires'];
		$json = json_encode($entry, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
		if ($json === false || strlen($json) > $this->maxBytes * 2) { return false; }
		// Prepare and compress outside the exclusive page lock.
		$payload = gzencode($json, 3);
		if ($payload === false) { return false; }
		$temp = @tempnam($dir, '.write-');
		if (!$temp || dirname($temp) !== $dir) { return false; }
		try {
			if (@file_put_contents($temp, $payload) !== strlen($payload) || !@chmod($temp, 0600)) {
				return false;
			}
			// mtime is the expiry of new cache files. Older files are migrated by prune().
			// This is only a cleaning hint: read() always validates the stored expiry.
			if (($reviewed || $this->ttl > 0) && $expires !== PHP_INT_MAX) { @touch($temp, $expires); }
			$lock = $this->lock($dir, 'page.lock', LOCK_EX);
			if (!$lock) { return false; }
			try {
				// A cold first render has no generation file. Create it only after
				// the HTML and response headers pass all cacheability checks.
				// Exclusive creation rejects an intervening purge or other writer.
				$generationPath = $dir . '/generation';
				if ($initialize) {
					if (!preg_match('/\\A[a-f0-9]{32}\\z/D', $generation)) {
						return false;
					}
					$handle = @fopen($generationPath, 'x');
					if (!$handle) { return false; }
					try {
						$written = @fwrite($handle, $generation);
					} finally { fclose($handle); }
					if ($written !== strlen($generation)) {
						@unlink($generationPath);
						return false;
					}
					@chmod($generationPath, 0600);
				}
				// A concurrent purge must prevent an older rendering from being published.
				if (@file_get_contents($generationPath) !== $generation ||
					$this->retainedGeneration($dir, $generation) !== $retainedGeneration || $expires <= time() ||
					($reviewed && $sourceExpires <= time())) {
					return false;
				}
				if ($replacement) {
					// Under the same exclusive generation lock, require a
					// structurally live original and never overwrite a second
					// structurally live sealed file. Core still authenticates
					// each candidate separately; this conservative check only
					// protects physical storage.
					$original = $this->decode(self::variantPath($dir, $variant, $identity));
					$second = $this->decode(self::variantPath($dir, $variant, $identity, true));
					if ($this->validatedSealedCandidate($original, $generation, $variant, $retainedGeneration) === null ||
						$this->validatedSealedCandidate($second, $generation, $variant, $retainedGeneration) !== null) {
						return false;
					}
				}
				return @rename($temp, self::variantPath($dir, $variant, $identity, $replacement));
			} finally { fclose($lock); }
		} finally {
			if (is_file($temp)) { @unlink($temp); }
		}
	}

	/**
	 * A retained-generation record is scoped to the exact current write
	 * generation. A hard invalidation (including an older binary) cannot
	 * accidentally reactivate an obsolete retention generation.
	 */
	private function retainedGeneration(string $dir, string $generation): string {
		$record = @file_get_contents($dir . '/retained-generation');
		if (is_string($record) && preg_match('/\A([a-f0-9]{32}):([a-f0-9]{32})\z/D', $record, $parts) &&
			$parts[1] === $generation) {
			return $parts[2];
		}
		return $generation;
	}

	/**
	 * Fence every in-flight publication, without modifying a payload.
	 * The store cannot decide when this is safe: only a reviewed caller
	 * with complete source visibility and explicit hard event handlers may
	 * choose this operation instead of invalidate().
	 */
	public function invalidateIndirect(string $page, ?string $expectedGeneration = null): void {
		$dir = $this->pageDirectory($page, $expectedGeneration === null);
		if ($expectedGeneration !== null && !is_file($dir . '/generation')) { return; }
		$lock = $this->lock($dir, 'page.lock', LOCK_EX);
		if (!$lock) { throw new \RuntimeException('Cannot lock indirect invalidation'); }
		try {
			$current = @file_get_contents($dir . '/generation');
			// A late publisher must not fence a newer generation.
			if ($expectedGeneration !== null && $current !== $expectedGeneration) { return; }
			$next = bin2hex(random_bytes(16));
			$retained = is_string($current) && preg_match('/\A[a-f0-9]{32}\z/D', $current)
				? $this->retainedGeneration($dir, $current) : $next;
			$record = $next . ':' . $retained;
			// Write the association first. Any interrupted/mismatched record
			// fails closed, rather than admitting an obsolete generation.
			if (@file_put_contents($dir . '/retained-generation', $record) !== strlen($record) ||
				@file_put_contents($dir . '/generation', $next) !== strlen($next)) {
				throw new \RuntimeException('Cannot fence indirect invalidation');
			}
		} finally { fclose($lock); }
	}

	public function invalidate(string $page): void {
		$dir = $this->pageDirectory($page);
		$lock = $this->lock($dir, 'page.lock', LOCK_EX);
		if (!$lock) { throw new \RuntimeException('Cannot lock page invalidation'); }
		try {
			// Keep lock files: unlinking an active lock would create two lock domains.
			$next = bin2hex(random_bytes(16));
			if (@file_put_contents($dir . '/generation', $next) !== strlen($next)) {
				throw new \RuntimeException('Cannot advance cache generation');
			}
			foreach (glob($dir . '/*.cache') as $path) { @unlink($path); }
		} finally { fclose($lock); }
	}


	/**
	 * Stream page-cache directories instead of materializing every generation
	 * path into a potentially enormous glob() array.
	 * @return \Generator<int,string>
	 */
	private function cachedPageDirectories(): \Generator {
		if (!is_dir($this->root)) { return; }
		foreach (new \FilesystemIterator($this->root, \FilesystemIterator::SKIP_DOTS) as $prefix) {
			if (!$prefix->isDir() || $prefix->isLink()) { continue; }
			foreach (new \FilesystemIterator($prefix->getPathname(), \FilesystemIterator::SKIP_DOTS) as $page) {
				if ($page->isDir() && !$page->isLink() &&
					is_file($page->getPathname() . '/generation')) {
					yield $page->getPathname();
				}
			}
		}
	}

	public function prune(bool $reviewedWhenUnlimited = false): int {
		// Keep the legacy TTL=0 no-op unless the reviewed domain is requested.
		if ($this->ttl === 0 && !$reviewedWhenUnlimited) { return 0; }
		$count = 0;
		$now = time();
		foreach ($this->cachedPageDirectories() as $dir) {
			$lock = $this->lock($dir, 'page.lock', LOCK_EX | LOCK_NB);
			if (!$lock) { continue; }
			try {
				// Iterating over files is bounded-memory even for high variant counts.
				foreach (new \FilesystemIterator($dir, \FilesystemIterator::SKIP_DOTS) as $file) {
					if (!$file->isFile() || $file->isLink() || $file->getExtension() !== 'cache') { continue; }
					$path = $file->getPathname();
					$reviewed = str_ends_with($path, '.reviewed.cache');
					if ($this->ttl === 0 && !$reviewed) { continue; }
					clearstatcache(true, $path);
					$modified = @filemtime($path);
					// New files carry the expiry in mtime, so most live files
					// need no decompression. Reject implausibly future timestamps.
					if (!$reviewed && $modified !== false && $modified > $now && $modified <= $this->expiresAt($now)) {
						continue;
					}
					// Legacy files and expired candidates still receive full validation.
					$entry = $this->decode($path);
					$expires = is_int($entry['expires'] ?? null) && is_int($entry['created'] ?? null)
						? $this->expiresAt($entry['created']) : 0;
					if (str_ends_with($path, '.interlanguage.reviewed.cache')) {
						// Preserve the original deadline of this distinct sealed
						// candidate; structural cleanup is not authentication.
						$expires = is_array($entry['identity'] ?? null) &&
							is_string($entry['generation'] ?? null) && is_string($entry['variant'] ?? null) &&
							$this->validInterlanguageEntry($entry, $entry['generation'], $entry['identity'], $entry['variant'],
								is_string($entry['retained_generation'] ?? null) ? $entry['retained_generation'] : null)
							? $entry['expires'] : 0;
					} elseif ($reviewed) {
						// Never trust mtime alone for a proof-bearing payload.
						// A later TTL setting cannot shorten a sealed publication.
						if (self::hasPublicationDeadline($entry) && $expires !== 0) {
							$expires = $entry['expires'];
						}
						$expires = is_int($entry['expires'] ?? null) &&
							($entry['identity']['format'] ?? null) === 'WikidebatesReviewedGraphHTML-1' &&
							is_array($entry['reviewed_proof'] ?? null) &&
							self::proofMatches($entry['reviewed_proof'], $entry['body'] ?? null) && self::validSourceDeadline($entry)
							? min($expires, $entry['expires']) : 0;
					} elseif (is_array($entry['reviewed_proof'] ?? null)) {
						// An earlier draft used the legacy filename for reviewed payloads.
						$expires = min($expires, (int)($entry['expires'] ?? 0));
					}
					if ($expires <= $now) {
						$count += (int)@unlink($path);
					} elseif (!$reviewed && !is_array($entry['reviewed_proof'] ?? null) && $modified !== $expires) {
						// Only historical legacy entries need the old mtime migration.
						@touch($path, $expires);
					}
				}
			} finally { fclose($lock); }
		}
		return $count;
	}

	/**
	 * Read-only maintenance diagnostics. This scans metadata only, not compressed HTML.
	 * Never invoke it on a visitor request.
	 * @return array<string,mixed>
	 */
	public function statistics(): array {
		$stats = ['pages' => 0, 'files' => 0, 'bytes' => 0,
			'maxVariantsPerPage' => 0, 'pagesWithMultipleVariants' => 0,
			'variantDistribution' => ['zero' => 0, 'one' => 0, 'twoToFive' => 0, 'sixToTen' => 0, 'overTen' => 0]];
		if (!is_dir($this->root)) { return $stats; }
		$prefixes = new \FilesystemIterator($this->root, \FilesystemIterator::SKIP_DOTS);
		foreach ($prefixes as $prefix) {
			if (!$prefix->isDir() || $prefix->isLink()) { continue; }
			foreach (new \FilesystemIterator($prefix->getPathname(), \FilesystemIterator::SKIP_DOTS) as $page) {
				if (!$page->isDir() || $page->isLink()) { continue; }
				$stats['pages']++;
				$variants = 0;
				foreach (new \FilesystemIterator($page->getPathname(), \FilesystemIterator::SKIP_DOTS) as $file) {
					if (!$file->isFile() || $file->isLink() || $file->getExtension() !== 'cache') { continue; }
					$variants++;
					$stats['files']++;
					$stats['bytes'] += $file->getSize();
				}
				$stats['maxVariantsPerPage'] = max($stats['maxVariantsPerPage'], $variants);
				if ($variants > 1) { $stats['pagesWithMultipleVariants']++; }
				$group = $variants === 0 ? 'zero' : ($variants === 1 ? 'one' :
					($variants <= 5 ? 'twoToFive' : ($variants <= 10 ? 'sixToTen' : 'overTen')));
				$stats['variantDistribution'][$group]++;
			}
		}
		return $stats;
	}

	/**
	 * Offline diagnostic only: hash HTML after masking exactly one occurrence
	 * each of MediaWiki's request ID and backend timing in inline scripts.
	 * Never use these hashes to select or serve a cache variant.
	 * @return array{normalized:string,withoutScripts:string,regions:?array}|null
	 */
	private function hashWithoutVolatileMetadata(string $html): ?array {
		$requestIds = 0;
		$timings = 0;
		$normalized = preg_replace_callback(
			'~<script\b[^>]*>.*?</script\s*>~is',
			static function (array $match) use (&$requestIds, &$timings): string {
				$script = preg_replace_callback(
					'~("wgRequestId"\s*:\s*")[^"]*(")~',
					static function (array $value) use (&$requestIds): string {
						$requestIds++;
						return $value[1] . '__REQUEST_ID__' . $value[2];
					},
					$match[0]
				);
				if ($script === null) { return $match[0]; }
				$script = preg_replace_callback(
					'~("wgBackendResponseTime"\s*:\s*)[0-9]+(?:\.[0-9]+)?(?=\s*[,}])~',
					static function (array $value) use (&$timings): string {
						$timings++;
						return $value[1] . '0';
					},
					$script
				);
				return $script ?? $match[0];
			},
			$html
		);
		if ($normalized === null || $requestIds !== 1 || $timings !== 1) {
			return null;
		}
		// Removing scripts is a diagnostic partition, not an HTML rewrite
		// used by the live cache. It includes inline and external scripts.
		$withoutScripts = preg_replace('~<script\\b[^>]*>.*?</script\\s*>~is', '', $normalized);
		return $withoutScripts === null ? null : [
			'normalized' => hash('sha256', $normalized),
			'withoutScripts' => hash('sha256', $withoutScripts),
			'regions' => $this->hashHtmlRegions($withoutScripts),
		];
	}

	/**
	 * Partition a scriptless HTML document into head, body, and the remaining
	 * document shell, without exposing the sections themselves.
	 * The body-text approximation removes tags and inline CSS; it is not an
	 * accessibility/rendered-text check and never affects the serving cache.
	 *
	 * @return array{head:string,body:string,shell:string,bodyText:string}|null
	 */
	private function hashHtmlRegions(string $html): ?array {
		if (preg_match_all('~<head\b[^>]*>.*?</head\s*>~is',
				$html, $heads, PREG_OFFSET_CAPTURE) !== 1 ||
			preg_match_all('~<body\b[^>]*>.*?</body\s*>~is',
				$html, $bodies, PREG_OFFSET_CAPTURE) !== 1) {
			return null;
		}
		[$head, $headStart] = $heads[0][0];
		[$body, $bodyStart] = $bodies[0][0];
		$headEnd = $headStart + strlen($head);
		$bodyEnd = $bodyStart + strlen($body);
		if ($headEnd > $bodyStart) { return null; }

		$shell = substr($html, 0, $headStart) .
			substr($html, $headEnd, $bodyStart - $headEnd) .
			substr($html, $bodyEnd);
		$bodyWithoutStyles = preg_replace(
			'~<style\b[^>]*>.*?</style\s*>~is', '', $body
		);
		if ($bodyWithoutStyles === null) { return null; }
		return [
			'head' => hash('sha256', $head),
			'body' => hash('sha256', $body),
			'shell' => hash('sha256', $shell),
			'bodyText' => hash('sha256', strip_tags($bodyWithoutStyles)),
		];
	}

	/**
	 * Sample actual stored HTML/header equivalence without exposing page content.
	 * This is an offline diagnostic, never part of a visitor request.
	 * It does not prove equivalence of future responses or different browsers.
	 * @return array<string,int>
	 */
	public function analyzeVariants(int $limitPages = 100, int $maxVariantsPerPage = 20): array {
		if ($limitPages < 1 || $limitPages > 50000 ||
			$maxVariantsPerPage < 2 || $maxVariantsPerPage > 250) {
			throw new \InvalidArgumentException('Invalid variant-audit sampling limits');
		}
		$stats = [
			'scannedPages' => 0, 'pagesWithMultipleFiles' => 0,
			'analyzedPages' => 0, 'validEntries' => 0,
			'identicalExtraEntries' => 0, 'divergentPages' => 0,
			'ignoredEntries' => 0, 'truncatedPages' => 0, 'racedPages' => 0,
			// Compare HTML and replayed headers only among entries with identical
			// identity (revision, touched timestamp, epochs, and format).
			'comparablePages' => 0, 'pagesWithIdentityDifferences' => 0,
			'pagesWithHtmlDifferences' => 0, 'pagesWithHeaderDifferences' => 0,
			'sameIdentityHtmlDuplicates' => 0, 'sameIdentityHeaderDuplicates' => 0,
			// Mask only the two confirmed per-request JavaScript config values,
			// and only for offline comparison of the existing stored HTML.
			'volatileMetadataEntries' => 0, 'volatileComparablePages' => 0,
			'pagesWithOnlyVolatileHtmlDifferences' => 0,
			'pagesWithResidualHtmlDifferences' => 0,
			'sameIdentityHtmlDuplicatesIgnoringVolatile' => 0,
			// Further distinguish differences inside script elements from
			// differences elsewhere in the HTML document (diagnostic only).
			'pagesWithResidualScriptOnlyDifferences' => 0,
			'pagesWithResidualOutsideScripts' => 0,
			'sameIdentityHtmlDuplicatesIgnoringScripts' => 0,
			// Subdivide residual HTML changes by document region, and compare
			// a conservative tag-stripped approximation of the body text.
			'regionEntries' => 0, 'regionComparablePages' => 0,
			'pagesWithResidualHeadDifferences' => 0,
			'pagesWithResidualBodyDifferences' => 0,
			'pagesWithResidualShellDifferences' => 0,
			'pagesWithResidualBodyTextDifferences' => 0,
			'pagesWithResidualBodyMarkupOnlyDifferences' => 0,
		];
		if (!is_dir($this->root)) { return $stats; }
		foreach (new \FilesystemIterator($this->root, \FilesystemIterator::SKIP_DOTS) as $prefix) {
			if (!$prefix->isDir() || $prefix->isLink()) { continue; }
			foreach (new \FilesystemIterator($prefix->getPathname(), \FilesystemIterator::SKIP_DOTS) as $page) {
				if (!$page->isDir() || $page->isLink()) { continue; }
				if ($stats['scannedPages'] >= $limitPages) { return $stats; }
				$stats['scannedPages']++;
				$dir = $page->getPathname();
				$paths = glob($dir . '/*.cache') ?: [];
				if (count($paths) < 2) { continue; }
				$stats['pagesWithMultipleFiles']++;
				if (count($paths) > $maxVariantsPerPage) { $stats['truncatedPages']++; }
				$generation = @file_get_contents($dir . '/generation');
				if (!is_string($generation) || $generation === '') {
					$stats['racedPages']++;
					continue;
				}
				$hashes = [];
				$byIdentity = [];
				$valid = 0;
				$ignored = 0;
				$normalizedEntries = 0;
				$regionEntries = 0;
				foreach (array_slice($paths, 0, $maxVariantsPerPage) as $path) {
					$entry = is_link($path) ? null : $this->decode($path);
					$identity = $entry['identity'] ?? null;
					if (!is_array($identity) || !$this->validEntry($entry, $generation, $identity)) {
						$ignored++;
						continue;
					}
					$identityJson = json_encode($identity,
						JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
					$headersJson = json_encode($entry['headers'],
						JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
					if ($identityJson === false || $headersJson === false) {
						$ignored++;
						continue;
					}
					$bodyHash = hash('sha256', $entry['body']);
					$headerHash = hash('sha256', $headersJson);
					$identityHash = hash('sha256', $identityJson);
					// No HTML, headers, or per-visitor fields leave the process.
					// This normalization is diagnostic only; stored and served HTML
					// remains byte-for-byte unchanged.
					$normalizedHashes = $this->hashWithoutVolatileMetadata($entry['body']);
					if ($normalizedHashes !== null) { $normalizedEntries++; }
					if (($normalizedHashes['regions'] ?? null) !== null) { $regionEntries++; }
					$byIdentity[$identityHash][] = [$bodyHash, $headerHash,
						$normalizedHashes['normalized'] ?? null,
						$normalizedHashes['withoutScripts'] ?? null,
						$normalizedHashes['regions'] ?? null];
					$fingerprint = hash('sha256', $identityHash . $headerHash . $bodyHash);
					$hashes[$fingerprint] = true;
					$valid++;
				}
				// Ignore samples interrupted by an invalidation; never block writers.
				if (@file_get_contents($dir . '/generation') !== $generation) {
					$stats['racedPages']++;
					continue;
				}
				$stats['analyzedPages']++;
				$stats['validEntries'] += $valid;
				$stats['ignoredEntries'] += $ignored;
				$stats['volatileMetadataEntries'] += $normalizedEntries;
				$stats['regionEntries'] += $regionEntries;
				$stats['identicalExtraEntries'] += $valid - count($hashes);
				if (count($hashes) > 1) { $stats['divergentPages']++; }
				if (count($byIdentity) > 1) { $stats['pagesWithIdentityDifferences']++; }
				$comparable = false;
				$htmlDifferent = false;
				$headersDifferent = false;
				$volatileComparable = false;
				$volatileOnly = false;
				$residualHtml = false;
				$scriptOnly = false;
				$outsideScripts = false;
				$regionComparable = false;
				$headDifferent = false;
				$bodyDifferent = false;
				$shellDifferent = false;
				$bodyTextDifferent = false;
				$bodyMarkupOnly = false;
				foreach ($byIdentity as $group) {
					if (count($group) < 2) { continue; }
					$comparable = true;
					$bodyHashes = [];
					$headerHashes = [];
					$normalizedHashes = [];
					$scriptlessHashes = [];
					$regionHashes = ['head' => [], 'body' => [], 'shell' => [], 'bodyText' => []];
					$normalizedCount = 0;
					$regionCount = 0;
					foreach ($group as [$bodyHash, $headerHash, $normalizedHash, $scriptlessHash, $regions]) {
						$bodyHashes[$bodyHash] = true;
						$headerHashes[$headerHash] = true;
						if ($normalizedHash !== null && $scriptlessHash !== null) {
							$normalizedHashes[$normalizedHash] = true;
							$scriptlessHashes[$scriptlessHash] = true;
							$normalizedCount++;
						}
						if ($regions !== null) {
							foreach ($regionHashes as $part => &$values) {
								$values[$regions[$part]] = true;
							}
							unset($values);
							$regionCount++;
						}
					}
					// Require every member of this identity group to contain
					// exactly one of each expected metadata field.
					if ($normalizedCount === count($group)) {
						$volatileComparable = true;
						$stats['sameIdentityHtmlDuplicatesIgnoringVolatile'] +=
							count($group) - count($normalizedHashes);
						$stats['sameIdentityHtmlDuplicatesIgnoringScripts'] +=
							count($group) - count($scriptlessHashes);
						if (count($bodyHashes) > 1 && count($normalizedHashes) === 1) {
							$volatileOnly = true;
						}
						if (count($normalizedHashes) > 1) {
							$residualHtml = true;
							if (count($scriptlessHashes) === 1) {
								$scriptOnly = true;
							} else {
								$outsideScripts = true;
							}
						}
					}
					// Region statistics are compared only if every variant in
					// this revision group was recognized as a full document.
					if ($regionCount === count($group)) {
						$regionComparable = true;
						if (count($regionHashes['head']) > 1) { $headDifferent = true; }
						if (count($regionHashes['body']) > 1) {
							$bodyDifferent = true;
							if (count($regionHashes['bodyText']) > 1) {
								$bodyTextDifferent = true;
							} else {
								$bodyMarkupOnly = true;
							}
						}
						if (count($regionHashes['shell']) > 1) { $shellDifferent = true; }
					}
					$stats['sameIdentityHtmlDuplicates'] += count($group) - count($bodyHashes);
					$stats['sameIdentityHeaderDuplicates'] += count($group) - count($headerHashes);
					if (count($bodyHashes) > 1) { $htmlDifferent = true; }
					if (count($headerHashes) > 1) { $headersDifferent = true; }
				}
				if ($comparable) { $stats['comparablePages']++; }
				if ($htmlDifferent) { $stats['pagesWithHtmlDifferences']++; }
				if ($headersDifferent) { $stats['pagesWithHeaderDifferences']++; }
				if ($volatileComparable) { $stats['volatileComparablePages']++; }
				if ($volatileOnly && !$residualHtml) {
					$stats['pagesWithOnlyVolatileHtmlDifferences']++;
				}
				if ($residualHtml) { $stats['pagesWithResidualHtmlDifferences']++; }
				if ($scriptOnly && !$outsideScripts) {
					$stats['pagesWithResidualScriptOnlyDifferences']++;
				}
				if ($outsideScripts) { $stats['pagesWithResidualOutsideScripts']++; }
				if ($regionComparable) { $stats['regionComparablePages']++; }
				if ($headDifferent) { $stats['pagesWithResidualHeadDifferences']++; }
				if ($bodyDifferent) { $stats['pagesWithResidualBodyDifferences']++; }
				if ($shellDifferent) { $stats['pagesWithResidualShellDifferences']++; }
				if ($bodyTextDifferent) { $stats['pagesWithResidualBodyTextDifferences']++; }
				if ($bodyMarkupOnly && !$bodyTextDifferent) {
					$stats['pagesWithResidualBodyMarkupOnlyDifferences']++;
				}
			}
		}
		return $stats;
	}
}
