<?php

declare(strict_types=1);

require_once __DIR__ . '/FullFormProbePatch.php';
require_once __DIR__ . '/FieldVariants.php';

function check( bool $value, string $message ): void {
	if ( !$value ) { throw new RuntimeException( $message ); }
}
function rejects( callable $fn ): void {
	try { $fn(); } catch ( RuntimeException $e ) { return; }
	throw new RuntimeException( 'Unexpected acceptance' );
}
$printer = file_get_contents( __DIR__ . '/fixture-printer.php' );
$changed = FullFormProbePatch::printer( $printer, false );
check( str_contains( $changed, 'class WDCategoryFormPrinter' ), 'Private printer' );
check( str_contains( $changed, 'WDDeferredPFFormFieldProbe::newFromFormFieldTag' ), 'Private factory' );
check( str_contains( $changed, "if ( !empty( \$other_args['wd canonical category'] ) ) {" ), 'Conditional widget' );
token_get_all( $changed, TOKEN_PARSE );
rejects( static fn () => FullFormProbePatch::printer( $printer ) );
$field = file_get_contents( __DIR__ . '/fixture-methods.php' );
foreach ( [ false, true ] as $emitter ) {
	$changed = FullFormProbePatch::field( $field, $emitter, false );
	check( str_contains( $changed, 'class WDDeferredPFFormFieldProbe' ), 'Private field' );
	check( str_contains( $changed, "++self::\$wdTrace['argument_catalogue_calls'];" ), 'Catalogue counter' );
	token_get_all( $changed, TOKEN_PARSE );
}
foreach ( [ 'fr' => "Nom de page d'argument", 'en' => 'Argument title' ] as $lang => $property ) {
	$common = 'input type=tokens|max values=1|delimiter=@@@|mandatory';
	$make = static fn ( string $arg ): string => '<noinclude>Doc</noinclude><includeonly>{{{field|page|hidden}}}{{{field|page|' . $common . '|' . $arg . '}}}</includeonly>';
	$a = FieldVariants::prepare( $make( "property=$property|values from property=$property" ), $lang, 'category' );
	$b = FieldVariants::prepare( $make( 'values from category=Arguments' ), $lang, 'category' );
	check( $a['form'] === $b['form'], 'Preserve already-native form' );
	rejects( static fn () => FieldVariants::prepare( $make( 'category=Arguments' ), $lang, 'category' ) );
	rejects( static fn () => FieldVariants::prepare( $make( "property=$property|values from category=Arguments" ), $lang, 'category' ) );
}
echo "Private printer/field transformation and guarded form migration checks passed.\n";
