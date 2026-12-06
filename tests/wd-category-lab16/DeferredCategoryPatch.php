<?php

declare(strict_types=1);

/**
 * Exact-source experiment only. No installation, settings or wiki writes.
 * Only ordinary remote category widgets use a canonical title protocol.
 * Legacy submissions and explicit catalogue consumers retain the old path.
 */
final class DeferredCategoryPatch {
	public const BASE_SHA256 = '9b8d6862e36599f378f6891527855acf34e7898270e7a679e70c0412d3cc1a7d';

	private static function replaceOnce( string $source, string $old, string $new ): string {
		if ( substr_count( $source, $old ) !== 1 ) {
			throw new RuntimeException( 'Unexpected or ambiguous source anchor: ' . substr( $old, 0, 100 ) );
		}
		return str_replace( $old, $new, $source );
	}

	public static function build( string $source, bool $checkHash = true ): string {
		if ( $checkHash && !hash_equals( self::BASE_SHA256, hash( 'sha256', $source ) ) ) {
			throw new RuntimeException( 'Installed PF_FormField.php has changed; candidate not generated.' );
		}
		$start = "\t\t\$f->setPossibleValues( \$valuesSourceType, \$valuesSource, \$values, \$cargo_table, \$cargo_field, \$cargo_where );";
		$end = "\n\t\tif ( \$template_in_form->allowsMultiple() ) {";
		$offset = strpos( $source, $start );
		$stop = $offset === false ? false : strpos( $source, $end, $offset );
		if ( $offset === false || $stop === false || substr_count( $source, $start ) !== 1 ) {
			throw new RuntimeException( 'Cannot isolate initial mapping block.' );
		}
		$old = substr( $source, $offset, $stop - $offset );
		if ( !str_contains( $old, 'PFMappingUtils::getMappedValuesForInput' ) ||
			!str_contains( $old, "setFieldArg( 'reverselookup', true )" ) ) {
			throw new RuntimeException( 'Mapping block not recognized.' );
		}
		$dispatch = <<<'CODE'
		// Ordinary remote category widgets do not need a catalogue.
		// Keep explicit catalogue consumers and nonordinary inputs unchanged.
		$canDeferCategory = $valuesSourceType === 'category' && is_string( $valuesSource ) &&
			trim( $valuesSource ) !== '' && !preg_match( '/[{}\[\]<>|]/', $valuesSource ) &&
			$values === null && $categoryFromTemplate === null && $namespaceFromTemplate === null &&
			$cargo_table === null && $cargo_field === null && $cargo_where === null &&
			$semantic_property === null && in_array( $f->template_field->getSemanticProperty(), [ null, '' ], true ) &&
			( !method_exists( $template_in_form, 'getDisplay' ) ||
				!in_array( $template_in_form->getDisplay(), [ 'spreadsheet', 'calendar' ], true ) ) &&
			!$form_is_disabled && !$f->mIsRestricted && !$f->mIsHidden && !$show_on_select &&
			in_array( $f->mInputType, [ 'tokens', 'combobox' ], true ) &&
			!array_diff( array_keys( $f->mFieldArgs ), [
				'input type', 'values from category', 'max values', 'size', 'delimiter',
				'mandatory', 'placeholder', 'list', 'existing values only', 'class',
				'default', 'preload', 'maxlength', 'remote autocompletion'
			] );
		$possibleValueArgs = [ $valuesSourceType, $valuesSource, $values, $cargo_table, $cargo_field, $cargo_where ];
		if ( $canDeferCategory ) {
			$f->mDeferredCategoryValues = $possibleValueArgs;
		} else {
			$f->initializePossibleValuesAndMapping( ...$possibleValueArgs );
		}

CODE;
		$source = self::replaceOnce( $source, $old, $dispatch );
		$oldBody = str_replace( '$f->', '$this->', rtrim( $old ) );
		$methods = <<<'CODE'
	/** @var array|null Arguments of a not-yet-needed remote category catalogue. */
	private $mDeferredCategoryValues = null;

	private function ensureDeferredCategoryValues() {
		if ( $this->mDeferredCategoryValues !== null ) {
			$args = $this->mDeferredCategoryValues;
			$this->mDeferredCategoryValues = null;
			$this->initializePossibleValuesAndMapping( ...$args );
		}
	}

	private function initializePossibleValuesAndMapping( $valuesSourceType, $valuesSource, $values, $cargo_table, $cargo_field, $cargo_where ) {

CODE;
		$methods .= $oldBody . "\n\t}\n\n";
		$anchor = "\tprivate function setPossibleValues( \$valuesSourceType, \$valuesSource, \$values, \$cargo_table, \$cargo_field, \$cargo_where ) {";
		$source = self::replaceOnce( $source, $anchor, $methods . $anchor );
		// Explicit callers of the catalogue must still see the historical values.
		$pattern = '/(\t(?:public )?function getPossibleValues\(\s*\)\s*\{\R)/';
		$source = preg_replace_callback( $pattern, static fn ( array $m ): string =>
			$m[1] . "\t\t\$this->ensureDeferredCategoryValues();\n", $source, -1, $count );
		if ( !is_string( $source ) || $count !== 1 ) {
			throw new RuntimeException( 'Cannot locate getPossibleValues.' );
		}
		// Old forms already open in the browser still submit the old map marker.
		// Only those old submissions may use the old catalogue. New submissions
		// carry canonical names and must not reverse-map a label to a title.
		$anchor = "\t\t\tif ( \$form_submitted && \$field_query_val != '' ) {\n";
		$source = self::replaceOnce( $source, $anchor, $anchor . <<<'CODE'
				if ( $this->mDeferredCategoryValues !== null ) {
					$marker = $template_instance_query_values['map_field'][$field_name] ?? null;
					if ( $marker === 'wd-category-title-v1' ) {
						unset( $template_instance_query_values['map_field'][$field_name] );
					} elseif ( $marker !== null ) {
						$this->ensureDeferredCategoryValues();
					}
				}
CODE
		. "\n" );
		$anchor = "\tpublic function valueStringToLabels( \$valueString, \$delimiter, \$formSubmitted ) {\n";
		$source = self::replaceOnce( $source, $anchor, $anchor .
			"\t\tif ( \$this->mDeferredCategoryValues !== null ) {\n\t\t\treturn \$valueString;\n\t\t}\n" );
		// The widget resolves only the selected names. It never uses the label
		// as the value, even if the label contains the field delimiter.
		$anchor = "\t\tif ( \$this->mPossibleValues != null ) {\n\t\t\t\$other_args['possible_values'] = \$this->mPossibleValues;";
		$source = self::replaceOnce( $source, $anchor,
			"\t\tif ( \$this->mDeferredCategoryValues !== null ) {\n" .
			"\t\t\t\$other_args['possible_values'] = [];\n" .
			"\t\t\t\$other_args['wd canonical category'] = true;\n" .
			"\t\t\t\$other_args['wd category display title'] = \$this->mUseDisplayTitle;\n" .
			"\t\t} elseif ( \$this->mPossibleValues != null ) {\n\t\t\t\$other_args['possible_values'] = \$this->mPossibleValues;" );
		// Version the already existing hidden map_field marker. This deliberately
		// preserves the old mapping path for forms opened before the change.
		foreach ( [ '[num][map_field][', '[map_field][' ] as $part ) {
			$old = "Html::hidden( \$template_name . '$part' . \$field_name . ']', 'true' )";
			$new = "Html::hidden( \$template_name . '$part' . \$field_name . ']', " .
				"\$this->mDeferredCategoryValues !== null ? 'wd-category-title-v1' : 'true' )";
			$source = self::replaceOnce( $source, $old, $new );
		}
		return $source;
	}

	public const WIDGET_HASHES = [
		'tokens' => 'cd1b4fc5725c625bf3e3e5ff4c7e4ff82b0926c5293403e4a4143ebc97f47089',
		'combobox' => 'd1812c50bf5bcb525abced0afe34068f148822f2e5671eaddd8f28ad831401c2',
	];

	/** Resolve labels only for explicitly selected titles, using the existing PF mapping. */
	public static function selectedLabels( array $values, array $args ): array {
		if ( empty( $args['wd category display title'] ) || !$values ) {
			return [];
		}
		$values = array_values( array_unique( array_filter( $values,
			static fn ( $value ) => is_string( $value ) && $value !== '' ) ) );
		if ( !$values ) {
			return [];
		}
		$services = \MediaWiki\MediaWikiServices::getInstance();
		// In the ordinary single-title case, the fallback is already the
		// submitted name. Only a distinct displaytitle needs read/visibility
		// checks. Keep the existing mapping path for aliases and lists.
		$singleLabel = null;
		global $wgPageFormsUseDisplayTitle;
		if ( $wgPageFormsUseDisplayTitle && count( $values ) === 1 &&
			empty( $args['reverselookup'] ) &&
			PFMappingUtils::getMappingType( $args, true ) === 'displaytitle' ) {
			$value = $values[0];
			$title = \MediaWiki\Title\Title::newFromText( $value );
			if ( $title && !$title->isExternal() && !$title->hasFragment() &&
				$title->getPrefixedText() === $value ) {
				$properties = $services->getPageProps()->getProperties( $title, 'displaytitle' );
				$display = $properties[$title->getArticleID()] ?? null;
				if ( !is_string( $display ) ||
					trim( str_replace( '&#160;', '', strip_tags( $display ) ) ) === '' ) {
					return [];
				}
				// Exactly the same decoding and comparison as PFMappingUtils.
				$display = htmlspecialchars_decode( $display );
				if ( mb_strtolower( $display, 'UTF-8' ) === mb_strtolower( $value, 'UTF-8' ) ) {
					return [];
				}
				$singleLabel = $display . ' (' . $value . ')';
			}
		}
		$anonymous = $services->getUserFactory()->newAnonymous();
		$authority = \MediaWiki\Context\RequestContext::getMain()->getAuthority();
		$values = array_values( array_filter( $values, static function ( string $value ) use ( $services, $anonymous, $authority ): bool {
			$title = \MediaWiki\Title\Title::newFromText( $value );
			if ( !$title || $title->isExternal() || $title->hasFragment() ||
				!$services->getPermissionManager()->userCan( 'read', $anonymous, $title ) ||
				!$authority->authorizeRead( 'read', $title ) ) {
				return false;
			}
			$revision = $services->getRevisionLookup()->getRevisionByTitle( $title, 0,
				\Wikimedia\Rdbms\IDBAccessObject::READ_LATEST );
			return $revision && $revision->getVisibility() === 0;
		} ) );
		if ( !$values ) {
			return [];
		}
		// Mapping is by exact key. Missing/renamed/invalid values keep their
		// original text, and labels never become submitted values.
		$mapped = $singleLabel !== null
			? [ $values[0] => $singleLabel ]
			: PFMappingUtils::getMappedValuesForInput( $values, $args );
		$out = [];
		foreach ( $values as $value ) {
			if ( isset( $mapped[$value] ) && is_string( $mapped[$value] ) && $mapped[$value] !== '' ) {
				$out[$value] = $mapped[$value];
			}
		}
		// getLabelsForTitles() in the installed Page Forms already appends
		// the real title. Do not append the same suffix a second time.
		foreach ( $out as $value => &$label ) {
			$suffix = ' (' . $value . ')';
			if ( $label !== $value && !str_ends_with( $label, $suffix ) ) {
				$label .= $suffix;
			}
		}
		unset( $label );
		return $out;
	}

	public static function buildWidget( string $source, string $kind, bool $checkHash = true ): string {
		if ( !isset( self::WIDGET_HASHES[$kind] ) ||
			( $checkHash && !hash_equals( self::WIDGET_HASHES[$kind], hash( 'sha256', $source ) ) ) ) {
			throw new RuntimeException( 'Unexpected widget source: ' . $kind );
		}
		// The helper is copied into each widget, so the generated patch has no
		// runtime dependency on this private experiment's PHP file.
		$reflection = new ReflectionMethod( self::class, 'selectedLabels' );
		$lines = file( __FILE__ );
		$helper = implode( '', array_slice( $lines, $reflection->getStartLine() - 1,
			$reflection->getEndLine() - $reflection->getStartLine() + 1 ) );
		$helper = str_replace( 'public static function selectedLabels', 'private static function wdSelectedCategoryLabels', $helper );
		$anchor = $kind === 'tokens'
			? "\tpublic static function getHTML( \$cur_value, \$input_name, \$is_mandatory, \$is_disabled, array \$other_args ) {"
			: "\tpublic static function getHTML( \$cur_value, string \$input_name, bool \$is_mandatory, bool \$is_disabled, array \$other_args ) {";
		$source = self::replaceOnce( $source, $anchor, $helper . "\n" . $anchor );
		if ( $kind === 'tokens' ) {
			$anchor = "\t\t\$cur_values = PFValuesUtils::getValuesArray( \$cur_value, \$delimiter );\n";
			$source = self::replaceOnce( $source, $anchor, <<<'CODE'
		// The legacy getValuesArray() maps page titles to labels globally.
		// In canonical mode keep the original titles in the option values.
		$cur_values = !empty( $other_args['wd canonical category'] )
			? ( (int)( $other_args['max values'] ?? 0 ) === 1
				? [ trim( (string)$cur_value ) ]
				: array_map( 'trim', explode( $delimiter, (string)$cur_value ) ) )
			: PFValuesUtils::getValuesArray( $cur_value, $delimiter );
		$wdLabels = !empty( $other_args['wd canonical category'] )
			? self::wdSelectedCategoryLabels( $cur_values, $other_args ) : [];
CODE
			. "\n" );
			$source = self::replaceOnce( $source, '$optionLabel = $current_value;',
				'$optionLabel = $wdLabels[$current_value] ?? $current_value;' );
		} else {
			$anchor = "\t\t\$className = 'pfComboBox';";
			$source = self::replaceOnce( $source, $anchor, <<<'CODE'
		if ( !empty( $other_args['wd canonical category'] ) && is_string( $cur_value ) && $cur_value !== '' ) {
			$wdLabels = self::wdSelectedCategoryLabels( [ $cur_value ], $other_args );
			$cur_label = $wdLabels[$cur_value] ?? $cur_value;
		}

CODE
			. "\n" . $anchor );
		}
		$anchor = "\t\tif ( \$remoteDataType !== null ) {\n\t\t\t\$inputAttrs['autocompletedatatype'] = \$remoteDataType;\n\t\t}";
		$source = self::replaceOnce( $source, $anchor, $anchor . <<<'CODE'

		if ( !empty( $other_args['wd canonical category'] ) ) {
			$inputAttrs['data-wd-category-title'] = 'v1';
		}
CODE
		. "\n" );
		return $source;
	}

	public static function probeWidget( string $source, string $kind ): string {
		$class = $kind === 'tokens' ? 'PFTokensInput' : 'PFComboBoxInput';
		foreach ( token_get_all( $source ) as $token ) {
			if ( is_array( $token ) && in_array( $token[0],
				[ T_DIR, T_FILE, T_REQUIRE, T_REQUIRE_ONCE, T_INCLUDE, T_INCLUDE_ONCE ], true ) ) {
				throw new RuntimeException( 'Unexpected path-sensitive widget source' );
			}
		}
		$out = preg_replace( '/\b' . $class . '\b/', 'WDCanonical' . $class, $source );
		if ( !is_string( $out ) || !str_contains( $out, 'class WDCanonical' . $class ) ) {
			throw new RuntimeException( 'Cannot isolate widget' );
		}
		return $out;
	}

	public static function probeClass( string $source ): string {
		foreach ( token_get_all( $source ) as $token ) {
			if ( is_array( $token ) && in_array( $token[0],
				[ T_DIR, T_FILE, T_REQUIRE, T_REQUIRE_ONCE, T_INCLUDE, T_INCLUDE_ONCE ], true ) ) {
				throw new RuntimeException( 'Unexpected path-sensitive source; isolated class refused.' );
			}
		}
		$renamed = preg_replace( '/\bPFFormField\b/', 'WDDeferredPFFormFieldProbe', $source );
		if ( !is_string( $renamed ) || !str_contains( $renamed, 'class WDDeferredPFFormFieldProbe' ) ) {
			throw new RuntimeException( 'Cannot create isolated test class.' );
		}
		return $renamed;
	}
}
