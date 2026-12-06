<?php
require_once __DIR__ . '/CategoryWireProtocol.php';
function check( bool $condition, string $name ): void {
	if ( !$condition ) { throw new RuntimeException( $name ); }
	echo "OK $name\n";
}
function refused( callable $fn, string $name ): void {
	try { $fn(); } catch ( RuntimeException $e ) { echo "OK $name\n"; return; }
	throw new LogicException( 'Unsafe acceptance: ' . $name );
}
$initial = [ "L'argument (A)", 'Argument B', 'Absent (titre)' ];
$raw = $initial + [ 'is_list' => '1' ];
$pending = CategoryWireProtocol::pending( implode( '@@@', $initial ), 'tokens', '@@@' );
check( CategoryWireProtocol::canonical( $pending, $raw, 'tokens', true ), 'Untouched field can remain lazy' );
check( CategoryWireProtocol::canonical( CategoryWireProtocol::READY, [ 'Other' ], 'tokens', true ), 'Ready client may change IDs' );
check( !CategoryWireProtocol::canonical( 'true', $raw, 'tokens', true ), 'Historical form retains historical mapping' );
check( !CategoryWireProtocol::canonical( null, $raw, 'tokens', true ), 'Unmarked form retains historical path' );
refused( fn () => CategoryWireProtocol::canonical( $pending, [ "Meme libelle (L'argument (A))" ], 'tokens', true ), 'Old JS / new HTML cannot save label' );
refused( fn () => CategoryWireProtocol::canonical( $pending, [ $initial[1], $initial[0], $initial[2] ], 'tokens', true ), 'Unconfirmed reorder rejected' );
refused( fn () => CategoryWireProtocol::canonical( $pending, null, 'tokens', true ), 'Unconfirmed removal rejected' );
refused( fn () => CategoryWireProtocol::canonical( CategoryWireProtocol::READY, $raw, 'tokens', false ), 'Changed schema rejected' );
refused( fn () => CategoryWireProtocol::canonical( 'wd-category-title-v1', $raw, 'tokens', true ), 'Unknown protocol rejected' );
refused( fn () => CategoryWireProtocol::canonical( CategoryWireProtocol::READY, [ [ 'Bad' ] ], 'tokens', true ), 'Malformed list rejected' );
check( CategoryWireProtocol::canonical( CategoryWireProtocol::pending( '', 'tokens', '@@@' ), [ 'is_list' => '1' ], 'tokens', true ), 'Uninitialized empty field accepted' );
check( CategoryWireProtocol::canonical( CategoryWireProtocol::pending( 'A (B)', 'combobox', ',' ), 'A (B)', 'combobox', true ), 'Untouched combobox retains exact title' );
refused( fn () => CategoryWireProtocol::canonical( CategoryWireProtocol::pending( 'A (B)', 'combobox', ',' ), '', 'combobox', true ), 'Unconfirmed combobox clear rejected' );
check( CategoryWireProtocol::canonical( CategoryWireProtocol::READY, '', 'combobox', true ), 'Confirmed combobox clear accepted' );
check( CategoryWireProtocol::renderedValues( ' A @@@ B @@@ ', 'tokens', '@@@' ) === [ 'A', 'B' ], 'Rendered list follows widget trimming' );
check( CategoryWireProtocol::renderedValues( [ 'A' => 'Label' ], 'combobox', ',' ) === [ 'A' ], 'Rendered associative combobox uses key' );
