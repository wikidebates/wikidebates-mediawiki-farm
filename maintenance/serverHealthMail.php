<?php

use MediaWiki\Maintenance\Maintenance;

// Dans une ferme MediaWiki, les scripts de maintenance ont besoin d'un wiki
// de configuration. KeyHelp, en mode « Exécuter un script PHP », ne permet
// pas de passer --wiki ; on utilise donc FR par défaut si l'option est absente.
if ( PHP_SAPI === 'cli' ) {
	$cliArgs = $_SERVER['argv'] ?? [];
	$hasWikiOption = false;

	foreach ( $cliArgs as $arg ) {
		if ( $arg === '--wiki' || str_starts_with( $arg, '--wiki=' ) ) {
			$hasWikiOption = true;
			break;
		}
	}

	if ( !$hasWikiOption ) {
		$cliArgs[] = '--wiki';
		$cliArgs[] = 'fr';
		$_SERVER['argv'] = $cliArgs;
		$GLOBALS['argv'] = $cliArgs;
		$GLOBALS['argc'] = count( $cliArgs );
	}
}

require_once __DIR__ . '/Maintenance.php';
require_once __DIR__ . '/ServerIncidentArchive.php';

class ServerHealthMail extends Maintenance {
	private const RECIPIENT = 'alertecrawler@wikidebats.org';
	private const FROM = 'noreply@wikidebats.org';
	private const FROM_NAME = 'Wikidébats';

	private const APACHE_BUSY_PRESSURE_THRESHOLD = 100;
	private const HTTPS_ALERT_THRESHOLD = 200;
	private const PHP_FPM_ACTIVE_ALERT_THRESHOLD = 16;
	private const PHP_FPM_QUEUE_ALERT_THRESHOLD = 1;
	private const PHP_FPM_FALLBACK_TOTAL_ALERT_THRESHOLD = 16;
	private const PHP_FPM_POOL_PROCESS_REGEX = '/php-fpm(?:[0-9.]+)?\\s*:\\s*pool\\s+webmaster\\b/i';

	private const UA_SUSPICIOUS_REQUEST_THRESHOLD = 15;
	private const UA_SUSPICIOUS_IP_THRESHOLD = 10;
	private const UA_DYNAMIC_REQUEST_THRESHOLD = 80;
	private const UA_DYNAMIC_IP_THRESHOLD = 40;

	private const WIKI_SUSPICIOUS_REQUEST_THRESHOLD = 25;
	private const WIKI_SUSPICIOUS_IP_THRESHOLD = 20;
	private const WIKI_DYNAMIC_REQUEST_THRESHOLD = 300;
	private const WIKI_DYNAMIC_IP_THRESHOLD = 200;

	private const API_POST_BURST_REQUEST_THRESHOLD = 20;
	private const API_POST_BURST_IP_THRESHOLD = 15;

	private const ORDINARY_PAGE_REQUEST_THRESHOLD = 80;
	private const ORDINARY_PAGE_IP_THRESHOLD = 70;
	private const ORDINARY_PAGE_IP_RATIO_THRESHOLD = 0.85;
	private const ORDINARY_PAGE_NON_DECLARED_BOT_REQUEST_THRESHOLD = 70;
	private const ORDINARY_PAGE_NON_DECLARED_BOT_IP_THRESHOLD = 65;
	private const ORDINARY_PAGE_NON_DECLARED_BOT_IP_RATIO_THRESHOLD = 0.85;
	private const ORDINARY_PAGE_NON_DECLARED_BOT_PEAK_1_THRESHOLD = 6;
	private const ORDINARY_PAGE_NON_DECLARED_BOT_PEAK_5_THRESHOLD = 10;
	private const ORDINARY_PAGE_NON_DECLARED_BOT_PEAK_10_THRESHOLD = 15;
	private const DECLARED_BOT_ORDINARY_REQUEST_THRESHOLD_WITH_PRESSURE = 80;
	private const DECLARED_BOT_ORDINARY_REQUEST_THRESHOLD_WITHOUT_PRESSURE = 300;
	private const ORDINARY_PAGE_CONCENTRATED_REQUEST_THRESHOLD = 300;
	private const ORDINARY_PAGE_HEAVY_IP_REQUEST_THRESHOLD = 80;
	private const ORDINARY_PAGE_CONCENTRATED_SHARE_THRESHOLD = 0.70;
	private const ORDINARY_PAGE_SHORT_BURST_10S_THRESHOLD_WITH_PRESSURE = 15;
	private const ORDINARY_PAGE_SHORT_BURST_10S_THRESHOLD_WITHOUT_PRESSURE = 30;

	private const LOAD_PHP_PRESSURE_REQUEST_THRESHOLD = 50;
	private const LOAD_PHP_PRESSURE_PEAK_10_THRESHOLD = 30;

	private const SECURITY_SCAN_IP_REQUEST_THRESHOLD_WITH_PRESSURE = 5;
	private const SECURITY_SCAN_IP_REQUEST_THRESHOLD_WITHOUT_PRESSURE = 25;
	private const BOT_IDENTITY_ROTATION_TOTAL_REQUEST_THRESHOLD_WITH_PRESSURE = 50;
	private const BOT_IDENTITY_ROTATION_TOTAL_REQUEST_THRESHOLD_WITHOUT_PRESSURE = 150;
	private const BOT_IDENTITY_ROTATION_DECLARED_REQUEST_THRESHOLD = 20;
	private const BOT_IDENTITY_ROTATION_DECLARED_UA_THRESHOLD = 5;

	private const INTERNAL_BOT_UA_PREFIX = 'ChatGPT/wikidebia_update';
	private const INTERNAL_BOT_IPS = [
		'2a01:4f9:6b:29e3::2',
	];
	private const PERSONAL_PYWIKIBOT_IDENTITIES = [
		'FR' => [
			'ip' => '20.171.21.131',
			'uaPrefix' => 'ChatGPT/-c (wikidebates:fr; User:ChatGPT) Pywikibot/',
		],
		'EN' => [
			'ip' => '20.171.21.139',
			'uaPrefix' => 'ChatGPT/wikidebia_review_workflow (wikidebates:en; User:ChatGPT) Pywikibot/',
		],
	];

	private const MAX_RECENT_DYNAMIC_LINES = 100;
	private const MAX_RECENT_SUSPICIOUS_LINES = 100;
	private const MAX_UA_LINES = 25;
	private const MAX_MAIL_LINES_PER_WIKI = 40;
	private const MAX_TOP_UAS = 10;
	private const MAX_TOP_URLS = 15;
	private const MAX_TOP_ALL_UAS = 10;
	private const MAX_TOP_PATHS = 15;
	private const MAX_TOP_IPS = 10;
	private const MAX_TOP_ORDINARY_SECONDS = 10;
	private const MAX_TOP_ORDINARY_UA_REF_GROUPS = 10;
	private const MAX_TOP_ORDINARY_IP_TEMPORAL = 10;
	private const ORDINARY_IP_TEMPORAL_MIN_REQUESTS = 5;
	private const MAX_API_POST_UAS = 10;
	private const MAX_API_GET_IPS = 10;
	private const MAX_API_GET_ACTIONS = 15;
	private const MAX_RECENT_API_GET_LINES = 50;
	private const API_GET_HETEROGENEOUS_REQUEST_THRESHOLD = 20;
	private const API_GET_HETEROGENEOUS_OPERATION_THRESHOLD = 10;
	private const MAX_RECENT_ORDINARY_LINES = 100;
	private const MAX_RECENT_FAST_REJECT_LINES = 50;
	private const MAX_FAST_REJECT_URLS = 10;
	private const MAX_RECENT_HTTP_429_LINES = 50;
	private const MAX_HTTP_429_URLS = 10;
	private const MAX_HTTP_429_UAS = 10;
	private const MAX_HTTP_429_IPS = 10;
	private const MAX_SHORT_BURST_IPS = 10;
	private const MAX_SNAPSHOT_IPS = 15;
	private const MAX_SNAPSHOT_WORKERS = 8;
	private const MAX_APACHE_ACTIVE_WORKERS = 30;
	private const MAX_APACHE_ACTIVE_VHOSTS = 15;
	private const MAX_APACHE_ACTIVE_REQUEST_GROUPS = 15;
	private const MAX_TOP_ALL_REQUEST_SECONDS = 10;
	private const MAX_SECURITY_IP_ISSUES = 5;
	private const MAX_SECURITY_SCAN_LINES = 40;
	private const MAX_SECURITY_SCAN_TYPES = 10;
	private const MAX_SECURITY_ROTATION_UAS = 10;

	private const STATE_FILE = '/home/users/webmaster/.cache/wikidebates-server-health.json';

	private array $wikis = [
		'FR' => '/home/users/webmaster/logs/fr.wikidebates.org/access.log',
		'EN' => '/home/users/webmaster/logs/en.wikidebates.org/access.log',
		'DE' => '/home/users/webmaster/logs/de.wikidebates.org/access.log',
		'ES' => '/home/users/webmaster/logs/es.wikidebates.org/access.log',
		'IT' => '/home/users/webmaster/logs/it.wikidebates.org/access.log',
		'PT' => '/home/users/webmaster/logs/pt.wikidebates.org/access.log',
		'DEV' => '/home/users/webmaster/logs/dev.wikidebates.org/access.log',
		'FARM' => '/home/users/webmaster/logs/farm.wikidebates.org/access.log',
		'MILITOTHÈQUE' => '/home/users/webmaster/logs/militotheque.org/access.log',
	];

	private array $fileCacheDirectories = [
		'FR' => '/home/users/webmaster/www/farm.wikidebates.org/w/cache/file/fr',
		'EN' => '/home/users/webmaster/www/farm.wikidebates.org/w/cache/file/en',
		'DE' => '/home/users/webmaster/www/farm.wikidebates.org/w/cache/file/de',
		'ES' => '/home/users/webmaster/www/farm.wikidebates.org/w/cache/file/es',
		'IT' => '/home/users/webmaster/www/farm.wikidebates.org/w/cache/file/it',
		'PT' => '/home/users/webmaster/www/farm.wikidebates.org/w/cache/file/pt',
		'MILITOTHÈQUE' => '/home/users/webmaster/www/militotheque.org/w/cache',
	];

	private array $fileCacheDepths = [
		'FR' => 1,
		'EN' => 1,
		'DE' => 0,
		'ES' => 0,
		'IT' => 0,
		'PT' => 0,
		'MILITOTHÈQUE' => 0,
	];

	public function __construct() {
		parent::__construct();

		$this->addDescription(
			'Surveille Apache, HTTPS, PHP-FPM et les crawlers furtifs, puis notifie uniquement une pression ou une saturation PHP-FPM récente.'
		);

		$this->addOption(
			'window',
			'Fenêtre d’analyse des logs, en minutes. Valeur par défaut : 5.',
			false,
			true
		);

		$this->addOption(
			'test-mail',
			'Envoie immédiatement un mail de test avec un diagnostic des logs récents, sans modifier l’état des alertes.',
			false,
			false
		);
	}

	public function execute() {
		$windowMinutes = max( 1, (int)$this->getOption( 'window', 5 ) );
		$configWiki = strtoupper( (string)$this->getOption( 'wiki', 'fr' ) );

		$now = new DateTimeImmutable( 'now', new DateTimeZone( 'UTC' ) );
		$since = $now->sub( new DateInterval( 'PT' . $windowMinutes . 'M' ) );

		$server = $this->collectServerMetrics();
		$state = $this->loadState();
		$phpFpmIssues = $this->detectPhpFpmIssues( $server, $state );
		$serverPressure = $this->isActiveServerPressure( $server, $phpFpmIssues );
		$hasServerIssues = $this->hasServerDiagnosticIssue( $server, $phpFpmIssues );
		$serverSnapshot = $hasServerIssues ? $this->collectServerSnapshot() : [];
		$logs = $this->analyseLogs( $since );

		if ( $this->hasOption( 'test-mail' ) ) {
			if ( !$serverSnapshot ) {
				$serverSnapshot = $this->collectServerSnapshot();
			}

			$this->sendTestMail(
				$configWiki,
				$server,
				$serverSnapshot,
				$logs,
				$windowMinutes
			);
			return;
		}

		$issues = [];
		$affectedWikis = [];

		if (
			$server['apacheStatusAvailable']
			&& $server['apacheBusyWorkers'] >= self::APACHE_BUSY_PRESSURE_THRESHOLD
		) {
			$issues[] = [
				'type' => 'apache-busy',
				'label' => 'Nombre élevé de workers Apache occupés',
				'value' => $server['apacheBusyWorkers'],
				'threshold' => self::APACHE_BUSY_PRESSURE_THRESHOLD,
			];
		}

		if ( $server['https'] >= self::HTTPS_ALERT_THRESHOLD ) {
			$issues[] = [
				'type' => 'https',
				'label' => 'Nombre élevé de connexions HTTPS établies',
				'value' => $server['https'],
				'threshold' => self::HTTPS_ALERT_THRESHOLD,
			];
		}

		foreach ( $phpFpmIssues as $issue ) {
			$issues[] = $issue;
		}

		$crawlerIssues = $this->detectCrawlerIssues( $logs, $serverPressure );
		$hasCrawlerIssues = $crawlerIssues !== [];

		foreach ( $crawlerIssues as $issue ) {
			$issues[] = $issue;
			$affectedWikis[$issue['wiki']] = true;
		}

		$affectedWikiCodes = array_keys( $affectedWikis );
		sort( $affectedWikiCodes, SORT_STRING );
		$diagnosticWikis = $affectedWikis;

		if ( $hasServerIssues ) {
			foreach ( $this->getBusiestWikis( $logs, 3 ) as $wiki ) {
				$diagnosticWikis[$wiki] = true;
			}
		}

		$diagnosticWikiCodes = array_keys( $diagnosticWikis );
		sort( $diagnosticWikiCodes, SORT_STRING );

		if ( $issues ) {
			$signature = $this->buildIssueSignature( $issues, $affectedWikiCodes );
			$newEpisode = empty( $state['active'] );
			$signatureChanged = ( $state['signature'] ?? '' ) !== $signature;
			$notification = ServerIncidentArchive::notificationPlan( $newEpisode ? [] : $state, $issues, $serverPressure );
			$lastArchiveAt = strtotime( (string)( $state['lastArchivedAt'] ?? '' ) ) ?: 0;
			$periodicUpdate = time() - $lastArchiveAt >= 900;
			$incidentId = ServerIncidentArchive::validId( $state['incidentId'] ?? null )
				? $state['incidentId'] : ServerIncidentArchive::newId();

			// Archive every episode independently of the pressure-only notification policy.
			if ( $newEpisode || $signatureChanged || $periodicUpdate || $notification['send'] ) {
				$subject = $this->buildAlertSubject(
					$affectedWikiCodes,
					$hasServerIssues,
					$serverPressure,
					$hasCrawlerIssues
				);
				$detailedBody = $this->buildAlertBody(
					$affectedWikiCodes,
					$diagnosticWikiCodes,
					$issues,
					$server,
					$serverSnapshot,
					$logs,
					$windowMinutes,
					$hasServerIssues,
					$serverPressure,
					$hasCrawlerIssues
				);
				$document = ServerIncidentArchive::snapshot(
					$incidentId,
					$newEpisode ? 'alert' : 'update',
					$now,
					$windowMinutes,
					$server,
					$issues,
					$logs,
					$serverPressure,
					ServerIncidentArchive::loadRecentFpmProbe(),
					$serverSnapshot['apacheActiveVhosts'] ?? []
				);
				$shortBody = $this->archiveAndSummarizeIncident( $document, $detailedBody );

				if ( $notification['send'] ) {
					$this->sendMail( $subject, $shortBody );
					$this->output( "Alerte synthétique envoyée : $subject\n" );
				} else {
					$this->output( "Incident archivé sans nouveau mail : $incidentId\n" );
				}

				$this->saveState( [
					'active' => true,
					'incidentId' => $incidentId,
					'signature' => $signature,
					'affectedWikis' => $affectedWikiCodes,
					'startedAt' => $newEpisode
						? $now->format( DATE_ATOM )
						: ( $state['startedAt'] ?? $now->format( DATE_ATOM ) ),
					'lastArchivedAt' => $now->format( DATE_ATOM ),
					'lastAlertAt' => $notification['send']
						? $now->format( DATE_ATOM )
						: ( $state['lastAlertAt'] ?? $now->format( DATE_ATOM ) ),
					'pressureNotified' => $notification['notified'],
					'activePressureNotified' => $notification['active_notified'],
					'notificationHighWater' => $notification['high_water'],
					'alertClass' => $hasServerIssues || ( $state['alertClass'] ?? '' ) === 'server'
						? 'server' : 'traffic',
					'fpmMaxChildrenReached' => $server['phpFpmMaxChildrenReached']
						?? ( $state['fpmMaxChildrenReached'] ?? null ),
				] );
			} else {
				$this->saveFpmBaselineIfNeeded( $state, $server );
				$this->output( "Alerte toujours active : aucun nouveau mail envoyé.\n" );
			}

			return;
		}

		if ( !empty( $state['active'] ) ) {
			$previousWikis = $state['affectedWikis'] ?? [];
			$previousAlertClass = (string)( $state['alertClass'] ?? 'server' );
			$subject = $this->buildRecoverySubject( $previousWikis, $previousAlertClass );
			$body = $this->buildRecoveryBody(
				$previousWikis,
				$server,
				$logs,
				$windowMinutes,
				$state
			);

			$incidentId = ServerIncidentArchive::validId( $state['incidentId'] ?? null )
				? $state['incidentId'] : ServerIncidentArchive::newId();
			$document = ServerIncidentArchive::snapshot(
				$incidentId,
				'recovery',
				$now,
				$windowMinutes,
				$server,
				[],
				$logs,
				false,
				ServerIncidentArchive::loadRecentFpmProbe()
			);
			$shortBody = $this->archiveAndSummarizeIncident( $document, $body );
			$sendRecovery = ( $state['pressureNotified'] ?? false ) === true;
			if ( $sendRecovery ) {
				$this->sendMail( $subject, $shortBody );
			}
			$this->saveState( [
				'active' => false,
				'signature' => '',
				'affectedWikis' => [],
				'recoveredAt' => $now->format( DATE_ATOM ),
				'fpmMaxChildrenReached' => $server['phpFpmMaxChildrenReached']
					?? ( $state['fpmMaxChildrenReached'] ?? null ),
			] );

			$this->output( $sendRecovery ? "Mail de retour à la normale envoyé.\n" : "Retour à la normale archivé sans mail.\n" );
			return;
		}

		$this->saveFpmBaselineIfNeeded( $state, $server );
		$this->output(
			'OK — ' . $this->formatApacheSummary( $server )
			. ", HTTPS {$server['https']}, "
			. $this->formatPhpFpmSummary( $server ) . ".\n"
		);
	}

	private function collectServerMetrics(): array {
		$apacheStatus = $this->parseApacheStatus( $this->fetchLocalStatus( '/server-status?auto' ) );
		$apacheStatusAvailable = array_key_exists( 'BusyWorkers', $apacheStatus )
			&& array_key_exists( 'IdleWorkers', $apacheStatus );
		$phpFpmStatus = $this->parsePhpFpmStatus( $this->fetchLocalStatus( '/fpm-status?json' ) );
		$statusAvailable = array_key_exists( 'activeProcesses', $phpFpmStatus )
			&& array_key_exists( 'listenQueue', $phpFpmStatus );
		$phpFpmTotalFromStatus = array_key_exists( 'totalProcesses', $phpFpmStatus );
		$phpFpmTotal = $phpFpmTotalFromStatus
			? max( 0, (int)$phpFpmStatus['totalProcesses'] )
			: $this->countPhpFpmPoolProcesses(
				$this->commandOutput( "ps -eo args= 2>/dev/null" )
			);

		return [
			'apache' => $this->commandToInt( "pgrep -c apache2 2>/dev/null" ),
			'apacheStatusAvailable' => $apacheStatusAvailable,
			'apacheBusyWorkers' => $apacheStatusAvailable ? (int)$apacheStatus['BusyWorkers'] : null,
			'apacheIdleWorkers' => $apacheStatusAvailable ? (int)$apacheStatus['IdleWorkers'] : null,
			'https' => $this->commandToInt(
				"ss -Htan state established '( sport = :443 )' 2>/dev/null | wc -l"
			),
			'phpFpm' => $phpFpmTotal,
			'phpFpmTotalSource' => $phpFpmTotalFromStatus ? 'fpm-status' : 'process-list',
			'phpFpmStatusAvailable' => $statusAvailable,
			'phpFpmActive' => $statusAvailable ? (int)( $phpFpmStatus['activeProcesses'] ?? 0 ) : null,
			'phpFpmIdle' => array_key_exists( 'idleProcesses', $phpFpmStatus )
				? (int)$phpFpmStatus['idleProcesses']
				: null,
			'phpFpmListenQueue' => $statusAvailable ? (int)( $phpFpmStatus['listenQueue'] ?? 0 ) : null,
			'phpFpmMaxChildrenReached' => array_key_exists( 'maxChildrenReached', $phpFpmStatus )
				? (int)$phpFpmStatus['maxChildrenReached']
				: null,
		];
	}

	private function detectPhpFpmIssues( array $server, array $state ): array {
		$issues = [];

		if ( !$server['phpFpmStatusAvailable'] ) {
			if ( $server['phpFpm'] >= self::PHP_FPM_FALLBACK_TOTAL_ALERT_THRESHOLD ) {
				$issues[] = [
					'type' => 'php-fpm-fallback-total',
					'label' => 'Nombre élevé de workers PHP-FPM (statut détaillé indisponible)',
					'value' => $server['phpFpm'],
					'threshold' => self::PHP_FPM_FALLBACK_TOTAL_ALERT_THRESHOLD,
				];
			}

			return $issues;
		}

		if ( $server['phpFpmActive'] >= self::PHP_FPM_ACTIVE_ALERT_THRESHOLD ) {
			$issues[] = [
				'type' => 'php-fpm-active',
				'label' => 'Nombre élevé de workers PHP-FPM actifs',
				'value' => $server['phpFpmActive'],
				'threshold' => self::PHP_FPM_ACTIVE_ALERT_THRESHOLD,
			];
		}

		if ( $server['phpFpmListenQueue'] >= self::PHP_FPM_QUEUE_ALERT_THRESHOLD ) {
			$issues[] = [
				'type' => 'php-fpm-queue',
				'label' => 'File d’attente PHP-FPM non vide',
				'value' => $server['phpFpmListenQueue'],
				'threshold' => self::PHP_FPM_QUEUE_ALERT_THRESHOLD,
			];
		}

		$previousMaxChildrenReached = array_key_exists( 'fpmMaxChildrenReached', $state )
			&& $state['fpmMaxChildrenReached'] !== null
			? (int)$state['fpmMaxChildrenReached']
			: null;

		if (
			$previousMaxChildrenReached !== null
			&& $server['phpFpmMaxChildrenReached'] !== null
			&& $server['phpFpmMaxChildrenReached'] > $previousMaxChildrenReached
		) {
			$issues[] = [
				'type' => 'php-fpm-max-children-increase',
				'label' => 'Nouveau dépassement de pm.max_children observé depuis le relevé précédent',
				'value' => $server['phpFpmMaxChildrenReached'],
				'previousValue' => $previousMaxChildrenReached,
				'threshold' => $previousMaxChildrenReached + 1,
			];
		}

		return $issues;
	}

	private function isActiveServerPressure( array $server, array $phpFpmIssues ): bool {
		$apachePressure = $server['apacheStatusAvailable']
			&& $server['apacheBusyWorkers'] >= self::APACHE_BUSY_PRESSURE_THRESHOLD;

		if ( $apachePressure || $server['https'] >= self::HTTPS_ALERT_THRESHOLD ) {
			return true;
		}

		foreach ( $phpFpmIssues as $issue ) {
			if ( !in_array( $issue['type'] ?? '', [ 'php-fpm-max-children-increase', 'php-fpm-fallback-total' ], true ) ) {
				return true;
			}
		}

		return false;
	}

	private function hasServerDiagnosticIssue( array $server, array $phpFpmIssues ): bool {
		return (
			(
				$server['apacheStatusAvailable']
				&& $server['apacheBusyWorkers'] >= self::APACHE_BUSY_PRESSURE_THRESHOLD
			)
			|| $server['https'] >= self::HTTPS_ALERT_THRESHOLD
			|| $phpFpmIssues !== []
		);
	}

	private function formatApacheSummary( array $server ): string {
		$summary = "Apache {$server['apache']} processus";

		if ( $server['apacheStatusAvailable'] ) {
			$summary .= " / {$server['apacheBusyWorkers']} occupés";
			$summary .= " / {$server['apacheIdleWorkers']} inactifs";
		} else {
			$summary .= ' / mod_status indisponible';
		}

		return $summary;
	}

	private function formatPhpFpmSummary( array $server ): string {
		$summary = "PHP-FPM {$server['phpFpm']} total";
		$totalSource = (string)( $server['phpFpmTotalSource'] ?? '' );

		if ( $totalSource === 'fpm-status' ) {
			$summary .= ' (via /fpm-status)';
		} elseif ( $totalSource === 'process-list' ) {
			$summary .= ' (via liste des processus)';
		}

		if ( $server['phpFpmStatusAvailable'] ) {
				$summary .= " / {$server['phpFpmActive']} actifs";

			if ( $server['phpFpmIdle'] !== null ) {
				$summary .= " / {$server['phpFpmIdle']} inactifs";
			}

			$summary .= " / file {$server['phpFpmListenQueue']}";
		}

		return $summary;
	}

	private function saveFpmBaselineIfNeeded( array $state, array $server ): void {
		if ( !$server['phpFpmStatusAvailable'] || $server['phpFpmMaxChildrenReached'] === null ) {
			return;
		}

		$current = $server['phpFpmMaxChildrenReached'];
		$stored = $state['fpmMaxChildrenReached'] ?? null;

		if ( $stored !== null && (int)$stored === $current ) {
			return;
		}

		$state['fpmMaxChildrenReached'] = $current;
		$this->saveState( $state );
	}

	private function collectServerSnapshot(): array {
		$httpsEstablished = $this->commandOutput(
			"ss -Htan state established '( sport = :443 )' 2>/dev/null"
		);
		$httpsAll = $this->commandOutput(
			"ss -Htan state all '( sport = :443 )' 2>/dev/null"
		);
		$apachePs = $this->commandOutput( "ps -C apache2 -o stat= 2>/dev/null" );
		$phpPs = $this->commandOutput(
			"ps -eo pid=,stat=,etime=,pcpu=,pmem=,rss=,args= --sort=-pcpu 2>/dev/null"
		);

		$apacheStatusRaw = $this->fetchLocalStatus( '/server-status?auto' );
		$apacheStatusHtml = $this->fetchLocalStatus( '/server-status' );
		$phpFpmStatusRaw = $this->fetchLocalStatus( '/fpm-status?json' );
		$apacheStatus = $this->parseApacheStatus( $apacheStatusRaw );
		$apacheWorkers = $this->parseApacheWorkerTable( $apacheStatusHtml );
		$apacheActiveWorkers = $this->getActiveApacheWorkers( $apacheWorkers );
		$apacheWorkerTableAvailable = (
			$apacheStatusHtml !== ''
			&& str_contains( $apacheStatusHtml, 'Srv' )
			&& str_contains( $apacheStatusHtml, 'Request' )
		);

		return [
			'httpsTopIps' => $this->countSocketPeerIps( $httpsEstablished ),
			'httpsStates' => $this->countSocketStates( $httpsAll ),
			'apacheProcessStates' => $this->countProcessStates( $apachePs ),
			'apacheStatus' => $apacheStatus,
			'apacheScoreboardStates' => $this->countApacheScoreboardStates(
				(string)( $apacheStatus['Scoreboard'] ?? '' )
			),
			'apacheWorkerTableAvailable' => $apacheWorkerTableAvailable,
			'apacheActiveWorkers' => array_slice(
				$apacheActiveWorkers,
				0,
				self::MAX_APACHE_ACTIVE_WORKERS
			),
			'apacheActiveWorkerCount' => count( $apacheActiveWorkers ),
			'apacheActiveVhosts' => array_slice(
				$this->groupApacheActiveWorkersByVhost( $apacheActiveWorkers ),
				0,
				self::MAX_APACHE_ACTIVE_VHOSTS
			),
			'apacheActiveRequestGroups' => array_slice(
				$this->groupApacheActiveRequests( $apacheActiveWorkers ),
				0,
				self::MAX_APACHE_ACTIVE_REQUEST_GROUPS
			),
			'phpFpmProcessStates' => $this->countPhpFpmProcessStates( $phpPs ),
			'phpFpmTopWorkers' => $this->extractPhpFpmWorkers( $phpPs ),
			'phpFpmStatus' => $this->parsePhpFpmStatus( $phpFpmStatusRaw ),
		];
	}

	private function commandOutput( string $command ): string {
		$output = shell_exec( $command );

		return $output === null ? '' : trim( $output );
	}

	private function fetchLocalStatus( string $path ): string {
		$command = 'curl -ksS -L --max-redirs 2 --connect-timeout 1 --max-time 2 '
			. '--resolve fr.wikidebates.org:443:127.0.0.1 '
			. escapeshellarg( 'https://fr.wikidebates.org' . $path )
			. ' 2>/dev/null';

		return $this->commandOutput( $command );
	}

	private function countSocketPeerIps( string $output ): array {
		$counts = [];

		foreach ( preg_split( '/\R/', $output, -1, PREG_SPLIT_NO_EMPTY ) as $line ) {
			$parts = preg_split( '/\s+/', trim( $line ) );

			if ( !$parts ) {
				continue;
			}

			$peer = (string)end( $parts );
			$ip = $this->socketEndpointToIp( $peer );

			if ( $ip === '' ) {
				continue;
			}

			$counts[$ip] = ( $counts[$ip] ?? 0 ) + 1;
		}

		arsort( $counts, SORT_NUMERIC );

		return $counts;
	}

	private function socketEndpointToIp( string $endpoint ): string {
		if ( preg_match( '/^\[([^]]+)](?::\d+|:\*)?$/', $endpoint, $matches ) ) {
			return $matches[1];
		}

		if ( preg_match( '/^(.*):(\d+|\*)$/', $endpoint, $matches ) ) {
			return rtrim( $matches[1], ':' );
		}

		return $endpoint;
	}

	private function countSocketStates( string $output ): array {
		$states = [];

		foreach ( preg_split( '/\R/', $output, -1, PREG_SPLIT_NO_EMPTY ) as $line ) {
			$parts = preg_split( '/\s+/', trim( $line ) );

			if ( !$parts ) {
				continue;
			}

			$first = strtoupper( (string)$parts[0] );
			$state = preg_match( '/^[A-Z-]+$/', $first ) ? $first : 'ESTAB';
			$states[$state] = ( $states[$state] ?? 0 ) + 1;
		}

		arsort( $states, SORT_NUMERIC );

		return $states;
	}

	private function countProcessStates( string $output ): array {
		$states = [];

		foreach ( preg_split( '/\R/', $output, -1, PREG_SPLIT_NO_EMPTY ) as $line ) {
			$state = strtoupper( substr( trim( $line ), 0, 1 ) );

			if ( $state === '' ) {
				continue;
			}

			$states[$state] = ( $states[$state] ?? 0 ) + 1;
		}

		arsort( $states, SORT_NUMERIC );

		return $states;
	}

	private function isPhpFpmPoolProcessLine( string $line ): bool {
		return preg_match( self::PHP_FPM_POOL_PROCESS_REGEX, $line ) === 1;
	}

	private function countPhpFpmPoolProcesses( string $output ): int {
		$count = 0;

		foreach ( preg_split( '/\R/', $output, -1, PREG_SPLIT_NO_EMPTY ) as $line ) {
			if ( $this->isPhpFpmPoolProcessLine( $line ) ) {
				$count++;
			}
		}

		return $count;
	}

	private function countPhpFpmProcessStates( string $output ): array {
		$states = [];

		foreach ( preg_split( '/\R/', $output, -1, PREG_SPLIT_NO_EMPTY ) as $line ) {
			if ( !$this->isPhpFpmPoolProcessLine( $line ) ) {
				continue;
			}

			$parts = preg_split( '/\s+/', trim( $line ), 3 );

			if ( count( $parts ) < 2 ) {
				continue;
			}

			$state = strtoupper( substr( $parts[1], 0, 1 ) );
			$states[$state] = ( $states[$state] ?? 0 ) + 1;
		}

		arsort( $states, SORT_NUMERIC );

		return $states;
	}

	private function extractPhpFpmWorkers( string $output ): array {
		$workers = [];

		foreach ( preg_split( '/\R/', $output, -1, PREG_SPLIT_NO_EMPTY ) as $line ) {
			if ( !$this->isPhpFpmPoolProcessLine( $line ) ) {
				continue;
			}

			$workers[] = trim( preg_replace( '/\s+/', ' ', $line ) );

			if ( count( $workers ) >= self::MAX_SNAPSHOT_WORKERS ) {
				break;
			}
		}

		return $workers;
	}

	private function parseApacheStatus( string $raw ): array {
		$result = [];

		foreach ( [ 'BusyWorkers', 'IdleWorkers', 'Scoreboard' ] as $key ) {
			if ( preg_match( '/^' . preg_quote( $key, '/' ) . ':\s*(.+)$/mi', $raw, $matches ) ) {
				$result[$key] = trim( $matches[1] );
			}
		}

		return $result;
	}


	private function countApacheScoreboardStates( string $scoreboard ): array {
		$counts = [];

		foreach ( str_split( $scoreboard ) as $state ) {
			$counts[$state] = ( $counts[$state] ?? 0 ) + 1;
		}

		arsort( $counts, SORT_NUMERIC );

		return $counts;
	}

	private function parseApacheWorkerTable( string $html ): array {
		if ( $html === '' ) {
			return [];
		}

		if ( !preg_match_all( '/<tr\\b[^>]*>(.*?)<\\/tr>/is', $html, $rowMatches ) ) {
			return [];
		}

		$headers = [];
		$workers = [];

		foreach ( $rowMatches[1] as $rowHtml ) {
			if ( !preg_match_all( '/<t[hd]\\b[^>]*>(.*?)<\\/t[hd]>/is', $rowHtml, $cellMatches ) ) {
				continue;
			}

			$cells = [];

			foreach ( $cellMatches[1] as $cellHtml ) {
				$text = html_entity_decode(
					strip_tags( $cellHtml ),
					ENT_QUOTES | ENT_HTML5,
					'UTF-8'
				);
				$cells[] = trim( preg_replace( '/\\s+/u', ' ', $text ) );
			}

			if ( !$headers ) {
				if ( in_array( 'Srv', $cells, true ) && in_array( 'M', $cells, true ) ) {
					$headers = $cells;
				}

				continue;
			}

			if ( count( $cells ) < count( $headers ) ) {
				continue;
			}

			$row = [];

			foreach ( $headers as $index => $header ) {
				$row[$header] = $cells[$index] ?? '';
			}

			$mode = trim( (string)( $row['M'] ?? '' ) );

			if ( $mode === '' ) {
				continue;
			}

			$requestParts = $this->parseApacheRequestLine( (string)( $row['Request'] ?? '' ) );
			$workers[] = [
				'srv' => (string)( $row['Srv'] ?? '' ),
				'pid' => (string)( $row['PID'] ?? '' ),
				'mode' => $mode,
				'cpu' => (string)( $row['CPU'] ?? '' ),
				'ss' => (string)( $row['SS'] ?? '' ),
				'req' => (string)( $row['Req'] ?? '' ),
				'client' => (string)( $row['Client'] ?? '' ),
				'protocol' => (string)( $row['Protocol'] ?? '' ),
				'vhost' => (string)( $row['VHost'] ?? '' ),
				'request' => $requestParts['display'],
				'requestMethod' => $requestParts['method'],
				'requestTarget' => $requestParts['target'],
				'requestPath' => $requestParts['path'],
			];
		}

		return $workers;
	}

	private function parseApacheRequestLine( string $request ): array {
		$request = trim( preg_replace( '/\\s+/u', ' ', $request ) );

		if ( $request === '' ) {
			return [
				'display' => '(requête indisponible)',
				'method' => '',
				'target' => '',
				'path' => '(indisponible)',
			];
		}

		if ( preg_match( '/^([A-Z]+)\\s+(\\S+)(?:\\s+HTTP\\/[0-9.]+)?$/', $request, $matches ) ) {
			$method = $matches[1];
			$target = $this->sanitizeUrl( $matches[2] );
			$urlParts = parse_url( $target );
			$path = is_array( $urlParts ) ? (string)( $urlParts['path'] ?? '' ) : '';

			return [
				'display' => $this->truncateDiagnosticText( "$method $target", 600 ),
				'method' => $method,
				'target' => $target,
				'path' => $path !== '' ? $path : '(chemin vide)',
			];
		}

		return [
			'display' => $this->truncateDiagnosticText( $request, 600 ),
			'method' => '',
			'target' => '',
			'path' => $this->truncateDiagnosticText( $request, 200 ),
		];
	}

	private function truncateDiagnosticText( string $text, int $maxLength ): string {
		if ( $maxLength < 1 || strlen( $text ) <= $maxLength ) {
			return $text;
		}

		if ( function_exists( 'mb_substr' ) ) {
			return mb_substr( $text, 0, $maxLength - 1, 'UTF-8' ) . '…';
		}

		return substr( $text, 0, $maxLength - 3 ) . '...';
	}

	private function getActiveApacheWorkers( array $workers ): array {
		$active = array_values( array_filter(
			$workers,
			static fn ( array $worker ): bool => !in_array(
				$worker['mode'] ?? '',
				[ '', '_', '.' ],
				true
			)
		) );

		usort( $active, static function ( array $a, array $b ): int {
			$ssA = is_numeric( $a['ss'] ?? null ) ? (int)$a['ss'] : -1;
			$ssB = is_numeric( $b['ss'] ?? null ) ? (int)$b['ss'] : -1;

			if ( $ssA !== $ssB ) {
				return $ssB <=> $ssA;
			}

			return strcmp( (string)( $a['srv'] ?? '' ), (string)( $b['srv'] ?? '' ) );
		} );

		return $active;
	}

	private function groupApacheActiveWorkersByVhost( array $workers ): array {
		$groups = [];

		foreach ( $workers as $worker ) {
			$vhost = trim( (string)( $worker['vhost'] ?? '' ) );
			$vhost = $vhost !== '' ? $vhost : '(vhost indisponible)';

			if ( !isset( $groups[$vhost] ) ) {
				$groups[$vhost] = [
					'count' => 0,
					'vhost' => $vhost,
					'wiki' => $this->apacheVhostToWikiLabel( $vhost ),
					'modes' => [],
					'clients' => [],
				];
			}

			$groups[$vhost]['count']++;
			$mode = (string)( $worker['mode'] ?? '' );
			$client = (string)( $worker['client'] ?? '' );

			if ( $mode !== '' ) {
				$groups[$vhost]['modes'][$mode] = ( $groups[$vhost]['modes'][$mode] ?? 0 ) + 1;
			}

			if ( $client !== '' ) {
				$groups[$vhost]['clients'][$client] = true;
			}
		}

		$groups = array_values( $groups );

		foreach ( $groups as &$group ) {
			arsort( $group['modes'], SORT_NUMERIC );
		}
		unset( $group );

		usort( $groups, static function ( array $a, array $b ): int {
			if ( $a['count'] !== $b['count'] ) {
				return $b['count'] <=> $a['count'];
			}

			return strcmp( $a['vhost'], $b['vhost'] );
		} );

		return $groups;
	}

	private function groupApacheActiveRequests( array $workers ): array {
		$groups = [];

		foreach ( $workers as $worker ) {
			$vhost = trim( (string)( $worker['vhost'] ?? '' ) );
			$path = trim( (string)( $worker['requestPath'] ?? '' ) );
			$method = trim( (string)( $worker['requestMethod'] ?? '' ) );
			$vhost = $vhost !== '' ? $vhost : '(vhost indisponible)';
			$path = $path !== '' ? $path : '(requête indisponible)';
			$wiki = $this->apacheVhostToWikiLabel( $vhost );
			$key = sha1( $vhost . "\n" . $method . "\n" . $path );

			if ( !isset( $groups[$key] ) ) {
				$groups[$key] = [
					'count' => 0,
					'vhost' => $vhost,
					'wiki' => $wiki,
					'method' => $method,
					'path' => $path,
					'modes' => [],
					'clients' => [],
					'example' => (string)( $worker['request'] ?? '' ),
				];
			}

			$groups[$key]['count']++;
			$mode = (string)( $worker['mode'] ?? '' );
			$client = (string)( $worker['client'] ?? '' );

			if ( $mode !== '' ) {
				$groups[$key]['modes'][$mode] = ( $groups[$key]['modes'][$mode] ?? 0 ) + 1;
			}

			if ( $client !== '' ) {
				$groups[$key]['clients'][$client] = true;
			}
		}

		$groups = array_values( $groups );
		usort( $groups, static function ( array $a, array $b ): int {
			if ( $a['count'] !== $b['count'] ) {
				return $b['count'] <=> $a['count'];
			}

			return strcmp( $a['vhost'] . $a['path'], $b['vhost'] . $b['path'] );
		} );

		return $groups;
	}


	private function apacheVhostToWikiLabel( string $vhost ): string {
		$host = strtolower( $vhost );

		if ( str_contains( $host, 'militotheque.org' ) ) {
			return 'MILITOTHÈQUE';
		}

		foreach ( [
			'fr.wikidebates.org' => 'FR',
			'en.wikidebates.org' => 'EN',
			'de.wikidebates.org' => 'DE',
			'es.wikidebates.org' => 'ES',
			'it.wikidebates.org' => 'IT',
			'pt.wikidebates.org' => 'PT',
			'dev.wikidebates.org' => 'DEV',
			'farm.wikidebates.org' => 'FARM',
		] as $domain => $wiki ) {
			if ( str_contains( $host, $domain ) ) {
				return $wiki;
			}
		}

		return '?';
	}

	private function parsePhpFpmStatus( string $raw ): array {
		if ( $raw === '' ) {
			return [];
		}

		$json = json_decode( $raw, true );

		if ( is_array( $json ) ) {
			$map = [
				'idle processes' => 'idleProcesses',
				'active processes' => 'activeProcesses',
				'total processes' => 'totalProcesses',
				'max active processes' => 'maxActiveProcesses',
				'max children reached' => 'maxChildrenReached',
				'slow requests' => 'slowRequests',
				'listen queue' => 'listenQueue',
				'max listen queue' => 'maxListenQueue',
			];
			$result = [];

			foreach ( $map as $source => $target ) {
				if ( array_key_exists( $source, $json ) ) {
					$result[$target] = $json[$source];
				}
			}

			return $result;
		}

		$map = [
			'idle processes' => 'idleProcesses',
			'active processes' => 'activeProcesses',
			'total processes' => 'totalProcesses',
			'max active processes' => 'maxActiveProcesses',
			'max children reached' => 'maxChildrenReached',
			'slow requests' => 'slowRequests',
			'listen queue' => 'listenQueue',
			'max listen queue' => 'maxListenQueue',
		];
		$result = [];

		foreach ( $map as $source => $target ) {
			if ( preg_match( '/^' . preg_quote( $source, '/' ) . ':\s*(.+)$/mi', $raw, $matches ) ) {
				$result[$target] = trim( $matches[1] );
			}
		}

		return $result;
	}

	private function commandToInt( string $command ): int {
		$output = shell_exec( $command );

		if ( $output === null ) {
			return 0;
		}

		return max( 0, (int)trim( $output ) );
	}

	/**
	 * Scan once. Keep the historical view for existing archive consumers, the
	 * complete view for load, and the external-or-unconfirmed view for crawl.
	 * Copies are made lazily only when a request differs between views.
	 */
	private function analyseLogs( DateTimeImmutable $since, ?array $evidence = null ): array {
		$result = [];
		$evidence ??= $this->loadTechnicalApiEvidence();
		foreach ( $this->wikis as $wiki => $logPath ) {
			$data = $this->emptyLogStats();
			$legacy = null;
			$external = null;
			$pending = [];
			$seenIds = [];
			$claims = 0;
			$confirmed = 0;
			$confirmed500 = 0;
			$confirmedCpu = 0;
			$historyExcluded = 0;
			$historyIps = [];
			$handle = is_readable( $logPath )
				? popen( 'tac ' . escapeshellarg( $logPath ) . ' 2>/dev/null', 'r' )
				: false;
			if ( $handle ) {
				while ( ( $line = fgets( $handle ) ) !== false ) {
					$parsed = $this->parseLogLine( $line );
					if ( !$parsed ) {
						continue;
					}
					if ( $parsed['time'] < $since ) {
						break;
					}
					$rid = $parsed['requestId'] ?? null;
					if ( $rid !== null && isset( $evidence[$rid] ) ) {
						$seenIds[$rid] = ( $seenIds[$rid] ?? 0 ) + 1;
					}
					$legacyMatch = $this->isIgnoredInternalBot( $parsed['ua'], $parsed['ip'], $wiki, $parsed['url'] );
					$match = $this->confirmedTechnicalPost( $wiki, $parsed, $evidence );
					if ( $legacyMatch ) {
						$legacy ??= $data;
						$historyExcluded++;
						$historyIps[$parsed['ip']] = true;
					}
					if ( $match !== null ) {
						$external ??= $data;
						// Defer positive rows until duplicate IDs in this exact
						// access-log scan have been ruled out.
						$pending[$rid][] = [ $parsed, $match ];
					}
					if ( $this->isClaimedTechnicalPost( $parsed ) ) {
						$claims++;
					}
					$this->accumulateLogRequest( $data, $wiki, $parsed );
					if ( $legacy !== null && !$legacyMatch ) {
						$this->accumulateLogRequest( $legacy, $wiki, $parsed );
					}
					if ( $external !== null && $match === null ) {
						$this->accumulateLogRequest( $external, $wiki, $parsed );
					}
				}
				pclose( $handle );
			}
			foreach ( $pending as $rid => $rows ) {
				if ( ( $seenIds[$rid] ?? 0 ) !== 1 ) {
					foreach ( $rows as [ $parsed, $match ] ) {
						$this->accumulateLogRequest( $external, $wiki, $parsed );
					}
					continue;
				}
				[ $parsed, $match ] = $rows[0];
				$confirmed++;
				$confirmed500 += (int)( $parsed['status'] === '500' );
				$confirmedCpu += $match;
			}
			$legacy ??= $data;
			$external ??= $data;
			$data['rawTotalRequests'] = $data['totalRequests'];
			$data['internalRequests'] = $historyExcluded;
			$data['internalIps'] = $historyIps;
			$legacy['rawTotalRequests'] = $data['rawTotalRequests'];
			$legacy['internalRequests'] = $historyExcluded;
			$legacy['internalIps'] = $historyIps;
			$data['legacyTraffic'] = $legacy;
			$data['crawlTraffic'] = $external;
			$data['dynamicTotalRequests'] = $data['dynamicRequests'];
			$data['apiPostTotalRequests'] = $data['apiPostRequests'];
			$data['apiGetTotalRequests'] = $data['apiGetRequests'];
			$data['externalSuspiciousRequests'] = $external['suspiciousRequests'];
			$data['externalDynamicRequests'] = $external['dynamicRequests'];
			$data['externalApiPostRequests'] = $external['apiPostRequests'];
			$data['confirmedInternalApiPostRequests'] = $confirmed;
			$data['confirmedInternalApiPostHttp500'] = $confirmed500;
			$data['confirmedInternalApiPostCpuUsec'] = $confirmedCpu;
			$data['claimedInternalApiPostRequests'] = $claims;
			$data['legacyExcludedRequests'] = $historyExcluded;
			$data['http500TotalRequests'] = $data['statuses']['500'] ?? 0;
			$result[$wiki] = $data;
		}
		return $result;
	}

	private function emptyLogStats(): array {
		return [
			'rawTotalRequests' => 0,
			'internalRequests' => 0,
			'internalIps' => [],
			'totalRequests' => 0,
			'pageRequests' => 0,
			'ordinaryPageRequests' => 0,
			'ordinaryPageIps' => [],
			'ordinaryPageIpRequestCounts' => [],
			'ordinaryPageIpSecondCounts' => [],
			'ordinaryPageSecondCounts' => [],
			'ordinaryPageSecondIps' => [],
			'ordinaryPageUaRefGroups' => [],
			'ordinaryPageDeclaredBotRequests' => 0,
			'ordinaryPageDeclaredBotIps' => [],
			'ordinaryPageDeclaredBotUa' => [],
			'ordinaryPageNonDeclaredBotRequests' => 0,
			'ordinaryPageNonDeclaredBotIps' => [],
			'ordinaryPageNonDeclaredBotIpRequestCounts' => [],
			'ordinaryPageNonDeclaredBotSecondCounts' => [],
			'ordinaryPageNonDeclaredBotSecondIps' => [],
			'ordinaryPageNonDeclaredBotUaRefGroups' => [],
			'recentOrdinaryPageLines' => [],
			'recentOrdinaryPageNonDeclaredBotLines' => [],
			'ordinaryPageFileCacheConfirmedRequests' => 0,
			'ordinaryPageFileCacheConfirmedIps' => [],
			'ordinaryPageProtectionRecords' => [],
			'ordinaryHeadRequests' => 0,
			'ordinaryHeadIps' => [],
			'ordinaryHeadIpRequestCounts' => [],
			'ordinaryHeadIpSecondCounts' => [],
			'ordinaryHeadSecondCounts' => [],
			'ordinaryHeadSecondIps' => [],
			'ordinaryHeadUa' => [],
			'recentOrdinaryHeadLines' => [],
			'dynamicRequests' => 0,
			'dynamicIps' => [],
			'fastRejectedRequests' => 0,
			'fastRejectedIps' => [],
			'fastRejectedUrls' => [],
			'recentFastRejectedLines' => [],
			'http429Requests' => 0,
			'http429Ips' => [],
			'http429IpRequestCounts' => [],
			'http429Urls' => [],
			'http429Ua' => [],
			'recentHttp429Lines' => [],
			'suspiciousRequests' => 0,
			'allIps' => [],
			'ipRequestCounts' => [],
			'ipSecondCounts' => [],
			'ipUaRequestCounts' => [],
			'ipDeclaredBotRequests' => [],
			'ipDeclaredBotUaRequestCounts' => [],
			'securityScanRequests' => 0,
			'securityScanIps' => [],
			'securityScanIpRequestCounts' => [],
			'securityScanIpTypes' => [],
			'securityScanIpLines' => [],
			'securityScanTypes' => [],
			'securityScanTypeIps' => [],
			'recentSecurityScanLines' => [],
			'allSecondCounts' => [],
			'allSecondIps' => [],
			'trafficBucketCounts' => [],
			'trafficBucketIps' => [],
			'trafficBucketSecondCounts' => [],
			'trafficBucketSecondIps' => [],
			'loadPhpDebugRequests' => 0,
			'loadPhpDebugIps' => [],
			'loadPhpDebugValues' => [],
			'statusSecondCounts' => [],
			'statusSecondIps' => [],
			'methods' => [],
			'statuses' => [],
			'allUa' => [],
			'paths' => [],
			'apiGetRequests' => 0,
			'apiGetIps' => [],
			'apiGetIpRequestCounts' => [],
			'apiGetIpActions' => [],
			'apiGetIpOperations' => [],
			'apiGetActions' => [],
			'apiGetOperations' => [],
			'recentApiGetLines' => [],
			'apiPostRequests' => 0,
			'apiPostIps' => [],
			'apiPostUa' => [],
			'recentApiPostLines' => [],
			'suspiciousIps' => [],
			'dynamicUrls' => [],
			'recentDynamicLines' => [],
			'recentSuspiciousLines' => [],
			'ua' => [],
		];

	}

	private function accumulateLogRequest( array &$data, string $wiki, array $parsed ): void {
		$data['totalRequests']++;
		$data['allIps'][$parsed['ip']] = true;
		$data['ipRequestCounts'][$parsed['ip']] = ( $data['ipRequestCounts'][$parsed['ip']] ?? 0 ) + 1;

		$method = strtoupper( (string)$parsed['method'] );
		$status = (string)$parsed['status'];
		$ua = $this->normalizeUserAgent( $parsed['ua'] );
		$safeUrl = $this->sanitizeUrl( $parsed['url'] );
		$safeReferrer = $this->sanitizeUrl( $parsed['referrer'] );
		$formattedLine = $this->formatLogLine(
			$parsed,
			$safeUrl,
			$safeReferrer
		);
		$second = $parsed['time']->getTimestamp();
		$trafficBucket = $this->classifyTrafficBucket( $parsed['url'] );

		$data['ipSecondCounts'][$parsed['ip']][$second] =
			( $data['ipSecondCounts'][$parsed['ip']][$second] ?? 0 ) + 1;
		$data['ipUaRequestCounts'][$parsed['ip']][$ua] =
			( $data['ipUaRequestCounts'][$parsed['ip']][$ua] ?? 0 ) + 1;

		if ( $this->isSelfDeclaredBotUserAgent( $ua ) ) {
			$data['ipDeclaredBotRequests'][$parsed['ip']] =
				( $data['ipDeclaredBotRequests'][$parsed['ip']] ?? 0 ) + 1;
			$data['ipDeclaredBotUaRequestCounts'][$parsed['ip']][$ua] =
				( $data['ipDeclaredBotUaRequestCounts'][$parsed['ip']][$ua] ?? 0 ) + 1;
		}

		$data['allSecondCounts'][$second] =
			( $data['allSecondCounts'][$second] ?? 0 ) + 1;
		$data['allSecondIps'][$second][$parsed['ip']] = true;
		$data['trafficBucketCounts'][$trafficBucket] =
			( $data['trafficBucketCounts'][$trafficBucket] ?? 0 ) + 1;
		$data['trafficBucketIps'][$trafficBucket][$parsed['ip']] = true;
		$data['trafficBucketSecondCounts'][$trafficBucket][$second] =
			( $data['trafficBucketSecondCounts'][$trafficBucket][$second] ?? 0 ) + 1;
		$data['trafficBucketSecondIps'][$trafficBucket][$second][$parsed['ip']] = true;

		if ( $trafficBucket === 'load' ) {
			$loadUrlParts = parse_url( $parsed['url'] );
			$loadArgs = [];

			if ( is_array( $loadUrlParts ) && isset( $loadUrlParts['query'] ) ) {
				parse_str( (string)$loadUrlParts['query'], $loadArgs );
			}

			if ( array_key_exists( 'debug', $loadArgs ) ) {
				$debugValue = $loadArgs['debug'];
				$debugValue = is_array( $debugValue ) ? (string)reset( $debugValue ) : (string)$debugValue;
				$debugValue = trim( $debugValue );
				$debugValue = $debugValue !== '' ? $debugValue : '(vide)';
				$data['loadPhpDebugRequests']++;
				$data['loadPhpDebugIps'][$parsed['ip']] = true;
				$data['loadPhpDebugValues'][$debugValue] =
					( $data['loadPhpDebugValues'][$debugValue] ?? 0 ) + 1;
			}
		}

		$data['statusSecondCounts'][$status][$second] =
			( $data['statusSecondCounts'][$status][$second] ?? 0 ) + 1;
		$data['statusSecondIps'][$status][$second][$parsed['ip']] = true;

		$data['methods'][$method] = ( $data['methods'][$method] ?? 0 ) + 1;
		$data['statuses'][$status] = ( $data['statuses'][$status] ?? 0 ) + 1;

		if ( !isset( $data['allUa'][$ua] ) ) {
			$data['allUa'][$ua] = [
				'requests' => 0,
				'ips' => [],
			];
		}

		$data['allUa'][$ua]['requests']++;
		$data['allUa'][$ua]['ips'][$parsed['ip']] = true;

		$urlParts = parse_url( $parsed['url'] );
		$path = is_array( $urlParts ) ? (string)( $urlParts['path'] ?? '' ) : '';
		$path = $path !== '' ? $path : '(chemin vide)';

		if ( !isset( $data['paths'][$path] ) ) {
			$data['paths'][$path] = [
				'count' => 0,
				'ips' => [],
			];
		}

		$data['paths'][$path]['count']++;
		$data['paths'][$path]['ips'][$parsed['ip']] = true;

		$isFastRejected = (string)$parsed['status'] === '418';

		if ( $isFastRejected ) {
			$data['fastRejectedRequests']++;
			$data['fastRejectedIps'][$parsed['ip']] = true;

			if ( !isset( $data['fastRejectedUrls'][$safeUrl] ) ) {
				$data['fastRejectedUrls'][$safeUrl] = [
					'count' => 0,
					'ips' => [],
				];
			}

			$data['fastRejectedUrls'][$safeUrl]['count']++;
			$data['fastRejectedUrls'][$safeUrl]['ips'][$parsed['ip']] = true;

			if ( count( $data['recentFastRejectedLines'] ) < self::MAX_RECENT_FAST_REJECT_LINES ) {
				$data['recentFastRejectedLines'][] = $formattedLine;
			}
		}

		if ( $status === '429' ) {
			$data['http429Requests']++;
			$data['http429Ips'][$parsed['ip']] = true;
			$data['http429IpRequestCounts'][$parsed['ip']] =
				( $data['http429IpRequestCounts'][$parsed['ip']] ?? 0 ) + 1;

			if ( !isset( $data['http429Urls'][$safeUrl] ) ) {
				$data['http429Urls'][$safeUrl] = [
					'count' => 0,
					'ips' => [],
				];
			}

			$data['http429Urls'][$safeUrl]['count']++;
			$data['http429Urls'][$safeUrl]['ips'][$parsed['ip']] = true;

			if ( !isset( $data['http429Ua'][$ua] ) ) {
				$data['http429Ua'][$ua] = [
					'requests' => 0,
					'ips' => [],
				];
			}

			$data['http429Ua'][$ua]['requests']++;
			$data['http429Ua'][$ua]['ips'][$parsed['ip']] = true;

			if ( count( $data['recentHttp429Lines'] ) < self::MAX_RECENT_HTTP_429_LINES ) {
				$data['recentHttp429Lines'][] = $formattedLine;
			}
		}

		if ( $method === 'GET' && strtolower( $path ) === '/w/api.php' ) {
			$apiAction = $this->extractApiAction( $parsed['url'] );
			$apiOperation = $this->extractApiOperation( $parsed['url'] );
			$data['apiGetRequests']++;
			$data['apiGetIps'][$parsed['ip']] = true;
			$data['apiGetIpRequestCounts'][$parsed['ip']] =
				( $data['apiGetIpRequestCounts'][$parsed['ip']] ?? 0 ) + 1;
			$data['apiGetIpActions'][$parsed['ip']][$apiAction] =
				( $data['apiGetIpActions'][$parsed['ip']][$apiAction] ?? 0 ) + 1;
			$data['apiGetIpOperations'][$parsed['ip']][$apiOperation] =
				( $data['apiGetIpOperations'][$parsed['ip']][$apiOperation] ?? 0 ) + 1;

			if ( !isset( $data['apiGetActions'][$apiAction] ) ) {
				$data['apiGetActions'][$apiAction] = [
					'requests' => 0,
					'ips' => [],
				];
			}

			$data['apiGetActions'][$apiAction]['requests']++;
			$data['apiGetActions'][$apiAction]['ips'][$parsed['ip']] = true;

			if ( !isset( $data['apiGetOperations'][$apiOperation] ) ) {
				$data['apiGetOperations'][$apiOperation] = [
					'requests' => 0,
					'ips' => [],
				];
			}

			$data['apiGetOperations'][$apiOperation]['requests']++;
			$data['apiGetOperations'][$apiOperation]['ips'][$parsed['ip']] = true;

			if ( count( $data['recentApiGetLines'] ) < self::MAX_RECENT_API_GET_LINES ) {
				$data['recentApiGetLines'][] = $formattedLine;
			}
		}

		if ( $method === 'POST' && strtolower( $path ) === '/w/api.php' ) {
			$data['apiPostRequests']++;
			$data['apiPostIps'][$parsed['ip']] = true;

			if ( !isset( $data['apiPostUa'][$ua] ) ) {
				$data['apiPostUa'][$ua] = [
					'requests' => 0,
					'ips' => [],
					'lines' => [],
				];
			}

			$data['apiPostUa'][$ua]['requests']++;
			$data['apiPostUa'][$ua]['ips'][$parsed['ip']] = true;

			if ( count( $data['apiPostUa'][$ua]['lines'] ) < self::MAX_UA_LINES ) {
				$data['apiPostUa'][$ua]['lines'][] = $formattedLine;
			}

			if ( count( $data['recentApiPostLines'] ) < self::MAX_RECENT_DYNAMIC_LINES ) {
				$data['recentApiPostLines'][] = $formattedLine;
			}
		}

		$class = $this->classifyRequest( $parsed['url'] );

		if ( $class['suspicious'] ) {
			$data['suspiciousRequests']++;
			$data['suspiciousIps'][$parsed['ip']] = true;

			if ( count( $data['recentSuspiciousLines'] ) < self::MAX_RECENT_SUSPICIOUS_LINES ) {
				$data['recentSuspiciousLines'][] = $formattedLine;
			}
		}

		if ( $class['scanType'] !== null ) {
			$scanType = $class['scanType'];
			$data['securityScanRequests']++;
			$data['securityScanIps'][$parsed['ip']] = true;
			$data['securityScanIpRequestCounts'][$parsed['ip']] =
				( $data['securityScanIpRequestCounts'][$parsed['ip']] ?? 0 ) + 1;
			$data['securityScanIpTypes'][$parsed['ip']][$scanType] =
				( $data['securityScanIpTypes'][$parsed['ip']][$scanType] ?? 0 ) + 1;
			$data['securityScanTypes'][$scanType] =
				( $data['securityScanTypes'][$scanType] ?? 0 ) + 1;
			$data['securityScanTypeIps'][$scanType][$parsed['ip']] = true;

			if ( count( $data['securityScanIpLines'][$parsed['ip']] ?? [] ) < self::MAX_SECURITY_SCAN_LINES ) {
				$data['securityScanIpLines'][$parsed['ip']][] = $formattedLine;
			}

			if ( count( $data['recentSecurityScanLines'] ) < self::MAX_SECURITY_SCAN_LINES ) {
				$data['recentSecurityScanLines'][] = $formattedLine;
			}
		}

		if ( !$class['pageLike'] ) {
			return;
		}

		$data['pageRequests']++;

		if ( $class['ordinary'] && $method === 'HEAD' && !$isFastRejected ) {
			$data['ordinaryHeadRequests']++;
			$data['ordinaryHeadIps'][$parsed['ip']] = true;
			$data['ordinaryHeadIpRequestCounts'][$parsed['ip']] =
				( $data['ordinaryHeadIpRequestCounts'][$parsed['ip']] ?? 0 ) + 1;
			$data['ordinaryHeadIpSecondCounts'][$parsed['ip']][$second] =
				( $data['ordinaryHeadIpSecondCounts'][$parsed['ip']][$second] ?? 0 ) + 1;
			$data['ordinaryHeadSecondCounts'][$second] =
				( $data['ordinaryHeadSecondCounts'][$second] ?? 0 ) + 1;
			$data['ordinaryHeadSecondIps'][$second][$parsed['ip']] = true;

			if ( !isset( $data['ordinaryHeadUa'][$ua] ) ) {
				$data['ordinaryHeadUa'][$ua] = [
					'requests' => 0,
					'ips' => [],
				];
			}

			$data['ordinaryHeadUa'][$ua]['requests']++;
			$data['ordinaryHeadUa'][$ua]['ips'][$parsed['ip']] = true;

			if ( count( $data['recentOrdinaryHeadLines'] ) < self::MAX_RECENT_ORDINARY_LINES ) {
				$data['recentOrdinaryHeadLines'][] = $formattedLine;
			}
		}

		if ( $class['ordinary'] && $method === 'GET' && !$isFastRejected ) {
			$data['ordinaryPageRequests']++;
			$data['ordinaryPageIps'][$parsed['ip']] = true;
			$data['ordinaryPageIpRequestCounts'][$parsed['ip']] =
				( $data['ordinaryPageIpRequestCounts'][$parsed['ip']] ?? 0 ) + 1;
			$data['ordinaryPageIpSecondCounts'][$parsed['ip']][$second] =
				( $data['ordinaryPageIpSecondCounts'][$parsed['ip']][$second] ?? 0 ) + 1;

			$data['ordinaryPageSecondCounts'][$second] =
				( $data['ordinaryPageSecondCounts'][$second] ?? 0 ) + 1;
			$data['ordinaryPageSecondIps'][$second][$parsed['ip']] = true;

			$uaRefKey = sha1( $ua . "\n" . $safeReferrer );

			if ( !isset( $data['ordinaryPageUaRefGroups'][$uaRefKey] ) ) {
				$data['ordinaryPageUaRefGroups'][$uaRefKey] = [
					'ua' => $ua,
					'referrer' => $safeReferrer,
					'requests' => 0,
					'ips' => [],
				];
			}

			$data['ordinaryPageUaRefGroups'][$uaRefKey]['requests']++;
			$data['ordinaryPageUaRefGroups'][$uaRefKey]['ips'][$parsed['ip']] = true;

			if ( $this->isSelfDeclaredBotUserAgent( $ua ) ) {
				$data['ordinaryPageDeclaredBotRequests']++;
				$data['ordinaryPageDeclaredBotIps'][$parsed['ip']] = true;

				if ( !isset( $data['ordinaryPageDeclaredBotUa'][$ua] ) ) {
					$data['ordinaryPageDeclaredBotUa'][$ua] = [
						'requests' => 0,
						'ips' => [],
						'lines' => [],
					];
				}

				$data['ordinaryPageDeclaredBotUa'][$ua]['requests']++;
				$data['ordinaryPageDeclaredBotUa'][$ua]['ips'][$parsed['ip']] = true;

				if (
					count( $data['ordinaryPageDeclaredBotUa'][$ua]['lines'] ) < self::MAX_UA_LINES
				) {
					$data['ordinaryPageDeclaredBotUa'][$ua]['lines'][] = $formattedLine;
				}
			} else {
				$data['ordinaryPageNonDeclaredBotRequests']++;
				$data['ordinaryPageNonDeclaredBotIps'][$parsed['ip']] = true;
				$data['ordinaryPageNonDeclaredBotIpRequestCounts'][$parsed['ip']] =
					( $data['ordinaryPageNonDeclaredBotIpRequestCounts'][$parsed['ip']] ?? 0 ) + 1;
				$data['ordinaryPageNonDeclaredBotSecondCounts'][$second] =
					( $data['ordinaryPageNonDeclaredBotSecondCounts'][$second] ?? 0 ) + 1;
				$data['ordinaryPageNonDeclaredBotSecondIps'][$second][$parsed['ip']] = true;

				if ( !isset( $data['ordinaryPageNonDeclaredBotUaRefGroups'][$uaRefKey] ) ) {
					$data['ordinaryPageNonDeclaredBotUaRefGroups'][$uaRefKey] = [
						'ua' => $ua,
						'referrer' => $safeReferrer,
						'requests' => 0,
						'ips' => [],
					];
				}

				$data['ordinaryPageNonDeclaredBotUaRefGroups'][$uaRefKey]['requests']++;
				$data['ordinaryPageNonDeclaredBotUaRefGroups'][$uaRefKey]['ips'][$parsed['ip']] = true;

				if (
					count( $data['recentOrdinaryPageNonDeclaredBotLines'] ) < self::MAX_RECENT_ORDINARY_LINES
				) {
					$data['recentOrdinaryPageNonDeclaredBotLines'][] = $formattedLine;
				}
			}

			if ( count( $data['recentOrdinaryPageLines'] ) < self::MAX_RECENT_ORDINARY_LINES ) {
				$data['recentOrdinaryPageLines'][] = $formattedLine;
			}

			if ( $this->isConfirmedFileCacheHit( $wiki, $parsed, $path ) ) {
				$data['ordinaryPageFileCacheConfirmedRequests']++;
				$data['ordinaryPageFileCacheConfirmedIps'][$parsed['ip']] = true;
			} else {
				$data['ordinaryPageProtectionRecords'][] = [
					'ip' => $parsed['ip'],
					'second' => $second,
					'ua' => $ua,
					'referrer' => $safeReferrer,
					'declaredBot' => $this->isSelfDeclaredBotUserAgent( $ua ),
					'line' => $formattedLine,
				];
			}
		}

		if ( $class['dynamic'] && !$isFastRejected ) {
			$data['dynamicRequests']++;
			$data['dynamicIps'][$parsed['ip']] = true;

			if ( !isset( $data['dynamicUrls'][$safeUrl] ) ) {
				$data['dynamicUrls'][$safeUrl] = [
					'count' => 0,
					'ips' => [],
				];
			}

			$data['dynamicUrls'][$safeUrl]['count']++;
			$data['dynamicUrls'][$safeUrl]['ips'][$parsed['ip']] = true;

			if ( count( $data['recentDynamicLines'] ) < self::MAX_RECENT_DYNAMIC_LINES ) {
				$data['recentDynamicLines'][] = $formattedLine;
			}
		}

		if ( !isset( $data['ua'][$ua] ) ) {
			$data['ua'][$ua] = [
				'requests' => 0,
				'dynamic' => 0,
				'suspicious' => 0,
				'ips' => [],
				'examples' => [],
				'lines' => [],
			];
		}

		$data['ua'][$ua]['requests']++;
		$data['ua'][$ua]['ips'][$parsed['ip']] = true;

		if ( $class['dynamic'] && !$isFastRejected ) {
			$data['ua'][$ua]['dynamic']++;
		}

		if ( $class['suspicious'] ) {
			$data['ua'][$ua]['suspicious']++;
		}

		if (
			( ( $class['dynamic'] && !$isFastRejected ) || $class['suspicious'] )
			&& count( $data['ua'][$ua]['lines'] ) < self::MAX_UA_LINES
		) {
			$data['ua'][$ua]['lines'][] = $formattedLine;
		}

		if (
			$class['suspicious']
			&& count( $data['ua'][$ua]['examples'] ) < 8
		) {
			$data['ua'][$ua]['examples'][] = $safeUrl;
		}
	}

	private function isConfirmedFileCacheHit( string $wiki, array $parsed, string $path ): bool {
		$cacheDirectory = $this->fileCacheDirectories[$wiki] ?? null;
		$cacheDepth = $this->fileCacheDepths[$wiki] ?? null;

		if (
			$cacheDirectory === null
			|| $cacheDepth === null
			|| (string)( $parsed['status'] ?? '' ) !== '200'
			|| !ctype_digit( (string)( $parsed['bytes'] ?? '' ) )
		) {
			return false;
		}

		$titleParts = $this->getFileCacheTitleParts( $path );

		if ( $titleParts === null ) {
			return false;
		}

		$key = 'ns' . $titleParts['namespace'] . ':' . $titleParts['dbKey'];
		$encodedKey = str_replace( '.', '%2E', urlencode( $key ) );
		$hashSubdirectory = '';

		if ( $cacheDepth > 0 ) {
			$hash = md5( $key );

			for ( $i = 1; $i <= $cacheDepth; $i++ ) {
				$hashSubdirectory .= substr( $hash, 0, $i ) . '/';
			}
		}

		$expectedBytes = (int)$parsed['bytes'];
		$requestTimestamp = $parsed['time']->getTimestamp();

		foreach ( [ '.html', '.html.gz' ] as $suffix ) {
			$file = $cacheDirectory . '/' . $hashSubdirectory . $encodedKey . $suffix;

			if ( !is_file( $file ) ) {
				continue;
			}

			$mtime = filemtime( $file );
			$size = filesize( $file );

			if (
				$mtime !== false
				&& $size !== false
				&& $mtime < $requestTimestamp
				&& $size === $expectedBytes
			) {
				return true;
			}
		}

		return false;
	}

	private function getFileCacheTitleParts( string $path ): ?array {
		if ( !str_starts_with( $path, '/wiki/' ) ) {
			return null;
		}

		$titleText = rawurldecode( substr( $path, 6 ) );
		$titleText = trim( $titleText );

		if ( $titleText === '' ) {
			return null;
		}

		$namespace = 0;
		$dbKey = $titleText;
		$colonPos = strpos( $titleText, ':' );

		if ( $colonPos !== false ) {
			$prefix = substr( $titleText, 0, $colonPos );
			$namespaceMap = $this->getFileCacheNamespaceAliasMap();
			$normalizedPrefix = str_replace( '_', ' ', trim( $prefix ) );
			$normalizedPrefix = preg_replace( '/\s+/u', ' ', $normalizedPrefix ) ?? $normalizedPrefix;
			$normalizedPrefix = function_exists( 'mb_strtolower' )
				? mb_strtolower( $normalizedPrefix, 'UTF-8' )
				: strtolower( $normalizedPrefix );

			if ( isset( $namespaceMap[$normalizedPrefix] ) ) {
				$namespace = $namespaceMap[$normalizedPrefix];
				$dbKey = substr( $titleText, $colonPos + 1 );
			}
		}

		$dbKey = str_replace( ' ', '_', trim( $dbKey ) );

		if ( $dbKey === '' ) {
			return null;
		}

		return [
			'namespace' => $namespace,
			'dbKey' => $dbKey,
		];
	}

	private function getFileCacheNamespaceAliasMap(): array {
		static $map = null;

		if ( $map !== null ) {
			return $map;
		}

		$aliases = [
			1 => [ 'talk', 'discussion', 'diskussion', 'discusión', 'discussione', 'discussão' ],
			2 => [ 'user', 'utilisateur', 'benutzer', 'usuario', 'utente', 'utilizador', 'usuário' ],
			3 => [ 'user talk', 'discussion utilisateur', 'benutzer diskussion', 'usuario discusión', 'discussioni utente', 'utilizador discussão', 'usuário discussão' ],
			4 => [ 'project', 'wikidébats', 'wikidebates', 'militothèque' ],
			5 => [ 'project talk', 'discussion wikidébats', 'discussion wikidebates', 'discussion militothèque' ],
			6 => [ 'file', 'image', 'fichier', 'datei', 'archivo', 'immagine', 'ficheiro' ],
			7 => [ 'file talk', 'image talk', 'discussion fichier', 'datei diskussion', 'archivo discusión', 'discussioni file', 'ficheiro discussão' ],
			8 => [ 'mediawiki' ],
			9 => [ 'mediawiki talk', 'discussion mediawiki', 'mediawiki diskussion', 'mediawiki discusión', 'discussioni mediawiki', 'mediawiki discussão' ],
			10 => [ 'template', 'modèle', 'vorlage', 'plantilla', 'predefinição' ],
			11 => [ 'template talk', 'discussion modèle', 'vorlage diskussion', 'plantilla discusión', 'discussioni template', 'predefinição discussão' ],
			12 => [ 'help', 'aide', 'hilfe', 'ayuda', 'aiuto', 'ajuda' ],
			13 => [ 'help talk', 'discussion aide', 'hilfe diskussion', 'ayuda discusión', 'discussioni aiuto', 'ajuda discussão' ],
			14 => [ 'category', 'catégorie', 'kategorie', 'categoría', 'categoria' ],
			15 => [ 'category talk', 'discussion catégorie', 'kategorie diskussion', 'categoría discusión', 'discussioni categoria', 'categoria discussão' ],
		];
		$map = [];

		foreach ( $aliases as $namespace => $names ) {
			foreach ( $names as $name ) {
				$map[$name] = $namespace;
			}
		}

		return $map;
	}

	private function buildOrdinaryProtectionData( array $records ): array {
		$data = [
			'ordinaryPageRequests' => 0,
			'ordinaryPageIps' => [],
			'ordinaryPageIpRequestCounts' => [],
			'ordinaryPageIpSecondCounts' => [],
			'ordinaryPageSecondCounts' => [],
			'ordinaryPageSecondIps' => [],
			'ordinaryPageUaRefGroups' => [],
			'ordinaryPageDeclaredBotRequests' => 0,
			'ordinaryPageDeclaredBotIps' => [],
			'ordinaryPageDeclaredBotUa' => [],
			'ordinaryPageNonDeclaredBotRequests' => 0,
			'ordinaryPageNonDeclaredBotIps' => [],
			'ordinaryPageNonDeclaredBotIpRequestCounts' => [],
			'ordinaryPageNonDeclaredBotSecondCounts' => [],
			'ordinaryPageNonDeclaredBotSecondIps' => [],
			'ordinaryPageNonDeclaredBotUaRefGroups' => [],
			'recentOrdinaryPageLines' => [],
			'recentOrdinaryPageNonDeclaredBotLines' => [],
		];

		foreach ( $records as $record ) {
			$ip = (string)( $record['ip'] ?? '' );
			$second = (int)( $record['second'] ?? 0 );
			$ua = (string)( $record['ua'] ?? '' );
			$referrer = (string)( $record['referrer'] ?? '' );
			$line = (string)( $record['line'] ?? '' );
			$declaredBot = !empty( $record['declaredBot'] );

			if ( $ip === '' || $second < 1 ) {
				continue;
			}

			$data['ordinaryPageRequests']++;
			$data['ordinaryPageIps'][$ip] = true;
			$data['ordinaryPageIpRequestCounts'][$ip] = ( $data['ordinaryPageIpRequestCounts'][$ip] ?? 0 ) + 1;
			$data['ordinaryPageIpSecondCounts'][$ip][$second] = ( $data['ordinaryPageIpSecondCounts'][$ip][$second] ?? 0 ) + 1;
			$data['ordinaryPageSecondCounts'][$second] = ( $data['ordinaryPageSecondCounts'][$second] ?? 0 ) + 1;
			$data['ordinaryPageSecondIps'][$second][$ip] = true;
			$uaRefKey = sha1( $ua . "\n" . $referrer );

			if ( !isset( $data['ordinaryPageUaRefGroups'][$uaRefKey] ) ) {
				$data['ordinaryPageUaRefGroups'][$uaRefKey] = [
					'ua' => $ua,
					'referrer' => $referrer,
					'requests' => 0,
					'ips' => [],
				];
			}

			$data['ordinaryPageUaRefGroups'][$uaRefKey]['requests']++;
			$data['ordinaryPageUaRefGroups'][$uaRefKey]['ips'][$ip] = true;

			if ( $declaredBot ) {
				$data['ordinaryPageDeclaredBotRequests']++;
				$data['ordinaryPageDeclaredBotIps'][$ip] = true;

				if ( !isset( $data['ordinaryPageDeclaredBotUa'][$ua] ) ) {
					$data['ordinaryPageDeclaredBotUa'][$ua] = [
						'requests' => 0,
						'ips' => [],
						'lines' => [],
					];
				}

				$data['ordinaryPageDeclaredBotUa'][$ua]['requests']++;
				$data['ordinaryPageDeclaredBotUa'][$ua]['ips'][$ip] = true;

				if ( count( $data['ordinaryPageDeclaredBotUa'][$ua]['lines'] ) < self::MAX_UA_LINES && $line !== '' ) {
					$data['ordinaryPageDeclaredBotUa'][$ua]['lines'][] = $line;
				}
			} else {
				$data['ordinaryPageNonDeclaredBotRequests']++;
				$data['ordinaryPageNonDeclaredBotIps'][$ip] = true;
				$data['ordinaryPageNonDeclaredBotIpRequestCounts'][$ip] = ( $data['ordinaryPageNonDeclaredBotIpRequestCounts'][$ip] ?? 0 ) + 1;
				$data['ordinaryPageNonDeclaredBotSecondCounts'][$second] = ( $data['ordinaryPageNonDeclaredBotSecondCounts'][$second] ?? 0 ) + 1;
				$data['ordinaryPageNonDeclaredBotSecondIps'][$second][$ip] = true;

				if ( !isset( $data['ordinaryPageNonDeclaredBotUaRefGroups'][$uaRefKey] ) ) {
					$data['ordinaryPageNonDeclaredBotUaRefGroups'][$uaRefKey] = [
						'ua' => $ua,
						'referrer' => $referrer,
						'requests' => 0,
						'ips' => [],
					];
				}

				$data['ordinaryPageNonDeclaredBotUaRefGroups'][$uaRefKey]['requests']++;
				$data['ordinaryPageNonDeclaredBotUaRefGroups'][$uaRefKey]['ips'][$ip] = true;

				if ( count( $data['recentOrdinaryPageNonDeclaredBotLines'] ) < self::MAX_RECENT_ORDINARY_LINES && $line !== '' ) {
					$data['recentOrdinaryPageNonDeclaredBotLines'][] = $line;
				}
			}

			if ( count( $data['recentOrdinaryPageLines'] ) < self::MAX_RECENT_ORDINARY_LINES && $line !== '' ) {
				$data['recentOrdinaryPageLines'][] = $line;
			}
		}

		return $data;
	}

	/**
	 * Correlation is observational only. A missing, unreadable or ambiguous
	 * source cannot authorize an exclusion.
	 */
	private function loadTechnicalApiEvidence(): array {
		$markers = $this->readEvidenceFile(
			'/home/users/webmaster/files/wikidebates-technical-api-log/technical-api.log', true
		);
		$apache = $this->readEvidenceFile( '/var/log/wikidebates-correlation/access.log', false );
		$fpm = $this->readEvidenceFile( '/var/log/php8.4-fpm-webmaster-access.log', false );
		if ( $markers === null || $apache === null || $fpm === null ) {
			return [];
		}
		return $this->projectTechnicalApiEvidence( $markers, $apache, $fpm, time() );
	}

	private function readEvidenceFile( string $path, bool $private ): ?array {
		$limit = 16 * 1024 * 1024;
		clearstatcache( true, $path );
		if ( realpath( $path ) !== $path || !is_readable( $path ) ) {
			return null;
		}
		$fp = @fopen( $path, 'rb' );
		if ( !$fp ) {
			return null;
		}
		try {
			$stat = fstat( $fp );
			$named = @lstat( $path );
			if ( !$stat || !$named || $stat['ino'] !== $named['ino'] || $stat['dev'] !== $named['dev']
				|| ( $stat['mode'] & 0170000 ) !== 0100000
				|| ( $stat['mode'] & 0022 ) !== 0
			) {
				return null;
			}
			if ( $private ) {
				$parent = @lstat( dirname( $path ) );
				if ( !function_exists( 'posix_geteuid' ) || posix_geteuid() === 0 || !$parent
					|| $stat['uid'] !== posix_geteuid() || $parent['uid'] !== $stat['uid']
					|| ( $stat['mode'] & 0777 ) !== 0600 || ( $parent['mode'] & 0170777 ) !== 0040700
					|| $stat['size'] > $limit
				) {
					return null;
				}
			} elseif ( $stat['uid'] !== 0 ) {
				return null;
			}
			$offset = max( 0, $stat['size'] - $limit );
			if ( fseek( $fp, $offset ) !== 0 ) {
				return null;
			}
			$contents = stream_get_contents( $fp, $stat['size'] - $offset );
			clearstatcache( true, $path );
			$after = @lstat( $path );
			if ( $contents === false || !$after || $after['ino'] !== $stat['ino']
				|| $after['dev'] !== $stat['dev'] || $after['size'] < $stat['size']
				|| strlen( $contents ) !== $stat['size'] - $offset
			) {
				return null;
			}
			if ( $private && $contents !== '' && !str_ends_with( $contents, "\n" ) ) {
				return null;
			}
			$lines = explode( "\n", $contents );
			if ( $offset > 0 ) {
				array_shift( $lines );
			}
			// A partial trailing row is never evidence.
			array_pop( $lines );
			return $lines;
		} finally {
			fclose( $fp );
		}
	}

	private function projectTechnicalApiEvidence( array $markers, array $apache, array $fpm, int $now ): array {
		$byId = [];
		foreach ( $markers as $line ) {
			if ( !preg_match( '/\Av1 ([0-9]{10}) ([A-Za-z0-9_@-]{16,128}) (FR|EN|DE|ES|IT|PT|DEV|FARM) account-session\z/D', $line, $m )
				|| isset( $byId[$m[2]] ) || (int)$m[1] > $now + 3
			) {
				return [];
			}
			$byId[$m[2]] = [ 'time' => (int)$m[1], 'wiki' => $m[3] ];
		}
		$aRows = [];
		$fRows = [];
		$aSeen = [];
		$fSeen = [];
		$apachePattern = <<<'REGEX'
/\A([A-Za-z0-9_@-]{16,128}) ([0-9]{15,17}) ([0-9]{15,17}) (\S+) (\S+) (\S+) ([A-Z]+) ([0-9]{3}) "((?:[^"\\]|\\.)*)"(?: "(?:wd-route-v1:[^"]+|-)"(?: "(?:wd-auth-v1:[^"]+|-)")?)?\z/D
REGEX;
		foreach ( $apache as $line ) {
			$id = explode( ' ', $line, 2 )[0];
			if ( !isset( $byId[$id] ) ) {
				continue;
			}
			$aSeen[$id] = ( $aSeen[$id] ?? 0 ) + 1;
			if ( preg_match( $apachePattern, $line, $m ) ) {
				$aRows[$id] = $m;
			}
		}
		$fpmPattern = <<<'REGEX'
/\A([0-9]{2}\/[A-Za-z]{3}\/[0-9]{4}:[0-9]{2}:[0-9]{2}:[0-9]{2} [+-][0-9]{4}) (\S+) "([A-Z]+) ([^"]*)" ([0-9]{3}) ([0-9]{1,12}(?:\.[0-9]{1,6})?)ms [0-9]+KB (.+)\z/D
REGEX;
		foreach ( $fpm as $line ) {
			// Count malformed rows bearing the same ID as contradictions too.
			if ( !preg_match( '/\A[^ ]+ [+-][0-9]{4} ([A-Za-z0-9_@-]{16,128})\|[^ ]* /D', $line, $idMatch ) ) {
				continue;
			}
			$id = $idMatch[1];
			if ( !isset( $byId[$id] ) ) {
				continue;
			}
			$fSeen[$id] = ( $fSeen[$id] ?? 0 ) + 1;
			if ( preg_match( $fpmPattern, $line, $m )
				&& preg_match( '/\A' . preg_quote( $id, '/' ) . '\|([0-9]+(?:\.[0-9]+)?)\z/D', $m[2], $cpu )
			) {
				$fRows[$id] = [ $m, (float)$cpu[1] ];
			}
		}
		$result = [];
		foreach ( $byId as $id => $marker ) {
			if ( ( $aSeen[$id] ?? 0 ) !== 1 || ( $fSeen[$id] ?? 0 ) !== 1
				|| !isset( $aRows[$id], $fRows[$id] ) || !in_array( $marker['wiki'], [ 'FR', 'EN' ], true )
			) {
				continue;
			}
			$a = $aRows[$id];
			[ $f, $cpuPercent ] = $fRows[$id];
			$start = intdiv( (int)$a[2], 1000000 );
			$end = intdiv( (int)$a[3], 1000000 );
			$ft = DateTimeImmutable::createFromFormat( '!d/M/Y:H:i:s O', $f[1] );
			if ( !$ft || $ft->format( 'd/M/Y:H:i:s O' ) !== $f[1]
				|| $a[4] !== strtolower( $marker['wiki'] ) . '.wikidebates.org'
				|| $a[7] !== 'POST' || $f[3] !== 'POST' || $a[8] !== $f[5]
				|| $f[7] !== '/home/users/webmaster/www/farm.wikidebates.org/w/api.php'
				|| parse_url( $f[4], PHP_URL_PATH ) !== '/w/api.php'
				|| (int)$a[3] < (int)$a[2] || $end > $now + 3
				|| $marker['time'] < $start || $marker['time'] > $end
				|| $marker['time'] > $ft->getTimestamp() || abs( $end - $ft->getTimestamp() ) > 3
				|| !is_finite( $cpuPercent ) || $cpuPercent > 10000
			) {
				continue;
			}
			$cpu = (float)$f[6] * $cpuPercent * 10;
			if ( !is_finite( $cpu ) || $cpu > 1000000000000 ) {
				continue;
			}
			$result[$id] = [
				'wiki' => $marker['wiki'], 'start' => $start, 'ip' => $a[5],
				'ua' => $a[9], 'status' => $a[8], 'cpu' => (int)round( $cpu ),
			];
		}
		return $result;
	}

	private function confirmedTechnicalPost( string $wiki, array $parsed, array $evidence ): ?int {
		$row = $evidence[$parsed['requestId'] ?? ''] ?? null;
		if ( $row === null || $parsed['method'] !== 'POST'
			|| parse_url( $parsed['url'], PHP_URL_PATH ) !== '/w/api.php'
			|| $row['wiki'] !== $wiki || $row['start'] !== $parsed['time']->getTimestamp()
			|| $row['status'] !== $parsed['status'] || $row['ip'] !== $parsed['ip'] || $row['ua'] !== $parsed['ua']
		) {
			return null;
		}
		return $row['cpu'];
	}

	private function isClaimedTechnicalPost( array $parsed ): bool {
		return $parsed['method'] === 'POST' && parse_url( $parsed['url'], PHP_URL_PATH ) === '/w/api.php'
			&& ( stripos( $parsed['ua'], 'wikidebia' ) !== false || stripos( $parsed['ua'], 'pywikibot' ) !== false );
	}

	private function parseLogLine( string $line ): ?array {
		// Only the explicitly server-generated, final combined-log field
		// is accepted as correlation evidence (never a header or UA token).
		// KeyHelp appends two numeric byte counters (%I %O, or 0 0) before it.
		$pattern = <<<'REGEX'
/\A(\S+) \S+ \S+ \[([^\]]+)\] "([A-Z]+) (\S+) HTTP\/[0-9.]+" ([0-9]{3}) ([0-9]+|-) "((?:[^"\\]|\\.)*)" "((?:[^"\\]|\\.)*)"(?: [0-9]+ [0-9]+)? "wd-id-v1:([A-Za-z0-9_@-]{16,128})"\z/D
REGEX;
		if ( preg_match( $pattern, rtrim( $line, "\r\n" ), $tagged ) ) {
			$time = DateTimeImmutable::createFromFormat( '!d/M/Y:H:i:s O', $tagged[2] );
			if ( $time && $time->format( 'd/M/Y:H:i:s O' ) === $tagged[2] ) {
				return [
					'ip' => $tagged[1], 'time' => $time, 'method' => $tagged[3],
					'url' => $tagged[4], 'status' => $tagged[5], 'bytes' => $tagged[6],
					'referrer' => $tagged[7], 'ua' => $tagged[8], 'requestId' => $tagged[9],
				];
			}
		}
		$parts = explode( '"', rtrim( $line ) );

		if ( count( $parts ) < 6 ) {
			return null;
		}

		if ( !preg_match( '/^(\S+).*?\[([^\]]+)\]/', $parts[0], $matches ) ) {
			return null;
		}

		$time = DateTimeImmutable::createFromFormat(
			'd/M/Y:H:i:s O',
			$matches[2]
		);

		if ( !$time ) {
			return null;
		}

		$requestParts = explode( ' ', $parts[1], 3 );

		if ( count( $requestParts ) < 2 ) {
			return null;
		}

		$statusAndBytes = preg_split( '/\s+/', trim( $parts[2] ) );

		return [
			'ip' => $matches[1],
			'time' => $time,
			'method' => $requestParts[0],
			'url' => $requestParts[1],
			'status' => $statusAndBytes[0] ?? '?',
			'bytes' => $statusAndBytes[1] ?? '?',
			'referrer' => $parts[3] ?? '',
			'ua' => $parts[5] ?? '',
		];
	}

	private function isIgnoredInternalBot( string $ua, string $ip, string $wiki, string $url ): bool {
		if (
			str_starts_with( $ua, self::INTERNAL_BOT_UA_PREFIX )
			&& in_array( $ip, self::INTERNAL_BOT_IPS, true )
		) {
			return true;
		}

		// Exclure les Pywikibot identifiés uniquement sur l'API de leur wiki.
		if ( $url !== '/w/api.php' && !str_starts_with( $url, '/w/api.php?' ) ) {
			return false;
		}

		$identity = self::PERSONAL_PYWIKIBOT_IDENTITIES[$wiki] ?? null;

		return $identity !== null
			&& $ip === $identity['ip']
			&& str_starts_with( $ua, $identity['uaPrefix'] );
	}

	private function normalizeUserAgent( string $ua ): string {
		if ( $ua === '' ) {
			return '(User-Agent vide)';
		}

		$normalized = strtolower( $ua );

		if ( str_contains( $normalized, 'meta-webindexer/' ) ) {
			return 'Meta-WebIndexer';
		}

		return $ua;
	}

	private function isSelfDeclaredBotUserAgent( string $ua ): bool {
		// Ce classement est uniquement comportemental et déclaratif : un UA peut être usurpé.
		// Il ne doit jamais servir d'exemption de sécurité.
		$normalized = strtolower( $ua );

		foreach ( [ 'bot', 'spider', 'crawler', 'slurp', 'indexer', 'externalhit' ] as $marker ) {
			if ( str_contains( $normalized, $marker ) ) {
				return true;
			}
		}

		return false;
	}

	private function classifyVulnerabilityScanPath( string $path ): ?string {
		$decodedPath = strtolower( rawurldecode( $path ) );

		if ( $decodedPath === '' ) {
			return null;
		}

		if ( str_starts_with( $decodedPath, '/@fs/' ) ) {
			return 'Exposition de système de fichiers / @fs';
		}

		if (
			str_starts_with( $decodedPath, '/wiki/' )
			|| str_starts_with( $decodedPath, '/w/images/' )
			|| str_starts_with( $decodedPath, '/w/resources/' )
		) {
			return null;
		}

		foreach ( [ '/proc/self/environ', '/proc/1/environ', '/etc/passwd', '/etc/shadow' ] as $marker ) {
			if ( str_contains( $decodedPath, $marker ) ) {
				return 'Fichiers système / variables d’environnement';
			}
		}

		$secretMarkers = [
			'/.config/gcloud/application_default_credentials.json',
			'/.aws/credentials',
			'/.azure/accesstokens.json',
			'/.s3cfg',
			'/.boto',
			'/.docker/config.json',
			'/.npmrc',
			'/.pypirc',
			'/.netrc',
			'/application_default_credentials.json',
			'/service-account.json',
			'/service_account.json',
			'/firebase-admin.json',
			'/firebase-credentials.json',
			'/gcp-key.json',
			'/google-credentials.json',
			'/sa.json',
		];

		foreach ( $secretMarkers as $marker ) {
			if ( str_contains( $decodedPath, $marker ) ) {
				return 'Identifiants cloud / fichiers de secrets';
			}
		}

		foreach ( [ '/.git/', '/.svn/', '/.hg/', '/.ssh/' ] as $marker ) {
			if ( str_contains( $decodedPath, $marker ) ) {
				return 'Dépôts ou répertoires cachés sensibles';
			}
		}

		$basename = basename( $decodedPath );
		$sensitiveConfigNames = [
			'.env',
			'.env.local',
			'.env.production',
			'.env.development',
			'config.yaml',
			'config.yml',
			'settings.py',
			'local_settings.py',
			'application.properties',
			'application.yml',
			'application.yaml',
			'wp-config.php',
			'configuration.php',
			'database.yml',
			'secrets.yml',
			'secrets.yaml',
			'.gitlab-ci.yml',
			'.gitlab-ci.yaml',
			'.zshrc',
			'.bashrc',
			'.bash_profile',
		];

		if ( in_array( $basename, $sensitiveConfigNames, true ) ) {
			return 'Fichiers de configuration applicative';
		}

		if (
			preg_match(
				'~/(?:config|configs|backend|app|src)/[^/]*(?:config|settings|secret|credential|storage)[^/]*\.(?:ya?ml|json|ini|conf|properties|py)$~',
				$decodedPath
			)
		) {
			return 'Fichiers de configuration applicative';
		}

		if (
			$decodedPath === '/firebase.json'
			|| str_contains( $decodedPath, '/.vite/manifest.json' )
			|| str_contains( $decodedPath, '/__vite_rsc_findsourcemapurl' )
			|| str_ends_with( $decodedPath, '.php.map' )
		) {
			return 'Artefacts de build / source maps / Firebase';
		}

		return null;
	}

	private function extractApiAction( string $url ): string {
		$parsed = parse_url( $url );

		if ( $parsed === false ) {
			return '(action indéterminée)';
		}

		$query = (string)( $parsed['query'] ?? '' );

		if ( $query === '' ) {
			return '(action absente)';
		}

		parse_str( $query, $args );

		if ( !isset( $args['action'] ) ) {
			return '(action absente)';
		}

		$action = $args['action'];
		$action = is_array( $action ) ? (string)reset( $action ) : (string)$action;
		$action = strtolower( trim( $action ) );

		return $action !== '' ? $action : '(action vide)';
	}

	private function extractApiOperation( string $url ): string {
		$parsed = parse_url( $url );

		if ( $parsed === false ) {
			return '(opération indéterminée)';
		}

		$query = (string)( $parsed['query'] ?? '' );

		if ( $query === '' ) {
			return '(action absente)';
		}

		parse_str( $query, $args );
		$action = $args['action'] ?? null;
		$action = is_array( $action ) ? (string)reset( $action ) : (string)$action;
		$action = strtolower( trim( $action ) );

		if ( $action === '' ) {
			return '(action absente)';
		}

		if ( $action !== 'query' ) {
			return $action;
		}

		$parts = [];

		foreach ( [ 'list', 'meta', 'prop', 'generator' ] as $name ) {
			if ( !isset( $args[$name] ) ) {
				continue;
			}

			$value = $args[$name];
			$value = is_array( $value ) ? implode( ',', array_map( 'strval', $value ) ) : (string)$value;
			$value = strtolower( trim( $value ) );

			if ( $value !== '' ) {
				$parts[] = $name . '=' . $value;
			}
		}

		return $parts ? 'query:' . implode( '+', $parts ) : 'query';
	}

	private function classifyRequest( string $url ): array {
		$parsed = parse_url( $url );

		if ( $parsed === false ) {
			return [
				'pageLike' => false,
				'ordinary' => false,
				'dynamic' => false,
				'suspicious' => false,
				'scanType' => null,
			];
		}

		$path = strtolower( $parsed['path'] ?? '' );
		$query = $parsed['query'] ?? '';
		$scanType = $this->classifyVulnerabilityScanPath( $path );

		parse_str( $query, $args );

		$argNames = [];

		foreach ( array_keys( $args ) as $name ) {
			$argNames[strtolower( (string)$name )] = true;
		}

		$action = '';

		if ( isset( $args['action'] ) ) {
			$value = $args['action'];
			$action = strtolower( is_array( $value ) ? (string)reset( $value ) : (string)$value );
		}

		$isSpecial = $this->isSpecialPath( $path ) || $this->isSpecialTitleArgument( $args );

		$pageLike = (
			str_starts_with( $path, '/wiki/' )
			|| $path === '/w/index.php'
			|| $path === '/w/api.php'
		);

		$ordinary = str_starts_with( $path, '/wiki/' ) && !$isSpecial;

		$dynamic = (
			$path === '/w/index.php'
			|| $path === '/w/api.php'
			|| $isSpecial
		);

		$suspicious = $scanType !== null;

		if ( $path === '/w/index.php' ) {
			if (
				$action === 'edit'
				&& ( isset( $argNames['undo'] ) || isset( $argNames['undoafter'] ) )
			) {
				$suspicious = true;
			}

			if (
				$action === 'history'
				&& (
					isset( $argNames['offset'] )
					|| isset( $argNames['dir'] )
					|| isset( $argNames['feed'] )
				)
			) {
				$suspicious = true;
			}

			foreach ( [ 'diff', 'oldid', 'redirect', 'topic_showpostid' ] as $name ) {
				if ( isset( $argNames[$name] ) ) {
					$suspicious = true;
					break;
				}
			}
		}

		return [
			'pageLike' => $pageLike,
			'ordinary' => $ordinary,
			'dynamic' => $dynamic,
			'suspicious' => $suspicious,
			'scanType' => $scanType,
		];
	}


	private function classifyTrafficBucket( string $url ): string {
		$parsed = parse_url( $url );

		if ( $parsed === false ) {
			return 'other';
		}

		$path = strtolower( (string)( $parsed['path'] ?? '' ) );
		$query = (string)( $parsed['query'] ?? '' );
		$args = [];

		if ( $query !== '' ) {
			parse_str( $query, $args );
		}

		if ( $this->isSpecialPath( $path ) || $this->isSpecialTitleArgument( $args ) ) {
			return 'special';
		}

		if ( str_starts_with( $path, '/wiki/' ) ) {
			return 'ordinary-wiki';
		}

		if ( $path === '/w/index.php' ) {
			return 'index';
		}

		if ( $path === '/w/api.php' ) {
			return 'api';
		}

		if ( $path === '/w/load.php' ) {
			return 'load';
		}

		if ( str_starts_with( $path, '/w/images/' ) ) {
			return 'images';
		}

		if ( str_starts_with( $path, '/w/resources/' ) ) {
			return 'resources';
		}

		return 'other';
	}

	private function trafficBucketLabel( string $bucket ): string {
		$labels = [
			'ordinary-wiki' => '/wiki/ hors pages spéciales',
			'special' => 'pages spéciales',
			'index' => '/w/index.php',
			'api' => '/w/api.php',
			'load' => '/w/load.php',
			'images' => '/w/images/',
			'resources' => '/w/resources/',
			'other' => 'autres chemins / statiques',
		];

		return $labels[$bucket] ?? $bucket;
	}

	private function isSpecialPath( string $path ): bool {
		$markers = [
			'/wiki/special:',
			'/wiki/special%3a',
			'/wiki/sp%c3%a9cial:',
			'/wiki/sp%c3%a9cial%3a',
			'/wiki/especial:',
			'/wiki/especial%3a',
			'/wiki/speciale:',
			'/wiki/speciale%3a',
			'/wiki/spezial:',
			'/wiki/spezial%3a',
		];

		foreach ( $markers as $marker ) {
			if ( str_contains( $path, $marker ) ) {
				return true;
			}
		}

		return false;
	}

	private function isSpecialTitleArgument( array $args ): bool {
		if ( !isset( $args['title'] ) ) {
			return false;
		}

		$title = $args['title'];
		$title = strtolower( is_array( $title ) ? (string)reset( $title ) : (string)$title );

		foreach ( [ 'special:', 'spécial:', 'especial:', 'speciale:', 'spezial:' ] as $prefix ) {
			if ( str_starts_with( $title, $prefix ) ) {
				return true;
			}
		}

		return false;
	}

	private function sanitizeUrl( string $url ): string {
		if ( $url === '' || $url === '-' ) {
			return $url;
		}

		$parts = parse_url( $url );

		if ( $parts === false || !isset( $parts['query'] ) ) {
			return $url;
		}

		$sensitiveNames = [
			'token',
			'accesstoken',
			'access_token',
			'auth',
			'authorization',
			'password',
			'pass',
			'wppassword',
			'csrf',
			'csrftoken',
			'session',
			'sessionid',
			'secret',
			'key',
			'apikey',
			'api_key',
		];

		$queryParts = explode( '&', $parts['query'] );
		$sanitizedParts = [];

		foreach ( $queryParts as $queryPart ) {
			$pair = explode( '=', $queryPart, 2 );
			$name = strtolower( rawurldecode( $pair[0] ) );

			if ( in_array( $name, $sensitiveNames, true ) ) {
				$sanitizedParts[] = $pair[0] . '=[REDACTED]';
				continue;
			}

			$sanitizedParts[] = $queryPart;
		}

		$sanitizedQuery = implode( '&', $sanitizedParts );
		$beforeQuery = strstr( $url, '?', true );

		if ( $beforeQuery === false ) {
			return $url;
		}

		return $beforeQuery . '?' . $sanitizedQuery;
	}

	private function formatLogLine(
		array $parsed,
		string $safeUrl,
		string $safeReferrer
	): string {
		$time = $parsed['time']
			->setTimezone( new DateTimeZone( 'Europe/Paris' ) )
			->format( 'Y-m-d H:i:s T' );

		$line = $time;
		$line .= ' | IP=' . $parsed['ip'];
		$line .= ' | ' . $parsed['method'] . ' ' . $safeUrl;
		$line .= ' | HTTP=' . $parsed['status'];
		$line .= ' | bytes=' . $parsed['bytes'];

		if ( $safeReferrer !== '' && $safeReferrer !== '-' ) {
			$line .= ' | ref=' . $safeReferrer;
		}

		$line .= ' | UA=' . ( $parsed['ua'] !== '' ? $parsed['ua'] : '(vide)' );

		return $line;
	}

	private function countSingleOrdinaryPageIps( array $ipCounts ): int {
		return count(
			array_filter(
				$ipCounts,
				static fn ( int $count ): bool => $count === 1
			)
		);
	}

	private function getOrdinaryPageWindowPeak(
		array $secondCounts,
		array $secondIps,
		int $windowSeconds
	): array {
		if ( !$secondCounts || $windowSeconds < 1 ) {
			return [
				'requests' => 0,
				'ips' => 0,
				'start' => null,
			];
		}

		ksort( $secondCounts, SORT_NUMERIC );
		$starts = array_keys( $secondCounts );
		$bestRequests = 0;
		$bestIps = 0;
		$bestStart = null;

		foreach ( $starts as $start ) {
			$requests = 0;
			$ips = [];
			$end = $start + $windowSeconds - 1;

			foreach ( $secondCounts as $second => $count ) {
				if ( $second < $start ) {
					continue;
				}

				if ( $second > $end ) {
					break;
				}

				$requests += $count;

				foreach ( $secondIps[$second] ?? [] as $ip => $_ ) {
					$ips[$ip] = true;
				}
			}

			if ( $requests > $bestRequests ) {
				$bestRequests = $requests;
				$bestIps = count( $ips );
				$bestStart = $start;
			}
		}

		return [
			'requests' => $bestRequests,
			'ips' => $bestIps,
			'start' => $bestStart,
		];
	}

	private function getSingleIpWindowPeak( array $secondCounts, int $windowSeconds ): array {
		if ( !$secondCounts || $windowSeconds < 1 ) {
			return [
				'requests' => 0,
				'start' => null,
			];
		}

		ksort( $secondCounts, SORT_NUMERIC );
		$seconds = array_keys( $secondCounts );
		$left = 0;
		$currentRequests = 0;
		$bestRequests = 0;
		$bestStart = null;

		foreach ( $seconds as $right => $second ) {
			$currentRequests += (int)$secondCounts[$second];

			while (
				$left <= $right
				&& $second - $seconds[$left] >= $windowSeconds
			) {
				$currentRequests -= (int)$secondCounts[$seconds[$left]];
				$left++;
			}

			if ( $currentRequests > $bestRequests ) {
				$bestRequests = $currentRequests;
				$bestStart = $seconds[$left] ?? $second;
			}
		}

		return [
			'requests' => $bestRequests,
			'start' => $bestStart,
		];
	}

	private function getOrdinaryIpTemporalDetails(
		array $data,
		array $candidateIpCounts,
		int $limit = self::MAX_TOP_ORDINARY_IP_TEMPORAL
	): array {
		if ( !$candidateIpCounts || $limit < 1 ) {
			return [];
		}

		arsort( $candidateIpCounts, SORT_NUMERIC );
		$details = [];

		foreach ( $candidateIpCounts as $ip => $count ) {
			$perSecond = $data['ordinaryPageIpSecondCounts'][$ip] ?? [];
			$details[] = [
				'ip' => $ip,
				'requests' => (int)$count,
				'peak1' => $this->getSingleIpWindowPeak( $perSecond, 1 ),
				'peak5' => $this->getSingleIpWindowPeak( $perSecond, 5 ),
				'peak10' => $this->getSingleIpWindowPeak( $perSecond, 10 ),
			];

			if ( count( $details ) >= $limit ) {
				break;
			}
		}

		return $details;
	}

	private function getOrdinaryShortBurstIpDetails( array $data, int $threshold ): array {
		$details = [];

		if ( $threshold < 1 ) {
			return [];
		}

		foreach ( $data['ordinaryPageIpSecondCounts'] ?? [] as $ip => $secondCounts ) {
			$peak10 = $this->getSingleIpWindowPeak( $secondCounts, 10 );

			if ( (int)( $peak10['requests'] ?? 0 ) < $threshold ) {
				continue;
			}

			$details[] = [
				'ip' => $ip,
				'requests' => (int)( $data['ordinaryPageIpRequestCounts'][$ip] ?? 0 ),
				'peak1' => $this->getSingleIpWindowPeak( $secondCounts, 1 ),
				'peak5' => $this->getSingleIpWindowPeak( $secondCounts, 5 ),
				'peak10' => $peak10,
			];
		}

		usort( $details, static function ( array $a, array $b ): int {
			$peakA = (int)( $a['peak10']['requests'] ?? 0 );
			$peakB = (int)( $b['peak10']['requests'] ?? 0 );

			if ( $peakA !== $peakB ) {
				return $peakB <=> $peakA;
			}

			return (int)( $b['requests'] ?? 0 ) <=> (int)( $a['requests'] ?? 0 );
		} );

		return array_slice( $details, 0, self::MAX_SHORT_BURST_IPS );
	}

	private function getOrdinaryIpTenSecondThresholdCounts( array $data ): array {
		$counts = [
			'over5' => 0,
			'over8' => 0,
			'over10' => 0,
		];

		foreach ( $data['ordinaryPageIpSecondCounts'] ?? [] as $secondCounts ) {
			$peak = $this->getSingleIpWindowPeak( $secondCounts, 10 );
			$requests = (int)$peak['requests'];

			if ( $requests > 5 ) {
				$counts['over5']++;
			}

			if ( $requests > 8 ) {
				$counts['over8']++;
			}

			if ( $requests > 10 ) {
				$counts['over10']++;
			}
		}

		return $counts;
	}

	private function formatSingleIpPeak( array $peak ): string {
		$line = (string)( $peak['requests'] ?? 0 ) . ' requête(s)';

		if ( isset( $peak['start'] ) && $peak['start'] !== null ) {
			$time = ( new DateTimeImmutable( '@' . $peak['start'] ) )
				->setTimezone( new DateTimeZone( 'Europe/Paris' ) );
			$line .= ' | début ' . $time->format( 'H:i:s T' );
		}

		return $line;
	}

	private function getTopOrdinaryUaRefGroup( array $groups ): ?array {
		if ( !$groups ) {
			return null;
		}

		uasort( $groups, static function ( array $a, array $b ): int {
			if ( $a['requests'] !== $b['requests'] ) {
				return $b['requests'] <=> $a['requests'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		$top = reset( $groups );

		return is_array( $top ) ? $top : null;
	}

	private function detectSecurityIpIssues( string $wiki, array $data, bool $serverPressure ): array {
		$scanThreshold = $serverPressure
			? self::SECURITY_SCAN_IP_REQUEST_THRESHOLD_WITH_PRESSURE
			: self::SECURITY_SCAN_IP_REQUEST_THRESHOLD_WITHOUT_PRESSURE;
		$rotationTotalThreshold = $serverPressure
			? self::BOT_IDENTITY_ROTATION_TOTAL_REQUEST_THRESHOLD_WITH_PRESSURE
			: self::BOT_IDENTITY_ROTATION_TOTAL_REQUEST_THRESHOLD_WITHOUT_PRESSURE;
		$candidateIps = [];

		foreach ( $data['securityScanIpRequestCounts'] ?? [] as $ip => $_ ) {
			$candidateIps[$ip] = true;
		}

		foreach ( $data['ipDeclaredBotUaRequestCounts'] ?? [] as $ip => $_ ) {
			$candidateIps[$ip] = true;
		}

		$issues = [];

		foreach ( array_keys( $candidateIps ) as $ip ) {
			$scanRequests = (int)( $data['securityScanIpRequestCounts'][$ip] ?? 0 );
			$totalRequests = (int)( $data['ipRequestCounts'][$ip] ?? 0 );
			$declaredBotRequests = (int)( $data['ipDeclaredBotRequests'][$ip] ?? 0 );
			$declaredBotUas = $data['ipDeclaredBotUaRequestCounts'][$ip] ?? [];
			$declaredBotUaCount = count( $declaredBotUas );
			$distinctUserAgents = count( $data['ipUaRequestCounts'][$ip] ?? [] );
			$qualifiesScan = $scanRequests >= $scanThreshold;
			$qualifiesRotation = (
				$totalRequests >= $rotationTotalThreshold
				&& $declaredBotRequests >= self::BOT_IDENTITY_ROTATION_DECLARED_REQUEST_THRESHOLD
				&& $declaredBotUaCount >= self::BOT_IDENTITY_ROTATION_DECLARED_UA_THRESHOLD
			);

			if ( !$qualifiesScan && !$qualifiesRotation ) {
				continue;
			}

			if ( $qualifiesScan && $qualifiesRotation ) {
				$type = 'security-scan-bot-rotation';
				$label = 'Scanner de vulnérabilités avec rotation d’identités de bots';
			} elseif ( $qualifiesScan ) {
				$type = 'security-scan';
				$label = 'Scan de vulnérabilités / recherche de secrets';
			} else {
				$type = 'bot-identity-rotation';
				$label = 'Rotation anormale d’identités de bots depuis une même IP';
			}

			$scanTypes = $data['securityScanIpTypes'][$ip] ?? [];
			arsort( $scanTypes, SORT_NUMERIC );
			$declaredBotUaExamples = $declaredBotUas;
			arsort( $declaredBotUaExamples, SORT_NUMERIC );
			$declaredBotUaExamples = array_slice(
				$declaredBotUaExamples,
				0,
				self::MAX_SECURITY_ROTATION_UAS,
				true
			);
			$perSecond = $data['ipSecondCounts'][$ip] ?? [];

			$issues[] = [
				'type' => $type,
				'label' => $label,
				'wiki' => $wiki,
				'sourceIp' => $ip,
				'totalRequestsFromIp' => $totalRequests,
				'scanRequests' => $scanRequests,
				'distinctUserAgents' => $distinctUserAgents,
				'declaredBotRequests' => $declaredBotRequests,
				'declaredBotUaCount' => $declaredBotUaCount,
				'scanTypes' => array_slice( $scanTypes, 0, self::MAX_SECURITY_SCAN_TYPES, true ),
				'declaredBotUaExamples' => $declaredBotUaExamples,
				'ipPeak1' => $this->getSingleIpWindowPeak( $perSecond, 1 ),
				'ipPeak5' => $this->getSingleIpWindowPeak( $perSecond, 5 ),
				'ipPeak10' => $this->getSingleIpWindowPeak( $perSecond, 10 ),
				'logLines' => array_slice(
					$data['securityScanIpLines'][$ip] ?? [],
					0,
					self::MAX_MAIL_LINES_PER_WIKI
				),
				'_score' => max( $scanRequests * 10, $totalRequests ),
			];
		}

		usort( $issues, static function ( array $a, array $b ): int {
			return ( $b['_score'] ?? 0 ) <=> ( $a['_score'] ?? 0 );
		} );
		$issues = array_slice( $issues, 0, self::MAX_SECURITY_IP_ISSUES );

		foreach ( $issues as &$issue ) {
			unset( $issue['_score'] );
		}
		unset( $issue );

		return $issues;
	}

	private function detectCrawlerIssues( array $logs, bool $serverPressure ): array {
		$issues = [];
		$declaredBotOrdinaryThreshold = $serverPressure
			? self::DECLARED_BOT_ORDINARY_REQUEST_THRESHOLD_WITH_PRESSURE
			: self::DECLARED_BOT_ORDINARY_REQUEST_THRESHOLD_WITHOUT_PRESSURE;

		foreach ( $logs as $wiki => $data ) {
			$data = $data['crawlTraffic'] ?? $data;
			foreach ( $this->detectSecurityIpIssues( $wiki, $data, $serverPressure ) as $securityIssue ) {
				$issues[] = $securityIssue;
			}

			$rawOrdinaryPageRequests = (int)( $data['ordinaryPageRequests'] ?? 0 );
			$fileCacheConfirmedRequests = (int)( $data['ordinaryPageFileCacheConfirmedRequests'] ?? 0 );
			$ordinaryProtectionData = $this->buildOrdinaryProtectionData(
				$data['ordinaryPageProtectionRecords'] ?? []
			);

			foreach ( $ordinaryProtectionData as $key => $value ) {
				$data[$key] = $value;
			}

			$wikiSuspiciousIps = count( $data['suspiciousIps'] );
			$wikiDynamicIps = count( $data['dynamicIps'] );
			$ordinaryPageIps = count( $data['ordinaryPageIps'] );
			$ordinaryPageRatio = $data['ordinaryPageRequests'] > 0
				? $ordinaryPageIps / $data['ordinaryPageRequests']
				: 0.0;
			$singleOrdinaryPageIps = $this->countSingleOrdinaryPageIps(
				$data['ordinaryPageIpRequestCounts']
			);
			$singleOrdinaryPageIpShare = $ordinaryPageIps > 0
				? $singleOrdinaryPageIps / $ordinaryPageIps
				: 0.0;
			$ordinaryPeak1 = $this->getOrdinaryPageWindowPeak(
				$data['ordinaryPageSecondCounts'],
				$data['ordinaryPageSecondIps'],
				1
			);
			$ordinaryPeak5 = $this->getOrdinaryPageWindowPeak(
				$data['ordinaryPageSecondCounts'],
				$data['ordinaryPageSecondIps'],
				5
			);
			$ordinaryPeak10 = $this->getOrdinaryPageWindowPeak(
				$data['ordinaryPageSecondCounts'],
				$data['ordinaryPageSecondIps'],
				10
			);
			$topOrdinaryUaRefGroup = $this->getTopOrdinaryUaRefGroup(
				$data['ordinaryPageUaRefGroups']
			);

			$nonDeclaredBotOrdinaryRequests = $data['ordinaryPageNonDeclaredBotRequests'];
			$nonDeclaredBotOrdinaryIps = count( $data['ordinaryPageNonDeclaredBotIps'] );
			$nonDeclaredBotOrdinaryRatio = $nonDeclaredBotOrdinaryRequests > 0
				? $nonDeclaredBotOrdinaryIps / $nonDeclaredBotOrdinaryRequests
				: 0.0;
			$nonDeclaredBotPeak1 = $this->getOrdinaryPageWindowPeak(
				$data['ordinaryPageNonDeclaredBotSecondCounts'],
				$data['ordinaryPageNonDeclaredBotSecondIps'],
				1
			);
			$nonDeclaredBotPeak5 = $this->getOrdinaryPageWindowPeak(
				$data['ordinaryPageNonDeclaredBotSecondCounts'],
				$data['ordinaryPageNonDeclaredBotSecondIps'],
				5
			);
			$nonDeclaredBotPeak10 = $this->getOrdinaryPageWindowPeak(
				$data['ordinaryPageNonDeclaredBotSecondCounts'],
				$data['ordinaryPageNonDeclaredBotSecondIps'],
				10
			);
			$topNonDeclaredBotUaRefGroup = $this->getTopOrdinaryUaRefGroup(
				$data['ordinaryPageNonDeclaredBotUaRefGroups']
			);
			$hasNonDeclaredBotBurst = (
				$nonDeclaredBotPeak1['requests'] >= self::ORDINARY_PAGE_NON_DECLARED_BOT_PEAK_1_THRESHOLD
				|| $nonDeclaredBotPeak5['requests'] >= self::ORDINARY_PAGE_NON_DECLARED_BOT_PEAK_5_THRESHOLD
				|| $nonDeclaredBotPeak10['requests'] >= self::ORDINARY_PAGE_NON_DECLARED_BOT_PEAK_10_THRESHOLD
			);
			$isWikiOrdinaryDistributed = (
				$data['ordinaryPageRequests'] >= self::ORDINARY_PAGE_REQUEST_THRESHOLD
				&& $ordinaryPageIps >= self::ORDINARY_PAGE_IP_THRESHOLD
				&& $ordinaryPageRatio >= self::ORDINARY_PAGE_IP_RATIO_THRESHOLD
				&& $nonDeclaredBotOrdinaryRequests >= self::ORDINARY_PAGE_NON_DECLARED_BOT_REQUEST_THRESHOLD
				&& $nonDeclaredBotOrdinaryIps >= self::ORDINARY_PAGE_NON_DECLARED_BOT_IP_THRESHOLD
				&& $nonDeclaredBotOrdinaryRatio >= self::ORDINARY_PAGE_NON_DECLARED_BOT_IP_RATIO_THRESHOLD
				&& $hasNonDeclaredBotBurst
			);
			$isWikiDynamicDistributed = (
				$data['dynamicRequests'] >= self::WIKI_DYNAMIC_REQUEST_THRESHOLD
				&& $wikiDynamicIps >= self::WIKI_DYNAMIC_IP_THRESHOLD
			);
			$heavyOrdinaryIpCounts = array_filter(
				$data['ordinaryPageIpRequestCounts'],
				static fn ( int $count ): bool => $count >= self::ORDINARY_PAGE_HEAVY_IP_REQUEST_THRESHOLD
			);
			$heavyOrdinaryRequests = array_sum( $heavyOrdinaryIpCounts );
			$heavyOrdinaryIps = count( $heavyOrdinaryIpCounts );
			$heavyOrdinaryShare = $data['ordinaryPageRequests'] > 0
				? $heavyOrdinaryRequests / $data['ordinaryPageRequests']
				: 0.0;
			$isWikiOrdinaryConcentrated = (
				$heavyOrdinaryRequests >= self::ORDINARY_PAGE_CONCENTRATED_REQUEST_THRESHOLD
				&& $heavyOrdinaryShare >= self::ORDINARY_PAGE_CONCENTRATED_SHARE_THRESHOLD
			);
			$ordinaryIpTenSecondThresholdCounts = $this->getOrdinaryIpTenSecondThresholdCounts( $data );
			$shortBurstThreshold = $serverPressure
				? self::ORDINARY_PAGE_SHORT_BURST_10S_THRESHOLD_WITH_PRESSURE
				: self::ORDINARY_PAGE_SHORT_BURST_10S_THRESHOLD_WITHOUT_PRESSURE;
			$shortBurstIpTemporalDetails = $this->getOrdinaryShortBurstIpDetails(
				$data,
				$shortBurstThreshold
			);
			$heavyOrdinaryIpTemporalDetails = $this->getOrdinaryIpTemporalDetails(
				$data,
				$heavyOrdinaryIpCounts
			);

			if ( $isWikiOrdinaryDistributed ) {
				$issues[] = [
					'type' => 'crawler-wiki-ordinary-distributed',
					'label' => 'Crawler distribué anonyme de pages ordinaires possible',
					'wiki' => $wiki,
					'ordinary' => $data['ordinaryPageRequests'],
					'ordinaryRaw' => $rawOrdinaryPageRequests,
					'fileCacheConfirmed' => $fileCacheConfirmedRequests,
					'ips' => $ordinaryPageIps,
					'ipRatio' => $ordinaryPageRatio,
					'nonDeclaredBotOrdinary' => $nonDeclaredBotOrdinaryRequests,
					'nonDeclaredBotIps' => $nonDeclaredBotOrdinaryIps,
					'nonDeclaredBotIpRatio' => $nonDeclaredBotOrdinaryRatio,
					'singleRequestIps' => $singleOrdinaryPageIps,
					'singleRequestIpShare' => $singleOrdinaryPageIpShare,
					'peak1' => $ordinaryPeak1,
					'peak5' => $ordinaryPeak5,
					'peak10' => $ordinaryPeak10,
					'nonDeclaredBotPeak1' => $nonDeclaredBotPeak1,
					'nonDeclaredBotPeak5' => $nonDeclaredBotPeak5,
					'nonDeclaredBotPeak10' => $nonDeclaredBotPeak10,
					'topUaRefGroup' => $topNonDeclaredBotUaRefGroup,
					'logLines' => array_slice(
						$data['recentOrdinaryPageNonDeclaredBotLines'],
						0,
						self::MAX_MAIL_LINES_PER_WIKI
					),
				];
			}

			foreach ( $data['ordinaryPageDeclaredBotUa'] as $ua => $stats ) {
				if ( $stats['requests'] < $declaredBotOrdinaryThreshold ) {
					continue;
				}

				$ipCount = count( $stats['ips'] );
				$issues[] = [
					'type' => 'crawler-declared-bot-ordinary-heavy',
					'label' => 'Crawler déclaré très actif sur pages ordinaires',
					'wiki' => $wiki,
					'ua' => $ua,
					'ordinary' => $stats['requests'],
					'ordinaryRaw' => $rawOrdinaryPageRequests,
					'fileCacheConfirmed' => $fileCacheConfirmedRequests,
					'ips' => $ipCount,
					'requestsPerIp' => $ipCount > 0 ? $stats['requests'] / $ipCount : 0.0,
					'logLines' => array_slice(
						$stats['lines'],
						0,
						self::MAX_MAIL_LINES_PER_WIKI
					),
				];
			}

			if ( $shortBurstIpTemporalDetails ) {
				$issues[] = [
					'type' => 'crawler-wiki-ordinary-short-burst',
					'label' => 'Burst concentré très rapide de pages ordinaires',
					'wiki' => $wiki,
					'ordinary' => $data['ordinaryPageRequests'],
					'ordinaryRaw' => $rawOrdinaryPageRequests,
					'fileCacheConfirmed' => $fileCacheConfirmedRequests,
					'ips' => count( $shortBurstIpTemporalDetails ),
					'shortBurstThreshold' => $shortBurstThreshold,
					'peak1' => $ordinaryPeak1,
					'peak5' => $ordinaryPeak5,
					'peak10' => $ordinaryPeak10,
					'topUaRefGroup' => $topOrdinaryUaRefGroup,
					'shortBurstIpTemporalDetails' => $shortBurstIpTemporalDetails,
					'logLines' => array_slice(
						$data['recentOrdinaryPageLines'],
						0,
						self::MAX_MAIL_LINES_PER_WIKI
					),
				];
			}

			if ( $isWikiOrdinaryConcentrated ) {
				$issues[] = [
					'type' => 'crawler-wiki-ordinary-concentrated',
					'label' => 'Crawler intensif de pages ordinaires concentré sur des IP très actives',
					'wiki' => $wiki,
					'ordinary' => $data['ordinaryPageRequests'],
					'ordinaryRaw' => $rawOrdinaryPageRequests,
					'fileCacheConfirmed' => $fileCacheConfirmedRequests,
					'heavyRequests' => $heavyOrdinaryRequests,
					'ips' => $heavyOrdinaryIps,
					'ordinaryShare' => $heavyOrdinaryShare,
					'requestsPerIp' => $heavyOrdinaryIps > 0
						? $heavyOrdinaryRequests / $heavyOrdinaryIps
						: 0.0,
					'singleRequestIps' => $singleOrdinaryPageIps,
					'singleRequestIpShare' => $singleOrdinaryPageIpShare,
					'peak1' => $ordinaryPeak1,
					'peak5' => $ordinaryPeak5,
					'peak10' => $ordinaryPeak10,
					'topUaRefGroup' => $topOrdinaryUaRefGroup,
					'ordinaryIpTenSecondThresholdCounts' => $ordinaryIpTenSecondThresholdCounts,
					'heavyOrdinaryIpTemporalDetails' => $heavyOrdinaryIpTemporalDetails,
					'logLines' => array_slice(
						$data['recentOrdinaryPageLines'],
						0,
						self::MAX_MAIL_LINES_PER_WIKI
					),
				];
			}

			if ( $isWikiDynamicDistributed ) {
				$issues[] = [
					'type' => 'crawler-wiki-dynamic-distributed',
					'label' => 'Crawler distribué massif avec User-Agent tournants',
					'wiki' => $wiki,
					'requests' => $data['totalRequests'],
					'dynamic' => $data['dynamicRequests'],
					'ips' => $wikiDynamicIps,
					'logLines' => array_slice(
						$data['recentDynamicLines'],
						0,
						self::MAX_MAIL_LINES_PER_WIKI
					),
				];
			}

			if (
				$data['suspiciousRequests'] >= self::WIKI_SUSPICIOUS_REQUEST_THRESHOLD
				&& $wikiSuspiciousIps >= self::WIKI_SUSPICIOUS_IP_THRESHOLD
			) {
				$issues[] = [
					'type' => 'crawler-rotating-ua',
					'label' => 'Crawler furtif possible avec User-Agent tournants',
					'wiki' => $wiki,
					'requests' => $data['suspiciousRequests'],
					'ips' => $wikiSuspiciousIps,
					'logLines' => array_slice(
						$data['recentSuspiciousLines'],
						0,
						self::MAX_MAIL_LINES_PER_WIKI
					),
				];
			}

			foreach ( $data['apiPostUa'] as $ua => $stats ) {
				$ipCount = count( $stats['ips'] );

				if (
					$stats['requests'] >= self::API_POST_BURST_REQUEST_THRESHOLD
					&& $ipCount >= self::API_POST_BURST_IP_THRESHOLD
				) {
					$issues[] = [
						'type' => 'crawler-api-post-distributed',
						'label' => 'Burst distribué de POST vers /w/api.php',
						'wiki' => $wiki,
						'ua' => $ua,
						'requests' => $stats['requests'],
						'ips' => $ipCount,
						'logLines' => array_slice(
							$stats['lines'],
							0,
							self::MAX_MAIL_LINES_PER_WIKI
						),
					];
				}
			}

			if ( $isWikiDynamicDistributed ) {
				continue;
			}

			foreach ( $data['ua'] as $ua => $stats ) {
				$ipCount = count( $stats['ips'] );

				$isSuspiciousPattern = (
					$stats['suspicious'] >= self::UA_SUSPICIOUS_REQUEST_THRESHOLD
					&& $ipCount >= self::UA_SUSPICIOUS_IP_THRESHOLD
				);

				$isDynamicBurst = (
					$stats['dynamic'] >= self::UA_DYNAMIC_REQUEST_THRESHOLD
					&& $ipCount >= self::UA_DYNAMIC_IP_THRESHOLD
				);

				if ( !$isSuspiciousPattern && !$isDynamicBurst ) {
					continue;
				}

				$issues[] = [
					'type' => 'crawler-ua',
					'label' => 'Crawler distribué possible',
					'wiki' => $wiki,
					'ua' => $ua,
					'requests' => $stats['requests'],
					'dynamic' => $stats['dynamic'],
					'suspicious' => $stats['suspicious'],
					'ips' => $ipCount,
					'examples' => $stats['examples'],
					'logLines' => array_slice(
						$stats['lines'],
						0,
						self::MAX_MAIL_LINES_PER_WIKI
					),
				];
			}
		}

		return $issues;
	}

	private function getBusiestWikis( array $logs, int $limit ): array {
		$counts = [];

		foreach ( $logs as $wiki => $data ) {
			if ( $data['rawTotalRequests'] > 0 ) {
				$counts[$wiki] = $data['rawTotalRequests'];
			}
		}

		arsort( $counts, SORT_NUMERIC );

		return array_slice( array_keys( $counts ), 0, $limit );
	}

	private function buildIssueSignature( array $issues, array $affectedWikis ): string {
		$signatureData = [
			'wikis' => $affectedWikis,
			'issues' => [],
		];

		foreach ( $issues as $issue ) {
			$signatureData['issues'][] = [
				'type' => $issue['type'] ?? '',
				'wiki' => $issue['wiki'] ?? '',
				'ua' => $issue['ua'] ?? '',
				'sourceIp' => $issue['sourceIp'] ?? '',
			];
		}

		return sha1( json_encode( $signatureData, JSON_UNESCAPED_UNICODE ) );
	}

	private function buildAlertSubject(
		array $affectedWikis,
		bool $hasServerIssues,
		bool $serverPressure,
		bool $hasCrawlerIssues
	): string {
		$wikiLabel = $affectedWikis ? implode( ', ', $affectedWikis ) : 'GLOBAL';

		if ( !$hasServerIssues ) {
			return "[Alerte trafic][$wikiLabel] Crawler anormal sans pression serveur";
		}

		if ( $serverPressure && $hasCrawlerIssues ) {
			return "[Alerte serveur][$wikiLabel] Pression serveur et crawler anormal";
		}

		if ( $serverPressure ) {
			return "[Alerte serveur][$wikiLabel] Pression serveur";
		}

		if ( $hasCrawlerIssues ) {
			return "[Alerte serveur][$wikiLabel] Signal serveur récent et crawler anormal";
		}

		return "[Alerte serveur][$wikiLabel] Signal serveur sans pression active";
	}

	private function buildRecoverySubject( array $affectedWikis, string $alertClass ): string {
		$wikiLabel = $affectedWikis ? implode( ', ', $affectedWikis ) : 'GLOBAL';

		if ( $alertClass === 'traffic' ) {
			return "[Retour à la normale][$wikiLabel] Trafic Wikidébats";
		}

		return "[Retour à la normale][$wikiLabel] Serveur Wikidébats";
	}

	private function buildAlertBody(
		array $affectedWikis,
		array $diagnosticWikis,
		array $issues,
		array $server,
		array $serverSnapshot,
		array $logs,
		int $windowMinutes,
		bool $hasServerIssues,
		bool $serverPressure,
		bool $hasCrawlerIssues
	): string {
		$timezone = new DateTimeZone( 'Europe/Paris' );
		$now = new DateTimeImmutable( 'now', $timezone );
		$wikiLabel = $affectedWikis ? implode( ', ', $affectedWikis ) : 'GLOBAL';

		if ( $hasServerIssues ) {
			$body = "Alerte serveur Wikidébats\n";
			$body .= "========================\n\n";
		} else {
			$body = "Alerte trafic Wikidébats\n";
			$body .= "=======================\n\n";
		}

		$body .= "Wiki(s) touché(s) : $wikiLabel\n";

		if ( $diagnosticWikis !== $affectedWikis ) {
			$diagnosticWikiLabel = $diagnosticWikis ? implode( ', ', $diagnosticWikis ) : 'aucun';
			$body .= "Wiki(s) détaillé(s) pour diagnostic : $diagnosticWikiLabel\n";
		}

		$body .= 'Date : ' . $now->format( 'd/m/Y H:i:s T' ) . "\n";
		$body .= "Fenêtre d’analyse : $windowMinutes minutes\n";

		if ( $serverPressure && $hasCrawlerIssues ) {
			$body .= "Qualification : crawler détecté + pression serveur active\n\n";
		} elseif ( $serverPressure ) {
			$body .= "Qualification : pression serveur active détectée\n\n";
		} elseif ( $hasServerIssues && $hasCrawlerIssues ) {
			$body .= "Qualification : signal serveur récent + crawler détecté — aucune pression active au moment du relevé\n\n";
		} elseif ( $hasServerIssues ) {
			$body .= "Qualification : signal serveur détecté — aucune pression active au moment du relevé\n\n";
		} else {
			$body .= "Qualification : crawler détecté — aucune pression serveur détectée par les seuils\n\n";
		}

		$body .= "État du serveur\n";
		$body .= "---------------\n\n";
		$body .= $this->formatApacheSummary( $server );

		if ( $server['apacheStatusAvailable'] ) {
			$body .= ' (pression active à partir de ' . self::APACHE_BUSY_PRESSURE_THRESHOLD;
			$body .= " workers occupés)\n";
		} else {
			$body .= " (mod_status indisponible : total informatif seulement)\n";
		}
		$body .= "Connexions HTTPS établies : {$server['https']}";
		$body .= ' (alerte à partir de ' . self::HTTPS_ALERT_THRESHOLD . ")\n";
		$body .= 'PHP-FPM webmaster : ' . $this->formatPhpFpmSummary( $server ) . "\n";

		if ( $server['phpFpmStatusAvailable'] ) {
			$body .= 'Seuil actifs : ' . self::PHP_FPM_ACTIVE_ALERT_THRESHOLD;
			$body .= ' | seuil file : ' . self::PHP_FPM_QUEUE_ALERT_THRESHOLD . "\n\n";
		} else {
			$body .= 'Statut détaillé indisponible : seuil de secours sur le total = ';
			$body .= self::PHP_FPM_FALLBACK_TOTAL_ALERT_THRESHOLD . "\n\n";
		}

		if ( $serverSnapshot ) {
			$body .= $this->buildServerSnapshotDiagnostics( $serverSnapshot );
		}

		$body .= $hasServerIssues ? "Anomalies détectées\n" : "Anomalies de trafic détectées\n";
		$body .= $hasServerIssues ? "-------------------\n\n" : "-----------------------------\n\n";

		foreach ( $issues as $issue ) {
			$body .= '- ' . $issue['label'];

			if ( isset( $issue['wiki'] ) ) {
				$body .= ' [' . $issue['wiki'] . ']';
			}

			$body .= "\n";

			if ( isset( $issue['value'] ) ) {
				$body .= "\tValeur : {$issue['value']} / seuil : {$issue['threshold']}\n";
			}

			if ( isset( $issue['previousValue'] ) ) {
				$body .= "\tValeur précédente : {$issue['previousValue']}\n";
			}

			if ( isset( $issue['requests'] ) ) {
				$body .= "\tRequêtes : {$issue['requests']}\n";
			}

			if ( isset( $issue['ordinary'] ) ) {
				if ( isset( $issue['ordinaryRaw'] ) ) {
					$body .= "\tPages ordinaires brutes : {$issue['ordinaryRaw']}\n";
					$body .= "\tHits file cache confirmés : {$issue['fileCacheConfirmed']}\n";
					$body .= "\tPages ordinaires retenues pour la détection : {$issue['ordinary']}\n";
				} else {
					$body .= "\tPages ordinaires : {$issue['ordinary']}\n";
				}
			}

			if ( isset( $issue['ipRatio'] ) ) {
				$body .= "\tRatio IP/page : " . number_format( $issue['ipRatio'], 2, ',', '' ) . "\n";
			}

			if ( isset( $issue['nonDeclaredBotOrdinary'] ) ) {
				$body .= "\tPages ordinaires hors UA se déclarant comme bots : {$issue['nonDeclaredBotOrdinary']}\n";
				$body .= "\tIP correspondantes : {$issue['nonDeclaredBotIps']}\n";
				$body .= "\tRatio IP/page hors bots déclarés : ";
				$body .= number_format( $issue['nonDeclaredBotIpRatio'], 2, ',', '' ) . "\n";
			}

			if ( isset( $issue['singleRequestIps'] ) ) {
				$body .= "\tIP avec exactement 1 page ordinaire : {$issue['singleRequestIps']}";

				if ( isset( $issue['singleRequestIpShare'] ) ) {
					$body .= ' (' . number_format( $issue['singleRequestIpShare'] * 100, 1, ',', '' ) . ' %)';
				}

				$body .= "\n";
			}

			foreach ( [ 1 => 'peak1', 5 => 'peak5', 10 => 'peak10' ] as $seconds => $peakKey ) {
				if ( empty( $issue[$peakKey] ) ) {
					continue;
				}

				$peak = $issue[$peakKey];
				$body .= "\tPic sur {$seconds} s : {$peak['requests']} requête(s)";
				$body .= " | {$peak['ips']} IP\n";
			}

			foreach (
				[ 1 => 'nonDeclaredBotPeak1', 5 => 'nonDeclaredBotPeak5', 10 => 'nonDeclaredBotPeak10' ]
				as $seconds => $peakKey
			) {
				if ( empty( $issue[$peakKey] ) ) {
					continue;
				}

				$peak = $issue[$peakKey];
				$body .= "\tPic hors bots déclarés sur {$seconds} s : {$peak['requests']} requête(s)";
				$body .= " | {$peak['ips']} IP\n";
			}

			if ( !empty( $issue['topUaRefGroup'] ) ) {
				$group = $issue['topUaRefGroup'];
				$body .= "\tPrincipal couple UA + Referer : {$group['requests']} requête(s)";
				$body .= ' | ' . count( $group['ips'] ) . " IP\n";
				$body .= "\t\tUA : {$group['ua']}\n";
				$body .= "\t\tReferer : " . ( $group['referrer'] !== '' ? $group['referrer'] : '(vide)' ) . "\n";
			}

			if ( isset( $issue['heavyRequests'] ) ) {
				$body .= "\tRequêtes du groupe d’IP très actives : {$issue['heavyRequests']}\n";
			}

			if ( isset( $issue['ordinaryShare'] ) ) {
				$body .= "\tPart des pages ordinaires portée par ce groupe : ";
				$body .= number_format( $issue['ordinaryShare'] * 100, 1, ',', '' ) . " %\n";
			}

			if ( isset( $issue['requestsPerIp'] ) ) {
				$body .= "\tMoyenne requêtes/IP dans ce groupe : ";
				$body .= number_format( $issue['requestsPerIp'], 1, ',', '' ) . "\n";
			}

			if ( isset( $issue['ordinaryIpTenSecondThresholdCounts'] ) ) {
				$thresholdCounts = $issue['ordinaryIpTenSecondThresholdCounts'];
				$body .= "\tIP dépassant 5 / 8 / 10 pages ordinaires sur 10 s : ";
				$body .= (int)( $thresholdCounts['over5'] ?? 0 ) . ' / ';
				$body .= (int)( $thresholdCounts['over8'] ?? 0 ) . ' / ';
				$body .= (int)( $thresholdCounts['over10'] ?? 0 ) . "\n";
			}

			if ( !empty( $issue['heavyOrdinaryIpTemporalDetails'] ) ) {
				$body .= "\tRythme individuel des IP très actives :\n";

				foreach ( $issue['heavyOrdinaryIpTemporalDetails'] as $detail ) {
					$body .= "\t\t{$detail['ip']} : {$detail['requests']} pages ordinaires\n";
					$body .= "\t\t\tPic 1 s : " . $this->formatSingleIpPeak( $detail['peak1'] ) . "\n";
					$body .= "\t\t\tPic 5 s : " . $this->formatSingleIpPeak( $detail['peak5'] ) . "\n";
					$body .= "\t\t\tPic 10 s : " . $this->formatSingleIpPeak( $detail['peak10'] ) . "\n";
				}
			}

			if ( isset( $issue['shortBurstThreshold'] ) ) {
				$body .= "\tSeuil du burst court : {$issue['shortBurstThreshold']} pages ordinaires / 10 s / IP\n";
			}

			if ( !empty( $issue['shortBurstIpTemporalDetails'] ) ) {
				$body .= "\tIP ayant franchi le seuil de burst court :\n";

				foreach ( $issue['shortBurstIpTemporalDetails'] as $detail ) {
					$body .= "\t\t{$detail['ip']} : {$detail['requests']} pages ordinaires dans la fenêtre\n";
					$body .= "\t\t\tPic 1 s : " . $this->formatSingleIpPeak( $detail['peak1'] ) . "\n";
					$body .= "\t\t\tPic 5 s : " . $this->formatSingleIpPeak( $detail['peak5'] ) . "\n";
					$body .= "\t\t\tPic 10 s : " . $this->formatSingleIpPeak( $detail['peak10'] ) . "\n";
				}
			}

			if ( isset( $issue['sourceIp'] ) ) {
				$body .= "\tIP source : {$issue['sourceIp']}\n";
			}

			if ( isset( $issue['totalRequestsFromIp'] ) ) {
				$body .= "\tRequêtes totales depuis cette IP : {$issue['totalRequestsFromIp']}\n";
			}

			if ( isset( $issue['scanRequests'] ) ) {
				$body .= "\tRequêtes de scan reconnues : {$issue['scanRequests']}\n";
			}

			if ( isset( $issue['distinctUserAgents'] ) ) {
				$body .= "\tUser-Agent distincts depuis cette IP : {$issue['distinctUserAgents']}\n";
			}

			if ( isset( $issue['declaredBotRequests'] ) ) {
				$body .= "\tRequêtes avec UA se déclarant comme bot : {$issue['declaredBotRequests']}\n";
			}

			if ( isset( $issue['declaredBotUaCount'] ) ) {
				$body .= "\tUA de bots déclarés distincts : {$issue['declaredBotUaCount']}\n";
			}

			if ( !empty( $issue['scanTypes'] ) ) {
				$body .= "\tTypes de scan :\n";

				foreach ( $issue['scanTypes'] as $type => $count ) {
					$body .= "\t\t$count requête(s) | $type\n";
				}
			}

			if ( !empty( $issue['declaredBotUaExamples'] ) ) {
				$body .= "\tUA de bots revendiqués les plus utilisés :\n";

				foreach ( $issue['declaredBotUaExamples'] as $ua => $count ) {
					$body .= "\t\t$count requête(s) | $ua\n";
				}
			}

			foreach ( [ 1 => 'ipPeak1', 5 => 'ipPeak5', 10 => 'ipPeak10' ] as $seconds => $peakKey ) {
				if ( !isset( $issue[$peakKey] ) ) {
					continue;
				}

				$body .= "\tPic toutes requêtes depuis cette IP sur {$seconds} s : ";
				$body .= $this->formatSingleIpPeak( $issue[$peakKey] ) . "\n";
			}

			if ( isset( $issue['dynamic'] ) ) {
				$body .= "\tRequêtes dynamiques : {$issue['dynamic']}\n";
			}

			if ( isset( $issue['suspicious'] ) ) {
				$body .= "\tRequêtes très suspectes : {$issue['suspicious']}\n";
			}

			if ( isset( $issue['ips'] ) ) {
				$body .= "\tIP différentes : {$issue['ips']}\n";
			}

			if ( isset( $issue['ua'] ) ) {
				$body .= "\tUser-Agent : {$issue['ua']}\n";
			}

			if ( !empty( $issue['examples'] ) ) {
				$body .= "\tExemples d’URL :\n";

				foreach ( $issue['examples'] as $example ) {
					$body .= "\t\t$example\n";
				}
			}

			if ( !empty( $issue['logLines'] ) ) {
				$body .= "\tLignes de requêtes associées :\n";

				foreach ( $issue['logLines'] as $logLine ) {
					$body .= "\t\t$logLine\n";
				}
			}

			$body .= "\n";
		}

		if ( $serverPressure ) {
			$shortBurstIssues = array_values( array_filter(
				$issues,
				static fn ( array $issue ): bool => ( $issue['type'] ?? '' ) === 'crawler-wiki-ordinary-short-burst'
			) );
			$loadPhpCorrelations = $this->getLoadPhpPressureCorrelations( $logs );

			if ( $shortBurstIssues || $loadPhpCorrelations ) {
				$body .= "Corrélation trafic / pression serveur\n";
				$body .= "-------------------------------------\n\n";

				if ( $shortBurstIssues ) {
					$body .= "Au moins un burst très rapide de pages ordinaires est observé dans la même fenêtre ";
					$body .= "qu’une pression serveur. Cette coïncidence temporelle ne démontre pas à elle seule un lien causal.\n";

					foreach ( $shortBurstIssues as $shortBurstIssue ) {
						$details = $shortBurstIssue['shortBurstIpTemporalDetails'] ?? [];
						$topDetail = $details[0] ?? null;

						if ( !$topDetail ) {
							continue;
						}

						$body .= "\t{$shortBurstIssue['wiki']} : {$topDetail['ip']} | pic 10 s = ";
						$body .= (int)( $topDetail['peak10']['requests'] ?? 0 ) . " page(s) ordinaire(s)\n";
					}

					$body .= "\n";
				}

				if ( $loadPhpCorrelations ) {
					$body .= "Un burst ResourceLoader /w/load.php est observé dans la même fenêtre qu’une pression serveur. ";
					$body .= "Ce trafic peut être produit par un navigateur légitime, notamment en mode debug ResourceLoader. ";
					$body .= "La concomitance avec la pression PHP-FPM en fait un candidat plausible, ";
					$body .= "sans indiquer à elle seule un trafic malveillant ni démontrer un lien causal.\n";

					foreach ( $loadPhpCorrelations as $correlation ) {
						$body .= "\t{$correlation['wiki']} : {$correlation['requests']} requête(s) /w/load.php";
						$body .= " | {$correlation['ips']} IP";

						if ( $correlation['singleIp'] !== null ) {
							$body .= " | IP={$correlation['singleIp']}";
						}

						$body .= " | pics 1s={$correlation['peak1']['requests']}";
						$body .= ", 5s={$correlation['peak5']['requests']}";
						$body .= ", 10s={$correlation['peak10']['requests']}";

						if ( $correlation['debugRequests'] > 0 ) {
							$body .= " | debug={$correlation['debugRequests']}";
							if ( $correlation['debugValues'] ) {
								$debugParts = [];
								foreach ( $correlation['debugValues'] as $value => $count ) {
									$debugParts[] = "$value:$count";
								}
								$body .= ' (' . implode( ', ', $debugParts ) . ')';
							}
						}

						$body .= "\n";
					}

					$body .= "\n";
				}
			}
		}

		$body .= $this->buildTrafficSummary( $logs );
		$body .= $this->buildWikiDiagnostics( $diagnosticWikis, $logs );

		$body .= "\nBloc à transmettre pour analyse\n";
		$body .= "===============================\n\n";
		$body .= "Le bloc « Diagnostic détaillé » ci-dessus contient les informations ";
		$body .= "nécessaires pour analyser le crawler et adapter les règles Cloudflare ";
		$body .= "sans devoir se reconnecter au serveur.\n";

		return $body;
	}

	private function getLoadPhpPressureCorrelations( array $logs ): array {
		$correlations = [];

		foreach ( $logs as $wiki => $data ) {
			$requests = (int)( $data['trafficBucketCounts']['load'] ?? 0 );
			$ips = $data['trafficBucketIps']['load'] ?? [];
			$secondCounts = $data['trafficBucketSecondCounts']['load'] ?? [];
			$secondIps = $data['trafficBucketSecondIps']['load'] ?? [];
			$peak1 = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, 1 );
			$peak5 = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, 5 );
			$peak10 = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, 10 );

			if (
				$requests < self::LOAD_PHP_PRESSURE_REQUEST_THRESHOLD
				|| (int)( $peak10['requests'] ?? 0 ) < self::LOAD_PHP_PRESSURE_PEAK_10_THRESHOLD
			) {
				continue;
			}

			$debugValues = $data['loadPhpDebugValues'] ?? [];
			arsort( $debugValues, SORT_NUMERIC );
			$singleIp = count( $ips ) === 1 ? (string)array_key_first( $ips ) : null;
			$correlations[] = [
				'wiki' => $wiki,
				'requests' => $requests,
				'ips' => count( $ips ),
				'singleIp' => $singleIp,
				'peak1' => $peak1,
				'peak5' => $peak5,
				'peak10' => $peak10,
				'debugRequests' => (int)( $data['loadPhpDebugRequests'] ?? 0 ),
				'debugIps' => count( $data['loadPhpDebugIps'] ?? [] ),
				'debugValues' => $debugValues,
			];
		}

		usort(
			$correlations,
			static fn ( array $a, array $b ): int => $b['peak10']['requests'] <=> $a['peak10']['requests']
		);

		return $correlations;
	}

	private function buildServerSnapshotDiagnostics( array $snapshot ): string {
		$body = "Instantané au déclenchement\n";
		$body .= "---------------------------\n\n";

		$body .= "Connexions HTTPS actuellement ouvertes\n";
		$body .= "---------------------------------------\n\n";

		if ( !empty( $snapshot['httpsStates'] ) ) {
			$body .= "États TCP :\n";

			foreach ( $snapshot['httpsStates'] as $state => $count ) {
				$body .= "	$state : $count\n";
			}
		} else {
			$body .= "États TCP : indisponibles\n";
		}

		$httpsTopIps = $snapshot['httpsTopIps'] ?? [];
		$body .= 'IP distinctes avec connexion HTTPS établie : ' . count( $httpsTopIps ) . "\n";

		if ( $httpsTopIps ) {
			$body .= "IP ayant le plus de connexions établies :\n";
			$shown = 0;

			foreach ( $httpsTopIps as $ip => $count ) {
				$body .= "	$count connexion(s) | $ip\n";
				$shown++;

				if ( $shown >= self::MAX_SNAPSHOT_IPS ) {
					break;
				}
			}
		}

		$body .= "\nApache\n";
		$body .= "------\n\n";
		$apacheStatus = $snapshot['apacheStatus'] ?? [];

		if ( isset( $apacheStatus['BusyWorkers'] ) || isset( $apacheStatus['IdleWorkers'] ) ) {
			$body .= 'Workers occupés (mod_status) : ' . ( $apacheStatus['BusyWorkers'] ?? '?' ) . "\n";
			$body .= 'Workers inactifs (mod_status) : ' . ( $apacheStatus['IdleWorkers'] ?? '?' ) . "\n";
		} else {
			$body .= "Workers occupés/inactifs (mod_status) : indisponible\n";
		}

		$body .= 'États OS des processus Apache : ';
		$body .= $this->formatCountMap( $snapshot['apacheProcessStates'] ?? [] ) . "\n";

		$scoreboardStates = $snapshot['apacheScoreboardStates'] ?? [];

		if ( $scoreboardStates ) {
			$body .= 'Scoreboard mod_status : ' . $this->formatCountMap( $scoreboardStates ) . "\n";
			$body .= "Légende scoreboard : _=attente, S=démarrage, R=lecture, W=réponse, K=keep-alive, ";
			$body .= "D=DNS, C=fermeture, L=journalisation, G=fin gracieuse, I=nettoyage, .=slot libre\n";
		}

		$activeWorkerCount = (int)( $snapshot['apacheActiveWorkerCount'] ?? 0 );
		$activeWorkers = $snapshot['apacheActiveWorkers'] ?? [];
		$activeVhosts = $snapshot['apacheActiveVhosts'] ?? [];
		$activeGroups = $snapshot['apacheActiveRequestGroups'] ?? [];

		if ( $activeWorkerCount > 0 ) {
			$body .= "Workers Apache actifs observés dans la table mod_status : $activeWorkerCount\n";
		}

		if ( $activeVhosts ) {
			$body .= "Workers Apache actifs par vhost :\n";

			foreach ( $activeVhosts as $vhost ) {
				$modes = $this->formatCountMap( $vhost['modes'] ?? [] );
				$clientCount = count( $vhost['clients'] ?? [] );
				$body .= "\t{$vhost['count']} worker(s) | wiki={$vhost['wiki']} | {$vhost['vhost']}";
				$body .= " | modes=$modes | clients=$clientCount\n";
			}
		}

		if ( $activeGroups ) {
			$body .= "Requêtes Apache en cours — regroupées par vhost et chemin :\n";

			foreach ( $activeGroups as $group ) {
				$modes = $this->formatCountMap( $group['modes'] ?? [] );
				$clientCount = count( $group['clients'] ?? [] );
				$method = $group['method'] !== '' ? $group['method'] . ' ' : '';
				$body .= "\t{$group['count']} worker(s) | wiki={$group['wiki']} | {$group['vhost']} | ";
				$body .= $method . $group['path'];
				$body .= " | modes=$modes | clients=$clientCount\n";
			}
		}

		if ( $activeWorkers ) {
			$body .= "Échantillon des workers Apache actifs (triés par SS décroissant) :\n";

			foreach ( $activeWorkers as $worker ) {
				$workerWiki = $this->apacheVhostToWikiLabel( (string)$worker['vhost'] );
				$body .= "\tM={$worker['mode']}";
				$body .= " | Srv={$worker['srv']} | PID={$worker['pid']}";
				$body .= " | SS={$worker['ss']} | Req={$worker['req']}";
				$body .= " | client={$worker['client']} | wiki=$workerWiki | vhost={$worker['vhost']}";
				$body .= " | {$worker['request']}\n";
			}

			if ( $activeWorkerCount > count( $activeWorkers ) ) {
				$body .= "\t… " . ( $activeWorkerCount - count( $activeWorkers ) );
				$body .= " worker(s) actif(s) supplémentaire(s) non affiché(s)\n";
			}
		} elseif ( !empty( $snapshot['apacheWorkerTableAvailable'] ) ) {
			$body .= "Table détaillée des workers Apache : aucune ligne active exploitable.\n";
		} else {
			$body .= "Table détaillée des workers Apache : indisponible.\n";
		}

		$body .= "\nPHP-FPM webmaster_php\n";
		$body .= "---------------------\n\n";
		$phpStatus = $snapshot['phpFpmStatus'] ?? [];

		if ( $phpStatus ) {
			$labels = [
				'activeProcesses' => 'Processus actifs',
				'idleProcesses' => 'Processus inactifs',
				'totalProcesses' => 'Processus totaux',
				'maxActiveProcesses' => 'Maximum de processus actifs',
				'maxChildrenReached' => 'Max children reached',
				'slowRequests' => 'Requêtes lentes',
				'listenQueue' => 'File d’attente actuelle',
				'maxListenQueue' => 'File d’attente maximale',
			];

			foreach ( $labels as $key => $label ) {
				if ( array_key_exists( $key, $phpStatus ) ) {
					$body .= "$label : {$phpStatus[$key]}\n";
				}
			}
		} else {
			$body .= "Statut détaillé PHP-FPM : indisponible (pm.status_path non accessible)\n";
		}

		$body .= 'États OS des workers PHP-FPM : ';
		$body .= $this->formatCountMap( $snapshot['phpFpmProcessStates'] ?? [] ) . "\n";

		if ( !empty( $snapshot['phpFpmTopWorkers'] ) ) {
			$body .= "Échantillon des workers PHP-FPM (triés par CPU) :\n";

			foreach ( $snapshot['phpFpmTopWorkers'] as $worker ) {
				$body .= "	$worker\n";
			}
		}

		$body .= "\n";

		return $body;
	}

	private function formatCountMap( array $counts ): string {
		if ( !$counts ) {
			return 'indisponible';
		}

		$parts = [];

		foreach ( $counts as $key => $count ) {
			$parts[] = "$key=$count";
		}

		return implode( ', ', $parts );
	}

	private function buildTrafficSummary( array $logs ): string {
		$body = "Trafic récent par wiki\n";
		$body .= "----------------------\n\n";

		$traffic = [];

		foreach ( $logs as $wiki => $data ) {
			$traffic[$wiki] = $data['rawTotalRequests'];
		}

		arsort( $traffic, SORT_NUMERIC );

		foreach ( $traffic as $wiki => $rawCount ) {
			$real = $logs[$wiki];
			$data = $real['legacyTraffic'] ?? $real;
			$body .= "$wiki : {$data['totalRequests']} requêtes analysées";
			$body .= " | brutes=$rawCount";
			$body .= " | internes ignorées={$data['internalRequests']}";
			$allIpCount = count( $data['allIps'] );
			$requestsPerIp = $allIpCount > 0 ? $data['totalRequests'] / $allIpCount : 0.0;
			$body .= ' | IP=' . $allIpCount;
			$body .= ' | req/IP=' . number_format( $requestsPerIp, 1, ',', '' );
			$body .= " | pages={$data['pageRequests']}";
			$body .= " | ordinaires GET={$data['ordinaryPageRequests']}";
			$body .= " | HEAD ordinaires={$data['ordinaryHeadRequests']}";
			$body .= " | file cache confirmés={$data['ordinaryPageFileCacheConfirmedRequests']}";
			$body .= ' | hors file cache=' . max(
				0,
				$data['ordinaryPageRequests'] - $data['ordinaryPageFileCacheConfirmedRequests']
			);
			$body .= " | bots déclarés={$data['ordinaryPageDeclaredBotRequests']}";
			$body .= " | autres UA={$data['ordinaryPageNonDeclaredBotRequests']}";
			$body .= " | dynamiques={$data['dynamicRequests']}";
			$loadPhpRequests = (int)( $data['trafficBucketCounts']['load'] ?? 0 );
			$loadPhpDebugRequests = (int)( $data['loadPhpDebugRequests'] ?? 0 );
			$body .= ' | load.php=' . $loadPhpRequests;

			if ( $loadPhpDebugRequests > 0 ) {
				$body .= " (debug=$loadPhpDebugRequests)";
			}

			$body .= " | rejets 418={$data['fastRejectedRequests']}";
			$body .= " | HTTP 429={$data['http429Requests']}";
			$body .= ' | IP dynamiques=' . count( $data['dynamicIps'] );
			$body .= " | GET API={$data['apiGetRequests']}";
			$body .= " | POST API={$data['apiPostRequests']}";
			$body .= " | très suspectes={$data['suspiciousRequests']}\n";
			$body .= "$wiki — trafic réel : dynamiques={$real['dynamicTotalRequests']} ; POST API={$real['apiPostTotalRequests']} ; POST internes confirmés={$real['confirmedInternalApiPostRequests']} ; dynamiques externes ou indéterminées={$real['externalDynamicRequests']} ; HTTP 500={$real['http500TotalRequests']}\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildWikiDiagnostics( array $affectedWikis, array $logs ): string {
		if ( !$affectedWikis ) {
			return '';
		}

		$body = "Diagnostic détaillé\n";
		$body .= "===================\n\n";

		foreach ( $affectedWikis as $wiki ) {
			if ( !isset( $logs[$wiki] ) ) {
				continue;
			}

			$real = $logs[$wiki];
			$data = $real['legacyTraffic'] ?? $real;

			$body .= "### $wiki ###\n\n";
			$body .= "Requêtes brutes : {$data['rawTotalRequests']}\n";
			$body .= "Requêtes internes ignorées : {$data['internalRequests']}\n";
			$body .= "Requêtes analysées : {$data['totalRequests']}\n";
			$allIpCount = count( $data['allIps'] );
			$ordinaryIpCount = count( $data['ordinaryPageIps'] );
			$body .= 'IP distinctes sur le trafic analysé : ' . $allIpCount . "\n";
			$body .= 'Ratio requêtes/IP : ';
			$body .= $allIpCount > 0
				? number_format( $data['totalRequests'] / $allIpCount, 2, ',', '' )
				: '0';
			$body .= "\n";
			$body .= "Requêtes de pages : {$data['pageRequests']}\n";
			$body .= "Pages ordinaires GET : {$data['ordinaryPageRequests']}\n";
			$body .= "Pages ordinaires HEAD : {$data['ordinaryHeadRequests']}\n";
			$body .= 'IP distinctes sur HEAD ordinaires : ' . count( $data['ordinaryHeadIps'] ) . "\n";
			$fileCacheConfirmed = (int)( $data['ordinaryPageFileCacheConfirmedRequests'] ?? 0 );
			$fileCacheCandidateRequests = max( 0, $data['ordinaryPageRequests'] - $fileCacheConfirmed );
			$body .= "Hits file cache confirmés : $fileCacheConfirmed\n";
			$body .= 'IP distinctes sur hits file cache confirmés : ';
			$body .= count( $data['ordinaryPageFileCacheConfirmedIps'] ?? [] ) . "\n";
			$body .= "Pages ordinaires non confirmées file cache : $fileCacheCandidateRequests\n";
			$body .= "Note : un hit file cache n’est confirmé que si le fichier existait avant la requête et si sa taille correspond exactement aux octets servis.\n";
			$body .= 'IP distinctes sur pages ordinaires : ' . $ordinaryIpCount . "\n";
			$body .= 'Ratio pages ordinaires/IP : ';
			$body .= $ordinaryIpCount > 0
				? number_format( $data['ordinaryPageRequests'] / $ordinaryIpCount, 2, ',', '' )
				: '0';
			$body .= "\n";
			$declaredBotOrdinary = $data['ordinaryPageDeclaredBotRequests'];
			$declaredBotOrdinaryShare = $data['ordinaryPageRequests'] > 0
				? $declaredBotOrdinary / $data['ordinaryPageRequests']
				: 0.0;
			$nonDeclaredBotOrdinary = $data['ordinaryPageNonDeclaredBotRequests'];
			$nonDeclaredBotOrdinaryIps = count( $data['ordinaryPageNonDeclaredBotIps'] );
			$body .= "Pages ordinaires — UA se déclarant comme bots : $declaredBotOrdinary";
			$body .= ' (' . number_format( $declaredBotOrdinaryShare * 100, 1, ',', '' ) . " %)\n";
			$body .= 'IP distinctes — UA se déclarant comme bots : ';
			$body .= count( $data['ordinaryPageDeclaredBotIps'] ) . "\n";
			$body .= "Pages ordinaires — autres UA : $nonDeclaredBotOrdinary\n";
			$body .= "IP distinctes — autres UA : $nonDeclaredBotOrdinaryIps\n";
			$body .= 'Ratio pages ordinaires/IP — autres UA : ';
			$body .= $nonDeclaredBotOrdinaryIps > 0
				? number_format( $nonDeclaredBotOrdinary / $nonDeclaredBotOrdinaryIps, 2, ',', '' )
				: '0';
			$body .= "\n";
			$body .= "Requêtes dynamiques : {$data['dynamicRequests']}\n";
			$body .= 'IP distinctes sur requêtes dynamiques : ' . count( $data['dynamicIps'] ) . "\n";
			$body .= "Rejets rapides HTTP 418 : {$data['fastRejectedRequests']}\n";
			$body .= 'IP distinctes sur rejets HTTP 418 : ' . count( $data['fastRejectedIps'] ) . "\n";
			$body .= "Réponses HTTP 429 observées à l’origine : {$data['http429Requests']}\n";
			$body .= 'IP distinctes sur HTTP 429 : ' . count( $data['http429Ips'] ) . "\n";
			$body .= "GET vers /w/api.php : {$data['apiGetRequests']}\n";
			$body .= 'IP distinctes sur GET API : ' . count( $data['apiGetIps'] ) . "\n";
			$body .= "POST vers /w/api.php : {$data['apiPostRequests']}\n";
			$body .= "Requêtes très suspectes : {$data['suspiciousRequests']}\n";
			$body .= 'IP distinctes sur requêtes très suspectes : ';
			$body .= count( $data['suspiciousIps'] ) . "\n\n";

			$body .= "Trafic réel (sans exclusion UA/IP) : {$real['rawTotalRequests']}\n";
			$body .= "Dynamiques totales : {$real['dynamicTotalRequests']} ; externes ou indéterminées : {$real['externalDynamicRequests']}\n";
			$body .= "API GET totaux : {$real['apiGetTotalRequests']} ; POST totaux : {$real['apiPostTotalRequests']} ; POST externes ou indéterminés : {$real['externalApiPostRequests']}\n";
			$body .= "POST internes confirmés : {$real['confirmedInternalApiPostRequests']} ; UA revendiqués (non probants) : {$real['claimedInternalApiPostRequests']}\n";
			$body .= "HTTP 500 réels : {$real['http500TotalRequests']} ; POST internes confirmés HTTP 500 : {$real['confirmedInternalApiPostHttp500']}\n";
			$body .= "CPU estimé des POST internes confirmés (microsecondes) : {$real['confirmedInternalApiPostCpuUsec']}\n";
			$body .= "Très suspectes externes ou indéterminées : {$real['externalSuspiciousRequests']}\n";
			$body .= $this->buildAllTrafficDiagnostics( $real );
			$body .= $this->buildFastRejectDiagnostics( $data );
			$body .= $this->buildHttp429Diagnostics( $data );
			$body .= $this->buildTopUserAgents( $real['crawlTraffic'] ?? $real );
			$body .= $this->buildTopDynamicUrls( $data );
			$body .= $this->buildRelevantLogLines( $data );
		}

		return $body;
	}

	private function buildAllTrafficDiagnostics( array $data ): string {
		$body = "Méthodes HTTP\n";
		$body .= "-------------\n\n";

		$methods = $data['methods'];
		arsort( $methods, SORT_NUMERIC );

		if ( !$methods ) {
			$body .= "Aucune méthode HTTP disponible.\n\n";
		} else {
			foreach ( $methods as $method => $count ) {
				$body .= "$method : $count\n";
			}

			$body .= "\n";
		}

		$body .= "Codes HTTP\n";
		$body .= "----------\n\n";

		$statuses = $data['statuses'];
		arsort( $statuses, SORT_NUMERIC );

		if ( !$statuses ) {
			$body .= "Aucun code HTTP disponible.\n\n";
		} else {
			foreach ( $statuses as $status => $count ) {
				$body .= "$status : $count\n";
			}

			$body .= "\n";
		}

		$body .= $this->buildAllRequestTemporalDiagnostics( $data );
		$body .= $this->buildTopAllUserAgents( $data );
		$body .= $this->buildTopPaths( $data );
		$body .= $this->buildTopIps( $data );
		$body .= $this->buildSecurityDiagnostics( $data );
		$body .= $this->buildTopOrdinaryPageIps( $data );
		$body .= $this->buildOrdinaryPageBehaviorDiagnostics( $data );
		$body .= $this->buildOrdinaryHeadDiagnostics( $data );
		$body .= $this->buildApiGetDiagnostics( $data );
		$body .= $this->buildApiPostDiagnostics( $data );

		return $body;
	}


	private function buildAllRequestTemporalDiagnostics( array $data ): string {
		$body = "Activité temporelle — toutes les requêtes\n";
		$body .= "------------------------------------------\n\n";
		$allSecondCounts = $data['allSecondCounts'] ?? [];
		$allSecondIps = $data['allSecondIps'] ?? [];

		foreach ( [ 1, 5, 10 ] as $seconds ) {
			$peak = $this->getOrdinaryPageWindowPeak( $allSecondCounts, $allSecondIps, $seconds );
			$body .= $this->formatTemporalPeakLine( "Toutes requêtes — pic {$seconds} s", $peak );
		}

		$body .= "\nPar type de chemin\n";
		$body .= "------------------\n\n";
		$bucketOrder = [
			'ordinary-wiki',
			'special',
			'index',
			'api',
			'load',
			'images',
			'resources',
			'other',
		];

		foreach ( $bucketOrder as $bucket ) {
			$total = (int)( $data['trafficBucketCounts'][$bucket] ?? 0 );
			$ips = count( $data['trafficBucketIps'][$bucket] ?? [] );
			$secondCounts = $data['trafficBucketSecondCounts'][$bucket] ?? [];
			$secondIps = $data['trafficBucketSecondIps'][$bucket] ?? [];
			$peak1 = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, 1 );
			$peak5 = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, 5 );
			$peak10 = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, 10 );
			$body .= $this->trafficBucketLabel( $bucket ) . " : $total requête(s) | $ips IP";
			$body .= " | pics 1s={$peak1['requests']}, 5s={$peak5['requests']}, 10s={$peak10['requests']}\n";
		}

		$body .= "\nPar code HTTP — pics temporels\n";
		$body .= "------------------------------\n\n";

		foreach ( [ '200', '304', '418', '429' ] as $status ) {
			$total = (int)( $data['statuses'][$status] ?? 0 );
			$secondCounts = $data['statusSecondCounts'][$status] ?? [];
			$secondIps = $data['statusSecondIps'][$status] ?? [];
			$peak1 = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, 1 );
			$peak5 = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, 5 );
			$peak10 = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, 10 );
			$body .= "HTTP $status : $total requête(s)";
			$body .= " | pics 1s={$peak1['requests']}, 5s={$peak5['requests']}, 10s={$peak10['requests']}\n";
		}

		$body .= "\nSecondes les plus actives — tout le trafic\n";
		$body .= "-----------------------------------------\n\n";
		$topSeconds = $allSecondCounts;
		arsort( $topSeconds, SORT_NUMERIC );
		$shown = 0;

		foreach ( $topSeconds as $second => $count ) {
			$time = ( new DateTimeImmutable( '@' . $second ) )
				->setTimezone( new DateTimeZone( 'Europe/Paris' ) );
			$parts = [];

			foreach ( $bucketOrder as $bucket ) {
				$bucketCount = (int)( $data['trafficBucketSecondCounts'][$bucket][$second] ?? 0 );

				if ( $bucketCount > 0 ) {
					$parts[] = $this->trafficBucketLabel( $bucket ) . '=' . $bucketCount;
				}
			}

			$body .= $time->format( 'H:i:s T' ) . " | $count requête(s)";
			$body .= ' | ' . count( $allSecondIps[$second] ?? [] ) . ' IP';

			if ( $parts ) {
				$body .= ' | ' . implode( ', ', $parts );
			}

			$body .= "\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_ALL_REQUEST_SECONDS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucune requête horodatée.\n";
		}

		$body .= "\n";

		return $body;
	}

	private function formatTemporalPeakLine( string $label, array $peak ): string {
		$line = "$label : {$peak['requests']} requête(s) | {$peak['ips']} IP";

		if ( $peak['start'] !== null ) {
			$time = ( new DateTimeImmutable( '@' . $peak['start'] ) )
				->setTimezone( new DateTimeZone( 'Europe/Paris' ) );
			$line .= ' | début ' . $time->format( 'H:i:s T' );
		}

		return $line . "\n";
	}

	private function buildTopAllUserAgents( array $data ): string {
		$uas = $data['allUa'];

		uasort( $uas, static function ( array $a, array $b ): int {
			if ( $a['requests'] !== $b['requests'] ) {
				return $b['requests'] <=> $a['requests'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		$body = "User-Agent les plus actifs — tout le trafic\n";
		$body .= "---------------------------------------------\n\n";
		$shown = 0;

		foreach ( $uas as $ua => $stats ) {
			$body .= 'UA : ' . $ua . "\n";
			$body .= "	Requêtes : {$stats['requests']}\n";
			$body .= "	IP différentes : " . count( $stats['ips'] ) . "\n\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_ALL_UAS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucun User-Agent disponible.\n\n";
		}

		return $body;
	}

	private function buildTopPaths( array $data ): string {
		$paths = $data['paths'];

		uasort( $paths, static function ( array $a, array $b ): int {
			if ( $a['count'] !== $b['count'] ) {
				return $b['count'] <=> $a['count'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		$body = "Chemins les plus demandés — tout le trafic\n";
		$body .= "-------------------------------------------\n\n";
		$shown = 0;

		foreach ( $paths as $path => $stats ) {
			$body .= $stats['count'] . ' requête(s)';
			$body .= ' | ' . count( $stats['ips'] ) . ' IP';
			$body .= ' | ' . $path . "\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_PATHS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucun chemin disponible.\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildTopIps( array $data ): string {
		$ipCounts = [];

		foreach ( $data['allUa'] as $stats ) {
			foreach ( $stats['ips'] as $ip => $_ ) {
				$ipCounts[$ip] = 0;
			}
		}

		foreach ( $data['paths'] as $stats ) {
			foreach ( $stats['ips'] as $ip => $_ ) {
				if ( !isset( $ipCounts[$ip] ) ) {
					$ipCounts[$ip] = 0;
				}
			}
		}

		foreach ( $data['ipRequestCounts'] ?? [] as $ip => $count ) {
			$ipCounts[$ip] = $count;
		}

		arsort( $ipCounts, SORT_NUMERIC );

		$body = "IP les plus actives — tout le trafic\n";
		$body .= "------------------------------------\n\n";
		$shown = 0;

		foreach ( $ipCounts as $ip => $count ) {
			$body .= "$count requête(s) | $ip\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_IPS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucune IP disponible.\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildSecurityDiagnostics( array $data ): string {
		$scanRequests = (int)( $data['securityScanRequests'] ?? 0 );
		$rotationCandidates = [];

		foreach ( $data['ipDeclaredBotUaRequestCounts'] ?? [] as $ip => $uaCounts ) {
			if ( count( $uaCounts ) < 3 ) {
				continue;
			}

			$rotationCandidates[$ip] = (int)( $data['ipRequestCounts'][$ip] ?? 0 );
		}

		if ( $scanRequests === 0 && !$rotationCandidates ) {
			return '';
		}

		$body = "Scans de vulnérabilités et rotation d’identités de bots\n";
		$body .= "---------------------------------------------------------\n\n";
		$body .= "Requêtes reconnues comme scans de vulnérabilités / recherche de secrets : $scanRequests\n";
		$body .= 'IP distinctes sur ces scans : ' . count( $data['securityScanIps'] ?? [] ) . "\n";

		$scanTypes = $data['securityScanTypes'] ?? [];
		arsort( $scanTypes, SORT_NUMERIC );

		if ( $scanTypes ) {
			$body .= "Types de scan les plus fréquents :\n";
			$shown = 0;

			foreach ( $scanTypes as $type => $count ) {
				$body .= "\t$count requête(s) | " . count( $data['securityScanTypeIps'][$type] ?? [] ) . " IP | $type\n";
				$shown++;

				if ( $shown >= self::MAX_SECURITY_SCAN_TYPES ) {
					break;
				}
			}
		}

		$scanIpCounts = $data['securityScanIpRequestCounts'] ?? [];
		arsort( $scanIpCounts, SORT_NUMERIC );

		if ( $scanIpCounts ) {
			$body .= "IP les plus actives sur les scans :\n";
			$shown = 0;

			foreach ( $scanIpCounts as $ip => $count ) {
				$body .= "\t$count scan(s) | $ip";
				$body .= ' | total=' . (int)( $data['ipRequestCounts'][$ip] ?? 0 );
				$body .= ' | UA distincts=' . count( $data['ipUaRequestCounts'][$ip] ?? [] );
				$body .= ' | UA bots déclarés=' . count( $data['ipDeclaredBotUaRequestCounts'][$ip] ?? [] ) . "\n";
				$shown++;

				if ( $shown >= self::MAX_TOP_IPS ) {
					break;
				}
			}
		}

		if ( $rotationCandidates ) {
			arsort( $rotationCandidates, SORT_NUMERIC );
			$body .= "IP revendiquant plusieurs identités de bots :\n";
			$shown = 0;

			foreach ( $rotationCandidates as $ip => $totalRequests ) {
				$uaCounts = $data['ipDeclaredBotUaRequestCounts'][$ip] ?? [];
				arsort( $uaCounts, SORT_NUMERIC );
				$body .= "\t$totalRequests requête(s) | $ip";
				$body .= ' | UA distincts=' . count( $data['ipUaRequestCounts'][$ip] ?? [] );
				$body .= ' | UA bots déclarés=' . count( $uaCounts );
				$body .= ' | requêtes bots déclarés=' . (int)( $data['ipDeclaredBotRequests'][$ip] ?? 0 );
				$body .= ' | scans=' . (int)( $data['securityScanIpRequestCounts'][$ip] ?? 0 ) . "\n";
				$uaShown = 0;

				foreach ( $uaCounts as $ua => $count ) {
					$body .= "\t\t$count requête(s) | $ua\n";
					$uaShown++;

					if ( $uaShown >= 5 ) {
						break;
					}
				}

				$shown++;

				if ( $shown >= self::MAX_TOP_IPS ) {
					break;
				}
			}
		}

		if ( $scanRequests > 0 ) {
			$body .= "Requêtes de scan récentes :\n";

			foreach ( array_slice( $data['recentSecurityScanLines'] ?? [], 0, self::MAX_SECURITY_SCAN_LINES ) as $line ) {
				$body .= "\t$line\n";
			}
		}

		$body .= "\n";

		return $body;
	}

	private function buildTopOrdinaryPageIps( array $data ): string {
		$ipCounts = $data['ordinaryPageIpRequestCounts'] ?? [];
		arsort( $ipCounts, SORT_NUMERIC );

		$body = "IP les plus actives — pages ordinaires\n";
		$body .= "--------------------------------------\n\n";
		$shown = 0;

		foreach ( $ipCounts as $ip => $count ) {
			$body .= "$count requête(s) | $ip\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_IPS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucune IP sur pages ordinaires.\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildOrdinaryPageBehaviorDiagnostics( array $data ): string {
		$ipCounts = $data['ordinaryPageIpRequestCounts'] ?? [];
		$ordinaryIpCount = count( $ipCounts );
		$singleRequestIps = $this->countSingleOrdinaryPageIps( $ipCounts );
		$singleRequestShare = $ordinaryIpCount > 0 ? $singleRequestIps / $ordinaryIpCount : 0.0;
		$secondCounts = $data['ordinaryPageSecondCounts'] ?? [];
		$secondIps = $data['ordinaryPageSecondIps'] ?? [];
		$nonDeclaredSecondCounts = $data['ordinaryPageNonDeclaredBotSecondCounts'] ?? [];
		$nonDeclaredSecondIps = $data['ordinaryPageNonDeclaredBotSecondIps'] ?? [];
		$declaredBotRequests = $data['ordinaryPageDeclaredBotRequests'] ?? 0;
		$ordinaryRequests = $data['ordinaryPageRequests'] ?? 0;
		$declaredBotShare = $ordinaryRequests > 0 ? $declaredBotRequests / $ordinaryRequests : 0.0;

		$body = "Comportement agrégé — pages ordinaires\n";
		$body .= "---------------------------------------\n\n";
		$body .= "IP avec exactement 1 page ordinaire : $singleRequestIps";
		$body .= " / $ordinaryIpCount";
		$body .= ' (' . number_format( $singleRequestShare * 100, 1, ',', '' ) . " %)\n";
		$body .= "Pages avec UA se déclarant comme bot : $declaredBotRequests";
		$body .= ' / ' . $ordinaryRequests;
		$body .= ' (' . number_format( $declaredBotShare * 100, 1, ',', '' ) . " %)\n";
		$body .= "Pages avec autres UA : " . ( $data['ordinaryPageNonDeclaredBotRequests'] ?? 0 );
		$body .= ' | IP : ' . count( $data['ordinaryPageNonDeclaredBotIps'] ?? [] ) . "\n";
		$body .= "Note : le classement « bot déclaré » repose uniquement sur le User-Agent et ne constitue pas une validation d’identité.\n";

		foreach ( [ 1, 5, 10 ] as $seconds ) {
			$peak = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, $seconds );
			$body .= "Pic sur {$seconds} s : {$peak['requests']} requête(s)";
			$body .= " | {$peak['ips']} IP";

			if ( $peak['start'] !== null ) {
				$time = ( new DateTimeImmutable( '@' . $peak['start'] ) )
					->setTimezone( new DateTimeZone( 'Europe/Paris' ) );
				$body .= ' | début ' . $time->format( 'H:i:s T' );
			}

			$body .= "\n";
		}

		foreach ( [ 1, 5, 10 ] as $seconds ) {
			$peak = $this->getOrdinaryPageWindowPeak(
				$nonDeclaredSecondCounts,
				$nonDeclaredSecondIps,
				$seconds
			);
			$body .= "Pic hors UA se déclarant comme bots sur {$seconds} s : {$peak['requests']} requête(s)";
			$body .= " | {$peak['ips']} IP";

			if ( $peak['start'] !== null ) {
				$time = ( new DateTimeImmutable( '@' . $peak['start'] ) )
					->setTimezone( new DateTimeZone( 'Europe/Paris' ) );
				$body .= ' | début ' . $time->format( 'H:i:s T' );
			}

			$body .= "\n";
		}

		$protectionData = $this->buildOrdinaryProtectionData( $data['ordinaryPageProtectionRecords'] ?? [] );
		$protectionSecondCounts = $protectionData['ordinaryPageSecondCounts'];
		$protectionSecondIps = $protectionData['ordinaryPageSecondIps'];
		$body .= "\nAprès exclusion des hits file cache confirmés : ";
		$body .= $protectionData['ordinaryPageRequests'] . ' page(s) ordinaire(s)';
		$body .= ' | ' . count( $protectionData['ordinaryPageIps'] ) . " IP\n";

		foreach ( [ 1, 5, 10 ] as $seconds ) {
			$peak = $this->getOrdinaryPageWindowPeak(
				$protectionSecondCounts,
				$protectionSecondIps,
				$seconds
			);
			$body .= "Pic retenu pour détection sur {$seconds} s : {$peak['requests']} requête(s)";
			$body .= " | {$peak['ips']} IP\n";
		}

		$thresholdCounts = $this->getOrdinaryIpTenSecondThresholdCounts( $data );
		$body .= "IP dépassant 5 pages ordinaires sur 10 s : {$thresholdCounts['over5']}\n";
		$body .= "IP dépassant 8 pages ordinaires sur 10 s : {$thresholdCounts['over8']}\n";
		$body .= "IP dépassant 10 pages ordinaires sur 10 s : {$thresholdCounts['over10']}\n";

		$individualIpCounts = array_filter(
			$ipCounts,
			static fn ( int $count ): bool => $count >= self::ORDINARY_IP_TEMPORAL_MIN_REQUESTS
		);
		$individualDetails = $this->getOrdinaryIpTemporalDetails( $data, $individualIpCounts );

		$body .= "\nRythme individuel — IP actives sur pages ordinaires\n";
		$body .= "---------------------------------------------------\n\n";

		foreach ( $individualDetails as $detail ) {
			$body .= "{$detail['requests']} page(s) | {$detail['ip']}\n";
			$body .= "\tPic 1 s : " . $this->formatSingleIpPeak( $detail['peak1'] ) . "\n";
			$body .= "\tPic 5 s : " . $this->formatSingleIpPeak( $detail['peak5'] ) . "\n";
			$body .= "\tPic 10 s : " . $this->formatSingleIpPeak( $detail['peak10'] ) . "\n";
		}

		if ( !$individualDetails ) {
			$body .= "Aucune IP avec au moins " . self::ORDINARY_IP_TEMPORAL_MIN_REQUESTS;
			$body .= " pages ordinaires dans la fenêtre.\n";
		}

		$body .= "\nUA se déclarant comme bots — pages ordinaires\n";
		$body .= "----------------------------------------------\n\n";
		$declaredBots = $data['ordinaryPageDeclaredBotUa'] ?? [];
		uasort( $declaredBots, static function ( array $a, array $b ): int {
			if ( $a['requests'] !== $b['requests'] ) {
				return $b['requests'] <=> $a['requests'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );
		$shown = 0;

		foreach ( $declaredBots as $ua => $stats ) {
			$body .= "{$stats['requests']} requête(s) | " . count( $stats['ips'] ) . " IP | $ua\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_ALL_UAS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucun UA se déclarant comme bot sur les pages ordinaires.\n";
		}

		$body .= "\nSecondes les plus actives — pages ordinaires\n";
		$body .= "-------------------------------------------\n\n";

		$topSeconds = $secondCounts;
		arsort( $topSeconds, SORT_NUMERIC );
		$shown = 0;

		foreach ( $topSeconds as $second => $count ) {
			$time = ( new DateTimeImmutable( '@' . $second ) )
				->setTimezone( new DateTimeZone( 'Europe/Paris' ) );
			$body .= $time->format( 'H:i:s T' ) . " | $count requête(s)";
			$body .= ' | ' . count( $secondIps[$second] ?? [] ) . " IP\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_ORDINARY_SECONDS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucune page ordinaire horodatée.\n";
		}

		$body .= "\nCouples User-Agent + Referer — pages ordinaires\n";
		$body .= "-----------------------------------------------\n\n";

		$groups = $data['ordinaryPageUaRefGroups'] ?? [];
		uasort( $groups, static function ( array $a, array $b ): int {
			if ( $a['requests'] !== $b['requests'] ) {
				return $b['requests'] <=> $a['requests'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );
		$shown = 0;

		foreach ( $groups as $group ) {
			$body .= "{$group['requests']} requête(s)";
			$body .= ' | ' . count( $group['ips'] ) . " IP\n";
			$body .= "	UA : {$group['ua']}\n";
			$body .= "	Referer : " . ( $group['referrer'] !== '' ? $group['referrer'] : '(vide)' ) . "\n\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_ORDINARY_UA_REF_GROUPS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucun couple User-Agent + Referer sur pages ordinaires.\n\n";
		}

		return $body;
	}

	private function buildOrdinaryHeadDiagnostics( array $data ): string {
		$total = (int)( $data['ordinaryHeadRequests'] ?? 0 );

		if ( $total === 0 ) {
			return '';
		}

		$ips = $data['ordinaryHeadIps'] ?? [];
		$ipCounts = $data['ordinaryHeadIpRequestCounts'] ?? [];
		$uaStats = $data['ordinaryHeadUa'] ?? [];
		$secondCounts = $data['ordinaryHeadSecondCounts'] ?? [];
		$secondIps = $data['ordinaryHeadSecondIps'] ?? [];
		$body = "HEAD vers pages ordinaires\n";
		$body .= "---------------------------\n\n";
		$body .= "Total : $total\n";
		$body .= 'IP différentes : ' . count( $ips ) . "\n";
		$body .= 'Ratio HEAD/IP : ';
		$body .= count( $ips ) > 0
			? number_format( $total / count( $ips ), 2, ',', '' )
			: '0';
		$body .= "\n";
		$body .= "Note : ces requêtes HEAD sont diagnostiquées séparément et ne sont pas ajoutées aux limites GET de CrawlerBurstProtection.\n";

		foreach ( [ 1, 5, 10 ] as $seconds ) {
			$peak = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, $seconds );
			$body .= $this->formatTemporalPeakLine( "HEAD ordinaires — pic {$seconds} s", $peak );
		}

		arsort( $ipCounts, SORT_NUMERIC );
		$body .= "\nIP les plus actives sur HEAD ordinaires\n";
		$body .= "----------------------------------------\n\n";
		$shown = 0;

		foreach ( $ipCounts as $ip => $count ) {
			$peak10 = $this->getSingleIpWindowPeak(
				$data['ordinaryHeadIpSecondCounts'][$ip] ?? [],
				10
			);
			$body .= "$count requête(s) | $ip | pic 10 s={$peak10['requests']}\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_IPS ) {
				break;
			}
		}

		uasort( $uaStats, static function ( array $a, array $b ): int {
			if ( $a['requests'] !== $b['requests'] ) {
				return $b['requests'] <=> $a['requests'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		$body .= "\nUser-Agent sur HEAD ordinaires\n";
		$body .= "-------------------------------\n\n";
		$shown = 0;

		foreach ( $uaStats as $ua => $stats ) {
			$body .= "{$stats['requests']} requête(s) | " . count( $stats['ips'] ) . " IP | $ua\n";
			$shown++;

			if ( $shown >= self::MAX_TOP_UAS ) {
				break;
			}
		}

		$recentLines = array_slice(
			$data['recentOrdinaryHeadLines'] ?? [],
			0,
			self::MAX_MAIL_LINES_PER_WIKI
		);

		if ( $recentLines ) {
			$body .= "\nHEAD ordinaires récents\n";
			$body .= "-------------------------\n\n";

			foreach ( $recentLines as $line ) {
				$body .= "$line\n";
			}
		}

		return $body . "\n";
	}

	private function buildApiGetDiagnostics( array $data ): string {
		$body = "GET vers /w/api.php\n";
		$body .= "-------------------\n\n";
		$body .= "Total : {$data['apiGetRequests']}\n";
		$body .= 'IP différentes : ' . count( $data['apiGetIps'] ) . "\n";

		if ( $data['apiGetRequests'] === 0 ) {
			$body .= "Aucun GET vers /w/api.php dans la fenêtre analysée.\n\n";
			return $body;
		}

		$actions = $data['apiGetActions'] ?? [];
		$operations = $data['apiGetOperations'] ?? [];
		$body .= 'Actions API distinctes : ' . count( $actions ) . "\n";
		$body .= 'Opérations API distinctes : ' . count( $operations ) . "\n\n";
		$ipCounts = $data['apiGetIpRequestCounts'] ?? [];
		arsort( $ipCounts, SORT_NUMERIC );

		$body .= "IP les plus actives sur GET API :\n";
		$shown = 0;

		foreach ( $ipCounts as $ip => $count ) {
			$ipActions = $data['apiGetIpActions'][$ip] ?? [];
			$ipOperations = $data['apiGetIpOperations'][$ip] ?? [];
			arsort( $ipActions, SORT_NUMERIC );
			arsort( $ipOperations, SORT_NUMERIC );
			$distinctActionCount = count( $ipActions );
			$distinctOperationCount = count( $ipOperations );
			$heterogeneous = (
				$count >= self::API_GET_HETEROGENEOUS_REQUEST_THRESHOLD
				&& $distinctOperationCount >= self::API_GET_HETEROGENEOUS_OPERATION_THRESHOLD
			);
			$body .= "\t$count requête(s) | $ip | $distinctActionCount action(s)";
			$body .= " | $distinctOperationCount opération(s) distincte(s)";

			if ( $heterogeneous ) {
				$body .= ' | forte diversité d’opérations API';
			}

			$body .= "\n";
			$operationShown = 0;

			foreach ( $ipOperations as $operation => $operationCount ) {
				$body .= "\t\t$operationCount requête(s) | opération=$operation\n";
				$operationShown++;

				if ( $operationShown >= 8 ) {
					break;
				}
			}

			$shown++;

			if ( $shown >= self::MAX_API_GET_IPS ) {
				break;
			}
		}

		uasort( $actions, static function ( array $a, array $b ): int {
			if ( $a['requests'] !== $b['requests'] ) {
				return $b['requests'] <=> $a['requests'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		$body .= "\nActions API GET les plus fréquentes :\n";
		$shown = 0;

		foreach ( $actions as $action => $stats ) {
			$body .= "\t{$stats['requests']} requête(s) | " . count( $stats['ips'] ) . " IP | action=$action\n";
			$shown++;

			if ( $shown >= self::MAX_API_GET_ACTIONS ) {
				break;
			}
		}

		uasort( $operations, static function ( array $a, array $b ): int {
			if ( $a['requests'] !== $b['requests'] ) {
				return $b['requests'] <=> $a['requests'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		$body .= "\nOpérations API GET les plus fréquentes :\n";
		$shown = 0;

		foreach ( $operations as $operation => $stats ) {
			$body .= "\t{$stats['requests']} requête(s) | " . count( $stats['ips'] ) . " IP | opération=$operation\n";
			$shown++;

			if ( $shown >= self::MAX_API_GET_ACTIONS ) {
				break;
			}
		}

		$body .= "\nRequêtes GET API récentes :\n";

		foreach ( array_slice( $data['recentApiGetLines'] ?? [], 0, 20 ) as $line ) {
			$body .= "\t$line\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildApiPostDiagnostics( array $data ): string {
		$body = "POST vers /w/api.php\n";
		$body .= "--------------------\n\n";
		$body .= "Total : {$data['apiPostRequests']}\n";
		$body .= 'IP différentes : ' . count( $data['apiPostIps'] ) . "\n\n";

		if ( $data['apiPostRequests'] === 0 ) {
			$body .= "Aucun POST vers /w/api.php dans la fenêtre analysée.\n\n";
			return $body;
		}

		$uas = $data['apiPostUa'];
		uasort( $uas, static function ( array $a, array $b ): int {
			if ( $a['requests'] !== $b['requests'] ) {
				return $b['requests'] <=> $a['requests'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		$body .= "User-Agent des POST API\n";
		$body .= "-----------------------\n\n";
		$shown = 0;

		foreach ( $uas as $ua => $stats ) {
			$body .= 'UA : ' . $ua . "\n";
			$body .= "	Requêtes : {$stats['requests']}\n";
			$body .= "	IP différentes : " . count( $stats['ips'] ) . "\n\n";
			$shown++;

			if ( $shown >= self::MAX_API_POST_UAS ) {
				break;
			}
		}

		$body .= "Requêtes POST API récentes\n";
		$body .= "---------------------------\n\n";

		foreach ( array_slice( $data['recentApiPostLines'], 0, self::MAX_MAIL_LINES_PER_WIKI ) as $line ) {
			$body .= $line . "\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildFastRejectDiagnostics( array $data ): string {
		$body = "Rejets rapides HTTP 418 — CrawlerProtection\n";
		$body .= "-------------------------------------------\n\n";
		$body .= "Total : {$data['fastRejectedRequests']}\n";
		$body .= 'IP différentes : ' . count( $data['fastRejectedIps'] ) . "\n\n";

		if ( $data['fastRejectedRequests'] === 0 ) {
			$body .= "Aucun rejet rapide HTTP 418 dans la fenêtre analysée.\n\n";
			return $body;
		}

		$urls = $data['fastRejectedUrls'];
		uasort( $urls, static function ( array $a, array $b ): int {
			if ( $a['count'] !== $b['count'] ) {
				return $b['count'] <=> $a['count'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		$body .= "URL rejetées les plus fréquentes :\n";
		$shown = 0;

		foreach ( $urls as $url => $stats ) {
			$body .= "	{$stats['count']} requête(s) | " . count( $stats['ips'] ) . " IP | $url\n";
			$shown++;

			if ( $shown >= self::MAX_FAST_REJECT_URLS ) {
				break;
			}
		}

		$body .= "Rejets HTTP 418 récents :\n";

		foreach ( array_slice( $data['recentFastRejectedLines'], 0, 20 ) as $line ) {
			$body .= "	$line\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildHttp429Diagnostics( array $data ): string {
		$body = "Réponses HTTP 429 observées à l’origine\n";
		$body .= "----------------------------------------\n\n";
		$body .= "Total : {$data['http429Requests']}\n";
		$body .= 'IP différentes : ' . count( $data['http429Ips'] ) . "\n";
		$body .= "Note : le code 429 est observé dans le journal d’accès de l’origine ; ";
		$body .= "ce diagnostic ne l’attribue pas automatiquement à CrawlerBurstProtection ou à Cloudflare.\n";

		if ( $data['http429Requests'] === 0 ) {
			$body .= "Aucune réponse HTTP 429 dans la fenêtre analysée.\n\n";
			return $body;
		}

		$secondCounts = $data['statusSecondCounts']['429'] ?? [];
		$secondIps = $data['statusSecondIps']['429'] ?? [];

		foreach ( [ 1, 5, 10 ] as $seconds ) {
			$peak = $this->getOrdinaryPageWindowPeak( $secondCounts, $secondIps, $seconds );
			$body .= $this->formatTemporalPeakLine( "HTTP 429 — pic {$seconds} s", $peak );
		}

		$ipCounts = $data['http429IpRequestCounts'] ?? [];
		arsort( $ipCounts, SORT_NUMERIC );

		if ( $ipCounts ) {
			$body .= "IP les plus concernées :\n";
			$shown = 0;

			foreach ( $ipCounts as $ip => $count ) {
				$body .= "\t$count réponse(s) 429 | $ip\n";
				$shown++;

				if ( $shown >= self::MAX_HTTP_429_IPS ) {
					break;
				}
			}
		}

		$uas = $data['http429Ua'] ?? [];
		uasort( $uas, static function ( array $a, array $b ): int {
			if ( $a['requests'] !== $b['requests'] ) {
				return $b['requests'] <=> $a['requests'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		if ( $uas ) {
			$body .= "User-Agent les plus concernés :\n";
			$shown = 0;

			foreach ( $uas as $ua => $stats ) {
				$body .= "\t{$stats['requests']} réponse(s) 429 | " . count( $stats['ips'] ) . " IP | $ua\n";
				$shown++;

				if ( $shown >= self::MAX_HTTP_429_UAS ) {
					break;
				}
			}
		}

		$urls = $data['http429Urls'] ?? [];
		uasort( $urls, static function ( array $a, array $b ): int {
			if ( $a['count'] !== $b['count'] ) {
				return $b['count'] <=> $a['count'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		if ( $urls ) {
			$body .= "URL les plus concernées :\n";
			$shown = 0;

			foreach ( $urls as $url => $stats ) {
				$body .= "\t{$stats['count']} réponse(s) 429 | " . count( $stats['ips'] ) . " IP | $url\n";
				$shown++;

				if ( $shown >= self::MAX_HTTP_429_URLS ) {
					break;
				}
			}
		}

		$body .= "Réponses HTTP 429 récentes :\n";

		foreach ( array_slice( $data['recentHttp429Lines'], 0, 20 ) as $line ) {
			$body .= "\t$line\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildTopUserAgents( array $data ): string {
		$uas = $data['ua'];

		uasort( $uas, static function ( array $a, array $b ): int {
			if ( $a['suspicious'] !== $b['suspicious'] ) {
				return $b['suspicious'] <=> $a['suspicious'];
			}

			if ( $a['dynamic'] !== $b['dynamic'] ) {
				return $b['dynamic'] <=> $a['dynamic'];
			}

			return $b['requests'] <=> $a['requests'];
		} );

		$body = "User-Agent les plus pertinents\n";
		$body .= "------------------------------\n\n";

		$shown = 0;

		foreach ( $uas as $ua => $stats ) {
			if ( $stats['dynamic'] === 0 && $stats['suspicious'] === 0 ) {
				continue;
			}

			$body .= 'UA : ' . $ua . "\n";
			$body .= "\tRequêtes : {$stats['requests']}\n";
			$body .= "\tDynamiques : {$stats['dynamic']}\n";
			$body .= "\tTrès suspectes : {$stats['suspicious']}\n";
			$body .= "\tIP différentes : " . count( $stats['ips'] ) . "\n\n";

			$shown++;

			if ( $shown >= self::MAX_TOP_UAS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucun User-Agent dynamique pertinent.\n\n";
		}

		return $body;
	}

	private function buildTopDynamicUrls( array $data ): string {
		$urls = $data['dynamicUrls'];

		uasort( $urls, static function ( array $a, array $b ): int {
			if ( $a['count'] !== $b['count'] ) {
				return $b['count'] <=> $a['count'];
			}

			return count( $b['ips'] ) <=> count( $a['ips'] );
		} );

		$body = "URL dynamiques les plus demandées\n";
		$body .= "---------------------------------\n\n";

		$shown = 0;

		foreach ( $urls as $url => $stats ) {
			$body .= $stats['count'] . ' requête(s)';
			$body .= ' | ' . count( $stats['ips'] ) . ' IP';
			$body .= ' | ' . $url . "\n";

			$shown++;

			if ( $shown >= self::MAX_TOP_URLS ) {
				break;
			}
		}

		if ( $shown === 0 ) {
			$body .= "Aucune URL dynamique dans la fenêtre analysée.\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildRelevantLogLines( array $data ): string {
		$lines = $data['recentSuspiciousLines'];

		if ( count( $lines ) < self::MAX_MAIL_LINES_PER_WIKI ) {
			foreach ( $data['recentDynamicLines'] as $line ) {
				if ( in_array( $line, $lines, true ) ) {
					continue;
				}

				$lines[] = $line;

				if ( count( $lines ) >= self::MAX_MAIL_LINES_PER_WIKI ) {
					break;
				}
			}
		}

		$body = "Requêtes pertinentes récentes\n";
		$body .= "-----------------------------\n\n";

		if ( !$lines ) {
			$body .= "Aucune requête dynamique récente disponible.\n\n";
			return $body;
		}

		foreach ( $lines as $line ) {
			$body .= $line . "\n";
		}

		$body .= "\n";

		return $body;
	}

	private function buildRecoveryBody(
		array $previousWikis,
		array $server,
		array $logs,
		int $windowMinutes,
		array $state
	): string {
		$timezone = new DateTimeZone( 'Europe/Paris' );
		$now = new DateTimeImmutable( 'now', $timezone );
		$wikiLabel = $previousWikis ? implode( ', ', $previousWikis ) : 'GLOBAL';
		$alertClass = (string)( $state['alertClass'] ?? 'server' );

		if ( $alertClass === 'traffic' ) {
			$body = "Retour à la normale — trafic Wikidébats\n";
			$body .= "=======================================\n\n";
		} else {
			$body = "Retour à la normale — serveur Wikidébats\n";
			$body .= "========================================\n\n";
		}
		$body .= "Wiki(s) précédemment touché(s) : $wikiLabel\n";
		$body .= 'Date : ' . $now->format( 'd/m/Y H:i:s T' ) . "\n";

		if ( !empty( $state['startedAt'] ) ) {
			$body .= 'Début de l’alerte : ' . $state['startedAt'] . "\n";
		}

		$body .= "\nÉtat actuel\n";
		$body .= "-----------\n\n";
		$body .= $this->formatApacheSummary( $server ) . "\n";
		$body .= "Connexions HTTPS établies : {$server['https']}\n";
		$body .= 'PHP-FPM webmaster : ' . $this->formatPhpFpmSummary( $server ) . "\n\n";

		$body .= "Trafic des $windowMinutes dernières minutes\n";
		$body .= str_repeat( '-', 36 ) . "\n\n";

		$traffic = [];

		foreach ( $logs as $wiki => $data ) {
			$traffic[$wiki] = $data['rawTotalRequests'];
		}

		arsort( $traffic, SORT_NUMERIC );

		foreach ( $traffic as $wiki => $rawCount ) {
			$real = $logs[$wiki];
			$data = $real['legacyTraffic'] ?? $real;
			$body .= "$wiki : {$data['totalRequests']} analysées";
			$body .= " | brutes=$rawCount";
			$body .= " | internes ignorées={$data['internalRequests']}";
			$body .= " | ordinaires GET={$data['ordinaryPageRequests']}";
			$body .= " | HEAD ordinaires={$data['ordinaryHeadRequests']}";
			$body .= " | file cache confirmés={$data['ordinaryPageFileCacheConfirmedRequests']}";
			$body .= ' | hors file cache=' . max(
				0,
				$data['ordinaryPageRequests'] - $data['ordinaryPageFileCacheConfirmedRequests']
			);
			$body .= " | bots déclarés={$data['ordinaryPageDeclaredBotRequests']}";
			$body .= " | autres UA={$data['ordinaryPageNonDeclaredBotRequests']}";
			$body .= " | dynamiques={$data['dynamicRequests']}";
			$body .= ' | IP dynamiques=' . count( $data['dynamicIps'] );
			$body .= " | rejets 418={$data['fastRejectedRequests']}";
			$body .= " | HTTP 429={$data['http429Requests']}";
			$body .= " | GET API={$data['apiGetRequests']}\n";
			$body .= "$wiki — trafic réel : dynamiques={$real['dynamicTotalRequests']} ; POST API={$real['apiPostTotalRequests']} ; POST internes confirmés={$real['confirmedInternalApiPostRequests']} ; dynamiques externes ou indéterminées={$real['externalDynamicRequests']} ; HTTP 500={$real['http500TotalRequests']}\n";
		}

		return $body;
	}

	private function loadState(): array {
		if ( !is_readable( self::STATE_FILE ) ) {
			return [
				'active' => false,
			];
		}

		$json = file_get_contents( self::STATE_FILE );

		if ( $json === false ) {
			return [
				'active' => false,
			];
		}

		$state = json_decode( $json, true );

		return is_array( $state ) ? $state : [ 'active' => false ];
	}

	private function saveState( array $state ): void {
		$directory = dirname( self::STATE_FILE );

		if ( !is_dir( $directory ) ) {
			if ( !mkdir( $directory, 0770, true ) && !is_dir( $directory ) ) {
				$this->fatalError( "Impossible de créer le répertoire d’état : $directory\n" );
			}
		}

		$json = json_encode(
			$state,
			JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES
		);

		if ( $json === false || file_put_contents( self::STATE_FILE, $json . "\n", LOCK_EX ) === false ) {
			$this->fatalError( "Impossible d’enregistrer l’état dans " . self::STATE_FILE . "\n" );
		}
	}

	private function sendTestMail(
		string $configWiki,
		array $server,
		array $serverSnapshot,
		array $logs,
		int $windowMinutes
	): void {
		$diagnosticWikis = $this->getBusiestWikis( $logs, 3 );
		$wikiLabel = $diagnosticWikis ? implode( ', ', $diagnosticWikis ) : $configWiki;
		$subject = "[Test alerte][$wikiLabel] Diagnostic synthétique Wikidébats";
		$detailedBody = "Test du système d’alerte serveur Wikidébats\n\n";
		$detailedBody .= $this->formatApacheSummary( $server ) . "\n";
		$detailedBody .= "Connexions HTTPS établies : {$server['https']}\n";
		$detailedBody .= 'PHP-FPM webmaster : ' . $this->formatPhpFpmSummary( $server ) . "\n\n";
		$detailedBody .= $this->buildServerSnapshotDiagnostics( $serverSnapshot );
		$detailedBody .= $this->buildTrafficSummary( $logs );
		$detailedBody .= $this->buildWikiDiagnostics( $diagnosticWikis, $logs );

		$document = ServerIncidentArchive::snapshot(
			ServerIncidentArchive::newId(),
			'alert',
			new DateTimeImmutable( 'now', new DateTimeZone( 'UTC' ) ),
			$windowMinutes,
			$server,
			[],
			$logs,
			false,
			ServerIncidentArchive::loadRecentFpmProbe()
		);
		$this->sendMail(
			$subject,
			"TEST — aucune modification de l’état des alertes.\n\n"
				. $this->archiveAndSummarizeIncident( $document, $detailedBody )
		);
		$this->output( "Mail de test synthétique envoyé à " . self::RECIPIENT . "\n" );
	}

	/**
	 * Persistence failure must not prevent a short alert from being sent.
	 * The full historical diagnosis never leaves the local archive.
	 */
	private function archiveAndSummarizeIncident( array $document, string $details ): string {
		$stored = false;
		try {
			( new ServerIncidentArchive() )->record( $document, $details );
			$stored = true;
		} catch ( \Throwable $error ) {
			$this->output( "Archivage de l’incident indisponible : " . $error->getMessage() . "\n" );
		}
		return ServerIncidentArchive::mail( $document, $stored );
	}

	private function sendMail( string $subject, string $body ): void {
		$status = \UserMailer::send(
			new \MailAddress( self::RECIPIENT ),
			new \MailAddress( self::FROM, self::FROM_NAME ),
			$subject,
			$body
		);

		if ( !$status->isOK() ) {
			$this->fatalError(
				"Erreur lors de l’envoi du mail à "
				. self::RECIPIENT
				. ' : '
				. $status->getWikiText()
				. "\n"
			);
		}
	}
}

$maintClass = ServerHealthMail::class;
require_once RUN_MAINTENANCE_IF_MAIN;
