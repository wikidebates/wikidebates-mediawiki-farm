<?php

declare(strict_types=1);

require_once __DIR__ . '/CategoryFormMigrationPlan.php';

function same( mixed $expected, mixed $actual, string $message ): void {
	if ( $expected !== $actual ) {
		throw new RuntimeException( 'Failed: ' . $message );
	}
}

function refuses( string $source, array $expected ): void {
	try {
		CategoryFormMigrationPlan::transform( $source, $expected );
	} catch ( RuntimeException $e ) {
		return;
	}
	throw new RuntimeException( 'Invalid definition accepted' );
}

$manifest = json_decode( file_get_contents( __DIR__ . '/manifest.json' ), true, 32, JSON_THROW_ON_ERROR );
$count = 0;
foreach ( $manifest['wikis'] as $lang => $forms ) {
	$fixtures = json_decode( file_get_contents( __DIR__ . '/' . $lang . '-form-fixtures.json' ),
		true, 32, JSON_THROW_ON_ERROR );
	same( array_keys( $forms ), array_keys( $fixtures ), 'All four actual forms' );
	foreach ( $forms as $name => $expected ) {
		$source = $fixtures[$name];
		same( $expected['reference_sha256'], hash( 'sha256', $source ), 'Exact public source' );
		same( 1, substr_count( $source, $expected['old_field'] ), 'Unique target in fixture' );
		$target = str_replace( $expected['old_field'], $expected['new_field'], $source );
		same( [ 'status' => 'ready', 'new_source' => $target ],
			CategoryFormMigrationPlan::transform( $source, $expected ), 'Exact change: ' . $name );
		same( [ 'status' => 'already', 'new_source' => $target ],
			CategoryFormMigrationPlan::transform( $target, $expected ), 'Idempotence: ' . $name );
		$prefix = "<noinclude>Unrelated change</noinclude>\n";
		same( $prefix . $target,
			CategoryFormMigrationPlan::transform( $prefix . $source, $expected )['new_source'],
			'Preserve unrelated source edits' );
		refuses( str_replace( $expected['old_field'],
			$expected['old_field'] . $expected['old_field'], $source ), $expected );
		refuses( str_replace( $expected['old_field'],
			str_replace( 'max values=1', 'max values=2', $expected['old_field'] ), $source ), $expected );
		refuses( str_replace( $expected['old_field'], '', $source ), $expected );
		refuses( $source . '<includeonly>Another section</includeonly>', $expected );
		$count++;
	}
}
echo "OK: $count exact FR/EN fixtures, idempotence, unrelated edits and refusal cases\n";
