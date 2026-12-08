<?php

/**
 * @covers PFValuesUtils
 * @group Database
 * @group PageForms
 */
class PFValuesUtilsRegressionTest extends MediaWikiIntegrationTestCase {

	public function testSortingPreservesNumericTitlesAndTrailingAtSigns(): void {
		$this->assertSame(
			[ 123 => 'Numeric', 'Email@' => 'Email', 'Double@@' => 'Double', 'Zulu' => 'Last' ],
			PFValuesUtils::fixedMultiSort(
				[ 'Zulu' => 'D', 123 => 'A', 'Email@' => 'B', 'Double@@' => 'C' ],
				[ 'Zulu@' => 'Last', '123@' => 'Numeric', 'Email@@' => 'Email', 'Double@@@' => 'Double' ]
			)
		);
	}

	public function testCategoryTraversalPreservesTitlesAndHandlesCycles(): void {
		$this->setMwGlobals( [
			'wgPageFormsUseDisplayTitle' => false,
			'wgPageFormsMaxLocalAutocompleteValues' => 100,
		] );
		$this->insertPage( 'Category:PFRegressionRoot', '[[Category:PFRegressionChild]]' );
		$this->insertPage( 'Category:PFRegressionChild', '[[Category:PFRegressionRoot]]' );
		$this->insertPage( 'PF Regression Email@', '[[Category:PFRegressionRoot]]' );
		$this->insertPage( 'PF Regression Child', '[[Category:PFRegressionChild]]' );
		$this->insertPage( 'PF Regression Shared', '[[Category:PFRegressionRoot]][[Category:PFRegressionChild]]' );

		$values = PFValuesUtils::getAllPagesForCategory( 'PFRegressionRoot', 5 );
		$this->assertCount( 3, $values );
		$this->assertSame( 'PF Regression Email@', $values['PF Regression Email@'] );
		$this->assertArrayHasKey( 'PF Regression Child', $values );
		$this->assertArrayHasKey( 'PF Regression Shared', $values );
		$this->assertSame(
			[ 'PFRegressionRoot' ],
			PFValuesUtils::getAllPagesForCategory( 'PFRegressionRoot', 0 )
		);
	}

	public function testNativeTopicFieldsUseRemoteLiteralValuesWithoutCatalogue(): void {
		$this->setMwGlobals( [
			'wgPageFormsUseDisplayTitle' => true,
			'wgPageFormsAutocompleteValues' => [],
		] );
		$user = $this->getTestSysop()->getUser();
		PFUtils::getParser()->parse( '', \MediaWiki\Title\Title::newFromText( 'Topic fixture' ),
			\MediaWiki\Parser\ParserOptions::newFromUser( $user ) );
		$forms = [
			[ 'Débat', 'sujet', 'max values=1|values from debate topics|delimiter=,|placeholder=ex : Vaccination' ],
			[ 'Portail des débats', 'sujet', 'values from debate topics|placeholder=ex : Cannabis' ],
			[ 'Debate', 'topic', 'max values=1|values from debate topics|delimiter=,|placeholder=ex: Vaccination' ],
		];
		foreach ( $forms as [ $templateName, $name, $definition ] ) {
			$template = new PFTemplate( $templateName, [ PFTemplateField::create( $name, null ) ] );
			$inForm = PFTemplateInForm::create( $templateName, null, false, null, [] );
			$tags = explode( '|', 'field|' . $name . '|input type=tokens|' . $definition );
			$field = PFFormField::newFromFormFieldTag( $tags, $template, $inForm, false, $user );
			$args = $field->getArgumentsForInputCall();
			$this->assertTrue( $args['values from debate topics'] );
			$this->assertSame( [], $field->getPossibleValues() );
			$html = PFTokensInput::getHTML( 'Éthique & société', $templateName . '[' . $name . ']',
				false, false, $args );
			$this->assertStringContainsString( 'autocompletedatatype="debate_topics"', $html );
			$this->assertStringContainsString( 'autocompletesettings="1,list,,"', $html );
			$this->assertStringContainsString( 'value="Éthique &amp; société"', $html );
			$this->assertStringNotContainsString( 'data-wd-category-title', $html );
			$this->assertStringNotContainsString( 'map_field', $field->additionalHTMLForInput(
				'Éthique & société', $name, $templateName ) );
			$this->assertSame( 'Éthique & société', $field->getCurrentValue(
				[ $name => [ 'Éthique & société', 'is_list' => '1' ] ], true, true, false ) );
			$this->assertSame( 'New topic', $field->getCurrentValue(
				[ $name => [ 'New topic', 'is_list' => '1' ] ], true, true, false ) );
		}
		$this->assertSame( [], $GLOBALS['wgPageFormsAutocompleteValues'] );
	}
	public function testNativePageTitleFieldsPreserveLiteralTokensAndDelimiters(): void {
		$this->setMwGlobals( [
			'wgPageFormsUseDisplayTitle' => true,
			'wgPageFormsAutocompleteValues' => [],
			'wgRestrictDisplayTitle' => false,
		] );
		$this->insertPage( 'WD canonical title', '{{DISPLAYTITLE:WD alternate label}}' );
		$user = $this->getTestSysop()->getUser();
		PFUtils::getParser()->parse( '', \MediaWiki\Title\Title::newFromText( 'Title fixture' ),
			\MediaWiki\Parser\ParserOptions::newFromUser( $user ) );
		$forms = [
			[ 'Argument pour', ';' ], [ 'Argument contre', ';' ],
			[ 'Justification', '@@@' ], [ 'Objection', ';' ],
			[ 'Pro argument', ';' ], [ 'Con argument', ';' ],
		];
		foreach ( $forms as [ $templateName, $delimiter ] ) {
			$template = new PFTemplate( $templateName, [ PFTemplateField::create( 'page', null ) ] );
			$inForm = PFTemplateInForm::create( $templateName, null, false, null, [] );
			$tags = explode( '|', 'field|page|input type=tokens|values from page titles=arguments' .
				'|max values=1|size=150|delimiter=' . $delimiter . '|mandatory|placeholder=Title' );
			$field = PFFormField::newFromFormFieldTag( $tags, $template, $inForm, false, $user );
			$args = $field->getArgumentsForInputCall();
			$this->assertSame( 'arguments', $args['values from page titles'] );
			$this->assertSame( [], $field->getPossibleValues() );
			$html = PFTokensInput::getHTML( 'WD canonical title', $templateName . '[page]', true, false, $args );
			$this->assertStringContainsString( 'autocompletedatatype="page_titles"', $html );
			$this->assertStringContainsString( 'autocompletesettings="arguments,list,' . $delimiter . '"', $html );
			$this->assertStringContainsString( 'maxvalues="1"', $html );
			$this->assertStringContainsString( 'value="WD canonical title"', $html );
			$this->assertStringNotContainsString( 'WD alternate label', $html );
			$this->assertStringNotContainsString( 'existingvaluesonly', $html );
			$this->assertStringNotContainsString( 'data-wd-category-title', $html );
			$this->assertStringNotContainsString( 'map_field', $field->additionalHTMLForInput(
				'WD canonical title', 'page', $templateName ) );
			foreach ( [ 'WD canonical title', 'Unresolved old title', 'New title & accents é' ] as $value ) {
				$this->assertSame( $value, $field->getCurrentValue(
					[ 'page' => [ $value, 'is_list' => '1' ] ], true, true, false ) );
			}
		}
		$this->assertSame( [], $GLOBALS['wgPageFormsAutocompleteValues'] );
	}

	public function testNativeMetadataScalarAndListTokens(): void {
		$this->setMwGlobals( [
			'wgPageFormsUseDisplayTitle' => true,
			'wgPageFormsAutocompleteValues' => [],
		] );
		$user = $this->getTestSysop()->getUser();
		PFUtils::getParser()->parse( '', \MediaWiki\Title\Title::newFromText( 'Metadata fixture' ),
			\MediaWiki\Parser\ParserOptions::newFromUser( $user ) );
		foreach ( [
			[ 'authors', ',', false, 'Ada, Émile', [ 'Ada', 'Émile' ] ],
			[ 'keywords', ',', false, 'Science, 0', [ 'Science', '0' ] ],
			[ 'work', '@@@', true, 'An exact, complete title', [ 'An exact, complete title' ] ],
			[ 'article', '@@@', true, 'A @@@ literal title', [ 'A @@@ literal title' ] ],
			[ 'publisher', ',', true, 'Little, Brown', [ 'Little, Brown' ] ],
			[ 'place', ',', true, 'Cambridge, MA', [ 'Cambridge, MA' ] ],
			[ 'site', ',', true, 'Journal, University', [ 'Journal, University' ] ],
		] as [ $source, $delimiter, $scalar, $value, $expected ] ) {
			$template = new PFTemplate( 'WD reference', [ PFTemplateField::create( 'field', null ) ] );
			$inForm = PFTemplateInForm::create( 'WD reference', null, false, null, [] );
			$tags = explode( '|', 'field|field|input type=tokens|values from page metadata=' . $source .
				'|delimiter=' . $delimiter . ( $scalar ? '|max values=1' : '' ) );
			$field = PFFormField::newFromFormFieldTag( $tags, $template, $inForm, false, $user );
			$this->assertSame( [], $field->getPossibleValues() );
			$html = PFTokensInput::getHTML( $value, 'WD reference[field]', false, false,
				$field->getArgumentsForInputCall() );
			$this->assertStringContainsString( 'autocompletedatatype="page_metadata"', $html );
			$this->assertSame( $scalar, str_contains( $html, 'data-wd-metadata-scalar="1"' ) );
			$doc = new DOMDocument();
			$doc->loadHTML( '<meta charset="UTF-8">' . $html, LIBXML_NOERROR | LIBXML_NOWARNING );
			$options = [];
			foreach ( $doc->getElementsByTagName( 'option' ) as $option ) {
				$options[] = $option->getAttribute( 'value' );
			}
			$this->assertSame( $expected, $options );
			$this->assertSame( $value, $field->getCurrentValue(
				[ 'field' => $expected + [ 'is_list' => '1' ] ], true, true, false ) );
			$this->assertStringNotContainsString( 'map_field', $field->additionalHTMLForInput(
				$value, 'field', 'WD reference' ) );
		}
		$this->assertSame( [], $GLOBALS['wgPageFormsAutocompleteValues'] );
	}
}
