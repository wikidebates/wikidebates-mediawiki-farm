<?php

use MediaWiki\Parser\ParserOptions;
use MediaWiki\Title\Title;

/**
 * @covers PFFormField
 * @group Database
 * @group PageForms
 */
class PFCategoryWireDecoderTest extends MediaWikiIntegrationTestCase {

	private const READY = 'wd-category-title-v2';

	protected function setUp(): void {
		parent::setUp();
		$this->setMwGlobals( [
			'wgPageFormsUseDisplayTitle' => true,
			'wgPageFormsMaxLocalAutocompleteValues' => 100,
		] );
	}

	private function field( string $input = 'tokens', string $delimiter = ';', int $max = 1,
		array $extra = [], bool $disabled = false ): PFFormField {
		$user = $this->getTestSysop()->getUser();
		PFUtils::getParser()->parse( '', Title::newFromText( 'PF decoder context' ),
			ParserOptions::newFromUser( $user ) );
		$template = new PFTemplate( 'PFDecoderFixture', [ PFTemplateField::create( 'page', null ) ] );
		$inForm = PFTemplateInForm::create( 'PFDecoderFixture', null, true, null, [] );
		$tags = [ 'field', 'page', 'input type=' . $input, 'values from category=PFDecoderCategory',
			'delimiter=' . $delimiter ];
		if ( $input === 'tokens' && $max > 0 ) {
			$tags[] = 'max values=' . $max;
		}
		return PFFormField::newFromFormFieldTag( array_merge( $tags, $extra ), $template, $inForm, $disabled, $user );
	}

	private static function pending( array $values ): string {
		return 'wd-category-pending-v2:' . hash( 'sha256', json_encode( $values,
			JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES ) );
	}

	private static function submitted( PFFormField $field, $marker, $value ) {
		$request = [ 'page' => $value ];
		if ( $marker !== null ) {
			$request['map_field']['page'] = $marker;
		}
		return $field->getCurrentValue( $request, true, true, false );
	}

	public function testDeferredCatalogueAndPendingMarker(): void {
		$this->insertPage( 'PF Decoder plain', '[[Category:PFDecoderCategory]]' );
		foreach ( [ true, false ] as $displayTitles ) {
			$this->setMwGlobals( 'wgPageFormsUseDisplayTitle', $displayTitles );
			$field = $this->field();
			$args = $field->getArgumentsForInputCall();
			$this->assertTrue( $args['wd canonical category'] );
			$this->assertSame( [], $args['possible_values'] );
			$title = "L'argument (A) ; un titre";
			$html = $field->additionalHTMLForInput( $title, 'page', 'PFDecoderFixture' );
			$this->assertStringContainsString( 'name="PFDecoderFixture[num][map_field][page]"', $html );
			$this->assertStringContainsString( 'value="' . self::pending( [ $title ] ) . '"', $html );
			$this->assertSame( $title, self::submitted( $field, self::pending( [ $title ] ), [ $title ] ) );
			$this->assertStringContainsString( 'value="' . self::pending( [] ) . '"',
				$field->additionalHTMLForInput( '', 'page', 'PFDecoderFixture' ) );
			$this->assertNotEmpty( $field->getPossibleValues() );
			$this->assertArrayNotHasKey( 'wd canonical category', $field->getArgumentsForInputCall() );
		}
	}

	public function testDecoderPreservesExplicitLegacyCatalogueAndMarker(): void {
		$this->insertPage( 'PF Decoder plain', '[[Category:PFDecoderCategory]]' );
		$field = $this->field();
		$this->assertNotEmpty( $field->getPossibleValues() );
		$html = $field->additionalHTMLForInput( 'PF Decoder plain', 'page', 'PFDecoderFixture' );
		$this->assertStringContainsString( 'name="PFDecoderFixture[num][map_field][page]"', $html );
		$this->assertStringContainsString( 'value="true"', $html );
		$this->assertStringNotContainsString( 'wd-category-', $html );
		foreach ( [ null, 'true' ] as $marker ) {
			$this->assertSame( 'PF Decoder plain', self::submitted( $field, $marker,
				[ 'PF Decoder plain', 'is_list' => '1' ] ) );
		}
		$this->setMwGlobals( 'wgPageFormsUseDisplayTitle', false );
		$field = $this->field();
		$field->getPossibleValues();
		$this->assertStringNotContainsString( 'map_field',
			$field->additionalHTMLForInput( 'PF Decoder plain', 'page', 'PFDecoderFixture' ) );
		$this->assertSame( 'PF Decoder plain', self::submitted( $field, self::READY, [ 'PF Decoder plain' ] ) );
	}

	public function testSingleCanonicalTitleKeepsDelimitersAndRedLinks(): void {
		foreach ( [ ';', '@@@' ] as $delimiter ) {
			$field = $this->field( 'tokens', $delimiter );
			$title = "L'argument (A) $delimiter un titre";
			$this->assertSame( $title, self::submitted( $field, self::READY, [ $title ] ) );
			$this->assertSame( $title, self::submitted( $field, self::pending( [ $title ] ),
				[ $title, 'is_list' => '1' ] ) );
			$this->assertSame( '', self::submitted( $field, self::READY, [ 'is_list' => '1' ] ) );
			$this->assertSame( '', self::submitted( $field, self::pending( [] ), null ) );
		}
	}

	public function testCanonicalListsAndCombobox(): void {
		$list = $this->field( 'tokens', '@@@', 0 );
		$this->assertSame( 'B@@@ A', self::submitted( $list, self::READY, [ 'B', 'A' ] ) );
		$combo = $this->field( 'combobox' );
		$this->assertSame( "L'argument (A)", self::submitted( $combo, self::READY, "L'argument (A)" ) );
		$this->assertSame( 'A (B)', self::submitted( $combo, self::pending( [ 'A (B)' ] ), 'A (B)' ) );
		$this->assertSame( '', self::submitted( $combo, self::READY, '' ) );
	}

	public static function rejectedSubmissions(): array {
		return [
			'changed pending' => [ 'tokens', self::pending( [ 'A' ] ), [ 'Label (A)' ], [], false, 'protocol mismatch' ],
			'cleared pending' => [ 'tokens', self::pending( [ 'A' ] ), null, [], false, 'protocol mismatch' ],
			'unknown version' => [ 'tokens', 'wd-category-title-v1', [ 'A' ], [], false, 'protocol mismatch' ],
			'maximum' => [ 'tokens', self::READY, [ 'A', 'B' ], [], false, 'Too many category values' ],
			'malformed list' => [ 'tokens', self::READY, [ [ 'A' ] ], [], false, 'Unexpected tokens submission' ],
			'malformed scalar' => [ 'tokens', self::READY, 'A', [], false, 'Unexpected tokens submission' ],
			'malformed combo' => [ 'combobox', self::READY, [ 'A' ], [], false, 'Unexpected combobox submission' ],
			'changed input' => [ 'checkboxes', self::READY, [ 'A' ], [], false, 'Category field changed' ],
			'closed list' => [ 'tokens', self::READY, [ 'A' ], [ 'values=A;B' ], false, 'Category field changed' ],
			'dependent list' => [ 'tokens', self::READY, [ 'A' ], [ 'values dependent on=Other[page]' ], false, 'Category field changed' ],
			'disabled' => [ 'tokens', self::READY, [ 'A' ], [], true, 'Category field changed' ],
		];
	}

	/**
	 * @dataProvider rejectedSubmissions
	 */
	public function testRejectsUnsafeVersionOrSchema( string $input, string $marker, $value, array $extra,
		bool $disabled, string $message ): void {
		$field = $this->field( $input, ';', 1, $extra, $disabled );
		$this->expectException( RuntimeException::class );
		$this->expectExceptionMessage( $message );
		self::submitted( $field, $marker, $value );
	}
}
