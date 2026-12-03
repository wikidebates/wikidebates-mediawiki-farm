<?php

use MediaWiki\MediaWikiServices;
use MediaWiki\Parser\ParserOptions;
use MediaWiki\Request\FauxRequest;
use MediaWiki\Title\Title;
use OOUI\BlankTheme;

/**
 * @covers PFWikiPage
 * @covers PFWikiPageTemplate
 * @covers PFTemplateInForm
 * @covers PFFormPrinter
 * @group Database
 * @group PageForms
 */
class PFQueryFunctionTest extends MediaWikiIntegrationTestCase {

	protected function setUp(): void {
		parent::setUp();
		\OOUI\Theme::setSingleton( new BlankTheme() );
		$this->setTemporaryHook(
			'PageForms::UserCanEditPage',
			static function ( $title, &$allowed ) {
				$allowed = true;
			}
		);
	}

	public static function searchGroups(): array {
		return [
			'advanced' => [ 'Recherche avancée', 'advanced' ],
			'keywords' => [ 'Recherche par mots-clés', 'keywords' ],
			'cloud' => [ 'Nuage de recherche', 'cloud' ],
		];
	}

	/**
	 * @dataProvider searchGroups
	 */
	public function testQueryFormWithoutStoredTemplate( string $name, string $mode ): void {
		global $wgPageFormsFormPrinter, $wgOut;
		$title = Title::newFromText( 'PF query function test' );
		$wgOut->getContext()->setTitle( $title );
		$this->assertFalse( Title::makeTitle( NS_TEMPLATE, $name )->exists() );

		// The production FR search forms explicitly define all four fields.
		// Keep their names, list input types and default radio value. Do not
		// require a stored template or its metadata to generate a native call.
		// In the standalone PageForms test wiki SMW may not be installed.
		// Keep the real property-driven inputs when it is available.
		$keywordsSource = defined( 'SMW_VERSION' ) ? 'property=Mot-clé' : "values=liberté d'expression,C++,R & D";
		$authorsSource = defined( 'SMW_VERSION' ) ? 'property=Auteur' : 'values=Ada Lovelace';
		$form = "{{{for template|$name|query function=#wksearch:$mode}}}\n" .
			"{{{field|type|mandatory|input type=radiobutton|values=Arguments, Débats|default=Débats}}}\n" .
			"{{{field|rubriques|input type=checkboxes|values=Économie, Politique|hide select all}}}\n" .
			"{{{field|mots-clés|input type=tokens|$keywordsSource}}}\n" .
			"{{{field|auteurs|input type=tokens|$authorsSource}}}\n" .
			"{{{end template}}}\n{{{standard input|run query|label=Rechercher}}}";
		$group = str_replace( ' ', '_', $name );
		$request = new FauxRequest( [
			'_run' => '',
			$group => [
				'type' => 'Débats',
				'rubriques' => [ 'is_list' => 1, 'Économie', 'Politique' ],
				'mots-clés' => [ 'is_list' => 1, "liberté d'expression", 'C++', 'R & D' ],
				'auteurs' => [ 'is_list' => 1, 'Ada Lovelace' ],
			],
		], false );
		$context = \RequestContext::getMain();
		$previousRequest = $context->getRequest();
		$this->setMwGlobals( [
			'wgRequest' => $request,
			'wgTitle' => $title,
		] );
		$context->setRequest( $request );
		try {
			$user = $this->getTestUser()->getUser();
			$render = static function ( string $definition, int $formContext ) use ( $wgPageFormsFormPrinter, $user ) {
				return $wgPageFormsFormPrinter->formHTML(
					$definition, true, false, null, null, 'PF query function test', null, $formContext, [], $user
				);
			};
			$legacyForm = str_replace( "|query function=#wksearch:$mode", '', $form );
			[ , $legacyText ] = $render( $legacyForm, PFFormPrinter::CONTEXT_QUERY );
			foreach ( [ PFFormPrinter::CONTEXT_QUERY, PFFormPrinter::CONTEXT_EMBEDDED_QUERY ] as $formContext ) {
				[ $formHtml, $queryText ] = $render( $form, $formContext );
				$expected = '{{#wksearch:' . $mode . substr( $legacyText, strlen( '{{' . $name ) );
				$this->assertStringStartsWith( '{{' . $name, $legacyText );
				$this->assertSame( $expected, $queryText );
				$this->assertStringContainsString( '|type=Débats', $queryText );
				$this->assertStringContainsString( '|rubriques=', $queryText );
				$this->assertStringContainsString( 'Économie', $queryText );
				$this->assertStringContainsString( 'Politique', $queryText );
				$this->assertStringContainsString( 'C++', $queryText );
				$this->assertStringContainsString( 'Ada Lovelace', $queryText );
				$this->assertMatchesRegularExpression(
					'/name="' . str_replace( ' ', '[ _]', preg_quote( $name, '/' ) ) . '\[type\]"/u',
					$formHtml
				);
				// The separate PageForms job has no Wikidebates magic word.
				// In that job exercise the same serialization with the core
				// #tag magic word; in the combined job exercise #wksearch itself
				// with a deterministic callback (SMW/SRF have their own tests).
				$parser = MediaWikiServices::getInstance()->getParserFactory()->create();
				$function = in_array( 'wksearch', $parser->getFunctionHooks(), true ) ? 'wksearch' : 'tag';
				$received = [];
				$parser->setFunctionHook( $function, static function ( $parser, $mode, ...$args ) use ( &$received ) {
					$received = $args;
					return 'native-' . trim( $mode ) . '-result';
				} );
				$parseText = $function === 'wksearch' ? $queryText :
					'{{#tag:' . substr( $queryText, strlen( '{{#wksearch:' ) );
				$options = ParserOptions::newFromUser( $user );
				$html = $parser->parse( $parseText, $title, $options )->getText();
				$this->assertStringContainsString( "native-$mode-result", $html );
				$this->assertStringContainsString( 'C++', implode( '|', $received ) );
			}
			[ , $editText ] = $render( $form, PFFormPrinter::CONTEXT_REGULAR );
			$this->assertStringStartsWith( '{{' . $name, $editText );
			$this->assertStringNotContainsString( '{{#wksearch:', $editText );
			$this->assertFalse( Title::makeTitle( NS_TEMPLATE, $name )->exists() );
		} finally {
			$context->setRequest( $previousRequest );
		}
	}

	public function testInvalidQueryFunctionIsRejected(): void {
		// The helper expands the template name using the shared PF parser,
		// which needs an initialized parse context even in a unit fixture.
		PFUtils::getParser()->parse( '', Title::newFromText( 'PF invalid query function' ),
			ParserOptions::newFromAnon() );
		$this->expectException( MWException::class );
		$this->expectExceptionMessage( 'Invalid query function' );
		PFTemplateInForm::newFromFormTag( [ 'for template', 'Query test', 'query function=Not a function' ] );
	}
}
