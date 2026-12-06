<?php

declare(strict_types=1);

/** Transform only the exact field reviewed in the successful laboratory. */
final class SectionFormMigrationPlan {
	public static function transform( string $source, array $expected ): array {
		if ( preg_match_all( '~<includeonly>(.*?)</includeonly>~is', $source, $sections, PREG_OFFSET_CAPTURE ) !== 1 ) {
			throw new RuntimeException( 'Expected exactly one includeonly section' );
		}
		[ $form, $offset ] = $sections[1][0];
		if ( preg_match_all( '/\{\{\{field\|(?:rubriques?|sections)\|(?:[^{}]*\|)?input type=(?:checkboxes|radiobutton)\|[^{}]*\}\}\}/u', $form, $fields ) !== 1 ) {
			throw new RuntimeException( 'Expected exactly one literal section selection field' );
		}
		$old = $expected['old_field'];
		$new = $expected['new_field'];
		if ( $fields[0][0] === $new && substr_count( $form, $new ) === 1 ) {
			return [ 'status' => 'already', 'new_source' => $source ];
		}
		if ( $fields[0][0] !== $old || substr_count( $form, $old ) !== 1 || str_contains( $form, $new ) ) {
			throw new RuntimeException( 'Section field changed; do not guess a replacement' );
		}
		$changed = substr_replace( $form, $new, strpos( $form, $old ), strlen( $old ) );
		return [
			'status' => 'ready',
			'new_source' => substr_replace( $source, $changed, $offset, strlen( $form ) ),
		];
	}
}
