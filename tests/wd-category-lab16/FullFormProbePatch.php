<?php

declare(strict_types=1);

require_once __DIR__ . '/ProtocolPatch.php';

/** Private test copies only; never installs or updates Page Forms. */
final class FullFormProbePatch {
	public const PRINTER_SHA = '3a4f0a817c4c4aa2840f02aeac38eb064b0a54b67cea0e0d82dd48b7c2b54e5d';
	private static function replace( string $source, string $old, string $new ): string {
		if ( substr_count( $source, $old ) !== 1 ) {
			throw new RuntimeException( 'Unexpected probe source anchor' );
		}
		return str_replace( $old, $new, $source );
	}

	public static function field( string $source, bool $emitter, bool $checkHash = true ): string {
		$source = ProtocolPatch::build( $source, $emitter, $checkHash );
		$anchor = "\tprivate bool \$mCanonicalCategoryEligible = false;";
		$source = self::replace( $source, $anchor, <<<'CODE'
	public static array $wdTrace = [ 'eligible' => 0, 'deferred' => 0, 'argument_catalogue_calls' => 0, 'forced' => 0 ];
	private bool $mCanonicalCategoryEligible = false;
CODE
		);
		$anchor = "\t\t\$f->mCanonicalCategoryEligible = \$canDeferCategory;";
		$source = self::replace( $source, $anchor, $anchor . "\n" . <<<'CODE'
		if ( $canDeferCategory && $valuesSource === 'Arguments' ) {
			++self::$wdTrace['eligible'];
		}
CODE
		);
		$anchor = "\t\t\t\$f->mDeferredCategoryValues = \$possibleValueArgs;";
		$source = self::replace( $source, $anchor, $anchor . "\n" . <<<'CODE'
			if ( $valuesSource === 'Arguments' ) {
				++self::$wdTrace['deferred'];
			}
CODE
		);
		$anchor = "\tprivate function setPossibleValues( \$valuesSourceType, \$valuesSource, \$values, \$cargo_table, \$cargo_field, \$cargo_where ) {";
		$source = self::replace( $source, $anchor, $anchor . "\n" . <<<'CODE'
		if ( $valuesSourceType === 'category' && $valuesSource === 'Arguments' ) {
			++self::$wdTrace['argument_catalogue_calls'];
		}
CODE
		);
		$anchor = "\t\t\t\$args = \$this->mDeferredCategoryValues;";
		$source = self::replace( $source, $anchor, $anchor . "\n" . <<<'CODE'
			if ( $args[1] === 'Arguments' ) {
				++self::$wdTrace['forced'];
			}
CODE
		);
		return DeferredCategoryPatch::probeClass( $source );
	}

	public static function printer( string $source, bool $checkHash = true ): string {
		if ( $checkHash && !hash_equals( self::PRINTER_SHA, hash( 'sha256', $source ) ) ) {
			throw new RuntimeException( 'Installed form printer changed' );
		}
		foreach ( token_get_all( $source ) as $token ) {
			if ( is_array( $token ) && in_array( $token[0],
				[ T_DIR, T_FILE, T_REQUIRE, T_REQUIRE_ONCE, T_INCLUDE, T_INCLUDE_ONCE ], true ) ) {
				throw new RuntimeException( 'Path-sensitive printer refused' );
			}
		}
		// Redirect the exact field factory and keep the original input hook
		// registry; select the private widgets only for the v2 fields.
		$source = self::replace( $source, 'class PFFormPrinter', 'class WDCategoryFormPrinter' );
		if ( !str_contains( $source, 'PFFormField::newFromFormFieldTag' ) ) {
			throw new RuntimeException( 'Form printer factory not recognized' );
		}
		$source = preg_replace( '/\bPFFormField\b/', 'WDDeferredPFFormFieldProbe', $source );
		$anchor = "\t\t\t\$form_input = new \$class_name( \$wgPageFormsFieldNum, \$cur_value, \$form_field->getInputName(), \$form_field->isDisabled(), \$other_args );";
		return self::replace( $source, $anchor, <<<'CODE'
			if ( !empty( $other_args['wd canonical category'] ) ) {
				if ( $class_name === 'PFTokensInput' ) {
					$class_name = 'WDCanonicalPFTokensInput';
				} elseif ( $class_name === 'PFComboBoxInput' ) {
					$class_name = 'WDCanonicalPFComboBoxInput';
				} else {
					throw new RuntimeException( 'Unexpected canonical widget class' );
				}
			}
CODE
			. "\n" . $anchor );
	}
}
