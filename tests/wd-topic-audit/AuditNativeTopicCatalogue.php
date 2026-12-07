<?php

declare( strict_types=1 );

require_once ( getenv( 'MW_INSTALL_PATH' ) ?: dirname( __DIR__, 2 ) ) . '/maintenance/Maintenance.php';
require_once __DIR__ . '/NativeTopicCatalogueAudit.php';

final class AuditNativeTopicCatalogue extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Read-only native topic coverage and exact legacy PageForms catalogue comparison' );
		$this->addOption( 'examples', 'Maximum page ID examples per coverage issue (default 10)', false, true );
		$this->addOption( 'bench', 'Number of representative uncached prefix measurements (0-30)', false, true );
	}

	public function execute() {
		$result = NativeTopicCatalogueAudit::inspect( (int)$this->getOption( 'examples', 10 ),
			(int)$this->getOption( 'bench', 0 ) );
		$this->output( json_encode( $result, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE |
			JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT ) . "\n" );
	}
}

$maintClass = AuditNativeTopicCatalogue::class;
require_once RUN_MAINTENANCE_IF_MAIN;
