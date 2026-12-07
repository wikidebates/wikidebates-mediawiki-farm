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

final class NativeTopicAutocompleteLab extends Maintenance {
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
		DeferredUpdates::doUpdates();
		$services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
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
		$topic = $lang === 'fr' ? 'Éthique & société' : 'Ethics & society';
		$source = static fn ( string $value ): string => '{{#debate:render|lang=' . $lang . '|topic=' . $value . '}}';
		$this->save( 'WD topic first', $source( $topic ) );
		$this->save( 'WD topic duplicate', $source( $topic ) );
		$this->save( 'WD topic zero', $source( '0' ) );
		$this->save( 'WD topic empty', $source( '' ) );
		$this->save( 'WD topic second', $source( $topic . ' and law' ) );
		$prefix = mb_strtolower( mb_substr( $topic, 0, 3 ) );
		$r = $this->request( [ 'debate_topics' => '1', 'substr' => $prefix, 'limit' => 1 ] );
		$this->expect( [ [ 'title' => $topic ] ], $r['pfautocomplete'], 'Exact first suggestion' );
		$this->expect( true, $r['pfautocomplete_more'], 'More than limit' );
		$r = $this->request( [ 'debate_topics' => '1', 'substr' => $prefix, 'limit' => 2 ] );
		$this->expect( [ [ 'title' => $topic ], [ 'title' => $topic . ' and law' ] ], $r['pfautocomplete'], 'Deduplicated literal suggestions' );
		$this->expect( false, $r['pfautocomplete_more'], 'Exact total is not truncated' );
		// Exercise the exact final Core search key through the real PageForms API.
		foreach ( [ 'eth', 'ETH', "E\u{0301}th" ] as $variant ) {
			$r = $this->request( [ 'debate_topics' => '1', 'substr' => $variant, 'limit' => 2 ] );
			$this->expect( [ [ 'title' => $topic ], [ 'title' => $topic . ' and law' ] ],
				$r['pfautocomplete'], 'Case and accent insensitive, literal spelling: ' . $variant );
			$this->expect( false, $r['pfautocomplete_more'], 'No false truncation for normalized prefix' );
		}
		$this->expect( [ [ 'title' => '0' ] ], $this->request( [ 'debate_topics' => '1', 'substr' => '0' ] )['pfautocomplete'], 'Numeric topic' );
		$this->expect( [], $this->request( [ 'debate_topics' => '1', 'substr' => '%' ] )['pfautocomplete'], 'Literal wildcard' );
		$this->save( 'WD topic first', 'Removed renderer' );
		$this->save( 'WD topic duplicate', $source( 'New topic' ) );
		$this->expect( [ [ 'title' => $topic . ' and law' ] ],
			$this->request( [ 'debate_topics' => '1', 'substr' => $prefix ] )['pfautocomplete'], 'Updated catalogue' );
		$category = DebatePortal::filters( [], $lang )['categories'][0];
		$this->save( 'WD topic incomplete', '[[Category:' . $category . ']]' );
		try {
			$this->request( [ 'debate_topics' => '1', 'substr' => $prefix ] );
		} catch ( ApiUsageException $e ) {
			$this->output( "INCOMPLETE_CATALOGUE_REFUSED $lang\n" );
			$this->output( "NATIVE_TOPIC_API_OK $lang\n" );
			return;
		}
		throw new RuntimeException( 'An incomplete catalogue was accepted' );
	}
}

$maintClass = NativeTopicAutocompleteLab::class;
require_once RUN_MAINTENANCE_IF_MAIN;
