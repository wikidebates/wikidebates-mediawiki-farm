<?php
require_once __DIR__ . '/ProtocolPatch.php';
function check( bool $condition, string $name ): void {
	if ( !$condition ) { throw new RuntimeException( $name ); }
	echo "OK $name\n";
}
$src = file_get_contents( __DIR__ . '/fixture-methods.php' );
foreach ( [ false, true ] as $emitV2 ) {
	$patched = ProtocolPatch::build( $src, $emitV2, false );
	$renamed = DeferredCategoryPatch::probeClass( $patched );
	$renamed = str_replace( 'WDDeferredPFFormFieldProbe', 'WDProbe' . (int)$emitV2, $renamed );
	eval( substr( $renamed, 5 ) );
	$class = 'WDProbe' . (int)$emitV2;
	$pending = new ReflectionMethod( $class, 'wdCategoryPending' );
	$canonical = new ReflectionMethod( $class, 'wdCategoryCanonical' );
	$marker = $pending->invoke( null, 'A (B)@@@C', 'tokens', '@@@' );
	check( $marker === CategoryWireProtocol::pending( 'A (B)@@@C', 'tokens', '@@@' ), 'inlined pending digest: ' . (int)$emitV2 );
	check( $canonical->invoke( null, $marker, [ 'A (B)', 'C', 'is_list' => '1' ], 'tokens', true ), 'inlined unchanged acceptance: ' . (int)$emitV2 );
	check( $canonical->invoke( null, CategoryWireProtocol::READY, [ 'D (E)' ], 'tokens', true ), 'inlined confirmed value: ' . (int)$emitV2 );
	try {
		$canonical->invoke( null, $marker, [ 'Label (A (B))' ], 'tokens', true );
		throw new LogicException( 'Unsafe acceptance' );
	} catch ( RuntimeException $e ) {
		check( str_contains( $e->getMessage(), 'protocol mismatch' ), 'inlined refusal: ' . (int)$emitV2 );
	}
	check( str_contains( $patched, '$canDeferCategory && ' . ( $emitV2 ? 'true' : 'false' ) ), 'compile-time emitter: ' . (int)$emitV2 );
}
foreach ( [ 'tokens', 'combobox' ] as $kind ) {
	$source = ProtocolPatch::buildWidget( file_get_contents( __DIR__ . "/fixture-$kind.php" ), $kind, false );
	check( str_contains( $source, "['data-wd-category-title'] = 'v2'" ), "$kind marker version" );
}
