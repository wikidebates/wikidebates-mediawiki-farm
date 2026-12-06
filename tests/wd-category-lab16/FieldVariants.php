<?php

declare(strict_types=1);

/** Transform only the recognized literal visible relation field in memory. */
final class FieldVariants {
	public static function prepare( string $source, string $language, string $variant ): array {
		if ( !in_array( $language, [ 'fr', 'en' ], true ) || $variant !== 'category' ) {
			throw new InvalidArgumentException( 'Unknown variant or language' );
		}
		$property = $language === 'fr' ? "Nom de page d'argument" : 'Argument title';
		if ( preg_match_all( '~<includeonly>(.*?)</includeonly>~is', $source, $sections ) !== 1 ) {
			throw new RuntimeException( 'Expected one includeonly section' );
		}
		$form = $sections[1][0];
		$count = preg_match_all( '/\{\{\{field\|page\|[^{}]*\}\}\}/u', $form, $matches, PREG_OFFSET_CAPTURE );
		if ( $count === false ) { throw new RuntimeException( 'Invalid form source' ); }
		$fields = [];
		foreach ( $matches[0] as [ $tag, $offset ] ) {
			$parts = explode( '|', substr( $tag, 3, -3 ) );
			if ( in_array( 'input type=tokens', $parts, true ) ) {
				$fields[] = [ $parts, $tag, $offset ];
			}
		}
		if ( count( $fields ) !== 1 ) {
			throw new RuntimeException( 'Expected exactly one literal visible tokens relation field' );
		}
		[ $parts, $tag, $offset ] = $fields[0];
		$hasProperty = false;
		$hasCategory = false;
		foreach ( $parts as $part ) {
			$key = trim( explode( '=', $part, 2 )[0] );
			if ( in_array( $part, [ 'property=' . $property, 'values from property=' . $property ], true ) ) {
				$hasProperty = true;
			} elseif ( $part === 'values from category=Arguments' ) {
				$hasCategory = true;
			} elseif ( in_array( $key, [ 'property', 'category', 'values', 'values dependent on',
				'autocomplete field type', 'autocompletion source' ], true ) ||
				str_starts_with( $key, 'mapping ' ) || str_starts_with( $key, 'values from ' ) ) {
				throw new RuntimeException( 'Unexpected autocomplete or mapping configuration' );
			}
		}
		if ( $hasProperty === $hasCategory || !in_array( 'mandatory', $parts, true ) ||
			!in_array( 'max values=1', $parts, true ) || !( in_array( 'delimiter=@@@', $parts, true ) xor in_array( 'delimiter=;', $parts, true ) ) ) {
			throw new RuntimeException( 'Unexpected source, cardinality or delimiter' );
		}
		if ( $hasProperty ) {
			$parts = array_values( array_filter( $parts, static fn ( string $part ): bool =>
				!in_array( $part, [ 'property=' . $property, 'values from property=' . $property ], true ) ) );
			$parts[] = 'values from category=Arguments';
			$form = substr_replace( $form, '{{{' . implode( '|', $parts ) . '}}}', $offset, strlen( $tag ) );
		}
		return [ 'parts' => $parts, 'form' => $form, 'property' => $property ];
	}
}
