<?php

use MediaWiki\MediaWikiServices;
use MediaWiki\Parser\ParserOptions;
use MediaWiki\Registration\ExtensionRegistry;
use MediaWiki\Title\Title;

/**
 * @covers PFNativeInfo
 * @covers PFNativeInfoIndex
 * @group Database
 * @group PageForms
 */
class PFNativeInfoTest extends MediaWikiIntegrationTestCase {
	private function parse( string $source ) {
		return MediaWikiServices::getInstance()->getParserFactory()->create()->parse(
			$source, Title::newFromText( 'PF native info fixture' ), ParserOptions::newFromAnon()
		);
	}

	public function testRealParserAndOutput(): void {
		$out = $this->parse( "{{#pfinfo:Read [[Main Page|the guide]] and ''examples'' = useful}} " .
			'{{#wkinfo:message=Check this|icon=warning|theme=square-border|max-width=280}} ' .
			'{{#pfinfo:Problem|error}} {{#pfinfo:Note|note}} {{#pfinfo:}} ' .
			'{{#pfinfo:Unsafe <script>alert(1)</script><img src=x onerror=alert(1)>|max-width=1px;position:fixed}}' );
		$raw = $out->getText();
		$this->assertStringNotContainsString( 'smw-highlighter', $raw );
		$this->assertNotContains( 'ext.smw.tooltip', $out->getModules() );
		$html = PFNativeInfo::enhance( $raw );
		$doc = new DOMDocument();
		$doc->loadHTML( '<?xml encoding="UTF-8">' . $html, LIBXML_NONET | LIBXML_NOERROR | LIBXML_NOWARNING );
		$xp = new DOMXPath( $doc );
		$this->assertSame( 5, $xp->query( '//button[contains(@class,"pf-native-info-trigger")]' )->length, $html );
		$this->assertSame( 1, $xp->query( '//*[@data-pf-info-popover]//a[contains(.,"the guide")]' )->length );
		$this->assertSame( 1, $xp->query( '//*[@data-pf-info-popover]//i[contains(.,"examples")]' )->length );
		$this->assertSame( 1, $xp->query( '//*[contains(@class,"pf-info-warning")]/*[@popover="auto"]' )->length );
		$this->assertStringContainsString( '280px', $html );
		$this->assertStringNotContainsString( '1px;position:fixed', $html );
		$this->assertSame( 0, $xp->query( '//script|//*[@onerror or @onclick]' )->length );
		foreach ( $xp->query( '//button[@popovertarget]' ) as $button ) {
			$this->assertSame( 'button', $button->getAttribute( 'type' ) );
			$this->assertNotSame( '', $button->getAttribute( 'aria-label' ) );
			$target = $button->getAttribute( 'popovertarget' );
			$this->assertSame( 1, $xp->query( '//*[@id="' . $target . '" and @popover="auto"]' )->length );
		}
		$this->assertSame( $html, PFNativeInfo::enhance( $html ) );
	}

	public function testLegacyHandlerCoexists(): void {
		$legacy = $this->parse( '{{#info:Legacy help|note}}' )->getText();
		if ( ExtensionRegistry::getInstance()->isLoaded( 'SemanticMediaWiki' ) ) {
			$this->assertStringContainsString( 'smw-highlighter', $legacy );
		} else {
			$this->assertStringContainsString( 'pf-native-info', $legacy );
		}
		$this->assertStringContainsString( 'pf-native-info', $this->parse( '{{#pfinfo:New help}}' )->getText() );
	}

	public function testRepeatedAndMalformedMarkers(): void {
		$marker = '<span class="pf-native-info" data-pf-info-pending="1"><span class="pf-native-info-content">A</span></span>';
		$html = PFNativeInfo::enhance( $marker . $marker );
		$this->assertSame( 2, substr_count( $html, 'popovertarget=' ) );
		preg_match_all( '/popovertarget="([^"]+)"/', $html, $matches );
		$this->assertCount( 2, array_unique( $matches[1] ) );
		$nested = str_replace( '>A</span>', '>' . $marker . '</span>', $marker );
		$this->assertSame( $nested, PFNativeInfo::enhance( $nested ) );
		$label = '<label>' . $marker . '</label>';
		$this->assertSame( $label, PFNativeInfo::enhance( $label ) );
		$ordinary = '<p>Ordinary article</p>';
		$this->assertSame( $ordinary, PFNativeInfo::enhance( $ordinary ) );
	}
}
