<?php

declare(strict_types=1);
require __DIR__ . '/SectionFormMigrationPlan.php';

function same( mixed $expected, mixed $actual ): void {
	if ( $expected !== $actual ) {
		throw new RuntimeException( 'Unexpected migration result' );
	}
}

function refuses( string $source, array $expected ): void {
	try {
		SectionFormMigrationPlan::transform( $source, $expected );
	} catch ( RuntimeException $e ) {
		return;
	}
	throw new RuntimeException( 'Unexpected acceptance' );
}

$manifest = json_decode( file_get_contents( __DIR__ . '/manifest.json' ), true, 32, JSON_THROW_ON_ERROR );
$count = 0;
foreach ( $manifest['wikis'] as $lang => $forms ) {
	same( $lang === 'fr' ? 10 : 7, count( $forms ) );
	foreach ( $forms as $name => $expected ) {
		$source = "<noinclude>Unchanged documentation</noinclude>\n<includeonly>\n" .
			$expected['old_field'] . "\n</includeonly>";
		$target = str_replace( $expected['old_field'], $expected['new_field'], $source );
		same( [ 'status' => 'ready', 'new_source' => $target ],
			SectionFormMigrationPlan::transform( $source, $expected ) );
		same( [ 'status' => 'already', 'new_source' => $target ],
			SectionFormMigrationPlan::transform( $target, $expected ) );
		same( $target, str_replace( $lang === 'fr' ? '|property=Rubrique' : '|property=Section', '', $source ) );
		refuses( str_replace( $expected['old_field'], $expected['old_field'] . $expected['old_field'], $source ), $expected );
		refuses( str_replace( '|values=', '|values=Changed, ', $source ), $expected );
		refuses( $source . '<includeonly>Other</includeonly>', $expected );
		$count++;
	}
}
echo "OK: $count reviewed section fields, exact replacement and refusal checks\n";
