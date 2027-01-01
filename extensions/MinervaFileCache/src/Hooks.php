<?php

namespace MediaWiki\Extension\MinervaFileCache;

use MediaWiki\MediaWikiServices;

class Hooks {
	public static function onArticleFromTitle($title, &$article, $context): void {
		if ($article || !$context->getConfig()->get('MinervaFileCacheEnabled')) {
			return;
		}
		// Leave the normal Article class untouched when the cache cannot be used.
		try {
			self::store($context->getConfig());
		} catch (\Throwable $e) {
			return;
		}
		switch ($title->getNamespace()) {
			case NS_FILE: $article = new CachedImagePage($title); break;
			case NS_CATEGORY: $article = new CachedCategoryPage($title); break;
			default: $article = new CachedArticle($title);
		}
	}

	/** Only the OutputPage selected for a public anonymous mobile file can opt out of the full-page semantic veto. */
	private static ?int $candidateOutputId = null;

	public static function setCandidateOutput($output): void {
		self::$candidateOutputId = spl_object_id($output);
	}

	public static function isCandidateOutput($output): bool {
		return self::$candidateOutputId === spl_object_id($output);
	}

	public static function clearCandidateOutput(): void {
		self::$candidateOutputId = null;
	}

	public static function store($config = null): Store {
		$config ??= MediaWikiServices::getInstance()->getMainConfig();
		$directory = $config->get('MinervaFileCacheDirectory');
		if (!is_string($directory) || $directory === '' || $directory[0] !== '/') {
			throw new \RuntimeException('An absolute private cache directory is required');
		}
		$real = @realpath($directory);
		if ($real === false || !is_dir($real) || !is_writable($real)) {
			throw new \RuntimeException('Cache directory is missing or not writable');
		}
		foreach ([MW_INSTALL_PATH, $_SERVER['DOCUMENT_ROOT'] ?? ''] as $webRoot) {
			$base = $webRoot === '' ? false : realpath($webRoot);
			if ($base && ($real === $base || str_starts_with($real . '/', $base . '/'))) {
				throw new \RuntimeException('Cache storage must be outside the web root');
			}
		}
		return new Store($real, \MediaWiki\WikiMap\WikiMap::getCurrentWikiId(),
			(int)$config->get('MinervaFileCacheTTL'), (int)$config->get('MinervaFileCacheMaxBytes'));
	}

	public static function onTitleSquidURLs($title, &$urls): void {
		// This callback also enumerates URLs for dependent pages. Only the
		// paired, independently reviewed Core policy may classify it as a
		// write fence rather than a hard file invalidation.
		$indirect = false;
		try {
			$policy = \MediaWiki\Extension\Wikidebates\Reading\FileReplayPolicy::class;
			// An older Core companion still hard-invalidates only main-space
			// direct edits. Keep its original scope during a rolling update.
			$indirect = is_callable([$policy, 'indirectForTitle'])
				? $policy::indirectForTitle($title)
				: ($title->getNamespace() === NS_MAIN &&
					is_callable([$policy, 'indirectEnabled']) && $policy::indirectEnabled());
		} catch (\Throwable $e) {
			self::logFailure('indirect-policy', $e);
		}
		self::invalidateTitle($title, $indirect);
	}

	/** Hard by default, including explicit direct-edit and security events. */
	public static function invalidateTitle($title, bool $indirect = false): void {
		// Keep invalidating even while serving is disabled.
		if (MediaWikiServices::getInstance()->getMainConfig()->get('MinervaFileCacheDirectory')) {
			try {
				$store = self::store();
				if ($indirect) {
					$store->invalidateIndirect($title->getPrefixedDBkey());
				} else {
					$store->invalidate($title->getPrefixedDBkey());
				}
			} catch (\Throwable $e) {
				self::logFailure('invalidation', $e);
			}
		}
	}

	/**
	 * MediaWiki invokes this after a RevisionDelete commit. TitleSquidURLs
	 * normally purges too, but explicitly invalidate the mobile generation
	 * even if CDN URL purging was skipped or disabled by configuration.
	 */
	public static function onArticleRevisionVisibilitySet($title, $ids, $changes): void {
		$indirect = false;
		try {
			$policy = \MediaWiki\Extension\Wikidebates\Reading\FileReplayPolicy::class;
			$reading = \MediaWiki\Extension\Wikidebates\Reading\ReadingHooks::class;
			$indirect = is_callable([$reading, 'visibilityMayRetain']) &&
				is_callable([$policy, 'indirectForTitle']) && $policy::indirectForTitle($title) &&
				$reading::visibilityMayRetain($title, $changes);
		} catch (\Throwable $e) {
			self::logFailure('visibility-policy', $e);
		}
		self::invalidateTitle($title, $indirect);
	}

	public static function logFailure(string $operation, \Throwable $e): void {
		\MediaWiki\Logger\LoggerFactory::getInstance('MinervaFileCache')->warning(
			'Minerva file cache {operation} failed ({type}); normal rendering remains available.',
			['operation' => $operation, 'type' => get_class($e)]);
	}
}
