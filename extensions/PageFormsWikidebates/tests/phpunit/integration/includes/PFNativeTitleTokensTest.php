<?php

use MediaWiki\Parser\ParserOptions;
use MediaWiki\Title\Title;

/**
 * @covers PFFormField
 * @covers PFTokensInput
 * @group Database
 * @group PageForms
 */
class PFNativeTitleTokensTest extends MediaWikiIntegrationTestCase {

	private function field( string $source, string $delimiter, bool $single ): PFFormField {
		$user = $this->getTestSysop()->getUser();
		PFUtils::getParser()->parse( '', Title::newFromText( 'PF native title context' ),
			ParserOptions::newFromUser( $user ) );
		$template = new PFTemplate( 'PFNativeTitleFixture', [ PFTemplateField::create( 'page', null ) ] );
		$inForm = PFTemplateInForm::create( 'PFNativeTitleFixture', null, true, null, [] );
		$tags = [ 'field', 'page', 'input type=tokens', 'values from page titles=' . $source,
			'delimiter=' . $delimiter ];
		if ( $single ) {
			$tags[] = 'max values=1';
		}
		return PFFormField::newFromFormFieldTag( $tags, $template, $inForm, false, $user );
	}

	private function options( PFFormField $field, string $value ): array {
		$html = PFTokensInput::getHTML( $value, 'PFNativeTitleFixture[num][page]', true,
			false, $field->getArgumentsForInputCall() );
		$document = new DOMDocument();
		$document->loadHTML( '<meta charset="UTF-8">' . $html,
			LIBXML_NOERROR | LIBXML_NOWARNING | LIBXML_NONET );
		$select = $document->getElementsByTagName( 'select' )->item( 0 );
		$this->assertNotNull( $select );
		$this->assertSame( 'page_titles', $select->getAttribute( 'autocompletedatatype' ) );
		$this->assertFalse( $select->hasAttribute( 'data-wd-category-title' ) );
		$options = [];
		foreach ( $select->getElementsByTagName( 'option' ) as $option ) {
			$this->assertTrue( $option->hasAttribute( 'selected' ) );
			$this->assertSame( $option->getAttribute( 'value' ), $option->textContent );
			$options[] = $option->getAttribute( 'value' );
		}
		return $options;
	}

	public function testLiteralNativeSingleTitleRoundTrip(): void {
		$this->setMwGlobals( [
			'wgPageFormsUseDisplayTitle' => true,
			'wgPageFormsMaxLocalAutocompleteValues' => 100,
		] );
		foreach ( [ 'arguments', 'debates' ] as $source ) {
			foreach ( [ ';', '@@@' ] as $delimiter ) {
				$field = $this->field( $source, $delimiter, true );
				$title = "L'argument (A) $delimiter un titre";
				$this->assertSame( [ $title ], $this->options( $field, $title ) );
				$this->assertSame( [], $this->options( $field, '' ) );
				$this->assertStringNotContainsString( 'map_field',
					$field->additionalHTMLForInput( $title, 'page', 'PFNativeTitleFixture' ) );
				$saved = $field->getCurrentValue( [ 'page' => [ $title, 'is_list' => '1' ] ],
					true, true, false );
				$this->assertSame( $title, $saved );
				$this->assertSame( [ $title ], $this->options( $field, $saved ) );
				$list = $this->field( $source, $delimiter, false );
				$this->assertSame( [ 'Alpha', 'Bêta' ],
					$this->options( $list, 'Alpha' . $delimiter . ' Bêta' ) );
			}
		}
	}
}
