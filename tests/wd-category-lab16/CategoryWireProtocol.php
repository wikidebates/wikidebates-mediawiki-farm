<?php

declare(strict_types=1);

/** Laboratory protocol. Marker detects accidental version mismatch, not authorization. */
final class CategoryWireProtocol {
	public const READY = 'wd-category-title-v2';
	public const PENDING = 'wd-category-pending-v2:';

	/** The exact values emitted by the candidate widgets, before JS initializes. */
	public static function renderedValues( $value, string $input, string $delimiter, int $maximum = 0 ): array {
		if ( $input === 'tokens' ) {
			if ( $delimiter === '' ) {
				throw new RuntimeException( 'Empty delimiter' );
			}
			if ( is_array( $value ) ) {
				$value = implode( $delimiter, $value );
			}
			if ( $maximum === 1 ) {
				$value = trim( (string)$value );
				return $value === '' ? [] : [ $value ];
			}
			return array_values( array_filter( array_map( 'trim', explode( $delimiter, (string)$value ) ),
				static fn ( string $v ): bool => $v !== '' ) );
		}
		if ( $input !== 'combobox' ) {
			throw new RuntimeException( 'Unexpected category widget' );
		}
		$value = is_array( $value ) ? (string)( array_key_first( $value ) ?? '' ) : (string)$value;
		return $value === '' ? [] : [ $value ];
	}

	private static function digest( array $values ): string {
		return hash( 'sha256', json_encode( $values,
			JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES ) );
	}

	public static function pending( $value, string $input, string $delimiter, int $maximum = 0 ): string {
		return self::PENDING . self::digest( self::renderedValues( $value, $input, $delimiter, $maximum ) );
	}

	/** Strict wire representation of an HTML select, not an arbitrary PF autoedit request. */
	public static function submittedValues( $value, string $input ): array {
		if ( $input === 'tokens' ) {
			if ( $value === null ) {
				return [];
			}
			if ( !is_array( $value ) ) {
				throw new RuntimeException( 'Unexpected tokens submission' );
			}
			$out = [];
			foreach ( $value as $key => $item ) {
				if ( $key === 'is_list' && $item === '1' ) {
					continue;
				}
				if ( !is_int( $key ) || !is_string( $item ) || $item === '' ) {
					throw new RuntimeException( 'Unexpected tokens submission' );
				}
				$out[] = $item;
			}
			return $out;
		}
		if ( $input !== 'combobox' || ( $value !== null && !is_string( $value ) ) ) {
			throw new RuntimeException( 'Unexpected combobox submission' );
		}
		return $value === null || $value === '' ? [] : [ $value ];
	}

	/** true = preserve canonical IDs; false = use the historical mapping. Never guess from a label. */
	public static function canonical( $marker, $value, string $input, bool $eligible ): bool {
		if ( $marker === null || $marker === 'true' || $marker === true ) {
			return false;
		}
		if ( !is_string( $marker ) || !str_starts_with( $marker, 'wd-category-' ) ) {
			return false;
		}
		if ( !$eligible ) {
			throw new RuntimeException( 'Category field changed; reload the form before saving.' );
		}
		$values = self::submittedValues( $value, $input );
		if ( $marker === self::READY ) {
			return true;
		}
		if ( preg_match( '/^wd-category-pending-v2:[a-f0-9]{64}$/D', $marker ) &&
			hash_equals( self::PENDING . self::digest( $values ), $marker ) ) {
			return true;
		}
		throw new RuntimeException( 'Category input protocol mismatch; reload the form before saving.' );
	}
}
