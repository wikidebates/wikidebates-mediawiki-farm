<?php

declare(strict_types=1);

require_once __DIR__ . '/DeferredCategoryPatch.php';
require_once __DIR__ . '/CategoryWireProtocol.php';

/** Exact-source review candidate; no installation or writes. */
final class ProtocolPatch {
	private static function replace( string $source, string $old, string $new ): string {
		if ( substr_count( $source, $old ) !== 1 ) {
			throw new RuntimeException( 'Unexpected source anchor: ' . substr( $old, 0, 100 ) );
		}
		return str_replace( $old, $new, $source );
	}

	/** The decoder-only release keeps old HTML and catalogue behavior. */
	public static function build( string $source, bool $emitV2, bool $checkHash = true ): string {
		$source = DeferredCategoryPatch::build( $source, $checkHash );
		$source = self::replace( $source, "\t\tif ( \$canDeferCategory ) {",
			"\t\t\$f->mCanonicalCategoryEligible = \$canDeferCategory;\n" .
			"\t\tif ( \$canDeferCategory && " . ( $emitV2 ? 'true' : 'false' ) . " ) {" );
		$anchor = "\tprivate \$mDeferredCategoryValues = null;";
		// Inline the small protocol class as private static methods. The generated
		// PHP has no dependency on the lab package and no new global setting.
		$code = file_get_contents( __DIR__ . '/CategoryWireProtocol.php' );
		$start = strpos( $code, 'final class CategoryWireProtocol {' );
		$end = strrpos( $code, '}' );
		if ( $start === false || $end === false ) {
			throw new RuntimeException( 'Cannot inline protocol' );
		}
		$start = strpos( $code, '{', $start ) + 1;
		$body = substr( $code, $start, $end - $start );
		$body = str_replace( [ 'public const ', 'public static function ', 'const READY ', 'const PENDING ', 'self::READY', 'self::PENDING' ],
			[ 'private const ', 'private static function ', 'const WD_CATEGORY_READY ', 'const WD_CATEGORY_PENDING ', 'self::WD_CATEGORY_READY', 'self::WD_CATEGORY_PENDING' ], $body );
		foreach ( [ 'renderedValues', 'submittedValues', 'digest', 'pending', 'canonical' ] as $method ) {
			$body = str_replace( [ 'function ' . $method . '(', 'self::' . $method . '(' ],
				[ 'function wdCategory' . ucfirst( $method ) . '(', 'self::wdCategory' . ucfirst( $method ) . '(' ], $body );
		}
		$source = self::replace( $source, $anchor, "\tprivate bool \$mCanonicalCategoryEligible = false;\n" . $anchor . "\n" . $body );
		$old = <<<'CODE'
			if ( $form_submitted && $field_query_val != '' ) {
				if ( $this->mDeferredCategoryValues !== null ) {
					$marker = $template_instance_query_values['map_field'][$field_name] ?? null;
					if ( $marker === 'wd-category-title-v1' ) {
						unset( $template_instance_query_values['map_field'][$field_name] );
					} elseif ( $marker !== null ) {
						$this->ensureDeferredCategoryValues();
					}
				}
CODE;
		$new = <<<'CODE'
			// A pending marker is checked even for an empty or removed value.
			// A decoder-only rollback also recognizes v2, independently of deferral.
			if ( $form_submitted ) {
				$marker = $template_instance_query_values['map_field'][$field_name] ?? null;
				if ( is_string( $marker ) && str_starts_with( $marker, 'wd-category-' ) ) {
					if ( self::wdCategoryCanonical( $marker, $field_query_val, $this->mInputType, $this->mCanonicalCategoryEligible ) ) {
						// The validated wire values are already canonical. Avoid
						// the legacy array-to-checkbox conversion heuristic.
						$canonicalValues = self::wdCategorySubmittedValues( $field_query_val, $this->mInputType );
						$maximum = (int)( $this->mFieldArgs['max values'] ?? 0 );
						if ( $this->mInputType === 'tokens' && $maximum > 0 && count( $canonicalValues ) > $maximum ) {
							throw new RuntimeException( 'Too many category values; reload the form before saving.' );
						}
						return implode( $delimiter . ' ', $canonicalValues );
					}
				} elseif ( $this->mDeferredCategoryValues !== null && $marker !== null ) {
					$this->ensureDeferredCategoryValues();
				}
			}
			if ( $form_submitted && $field_query_val != '' ) {
CODE;
		$source = self::replace( $source, $old, $new );
		// Emit a pending marker even if display titles are disabled. Noneligible
		// fields use the untouched marker and mapping. The real source has the
		// mUseDisplayTitle condition; the stripped structural fixture does not.
		$condition = "\t\t\t\$this->mUseDisplayTitle ) {";
		if ( $checkHash || str_contains( $source, $condition ) ) {
			$source = self::replace( $source, $condition,
				"\t\t\t\$this->mUseDisplayTitle || \$this->mDeferredCategoryValues !== null ) {" );
		}
		$marker = '$this->mDeferredCategoryValues !== null ? \'wd-category-title-v1\' : \'true\'';
		if ( substr_count( $source, $marker ) !== 2 ) {
			throw new RuntimeException( 'Unexpected marker generation' );
		}
		return str_replace( $marker, '$this->mDeferredCategoryValues !== null ? self::wdCategoryPending( $cur_value, $this->mInputType, (string)( $this->mFieldArgs[\'delimiter\'] ?? \',\' ), (int)( $this->mFieldArgs[\'max values\'] ?? 0 ) ) : \'true\'', $source );
	}

	public static function buildWidget( string $source, string $kind, bool $checkHash = true ): string {
		return self::replace( DeferredCategoryPatch::buildWidget( $source, $kind, $checkHash ),
			"\$inputAttrs['data-wd-category-title'] = 'v1';", "\$inputAttrs['data-wd-category-title'] = 'v2';" );
	}
}
