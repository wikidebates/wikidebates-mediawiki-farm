<?php

use MediaWiki\Title\Title;

/**
 * @covers PFCategoryAutocomplete
 * @covers PFAutocompleteSearch
 * @covers PFTreeInput
 * @covers PFValuesUtils
 * @covers PFFormPrinter
 * @covers PFTextAreaInput
 * @covers PFTextInput
 * @group Database
 * @group PageForms
 */
class PFFluidEditingTest extends MediaWikiIntegrationTestCase {

	protected function setUp(): void {
		parent::setUp();
		$this->setMwGlobals( [
			'wgPageFormsUseDisplayTitle' => false,
			'wgPageFormsMaxAutocompleteValues' => 1000,
			'wgPageFormsAutocompleteWordFallback' => true,
			'wgPageFormsCategoryTraversalLimit' => 2000,
		] );
	}

	public function testSingleLineTextAreaContract(): void {
		$cases = [
			[ 'Objection[1a][titre-affiché]', [ 'rows' => '1', 'autogrow' => true ], true ],
			[ 'Pro argument[1a][displayed-title]', [ 'rows' => 1, 'autogrow' => true ], true ],
			[ 'Item[Body]', [ 'rows' => 3, 'autogrow' => true ], false ],
			[ 'Item[Body]', [ 'rows' => 1 ], false ],
			[ 'Item[Body]', [], false ],
			[ 'Item[Body]', [ 'rows' => 1, 'autogrow' => true, 'editor' => 'visualeditor' ], false ],
			[ 'pf_free_text', [ 'rows' => 1, 'autogrow' => true ], false ],
			[ 'Body', [ 'rows' => 1, 'autogrow' => true, 'isSection' => true ], false ],
		];
		foreach ( $cases as [ $name, $args, $short ] ) {
			// Inspect the field attributes even when an optional editor is loaded.
			$input = new class( 1, 'Text', $name, false, $args ) extends PFTextAreaInput {
				public function attributes(): array {
					return $this->getTextAreaAttributes();
				}
			};
			$classes = explode( ' ', $input->attributes()['class'] );
			$this->assertSame( $short, in_array( 'pf-singleline-text', $classes, true ), $name );
		}
		$this->assertStringContainsString(
			'pf-singleline-text',
			PFTextInput::getHTML( 'Text', 'Item[Title]', false, false, [] )
		);
	}

	public function testArgumentPageTitleByteLimit(): void {
		foreach ( [ 'Argument pour', 'Argument contre', 'Pro argument', 'Con argument', 'Justification', 'Objection' ] as $template ) {
			foreach ( [ str_repeat( 'a', 255 ), str_repeat( 'é', 127 ) . 'a', str_repeat( '😀', 63 ) . 'abc' ] as $value ) {
				$this->assertFalse( PFFormPrinter::isArgumentPageTitleTooLong( $template, 'page', $value ) );
			}
			foreach ( [ str_repeat( 'a', 256 ), str_repeat( 'é', 128 ), str_repeat( '😀', 64 ) ] as $value ) {
				$this->assertTrue( PFFormPrinter::isArgumentPageTitleTooLong( $template, 'page', $value ) );
				$this->assertFalse( PFFormPrinter::isArgumentPageTitleTooLong( $template, 'titre-affiché', $value ) );
				$this->assertFalse( PFFormPrinter::isArgumentPageTitleTooLong( $template, 'displayed-title', $value ) );
			}
		}
		$this->assertTrue( PFFormPrinter::isArgumentPageTitleTooLong( 'Template:Pro_argument', 'page', str_repeat( 'a', 256 ) ) );
		$this->assertFalse( PFFormPrinter::isArgumentPageTitleTooLong( 'Unrelated', 'page', str_repeat( 'a', 256 ) ) );
		$this->assertFalse( PFFormPrinter::isArgumentPageTitleTooLong( 'Objection', 'page', ' ' . str_repeat( 'a', 255 ) . "\n" ) );
	}

	public function testSubmittedArgumentFormRejectsLongPageIdentity(): void {
		// Match PFAutoeditAPI::execute() before rendering the form's OOUI widgets.
		\MediaWiki\Context\RequestContext::getMain()->getOutput()->enableOOUI();
		$this->insertPage( 'Template:Objection', '{{{page|}}} {{{displayed-title|}}}' );
		$user = $this->getTestSysop()->getUser();
		$title = Title::newFromText( 'PF argument target fixture' );
		$form = "{{{for template|Objection}}}\n{{{field|page|input type=text}}}\n" .
			"{{{field|displayed-title|input type=text}}}\n{{{end template}}}";
		$label = str_repeat( 'é', 128 );
		$valid = str_repeat( 'é', 127 ) . 'a';
		$render = function ( string $page ) use ( $user, $title, $form, $label ): array {
			$this->setMwGlobals( 'wgRequest', new \MediaWiki\Request\FauxRequest( [
				'Objection' => [ 'page' => $page, 'displayed-title' => $label ]
			], true ) );
			PFUtils::getParser()->startExternalParse( $title,
				\MediaWiki\Parser\ParserOptions::newFromUser( $user ), \MediaWiki\Parser\Parser::OT_WIKI );
			return ( new PFFormPrinter() )->formHTML( $form, true, false, null, '', $title->getText(),
				null, PFFormPrinter::CONTEXT_REGULAR, [], $user );
		};
		[ , $text ] = $render( $valid );
		$this->assertStringContainsString( $valid, $text );
		$this->assertStringContainsString( $label, $text );
		$this->expectException( MWException::class );
		$this->expectExceptionMessage( wfMessage( 'pf_argument_page_title_too_long' )->text() );
		$render( $label );
	}

	public function testDiscoveryIsNotTruncatedByTwentyMatchingPages(): void {
		$this->insertPage( 'Category:PFFluidRoot', '' );
		for ( $i = 0; $i < 25; $i++ ) {
			$this->insertPage( "PFFluid Match $i", '[[Category:PFFluidRoot]]' );
		}
		$this->insertPage( 'Category:PFFluidChild', '[[Category:PFFluidRoot]]' );
		$this->insertPage( 'PFFluid Match', '[[Category:PFFluidChild]]' );
		$values = PFValuesUtils::getAllPagesForCategory( 'PFFluidRoot', 3, 'PFFluid Match' );
		$this->assertArrayHasKey( 'PFFluid Match', $values );
		$this->assertSame( 'PFFluid Match', array_key_first( $values ) );
		$this->assertLessThanOrEqual( 20, count( $values ) );
	}

	public function testDepthAndCyclesAndDuplicateMembership(): void {
		$this->insertPage( 'Category:PFFluidRoot', '[[Category:PFFluidChild]]' );
		$this->insertPage( 'Category:PFFluidChild', '[[Category:PFFluidRoot]]' );
		$this->insertPage( 'PFFluid Shared@', '[[Category:PFFluidRoot]][[Category:PFFluidChild]]' );
		$this->insertPage( 'PFFluid Child', '[[Category:PFFluidChild]]' );
		$this->assertCount( 1, PFValuesUtils::getAllPagesForCategory( 'PFFluidRoot', 1 ) );
		$this->assertCount( 2, PFValuesUtils::getAllPagesForCategory( 'PFFluidRoot', 5 ) );
	}

	public function testCategoryBudgetFailsExplicitly(): void {
		$this->setMwGlobals( 'wgPageFormsCategoryTraversalLimit', 1 );
		$this->insertPage( 'Category:PFFluidRoot', '' );
		$this->insertPage( 'Category:PFFluidChild', '[[Category:PFFluidRoot]]' );
		$this->expectException( LengthException::class );
		PFValuesUtils::getAllPagesForCategory( 'PFFluidRoot', 2, 'Test' );
	}

	public function testCrossesQueryBatchBoundaries(): void {
		$this->insertPage( 'Category:PFFluidRoot', '' );
		for ( $i = 0; $i < 51; $i++ ) {
			$this->insertPage( 'Category:PFFluidChild' . $i, '[[Category:PFFluidRoot]]' );
		}
		$this->insertPage( 'PFFluid Last Batch', '[[Category:PFFluidChild9]]' );
		$this->assertArrayHasKey( 'PFFluid Last Batch', PFValuesUtils::getAllPagesForCategory( 'PFFluidRoot', 2, 'PFFluid Last' ) );
	}

	public function testWordFallbackIsRestrictedToCategoryAndCanBeDisabled(): void {
		$this->insertPage( 'PFFluid Question About Existence Of God', '[[Category:PFFluidRoot]]' );
		$this->insertPage( 'PFFluid Outside Existence God', '' );
		$values = PFValuesUtils::getAllPagesForCategory( 'PFFluidRoot', 1, 'existence god' );
		$this->assertSame( [ 'PFFluid Question About Existence Of God' ], array_keys( $values ) );
		$this->setMwGlobals( 'wgPageFormsAutocompleteWordFallback', false );
		$this->assertSame( [], PFValuesUtils::getAllPagesForCategory( 'PFFluidRoot', 1, 'existence god' ) );
	}

	public function testFallbackDoesNotTreatSqlWildcardsAsOperators(): void {
		$this->insertPage( "PFFluid A Percent% Quote'", '[[Category:PFFluidRoot]]' );
		$this->insertPage( 'PFFluid Ordinary', '[[Category:PFFluidRoot]]' );
		$this->assertSame( [], PFValuesUtils::getAllPagesForCategory( 'PFFluidRoot', 1, "%' OR 1=1" ) );
	}

	public function testCanonicalTitleStillMatchesWithDisplayTitle(): void {
		$this->setMwGlobals( 'wgPageFormsUseDisplayTitle', true );
		$this->insertPage( 'PFFluid Canonical', '[[Category:PFFluidRoot]]' );
		$title = Title::newFromText( 'PFFluid Canonical' );
		$this->getDb()->newInsertQueryBuilder()->insertInto( 'page_props' )->row( [
			'pp_page' => $title->getArticleID(), 'pp_propname' => 'displaytitle', 'pp_value' => 'Completely different label',
		] )->caller( __METHOD__ )->execute();
		$values = PFValuesUtils::getAllPagesForCategory( 'PFFluidRoot', 1, 'PFFluid Canonical' );
		$this->assertSame( 'Completely different label', $values['PFFluid Canonical'] );
	}

	public function testRankingExactPrefixWordsAndNumericKeys(): void {
		$values = [ 'A god existence discussion', 'God existence extended', 'God existence' ];
		$this->assertSame( [ 2, 1, 0 ], array_keys( PFAutocompleteSearch::rank( $values, 'god existence' ) ) );
		$this->assertSame( [ 123, 'Tail@' ], array_keys( PFAutocompleteSearch::rank( [ 'Tail@' => '123 other', 123 => '123' ], '123', true ) ) );
	}

	public function testUnicodeCaseAndNormalization(): void {
		$this->assertSame( 'etat', PFAutocompleteSearch::normalize( 'ETAT' ) );
		$this->assertSame( "\u{00e9}tat", PFAutocompleteSearch::normalize( "\u{00c9}tat" ) );
		$this->assertSame( "\u{00e9}tat", PFAutocompleteSearch::normalize( "E\u{0301}tat" ) );
	}

	public function testUninitializedTreeKeepsItsSubmittedValueAndEscapesName(): void {
		$html = PFTreeInput::getHTML( 'First', "Item[Quote'Value]", false, false, [ 'structure' => "* First\n* Second" ] );
		$dom = new DOMDocument();
		$dom->loadHTML( $html );
		$input = $dom->getElementsByTagName( 'input' )->item( 0 );
		$this->assertSame( 'First', $input->getAttribute( 'value' ) );
		$this->assertSame( "Item[Quote'Value]", $input->getAttribute( 'name' ) );
	}
}
