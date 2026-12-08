<?php

require_once (getenv('MW_INSTALL_PATH') ?: dirname(__DIR__, 3)) . '/maintenance/Maintenance.php';

class PruneMinervaFileCache extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->addDescription('Remove expired local HTML payloads, including reviewed graph deadlines.');
		$this->addOption('reviewed', 'Also prune the reviewed domain at TTL zero, including after rollback.');
		$this->requireExtension('MinervaFileCache');
	}
	public function execute() {
		$reviewed = $this->hasOption('reviewed') ||
			(class_exists(\MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview::class) &&
				\MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphReadReview::enabled());
		$count = \MediaWiki\Extension\MinervaFileCache\Hooks::store()->prune($reviewed);
		$this->output("Removed $count expired or damaged Minerva cache payloads.\n");
	}
}
$maintClass = PruneMinervaFileCache::class;
require_once RUN_MAINTENANCE_IF_MAIN;
