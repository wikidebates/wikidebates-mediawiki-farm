<?php
/**
 * @file
 * @ingroup PF
 */

use MediaWiki\Html\Html;
use MediaWiki\MediaWikiServices;

/**
 * @ingroup PFFormInput
 */
class PFTokensInput extends PFFormInput {

	public static function getName(): string {
		return 'tokens';
	}

	public static function getDefaultPropTypes() {
		return [];
	}

	public static function getOtherPropTypesHandled() {
		return [ '_txt', '_wpg' ];
	}

	public static function getDefaultPropTypeLists() {
		return [
			'_wpg' => [ 'is_list' => true, 'size' => 100 ]
		];
	}

	public static function getOtherPropTypeListsHandled() {
		return [ '_txt' ];
	}

	public static function getDefaultCargoTypes() {
		return [];
	}

	public static function getOtherCargoTypesHandled() {
		return [ 'Page', 'String' ];
	}

	public static function getDefaultCargoTypeLists() {
		return [
			'Page' => [ 'is_list' => true, 'size' => 100 ]
		];
	}

	public static function getOtherCargoTypeListsHandled() {
		return [ 'String' ];
	}

	private static function wdSelectedCategoryLabels( array $values, array $args ): array {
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

	public static function getHTML( $cur_value, $input_name, $is_mandatory, $is_disabled, array $other_args ) {
		global $wgPageFormsTabIndex, $wgPageFormsFieldNum, $wgPageFormsEDSettings;

		$other_args['is_list'] = true;

		if ( array_key_exists( 'values from external data', $other_args ) ) {
			$autocompleteSettings = 'external data';
			$remoteDataType = null;
			if ( array_key_exists( 'origName', $other_args ) ) {
				$name = $other_args['origName'];
			} else {
				$name = $input_name;
			}
			$wgPageFormsEDSettings[$name] = [];
			if ( $other_args['values from external data'] != null ) {
				$wgPageFormsEDSettings[$name]['title'] = $other_args['values from external data'];
			}
			if ( array_key_exists( 'image', $other_args ) ) {
				$repoGroup = MediaWikiServices::getInstance()->getRepoGroup();
				$image_param = $other_args['image'];
				$wgPageFormsEDSettings[$name]['image'] = $image_param;
				global $edgValues;
				for ( $i = 0; $i < count( $edgValues[$image_param] ); $i++ ) {
					$image = $edgValues[$image_param][$i];
					if ( strpos( $image, "http" ) !== 0 ) {
						$file = $repoGroup->findFile( $image );
						if ( $file ) {
							$url = $file->getFullUrl();
							$edgValues[$image_param][$i] = $url;
						} else {
							$edgValues[$image_param][$i] = "";
						}
					}
				}
			}
			if ( array_key_exists( 'description', $other_args ) ) {
				$wgPageFormsEDSettings[$name]['description'] = $other_args['description'];
			}
			if ( array_key_exists( 'delimiter', $other_args ) ) {
				$delimiter = $other_args['delimiter'];
			} else {
				$delimiter = ',';
			}
		} else {
			[ $autocompleteSettings, $remoteDataType, $delimiter ] = PFValuesUtils::setAutocompleteValues( $other_args, true );
		}

		if ( is_array( $cur_value ) ) {
			$cur_value = implode( $delimiter, $cur_value );
		}

		$className = 'pfTokens ';
		$className .= ( $is_mandatory ) ? 'mandatoryField' : 'createboxInput';
		if ( array_key_exists( 'class', $other_args ) ) {
			$className .= ' ' . $other_args['class'];
		}
		$input_id = 'input_' . $wgPageFormsFieldNum;

		if ( array_key_exists( 'size', $other_args ) ) {
			$size = intval( $other_args['size'] );
			if ( $size == 0 ) {
				$size = 100;
			}
		} else {
			$size = 100;
		}

		$inputAttrs = [
			'id' => $input_id,
			'name' => $input_name . '[]',
			'class' => $className,
			'multiple' => 'multiple',
			'value' => $cur_value,
			'size' => 1,
			'data-size' => '100%',
			'data-size-ch' => $size,
			'tabindex' => $wgPageFormsTabIndex,
			'autocompletesettings' => $autocompleteSettings,
		];
		if ( array_key_exists( 'origName', $other_args ) ) {
			$inputAttrs['origName'] = $other_args['origName'];
		}
		if ( array_key_exists( 'existing values only', $other_args ) ) {
			$inputAttrs['existingvaluesonly'] = 'true';
		}
		if ( $remoteDataType !== null ) {
			$inputAttrs['autocompletedatatype'] = $remoteDataType;
		}
		if ( !empty( $other_args['wd canonical category'] ) ) {
			$inputAttrs['data-wd-category-title'] = 'v2';
		}

		if ( $is_disabled ) {
			$inputAttrs['disabled'] = true;
		}
		if ( array_key_exists( 'maxlength', $other_args ) ) {
			$inputAttrs['maxlength'] = $other_args['maxlength'];
		}
		if ( array_key_exists( 'placeholder', $other_args ) ) {
			$inputAttrs['placeholder'] = $other_args['placeholder'];
		}
		if ( array_key_exists( 'max values', $other_args ) ) {
			$inputAttrs['maxvalues'] = $other_args['max values'];
		}

		// Metadata titles, publishers, places and sites are scalars.
		// Keep an existing comma (or legacy delimiter) inside the single
		// token, and disable automatic client tokenization for this field.
		$metadataScalar = $remoteDataType === 'page_metadata' &&
			(int)( $other_args['max values'] ?? 0 ) === 1 &&
			in_array( $other_args['values from page metadata'] ?? null,
				[ 'work', 'article', 'publisher', 'place', 'site' ], true );
		if ( $metadataScalar ) {
			$inputAttrs['data-wd-metadata-scalar'] = '1';
		}

		// This code adds predefined tokens in the form of <options>

		// Preserve literal native metadata and page-title values as well as
		// canonical category values; legacy widgets still use label mapping.
		$canonicalCategory = !empty( $other_args['wd canonical category'] );
		$singlePageTitle = $remoteDataType === 'page_titles' &&
			(int)( $other_args['max values'] ?? 0 ) === 1;
		if ( $metadataScalar || $singlePageTitle ||
			( $canonicalCategory && (int)( $other_args['max values'] ?? 0 ) === 1 ) ) {
			$cur_values = [ trim( (string)$cur_value ) ];
		} elseif ( $canonicalCategory || in_array( $remoteDataType, [ 'page_titles', 'page_metadata' ], true ) ) {
			$cur_values = array_map( 'trim', explode( $delimiter, (string)$cur_value ) );
		} else {
			$cur_values = PFValuesUtils::getValuesArray( $cur_value, $delimiter );
		}
		$wdLabels = $canonicalCategory ? self::wdSelectedCategoryLabels( $cur_values, $other_args ) : [];
		$optionsText = '';

		foreach ( $cur_values as $current_value ) {
			if ( $current_value !== '' ) {
				$optionAttrs = [ 'value' => $current_value, 'selected' => 'selected' ];
				$optionLabel = $wdLabels[$current_value] ?? $current_value;
				$optionsText .= Html::element( 'option', $optionAttrs, $optionLabel );
			}
		}

		$text = "\n\t" . Html::rawElement( 'select', $inputAttrs, $optionsText ) . "\n";
		$text .= Html::hidden( $input_name . '[is_list]', 1 );

		if ( array_key_exists( 'uploadable', $other_args ) && $other_args['uploadable'] == true ) {
			if ( array_key_exists( 'default filename', $other_args ) ) {
				$default_filename = $other_args['default filename'];
			} else {
				$default_filename = '';
			}

			$text .= PFTextInput::uploadableHTML( $input_id, $delimiter, $default_filename, $cur_value, $other_args );
		}

		$spanID = 'span_' . $wgPageFormsFieldNum;
		$spanClass = 'inputSpan';
		if ( $is_mandatory ) {
			$spanClass .= ' mandatoryFieldSpan';
		}

		if ( array_key_exists( 'show on select', $other_args ) ) {
			$spanClass .= ' pfShowIfSelected';
			PFFormUtils::setShowOnSelect( $other_args['show on select'], $spanID );
		}

		$spanAttrs = [
			'id' => $spanID,
			'class' => $spanClass,
			'data-input-type' => 'tokens'
		];
		$text = "\n" . Html::rawElement( 'span', $spanAttrs, $text );

		return $text;
	}

	public static function getParameters() {
		$params = parent::getParameters();
		$params[] = [
			'name' => 'size',
			'type' => 'int',
			'description' => wfMessage( 'pf_forminputs_size' )->text()
		];
		$params[] = [
			'name' => 'placeholder',
			'type' => 'string',
			'description' => wfMessage( 'pf_forminputs_placeholder' )->text()
		];
		$params[] = [
			'name' => 'existing values only',
			'type' => 'boolean',
			'description' => wfMessage( 'pf_forminputs_existingvaluesonly' )->text()
		];
		$params[] = [
			'name' => 'max values',
			'type' => 'int',
			'description' => wfMessage( 'pf_forminputs_maxvalues' )->text()
		];
		$params = array_merge( $params, PFTextWithAutocompleteInput::getAutocompletionParameters() );
		$params[] = [
			'name' => 'uploadable',
			'type' => 'boolean',
			'description' => wfMessage( 'pf_forminputs_uploadable' )->text()
		];
		$params[] = [
			'name' => 'default filename',
			'type' => 'string',
			'description' => wfMessage( 'pf_forminputs_defaultfilename' )->text()
		];

		return $params;
	}

	/**
	 * Returns the HTML code to be included in the output page for this input.
	 * @return string
	 */
	public function getHtmlText(): string {
		return self::getHTML(
			$this->mCurrentValue,
			$this->mInputName,
			$this->mIsMandatory,
			$this->mIsDisabled,
			$this->mOtherArgs
		);
	}
}
