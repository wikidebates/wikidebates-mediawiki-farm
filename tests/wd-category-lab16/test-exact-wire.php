<?php

declare(strict_types=1);
require_once __DIR__ . '/ProtocolPatch.php';

// Isolated tests of the exact generated PFFormField class. Only the unrelated
// Translate extension check is stubbed; no MediaWiki runtime is claimed.
final class PFUtils {
	public static function isTranslateEnabled() { return false; }
}
function verify( bool $ok, string $test ): void {
	if ( !$ok ) { throw new RuntimeException( $test ); }
	echo "PASS $test\n";
}
$dir = $argv[1] . '/PageFormsWikidebates/includes/';
require $dir . 'PF_TemplateField.php';
$source = file_get_contents( $dir . 'PF_FormField.php' );
foreach ( [ false, true ] as $emit ) {
	$name = 'ExactPF' . (int)$emit;
	$candidate = str_replace( 'WDDeferredPFFormFieldProbe', $name,
		DeferredCategoryPatch::probeClass( ProtocolPatch::build( $source, $emit ) ) );
	eval( substr( $candidate, 5 ) );
	$class = new ReflectionClass( $name );
	foreach ( [ ';', '@@@' ] as $delimiter ) {
		$f = $class->newInstanceWithoutConstructor();
		foreach ( [ 'template_field' => PFTemplateField::create( 'page', null ), 'mInputType' => 'tokens',
			'mFieldArgs' => [ 'delimiter' => $delimiter, 'max values' => '1' ], 'mCanonicalCategoryEligible' => true ] as $key => $value ) {
			$class->getProperty( $key )->setValue( $f, $value );
		}
		$title = "L'argument (A) $delimiter un titre";
		$pending = CategoryWireProtocol::pending( $title, 'tokens', $delimiter, 1 );
		verify( CategoryWireProtocol::renderedValues( $title, 'tokens', $delimiter, 1 ) === [ $title ], "$name single title $delimiter" );
		$inlined = $class->getMethod( 'wdCategoryPending' )->invoke( null, $title, 'tokens', $delimiter, 1 );
		verify( $pending === $inlined, "$name pending digest $delimiter" );
		$invoke = static fn ( $marker, $value ) => $f->getCurrentValue( [ 'page' => $value, 'map_field' => [ 'page' => $marker ] ], true, true, false );
		verify( $invoke( $pending, [ $title, 'is_list' => '1' ] ) === $title, "$name unchanged single $delimiter" );
		verify( $invoke( CategoryWireProtocol::READY, [ $title ] ) === $title, "$name avoids checkbox coercion $delimiter" );
		verify( $invoke( CategoryWireProtocol::READY, [ 'is_list' => '1' ] ) === '', "$name cleared value $delimiter" );
		foreach ( [ [ $pending, [ 'Different label', 'is_list' => '1' ] ], [ CategoryWireProtocol::READY, [ 'A', 'B', 'is_list' => '1' ] ] ] as [ $marker, $value ] ) {
			$refused = false;
			try { $invoke( $marker, $value ); } catch ( RuntimeException $e ) { $refused = true; }
			verify( $refused, "$name invalid wire refused $delimiter" );
		}
	}
}
