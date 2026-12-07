<?php

declare(strict_types=1);

use MediaWiki\CommentStore\CommentStoreComment;
use MediaWiki\Content\WikitextContent;
use MediaWiki\Deferred\DeferredUpdates;
use MediaWiki\Extension\Wikidebates\DebatePortal;
use MediaWiki\MediaWikiServices;
use MediaWiki\Request\FauxRequest;
use MediaWiki\Revision\SlotRecord;
use MediaWiki\Title\Title;

require_once dirname( __DIR__, 2 ) . '/maintenance/Maintenance.php';
require_once __DIR__ . '/NativeTopicCatalogueAudit.php';

final class TopicCatalogueAuditLab extends Maintenance {
	private function expect( mixed $expected, mixed $actual, string $message ): void {
		if ( $expected !== $actual ) {
			throw new RuntimeException( $message . ': ' . json_encode( [ $expected, $actual ], JSON_THROW_ON_ERROR ) );
		}
	}

	private function save( string $name, string $source ): void {
		$services = MediaWikiServices::getInstance();
		$title = Title::newFromText( $name );
		$actor = $services->getUserFactory()->newFromName( 'Admin' );
		$updater = $services->getWikiPageFactory()->newFromTitle( $title )->newPageUpdater( $actor );
		$updater->setContent( SlotRecord::MAIN, new WikitextContent( $source ) );
		$updater->saveRevision( CommentStoreComment::newUnsavedComment( 'Disposable fixture' ) );
		if ( !$updater->wasSuccessful() || !$updater->wasRevisionCreated() ) {
			throw new RuntimeException( 'Cannot save fixture' );
		}
		$services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
		for ( $round = 0; $round < 20; $round++ ) {
			DeferredUpdates::doUpdates();
			$services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
			$group = $services->getJobQueueGroup();
			$count = 0;
			foreach ( $group->getQueueTypes() as $type ) {
				while ( $job = $group->pop( $type ) ) {
					if ( ++$count > 500 || $job->run() === false ) {
						throw new RuntimeException( 'Fixture job queue failed' );
					}
					$group->ack( $job );
					DeferredUpdates::doUpdates();
					$services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
				}
			}
			if ( !$count && DeferredUpdates::pendingUpdatesCount() === 0 ) {
				\SMW\Services\ServicesFactory::getInstance()->getStore()->clear();
				return;
			}
		}
		throw new RuntimeException( 'Fixture job queue did not converge' );
	}

	private function request( array $params ): array {
		$api = new ApiMain( new FauxRequest( [ 'action' => 'pfautocomplete', 'format' => 'json' ] + $params ), false );
		$api->execute();
		return $api->getResult()->getResultData( null, [ 'Strip' => 'all' ] );
	}

	public function execute() {
		$services = MediaWikiServices::getInstance();
		$lang = $services->getContentLanguage()->getCode();
		if ( getenv( 'CI' ) !== 'true' || getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
			!in_array( $lang, [ 'fr', 'en' ], true ) ||
			!str_starts_with( $services->getConnectionProvider()->getPrimaryDatabase()->getDBname(), 'wd_topic_lab_' ) ) {
			throw new RuntimeException( 'Disposable CI only' );
		}
		$filters = DebatePortal::filters( [], $lang );
		$property = $filters['property'];
		$this->save( Title::makeTitle( SMW_NS_PROPERTY, $property )->getPrefixedText(),
			$lang === 'fr' ? '[[A le type::Texte]]' : '[[Has type::Text]]' );
		$source = static fn ( string $value ): string => '{{#debate:render|lang=' . $lang . '|topic=' . $value . '}}';
		$topic = $lang === 'fr' ? 'Éthique & société' : 'Ethics & society';
		$this->save( 'WD topic first', $source( $topic ) );
		$this->save( 'WD topic duplicate', $source( $topic ) );
		$this->save( 'WD topic zero', $source( '0' ) );
		$this->save( 'WD topic empty', $source( '' ) );
		$result = NativeTopicCatalogueAudit::inspect( 5, 6 );
		$this->expect( 4, $result['coverage']['complete'], 'Complete native coverage' );
		$this->expect( 2, $result['legacy_distinct_topics'], 'Exact distinct legacy catalogue' );
		$this->expect( true, $result['catalogue_parity'], 'Native and old catalogue parity' );
		$this->expect( true, count( $result['prefix_benchmark'] ) > 0, 'Measured actual legacy and native prefix providers' );
		$this->save( 'WD topic legacy only', '{{#set:' . $property . '=Other topic}}' );
		$result = NativeTopicCatalogueAudit::inspect();
		$this->expect( false, $result['catalogue_parity'], 'Legacy value outside debate collection is detected' );
		$this->expect( 1, $result['legacy_only'], 'One extra legacy value' );
		$this->save( 'WD topic incomplete', '[[Category:' . $filters['categories'][0] . ']]' );
		$result = NativeTopicCatalogueAudit::inspect( 1, 6 );
		$this->expect( 1, $result['coverage']['unindexed'], 'Missing projection detected' );
		$this->expect( false, $result['coverage_complete'], 'Incomplete projection refused' );
		$this->expect( false, $result['catalogue_parity'], 'Incomplete projection not certified' );
		$this->expect( true, isset( $result['benchmark_skipped'] ), 'Incomplete provider not benchmarked' );
		$this->expect( 1, count( $result['sample_page_ids']['unindexed'] ), 'Bounded diagnostic examples' );
		// Reproduce the actual FR Keyword/EN Text distinction independently
		// of localized datatype aliases. Use the canonical English name
		// supported by SMW for the synthetic property definition.
		$this->save( Title::makeTitle( SMW_NS_PROPERTY, $property )->getPrefixedText(), '[[Has type::Keyword]]' );
		$this->save( 'WD topic first', $source( $topic ) . '<!-- Keyword refresh -->' );
		$this->save( 'WD topic duplicate', $source( $topic ) . '<!-- Keyword refresh -->' );
		$this->save( 'WD topic zero', $source( '0' ) . '<!-- Keyword refresh -->' );
		$this->save( 'WD topic empty', $source( '' ) . '<!-- Keyword refresh -->' );
		$this->save( 'WD topic legacy only', 'Removed legacy annotation' );
		$this->save( 'WD topic incomplete', 'Removed debate category' );
		$result = NativeTopicCatalogueAudit::inspect();
		$this->expect( '_keyw', $result['legacy_property_type'], 'Actual SMW Keyword datatype' );
		$this->expect( true, $result['coverage_complete'], 'Native values complete after keyword migration fixture' );
		$this->expect( false, $result['catalogue_parity'], 'Normalized legacy index differs from original spelling' );
		$this->expect( true, $result['keyword_index_comparison']['equal'], 'Exact normalized Keyword index comparison' );
		$this->output( "KEYWORD_INDEX_COMPARISON_OK $lang\n" );
		$this->output( "TOPIC_CATALOGUE_AUDIT_OK $lang\n" );
	}
}

$maintClass = TopicCatalogueAuditLab::class;
require_once RUN_MAINTENANCE_IF_MAIN;
