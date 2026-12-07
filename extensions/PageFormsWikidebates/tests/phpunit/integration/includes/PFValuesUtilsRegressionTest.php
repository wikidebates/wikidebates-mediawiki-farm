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
}
