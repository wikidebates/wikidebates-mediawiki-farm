<?php

use MediaWiki\Parser\ParserOptions;
use MediaWiki\Title\Title;

/**
 * @covers PFFormField
 * @group Database
 * @group PageForms
 */
class PFSectionFieldRetirementTest extends MediaWikiIntegrationTestCase {
	public function testExplicitSectionChoicesAndSubmissionWithoutProperty(): void {
		$manifest = json_decode( file_get_contents( dirname( __DIR__, 6 ) . '/tests/wd-section-migration/manifest.json' ),
			true, 32, JSON_THROW_ON_ERROR );
		$user = $this->getTestSysop()->getUser();
		PFUtils::getParser()->parse( '', Title::newFromText( 'Section fixture' ), ParserOptions::newFromUser( $user ) );
		foreach ( $manifest['wikis'] as $forms ) {
			foreach ( $forms as $expected ) {
				$results = [];
				foreach ( [ 'old_field', 'new_field' ] as $key ) {
					$tags = explode( '|', substr( $expected[$key], 3, -3 ) );
					$name = $tags[1];
					$template = new PFTemplate( 'WDSectionFixture', [ PFTemplateField::create( $name, null ) ] );
					$inForm = PFTemplateInForm::create( 'WDSectionFixture', null, false, null, [] );
					$field = PFFormField::newFromFormFieldTag( $tags, $template, $inForm, false, $user );
					$options = $field->getPossibleValues();
					$this->assertGreaterThanOrEqual( 18, count( $options ) );
					$inputArgs = $field->getArgumentsForInputCall();
					$value = in_array( 'input type=radiobutton', $tags, true )
						? $options[1] : [ $options[0], $options[1], 'is_list' => '1' ];
					$results[] = [
						$options, $inputArgs['delimiter'], $inputArgs['is_list'],
						$field->getCurrentValue( [ $name => $value ], true, true, false ),
						$field->additionalHTMLForInput( '', $name, 'WDSectionFixture' ),
					];
				}
				$this->assertSame( $results[0], $results[1], $expected['old_field'] );
			}
		}
	}
}
