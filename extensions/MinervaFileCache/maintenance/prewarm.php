<?php

require_once (getenv('MW_INSTALL_PATH') ?: dirname(__DIR__, 3)) . '/maintenance/Maintenance.php';

use MediaWiki\Extension\MinervaFileCache\Hooks;
use MediaWiki\Extension\MinervaFileCache\PairConfigurationGuard;
use MediaWiki\Extension\MinervaFileCache\Prewarm;
use MediaWiki\Extension\MinervaFileCache\TargetedHttpPacing;
use MediaWiki\Title\Title;
use MediaWiki\WikiMap\WikiMap;

/** Sequentially request eligible wiki pages as a cookie-free mobile visitor. */
class PrewarmMinervaFileCache extends Maintenance {
	private const BATCH_SIZE = 100;

	public function __construct() {
		parent::__construct();
		$this->addDescription('Prewarm MinervaFileCache for all non-redirect pages through anonymous mobile HTTP GETs.');
		$this->requireExtension('MinervaFileCache');
		$this->addOption('limit', 'Maximum pages to visit (0 = all; default 0).', false, true);
		$this->addOption('page-id', 'Prepare exactly one page_id; incompatible with filters and resume.', false, true);
		$this->addOption('delay-ms', 'Pause between requests in milliseconds (default 6000, minimum 250).', false, true);
		$this->addOption('timeout', 'HTTP request timeout in seconds (default 30).', false, true);
		$this->addOption('retries', 'Extra retries for transient failures (0-3, default 0); obey Retry-After.', false, true);
		$this->addOption('device', 'Mobile User-Agent variant: android (default) or iphone.', false, true);
		$this->addOption('device-pair', 'Experimental targeted Android then iPhone preparation in one CLI process.');
		$this->addOption('namespace', 'Only warm pages in this numeric namespace ID.', false, true);
		$this->addOption('category', 'Warm only pages directly in this category (name or Category:Title).', false, true);
		$this->addOption('recursive', 'Include members of all subcategories (requires --category).');
		$this->addOption('after-id', 'Resume manually after this page_id (default 0).', false, true);
		$this->addOption('resume', 'Keep a private checkpoint for automatic resumption.');
		$this->addOption('reset', 'Discard a previous checkpoint (only with --resume).');
		$this->addOption('dry-run', 'List URLs without making HTTP requests.');
		$this->addOption('skip-valid', 'For --page-id, reuse the exact valid local mobile variant without HTTP.');
		$this->addOption('pace-before-http', 'For targeted --skip-valid, apply --delay-ms only before a real HTTP request.');
	}

	public function execute() {
		return $this->hasOption('device-pair') ? $this->executePair() : $this->executeDevice();
	}

	/**
	 * Experimental, CLI only. Keep the two original targeted executions,
	 * including their independent admission and HTTP response checks.
	 * No cached result from the first device can acknowledge the second.
	 */
	private function executePair(): bool {
		if (PHP_SAPI !== 'cli' || !$this->hasOption('page-id') || !$this->hasOption('skip-valid') ||
			$this->hasOption('device') || $this->hasOption('pace-before-http') ||
			$this->hasOption('limit') || $this->hasOption('namespace') || $this->hasOption('category') ||
			$this->hasOption('recursive') || $this->hasOption('after-id') ||
			$this->hasOption('resume') || $this->hasOption('reset') || $this->hasOption('dry-run')) {
			$this->fatalError('Device pair requires a single live targeted skip-valid request.');
			return false;
		}
		try {
			$id = Prewarm::number($this->getOption('page-id'), '--page-id', 1, PHP_INT_MAX);
			Prewarm::number($this->getOption('retries', 0), '--retries', 0, 0);
			$services = $this->getServiceContainer();
			// Refuse unreviewed request-wide dynamic permission caching.
			// Other permission hooks are still invoked by each native check.
			// This is an experimental gate, not a proof of all installed hooks.
			if (!class_exists(\MediaWiki\Extension\Wikidebates\Reading\GraphPreparationWindow::class) ||
				!class_exists(\MediaWiki\Extension\Wikidebates\Reading\CachePreparationResults::class) ||
				!class_exists(\MediaWiki\Extension\Wikidebates\Reading\AnonymousCacheSafety::class) ||
				!\MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview::enabled() ||
				$services->getMainConfig()->get(\MediaWiki\MainConfigNames::BlockDisablesLogin) ||
				$services->getHookContainer()->isRegistered('UserIsEveryoneAllowed')) {
				$this->error('Device pair unsupported by current review or permissions.');
				return false;
			}
			$configuration = PairConfigurationGuard::open($services->getMainConfig());
			if ($configuration === null) {
				$this->error('Device pair requires a current reviewed configuration reader.');
				return false;
			}
			$fresh = static function () use ($services): bool {
				$db = $services->getConnectionProvider()->getPrimaryDatabase();
				$factory = $services->getDBLoadBalancerFactory();
				if ($db->getType() !== 'mysql' ||
					$db->getReferenceRole() !== \Wikimedia\Rdbms\ILoadBalancer::DB_PRIMARY ||
					$db->trxLevel() || $db->getFlag(\Wikimedia\Rdbms\IDatabase::DBO_TRX) ||
					$factory->hasPrimaryChanges()) {
					return false;
				}
				// Do not commit or roll back unexpected transactions.
				$factory->flushReplicaSnapshots(__METHOD__);
				Title::clearCaches();
				$services->getPermissionManager()->invalidateUsersRightsCache();
				return !$db->trxLevel() && !$db->getFlag(\Wikimedia\Rdbms\IDatabase::DBO_TRX);
			};
			if (!$fresh()) {
				$this->error('Device pair requires fresh autocommit primary reads.');
				return false;
			}
			$window = \MediaWiki\Extension\Wikidebates\Reading\GraphPreparationWindow::open();
			$identity = \MediaWiki\Extension\Wikidebates\Reading\AnonymousCacheSafety::fingerprint($id);
			if ($window === null || $identity === null) {
				$this->error('Device pair requires a clean graph and public subject.');
				return false;
			}
			$boundary = static fn(): bool => $configuration() && $fresh() && $window() &&
				\MediaWiki\Extension\Wikidebates\Reading\AnonymousCacheSafety::fingerprint($id) === $identity &&
				$configuration();
			$statuses = [];
			$pace = false;
			foreach (['android', 'iphone'] as $device) {
				if (!$boundary()) {
					$this->error('Device pair boundary changed; retry independently.');
					return false;
				}
				$completed = null;
				if (!$this->executeDevice($device, $pace, $completed) || $completed === null) {
					return false;
				}
				$outcome = \MediaWiki\Extension\Wikidebates\Reading\CachePreparationResults::interpret(
					'minerva', $id, 0, $completed);
				if (!$outcome['ok'] || !$boundary()) {
					$this->error('Device pair outcome or identity rejected; retry independently.');
					return false;
				}
				$statuses[$device] = $outcome['status'];
				$pace = !in_array($outcome['status'],
					['LOCAL_HIT', 'SKIPPED_SMW_ARTICLE', 'SKIPPED_FLOW_BOARD'], true);
			}
			$this->output('WD_MOBILE_PAIR_RESULT=' . json_encode([
				'page_id' => $id, 'devices' => $statuses
			], JSON_THROW_ON_ERROR) . "\n");
			return true;
		} catch (\Throwable $error) {
			$this->error('Device pair failed: ' . get_class($error));
			return false;
		}
	}

	private function executeDevice(?string $deviceOverride = null, ?bool $paceOverride = null,
		?string &$completed = null): bool {
		try {
			$limit = Prewarm::number($this->getOption('limit', 0), '--limit', 0, PHP_INT_MAX);
			$delay = Prewarm::number($this->getOption('delay-ms', 6000), '--delay-ms', 250, 60000);
			$timeout = Prewarm::number($this->getOption('timeout', 30), '--timeout', 1, 120);
			$retries = Prewarm::number($this->getOption('retries', 0), '--retries', 0, 3);
			$afterId = Prewarm::number($this->getOption('after-id', 0), '--after-id', 0, PHP_INT_MAX);
			$pageId = $this->hasOption('page-id') ?
				Prewarm::number($this->getOption('page-id'), '--page-id', 1, PHP_INT_MAX) : null;
			$device = $deviceOverride ?? (string)$this->getOption('device', 'android');
			$userAgent = Prewarm::userAgent($device);
			$namespace = $this->hasOption('namespace') ?
				Prewarm::number($this->getOption('namespace'), '--namespace', 0, PHP_INT_MAX) : null;
		} catch (\InvalidArgumentException $e) {
			$this->fatalError($e->getMessage());
			return false;
		}
		$recursive = $this->hasOption('recursive');
		$category = null;
		if ($this->hasOption('category')) {
			$rawCategory = trim((string)$this->getOption('category'));
			$title = $rawCategory === '' ? null : Title::newFromText($rawCategory, NS_CATEGORY);
			if (!$title || $title->getNamespace() !== NS_CATEGORY) {
				$this->fatalError('Invalid --category: supply a category name or localized Category:Title.');
				return false;
			}
			$category = $title->getDBkey();
		}
		if ($recursive && $category === null) {
			$this->fatalError('--recursive requires --category.');
			return false;
		}
		$resume = $this->hasOption('resume');
		$reset = $this->hasOption('reset');
		$dryRun = $this->hasOption('dry-run');
		$skipValid = $this->hasOption('skip-valid');
		$paceBeforeHttp = $paceOverride ?? $this->hasOption('pace-before-http');
		if ($paceBeforeHttp && ($pageId === null || !$skipValid || $dryRun || $retries !== 0)) {
			$this->fatalError('--pace-before-http requires targeted live --skip-valid with zero retries.');
			return false;
		}
		if ($skipValid && $pageId === null) {
			$this->fatalError('--skip-valid requires --page-id for a PRIMARY revision check.');
			return false;
		}
		if ($pageId !== null && ($resume || $reset || $afterId !== 0 ||
			$namespace !== null || $category !== null || $recursive || $limit > 1)) {
			$this->fatalError('--page-id cannot be combined with pagination, namespace/category filters or resume.');
			return false;
		}
		if (($resume && ($dryRun || $afterId !== 0)) || ($reset && !$resume)) {
			$this->fatalError('--resume cannot be combined with --dry-run or --after-id; --reset needs --resume.');
			return false;
		}

		$config = $this->getServiceContainer()->getMainConfig();
		$reviewed = class_exists(\MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview::class) &&
			\MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview::enabled();
		$domain = null;
		if ($reviewed) {
			// Never use the legacy local shortcut in reviewed mode. A compatible
			// Core can check the exact proof-bearing variant for targeted work.
			if (!$dryRun && (!class_exists(\MediaWiki\Extension\Wikidebates\Reading\GraphHtmlCache::class) ||
				!$config->get('WikidebatesNativeGraphHtmlCacheReuse') ||
				!\MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphRenderCache::enabled())) {
				$this->fatalError('Reviewed graph HTML cache is not enabled.');
				return false;
			}
			$domain = hash('sha256', serialize(['reviewed-graph-html-v1',
				$config->get('WikidebatesNativeGraphReadReview'), $config->get('CacheEpoch'),
				$config->get('MinervaFileCacheEpoch')]));
		}
		$server = (string)$config->get('Server');
		$origin = parse_url($server);
		if (!is_array($origin) || !in_array($origin['scheme'] ?? '', ['https', 'http'], true) ||
			!isset($origin['host']) || isset($origin['user']) || isset($origin['pass']) ||
			isset($origin['path']) || isset($origin['query']) || isset($origin['fragment'])) {
			$this->fatalError('Configure an absolute $wgServer origin (https://wiki.example.org) for this wiki.');
			return false;
		}
		if (!$dryRun) {
			if (!$config->get('MinervaFileCacheEnabled') || !$config->get('UseFileCache') ||
				!$config->get('MinervaFileCacheDebugHeaders')) {
				$this->fatalError('Enable MinervaFileCache, $wgUseFileCache and diagnostic headers before prewarming.');
				return false;
			}
			try {
				Hooks::store();
			} catch (\Throwable $e) {
				$this->fatalError('Minerva cache storage is unavailable: ' . $e->getMessage());
				return false;
			}
		}

		$services = $this->getServiceContainer();
		$http = $services->getHttpRequestFactory();
		if (!$dryRun && !$http->canMakeRequests()) {
			$this->fatalError('This PHP interpreter cannot send HTTP requests.');
			return false;
		}

		$checkpoint = null;
		$checkpointLock = null;
		if ($resume) {
			$checkpoint = Prewarm::checkpointPath(
				(string)$config->get('MinervaFileCacheDirectory'), WikiMap::getCurrentWikiId(),
				$server, (string)$config->get('LanguageCode'), $device, $namespace,
				$category, $recursive, $domain
			);
			$checkpointLock = @fopen($checkpoint . '.lock', 'c');
			if (!$checkpointLock || !@flock($checkpointLock, LOCK_EX | LOCK_NB)) {
				$this->fatalError('Cannot lock the checkpoint; another prewarm may be running.');
				return false;
			}
			@chmod($checkpoint . '.lock', 0600);
			try {
				if ($reset) {
					if (is_file($checkpoint) && !@unlink($checkpoint)) {
						throw new \RuntimeException('Cannot reset prewarm checkpoint');
					}
				} else {
					$afterId = Prewarm::readCheckpoint($checkpoint);
				}
			} catch (\Throwable $e) {
				$this->fatalError($e->getMessage());
				return false;
			}
		}

		$count = 0;
		$stats = [];
		$bypassReasons = [];
		$missingHeaders = 0;
		$lastId = $afterId;
		$finished = false;
		$this->output("Starting Minerva prewarm: wiki=" . WikiMap::getCurrentWikiId() .
			" device=$device after-id=$afterId" .
			($category === null ? '' : ' category=' . $category . ($recursive ? ' [recursive]' : '')) .
			($reviewed ? ' [reviewed graph]' : '') . ($dryRun ? ' [dry-run]' : '') . "\n");
		try {
			// A targeted page ID must resolve against PRIMARY. A stale replica
			// could still associate this ID with the previous title after a move,
			// causing an anonymous GET for the wrong page. Broad prewarm scans
			// continue to use replicas to avoid unnecessary primary load.
			$dbr = $pageId !== null ? $services->getConnectionProvider()->getPrimaryDatabase() :
				$services->getConnectionProvider()->getReplicaDatabase();
			$categories = $category === null ? null : Prewarm::categories($dbr, $category, $recursive);
			if ($categories !== null) {
				$this->output('Selected ' . count($categories) . " categories.\n");
			}
			while (true) {
				// A targeted live preparation must distinguish a real redirect on
				// PRIMARY from a missing page. Bulk scans and previews still exclude
				// redirects. Do not request the redirect or its destination over HTTP.
				$conditions = $pageId !== null && !$dryRun ? [] : ['page_is_redirect' => 0];
				if ($pageId !== null) {
					$conditions['page_id'] = $pageId;
				} else {
					$conditions[] = 'page_id > ' . (int)$lastId;
				}
				if ($namespace !== null) {
					$conditions['page_namespace'] = $namespace;
				}
				$rows = $categories === null ?
					$dbr->select('page', $skipValid ?
							['page_id', 'page_namespace', 'page_title', 'page_content_model', 'page_is_redirect', 'page_latest', 'page_touched'] :
							['page_id', 'page_namespace', 'page_title', 'page_content_model', 'page_is_redirect'],
						$conditions, __METHOD__, ['ORDER BY' => 'page_id ASC', 'LIMIT' => self::BATCH_SIZE]) :
					Prewarm::categoryPageBatch($dbr, $categories, $lastId, $namespace, self::BATCH_SIZE);
				$inBatch = 0;
				foreach ($rows as $row) {
					$inBatch++;
					$id = (int)$row->page_id;
					$title = Title::makeTitle((int)$row->page_namespace, (string)$row->page_title);
					$url = $title->getFullURL();
					$parts = parse_url($url);
					if (!is_array($parts) || ($parts['scheme'] ?? null) !== $origin['scheme'] ||
						strcasecmp((string)($parts['host'] ?? ''), $origin['host']) !== 0 ||
						($parts['port'] ?? null) !== ($origin['port'] ?? null) ||
						isset($parts['user']) || isset($parts['pass'])) {
						$this->fatalError('Refusing to request a page URL outside $wgServer: ' . $url);
						return false;
					}
					$localBypassReason = null;
					if (!$dryRun && $pageId !== null && (int)$row->page_is_redirect === 1) {
						// Reuse the coordinator's existing explicit redirect policy
						// result. This is a local PRIMARY classification, not a
						// synthetic HTTP response or a successful cache publication.
						$state = 'BYPASS';
						$localBypassReason = 'redirect';
					} elseif ($dryRun) {
						$state = 'DRY_RUN';
						$this->output("$id $url\n");
					} elseif (Prewarm::hasFlowBoardContentModel($row->page_content_model ?? null)) {
						// Flow deliberately disables parser caching for dynamic boards.
						// Never publish an anonymous mobile snapshot of a Flow discussion.
						$state = 'SKIPPED_FLOW_BOARD';
					} elseif (Prewarm::hasSmwCustomArticle($title->getNamespace())) {
						// SMW installs its own Article for Property and Concept pages.
						// Its dynamically generated lists cannot use our HTML adapter.
						// A known, explicit skip is safer than accepting NO_HEADER.
						$state = 'SKIPPED_SMW_ARTICLE';
					} else {
						$localHit = false;
						if ($skipValid && $reviewed && is_callable([
							\MediaWiki\Extension\Wikidebates\Reading\GraphHtmlCache::class, 'prewarmLocalHit'
						])) {
							// Reuse the same proof checks as Vector; missing support or an
							// unadmitted local file falls back to the real anonymous GET.
							$localHit = \MediaWiki\Extension\Wikidebates\Reading\GraphHtmlCache::prewarmLocalHit(
								$title, $id, (int)$row->page_latest, (string)$row->page_touched,
								'minerva', $url, $userAgent
							);
						} elseif ($skipValid && !$reviewed) {
							try {
								$identity = [
									'revision' => (int)$row->page_latest,
									'touched' => (string)$row->page_touched,
									'epoch' => (string)$config->get('MinervaFileCacheEpoch'),
									'coreEpoch' => $config->get('CacheEpoch'),
									'format' => 'MinervaFileCache-0.1.0'
								];
								$variant = Prewarm::targetVariant(
									$url, $server, (string)$config->get('LanguageCode'), $userAgent
								);
								$localHit = \MediaWiki\Extension\MinervaFileCache\PublicPageGuard::matches(
									$title, $identity['revision'], $identity['touched']
								) && Hooks::store()->readIfPresent(
									$title->getPrefixedDBkey(), $variant, $identity
								)['entry'] !== null;
							} catch (\Throwable $e) {
								$this->fatalError('Cannot verify local Minerva variant: ' . get_class($e));
								return false;
							}
						}
						if ($localHit) {
							$state = 'LOCAL_HIT';
						} else {
							// A preceding variant may already have published the
							// shared reviewed profile. Only an actual local miss
							// needs pacing; preserve the full delay before GET.
							if ($paceBeforeHttp && !TargetedHttpPacing::waitAndConfirm($dbr, $row, $delay)) {
								$this->fatalError('Target page identity changed before paced HTTP; retry preparation.');
								return false;
							}
							$retryNumber = 0;
							do {
								$header = null;
								$retryAfter = null;
								try {
									$request = $http->create($url, [
										'timeout' => $timeout, 'followRedirects' => false,
										'userAgent' => $userAgent,
									], __METHOD__);
									$request->setHeader('Accept-Language', (string)$config->get('LanguageCode'));
									$result = $request->execute();
									$code = (int)$request->getStatus();
									$header = $request->getResponseHeader($reviewed ?
										'X-Wikidebates-Graph-HTML-Cache' : 'X-Minerva-File-Cache');
									$retryAfter = $request->getResponseHeader('Retry-After');
									$state = $code === 0 ? 'TRANSPORT_ERROR' : Prewarm::responseState($code, $header);
								} catch (\Throwable $e) {
									$state = 'TRANSPORT_ERROR';
									$this->error("Request failed at page_id=$id url=$url: " . $e->getMessage());
								}
								if ($retryNumber >= $retries) { break; }
								$wait = Prewarm::retryDelaySeconds($state, $retryAfter, $retryNumber + 1);
								if ($wait === null) { break; }
								$retryNumber++;
								$this->output("Retrying page_id=$id state=$state attempt=$retryNumber/$retries after {$wait}s\n");
								if ($wait > 0) { sleep($wait); }
							} while (true);
							if ($state === 'NO_HEADER' || $state === 'UNKNOWN_HEADER') {
								$missingHeaders++;
							} else {
								$missingHeaders = 0;
							}
							if ($state === 'TRANSPORT_ERROR' ||
								(str_starts_with($state, 'HTTP_') && !in_array($state, ['HTTP_404', 'HTTP_410'], true)) ||
								($state === 'BYPASS' && str_contains((string)$header, 'reason=storage-error')) ||
								$missingHeaders >= 5) {
								$retryHint = '';
								if ($state === 'HTTP_429' && $retryAfter !== null) {
									$seconds = filter_var(trim($retryAfter), FILTER_VALIDATE_INT,
										['options' => ['min_range' => 0]]);
									if ($seconds !== false) {
										$retryHint = " retry-after={$seconds}s";
									}
								}
								$this->output("Stopping at page_id=$id state=$state$retryHint url=$url; last completed page_id=$lastId\n");
								$this->output("Retry with --resume, or --after-id=$lastId.\n");
								return false;
							}
						}
					}
					$stats[$state] = ($stats[$state] ?? 0) + 1;
					if (!$dryRun && $state === 'BYPASS') {
						$reason = $localBypassReason ?? Prewarm::bypassReason(200, $header);
						$bypassReasons[$reason] = ($bypassReasons[$reason] ?? 0) + 1;
					}
					$count++;
					$lastId = $id;
					if ($checkpoint !== null) {
						Prewarm::saveCheckpoint($checkpoint, $lastId);
					}
					if ($count % 25 === 0) {
						$this->output("Processed $count pages; last page_id=$lastId; " .
							json_encode($stats + ['bypassReasons' => $bypassReasons], JSON_UNESCAPED_SLASHES) . "\n");
					}
					if ($limit > 0 && $count >= $limit) {
						$this->output("Stopped at --limit=$limit; last page_id=$lastId.\n");
						$this->output(json_encode($stats + ['bypassReasons' => $bypassReasons]) . "\n");
						return true;
					}
					// --page-id issues at most one HTTP request. Pacing a lone
					// request after it has finished adds no protection; the
					// coordinating worker throttles between page requests.
					if (!$dryRun && $pageId === null &&
						!in_array($state, ['LOCAL_HIT', 'SKIPPED_SMW_ARTICLE', 'SKIPPED_FLOW_BOARD'], true)) {
						usleep($delay * 1000);
					}
				}
				if ($inBatch < self::BATCH_SIZE) {
					$finished = true;
					break;
				}
			}
			$completed = "Completed $count pages; " . json_encode($stats + ['bypassReasons' => $bypassReasons]) . "\n";
			$this->output($completed);
			return true;
		} finally {
			if ($finished && $checkpoint !== null) {
				@unlink($checkpoint);
			}
			if ($checkpointLock) {
				flock($checkpointLock, LOCK_UN);
				fclose($checkpointLock);
			}
		}
	}
}

$maintClass = PrewarmMinervaFileCache::class;
require_once RUN_MAINTENANCE_IF_MAIN;
