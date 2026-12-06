<?php
class PFFormField {
	private $mPossibleValues;
	public function getPossibleValues() {
		return $this->mPossibleValues;
	}
	static function newFromFormFieldTag(
		$tag_components,
		$template,
		$template_in_form,
		$form_is_disabled,
		User $user
	) {
		global $wgPageFormsEmbeddedTemplates;

		$parser = PFUtils::getParser();

		$f = new PFFormField();
		$f->mFieldArgs = [];

		$field_name = trim( $tag_components[1] );
		$template_name = $template_in_form->getTemplateName();

		// See if this field matches one of the fields defined for this
		// template - if it does, use all available information about
		// that field; if it doesn't, either include it in the form or
		// not, depending on whether the template has a 'strict'
		// setting in the form definition.
		$template_field = $template->getFieldNamed( $field_name );

		if ( $template_field != null ) {
			$f->template_field = $template_field;
		} else {
			if ( $template_in_form->strictParsing() ) {
				$f->template_field = new PFTemplateField();
				$f->mIsList = false;
				return $f;
			}
			$f->template_field = PFTemplateField::create( $field_name, null );
		}

		$embeddedTemplate = $f->template_field->getHoldsTemplate();
		if ( $embeddedTemplate != '' ) {
			$f->mIsHidden = true;
			$f->mHoldsTemplate = true;
			// Store this information so that the embedded/"held"
			// template - which is hopefully after this one in the
			// form definition - can be handled correctly. In forms,
			// both the embedding field and the embedded template are
			// specified as such, but in templates (i.e., with
			// #template_params), it's only the embedding field.
			$wgPageFormsEmbeddedTemplates[$embeddedTemplate] = [ $template_name, $field_name ];
		}

		$semantic_property = null;
		$cargo_table = $cargo_field = $cargo_where = null;
		$show_on_select = [];
		$fullFieldName = $template_name . '[' . $field_name . ']';
		$values = $valuesSourceType = $valuesSource = null;

		// We set "values from ..." params if there are corresponding
		// values set in #template_params - this is a bit of a @hack,
		// since we should really just use these values directly, but
		// there are various places in the code that check for "values
		// from ...", so it's easier to just pretend that these params
		// were set.
		$categoryFromTemplate = $f->getTemplateField()->getCategory();
		if ( $categoryFromTemplate !== null ) {
			$f->mFieldArgs['values from category'] = $categoryFromTemplate;
		}
		$namespaceFromTemplate = $f->getTemplateField()->getNSText();
		if ( $namespaceFromTemplate !== null ) {
			$f->mFieldArgs['values from namespace'] = $namespaceFromTemplate;
		}

		// Cycle through the other components.
		for ( $i = 2; $i < count( $tag_components ); $i++ ) {
			$component = trim( $tag_components[$i] );

			if ( $component == 'mandatory' ) {
				$f->mIsMandatory = true;
			} elseif ( $component == 'hidden' ) {
				$f->mIsHidden = true;
			} elseif ( $component == 'restricted' ) {
				$f->mIsRestricted = ( !$user || !$user->isAllowed( 'editrestrictedfields' ) );
			} elseif ( $component == 'list' ) {
				$f->mIsList = true;
			} elseif ( $component == 'unique' ) {
				$f->mFieldArgs['unique'] = true;
			} elseif ( $component == 'edittools' ) {
				// free text only
				$f->mFieldArgs['edittools'] = true;
			}

			$sub_components = array_map( 'trim', explode( '=', $component, 2 ) );

			if ( count( $sub_components ) == 1 ) {
				// add handling for single-value params, for custom input types
				$f->mFieldArgs[$sub_components[0]] = true;

				if ( $component == 'holds template' ) {
					$f->mIsHidden = true;
					$f->mHoldsTemplate = true;
				}
			} elseif ( count( $sub_components ) == 2 ) {
				// First, set each value as its own entry in $this->mFieldArgs.
				$f->mFieldArgs[$sub_components[0]] = $sub_components[1];

				// Then, do all special handling.
				if ( $sub_components[0] == 'input type' ) {
					$f->mInputType = $sub_components[1];
				} elseif ( $sub_components[0] == 'default' ) {
					// We call recursivePreprocess() here,
					// and not the more standard
					// recursiveTagParse(), so that
					// wikitext in the value, and bare URLs,
					// will not get turned into HTML.
					$f->mDefaultValue = $parser->recursivePreprocess( $sub_components[1] );
				} elseif ( $sub_components[0] == 'preload' ) {
					$f->mPreloadPage = $sub_components[1];
				} elseif ( $sub_components[0] == 'label' ) {
					$f->mLabel = $sub_components[1];
				} elseif ( $sub_components[0] == 'label msg' ) {
					$f->mLabelMsg = $sub_components[1];
				} elseif ( $sub_components[0] == 'show on select' ) {
					// html_entity_decode() is needed to turn '&gt;' to '>'
					$vals = explode( ';', html_entity_decode( $sub_components[1] ) );
					foreach ( $vals as $val ) {
						$val = trim( $val );
						if ( empty( $val ) ) {
							continue;
						}
						$option_div_pair = explode( '=>', $val, 2 );
						if ( count( $option_div_pair ) > 1 ) {
							$option = PFFormPrinter::getParsedValue( $parser, trim( $option_div_pair[0] ) );
							$div_id = $option_div_pair[1];
							if ( array_key_exists( $div_id, $show_on_select ) ) {
								$show_on_select[$div_id][] = $option;
							} else {
								$show_on_select[$div_id] = [ $option ];
							}
						} else {
							$show_on_select[$val] = [];
						}
					}
				} elseif ( $sub_components[0] == 'values' ) {
					// Handle this one only after
					// 'delimiter' has also been set.
					$values = PFFormPrinter::getParsedValue( $parser, $sub_components[1] );
				} elseif ( $sub_components[0] == 'values from property' ) {
					$valuesSourceType = 'property';
					$valuesSource = $sub_components[1];
				} elseif ( $sub_components[0] == 'values from wikidata' ) {
					$valuesSourceType = 'wikidata';
					$valuesSource = urlencode( $sub_components[1] );
				} elseif ( $sub_components[0] == 'values from query' ) {
					$valuesSourceType = 'query';
					$valuesSource = $sub_components[1];
				} elseif ( $sub_components[0] == 'values from category' ) {
					$valuesSource = PFFormPrinter::getParsedValue( $parser, $sub_components[1] );
					global $wgCapitalLinks;
					if ( $wgCapitalLinks ) {
						$valuesSource = ucfirst( $valuesSource );
					}
					$valuesSourceType = 'category';
				} elseif ( $sub_components[0] == 'values from concept' ) {
					$valuesSourceType = 'concept';
					$valuesSource = PFFormPrinter::getParsedValue( $parser, $sub_components[1] );
				} elseif ( $sub_components[0] == 'values from namespace' ) {
					$valuesSourceType = 'namespace';
					$valuesSource = PFFormPrinter::getParsedValue( $parser, $sub_components[1] );
				} elseif ( $sub_components[0] == 'values dependent on' ) {
					global $wgPageFormsDependentFields;
					$wgPageFormsDependentFields[] = [ $sub_components[1], $fullFieldName ];
				} elseif ( $sub_components[0] == 'unique for category' ) {
					$f->mFieldArgs['unique'] = true;
					$f->mFieldArgs['unique_for_category'] = PFFormPrinter::getParsedValue( $parser, $sub_components[1] );
				} elseif ( $sub_components[0] == 'unique for namespace' ) {
					$f->mFieldArgs['unique'] = true;
					$f->mFieldArgs['unique_for_namespace'] = PFFormPrinter::getParsedValue( $parser, $sub_components[1] );
				} elseif ( $sub_components[0] == 'unique for concept' ) {
					$f->mFieldArgs['unique'] = true;
					$f->mFieldArgs['unique_for_concept'] = PFFormPrinter::getParsedValue( $parser, $sub_components[1] );
				} elseif ( $sub_components[0] == 'property' ) {
					$semantic_property = $sub_components[1];
				} elseif ( $sub_components[0] == 'cargo table' ) {
					$cargo_table = $sub_components[1];
				} elseif ( $sub_components[0] == 'cargo field' ) {
					$cargo_field = $sub_components[1];
				} elseif ( $sub_components[0] == 'cargo where' ) {
					$cargo_where = PFFormPrinter::getParsedValue( $parser, $sub_components[1] );
				} elseif ( $sub_components[0] == 'default filename' ) {
					global $wgTitle;
					$page_name = $wgTitle->getText();
					if ( $wgTitle->isSpecialPage() ) {
						// If it's of the form
						// Special:FormEdit/form/target,
						// get just the target.
						$pageNameComponents = explode( '/', $page_name, 3 );
						if ( count( $pageNameComponents ) == 3 ) {
							$page_name = $pageNameComponents[2];
						}
					}
					$default_filename = str_replace( '<page name>', $page_name, $sub_components[1] );
					// Parse value, so default filename can
					// include parser functions.
					$default_filename = PFFormPrinter::getParsedValue( $parser, $default_filename );
					$f->mFieldArgs['default filename'] = $default_filename;
				} elseif ( $sub_components[0] == 'restricted' ) {
					$effectiveGroups = MediaWikiServices::getInstance()->getUserGroupManager()->getUserEffectiveGroups( $user );
					$f->mIsRestricted = !array_intersect(
						$effectiveGroups, array_map( 'trim', explode( ',', $sub_components[1] ) )
					);
				}
			}
		}
		// end for

		if ( in_array( $valuesSourceType, [ 'category', 'namespace', 'concept' ] ) ) {
			global $wgPageFormsUseDisplayTitle;
			$f->mUseDisplayTitle = $wgPageFormsUseDisplayTitle;
		} else {
			$f->mUseDisplayTitle = false;
		}

		if ( !array_key_exists( 'delimiter', $f->mFieldArgs ) ) {
			$delimiterFromTemplate = $f->getTemplateField()->getDelimiter();
			if ( $delimiterFromTemplate == '' ) {
				$f->mFieldArgs['delimiter'] = ',';
			} else {
				$f->mFieldArgs['delimiter'] = $delimiterFromTemplate;
				$f->mIsList = true;
			}
		}

		// Do some data storage specific to the Semantic MediaWiki and
		// Cargo extensions.
		if ( defined( 'SMW_VERSION' ) ) {
			// If a property was set in the form definition,
			// overwrite whatever is set in the template field -
			// this is somewhat of a hack, since parameters set in
			// the form definition are meant to go into the
			// PFFormField object, not the PFTemplateField object
			// it contains;
			// it seemed like too much work, though, to create an
			// PFFormField::setSemanticProperty() function just for
			// this call.
			if ( $semantic_property !== null ) {
				$f->template_field->setSemanticProperty( $semantic_property );
			} else {
				$semantic_property = $f->template_field->getSemanticProperty();
			}
			if ( $semantic_property !== null ) {
				global $wgPageFormsFieldProperties;
				$wgPageFormsFieldProperties[$fullFieldName] = $semantic_property;
			}
		}
		if ( defined( 'CARGO_VERSION' ) ) {
			if ( $cargo_table != null && $cargo_field != null ) {
				$f->template_field->setCargoFieldData( $cargo_table, $cargo_field );
			}
			$fullCargoField = $f->template_field->getFullCargoField();
			if ( $fullCargoField !== null ) {
				global $wgPageFormsCargoFields;
				$wgPageFormsCargoFields[$fullFieldName] = $fullCargoField;
			}
		}

		$f->setPossibleValues( $valuesSourceType, $valuesSource, $values, $cargo_table, $cargo_field, $cargo_where );

		$mappingType = PFMappingUtils::getMappingType( $f->mFieldArgs, $f->mUseDisplayTitle );
		if ( $mappingType !== null && !empty( $f->mPossibleValues ) ) {
			// If we're going to be mapping values, we need to have
			// the exact page name - and if these values come from
			// "values from namespace", the namespace prefix was
			// not included, so we need to add it now.
			if ( $valuesSourceType == 'namespace' ) {
				if ( $valuesSource != '' && $valuesSource != 'Main' ) {
					foreach ( $f->mPossibleValues as $index => &$value ) {
						$value = $valuesSource . ':' . $value;
					}
				}
			}

			$mappedValuesKey = json_encode( $f->mFieldArgs ) . $mappingType;
			if ( array_key_exists( $mappedValuesKey, self::$mappedValuesCache ) ) {
				$f->mPossibleValues = self::$mappedValuesCache[$mappedValuesKey];
			} else {
				$f->mPossibleValues = PFMappingUtils::getMappedValuesForInput( $f->mPossibleValues, $f->mFieldArgs );
				self::$mappedValuesCache[$mappedValuesKey] = $f->mPossibleValues;
			}

			// If the number of possible values is greater than the max values to retrieve, set reverselookup to true.
			// This enforces the use of the remote autocomplete feature for larger fields and prevents
			// the form from loading slowly.
			if ( count( $f->mPossibleValues ) >= PFValuesUtils::getMaxValuesToRetrieve() ) {
				$f->setFieldArg( 'reverselookup', true );
			}

		}

		if ( $template_in_form->allowsMultiple() ) {
			$f->mFieldArgs['part_of_multiple'] = true;
		}
		if ( count( $show_on_select ) > 0 ) {
			$f->mFieldArgs['show on select'] = $show_on_select;
		}

		// Disable this field if either the whole form is disabled, or
		// it's a restricted field and user doesn't have sysop privileges.
		$f->mIsDisabled = ( $form_is_disabled || $f->mIsRestricted );

		if ( $template_name === null || $template_name === '' ) {
			$f->mInputName = $field_name;
		} elseif ( $template_in_form->allowsMultiple() ) {
			// 'num' will get replaced by an actual index, either in PHP
			// or in Javascript, later on
			$f->mInputName = $template_name . '[num][' . $field_name . ']';
			$f->setFieldArg( 'origName', $fullFieldName );
		} else {
			$f->mInputName = $fullFieldName;
		}

		return $f;
	}

	private function setPossibleValues( $valuesSourceType, $valuesSource, $values, $cargo_table, $cargo_field, $cargo_where ) {
		// Set the $mPossibleValues field, using the following logic:
		// - If "values" was set in the form definition, use that.
		// - If any "values from ..." parameter was set, use that.
		// - If "cargo where" was set, use it, if a Cargo table and field have also been defined.
		// - If "cargo table" and "cargo field" were set, then:
		//     - If there are "allowed values" for that field use those.
		//     - Otherwise, use that field's existing values.
		// - Otherwise, use the possible values defined within the corresponding template field, if any.

		if ( $values != null ) {
			$delimiter = $this->mFieldArgs['delimiter'];
			// Remove whitespaces, and un-escape characters
			$valuesArray = array_map( 'trim', explode( $delimiter, $values ) );
			$this->mPossibleValues = array_map( 'htmlspecialchars_decode', $valuesArray );
			return;
		}

		if ( $valuesSourceType !== null && ( $valuesSourceType !== 'wikidata' || ( $this->mInputType !== 'combobox' &&
		$this->mInputType !== 'tokens' ) ) ) {
			$this->mPossibleValues = PFValuesUtils::getAutocompleteValues( $valuesSource, $valuesSourceType );
			return;
		}

		if ( defined( 'CARGO_VERSION' ) && $cargo_where != null ) {
			if ( $cargo_table == null || $cargo_field == null ) {
				$fullCargoField = $this->template_field->getFullCargoField();
				$table_and_field = explode( '|', $fullCargoField );
				$cargo_table = $table_and_field[0];
				$cargo_field = $table_and_field[1];
			}
			$cargoValues = PFValuesUtils::getValuesForCargoField( $cargo_table, $cargo_field, $cargo_where );
			$this->mPossibleValues = array_filter( $cargoValues, 'strlen' );
			return;
		}

		// If we're using Cargo, there's no equivalent for "values from
		// property" - instead, we just always get the values if a
		// field and table have been specified.
		if ( defined( 'CARGO_VERSION' ) && $cargo_table != null && $cargo_field != null ) {
			// If there are "allowed values" defined, use those.
			$fieldDesc = PFUtils::getCargoFieldDescription( $cargo_table, $cargo_field );
			if ( $fieldDesc !== null && $fieldDesc->mAllowedValues !== null ) {
				$this->mPossibleValues = $fieldDesc->mAllowedValues;
				return;
			}
			// We only want the non-null values. Ideally this could
			// be done by calling getValuesForCargoField() with
			// an "IS NOT NULL" clause, but unfortunately that fails
			// for array/list fields.
			// Instead of getting involved with all that, we'll just
			// remove the null/blank values afterward.
			$cargoValues = PFValuesUtils::getAllValuesForCargoField( $cargo_table, $cargo_field );
			$this->mPossibleValues = array_filter( $cargoValues, 'strlen' );
			return;
		}

		$this->mPossibleValues = $this->template_field->getPossibleValues();
	}

	function getCurrentValue( $template_instance_query_values, $form_submitted, $source_is_page, $all_instances_printed, &$val_modifier = null, $is_autoedit = false ) {
		// Get the value from the request, if
		// it's there, and if it's not an array.
		$field_name = $this->template_field->getFieldName();
		$delimiter = $this->mFieldArgs['delimiter'];
		$escaped_field_name = str_replace( "'", "\'", $field_name );

		if ( PFUtils::isTranslateEnabled() && $this->hasFieldArg( 'translatable' ) && $this->getFieldArg( 'translatable' ) ) {
			// If this is a translatable field, and both it and its corresponding translate ID tag are passed in, we add it.
			$fieldName = $this->getTemplateField()->getFieldName();
			$fieldNameTag = $fieldName . '_translate_number_tag';
			if ( isset( $template_instance_query_values[$fieldName] ) && isset( $template_instance_query_values[$fieldNameTag] ) ) {
				$tag = $template_instance_query_values[$fieldNameTag];
				if ( !preg_match( '/( |\n)$/', $tag ) ) {
					$tag .= "\n";
				}
				if ( trim( $template_instance_query_values[$fieldName] ) ) {
					// Don't add the tag if field content has been removed.
					$template_instance_query_values[$fieldName] = '<translate>' . $tag .
						$template_instance_query_values[$fieldName] . '</translate>';
				}
			}
			// If user has deleted some content, and there is some translate tag ("<!--T:X-->") with no content, remove the tag.
			if ( isset( $template_instance_query_values[$fieldName] ) ) {
				$this->cleanupTranslateTags( $template_instance_query_values[$fieldName] );
			}
		}

		if ( isset( $template_instance_query_values ) &&
			$template_instance_query_values != null &&
			is_array( $template_instance_query_values )
		) {
			// If the field name contains an apostrophe, the array
			// sometimes has the apostrophe escaped, and sometimes
			// not. For now, just check for both versions.
			// @TODO - figure this out.
			$field_query_val = null;
			if ( array_key_exists( $escaped_field_name, $template_instance_query_values ) ) {
				$field_query_val = $template_instance_query_values[$escaped_field_name];
			} elseif ( array_key_exists( $field_name, $template_instance_query_values ) ) {
				$field_query_val = $template_instance_query_values[$field_name];
			} else {
				// The next checks are to allow for support for appending/prepending with autoedit.
				if ( array_key_exists( "$field_name+", $template_instance_query_values ) ) {
					$field_query_val = $template_instance_query_values["$field_name+"];
					$val_modifier = '+';
				} elseif ( array_key_exists( "$field_name-", $template_instance_query_values ) ) {
					$field_query_val = $template_instance_query_values["$field_name-"];
					$val_modifier = '-';
				}
			}

			if ( $form_submitted && $field_query_val != '' ) {
				$map_field = false;
				if ( array_key_exists( 'map_field', $template_instance_query_values ) &&
					array_key_exists( $field_name, $template_instance_query_values['map_field'] ) ) {
					$map_field = true;
				}
				if ( is_array( $field_query_val ) ) {
					$cur_values = [];
					if ( $map_field && $this->mPossibleValues !== null ) {
						foreach ( $field_query_val as $key => $val ) {
							$val = trim( $val );
							if ( $key === 'is_list' ) {
								$cur_values[$key] = $val;
							} else {
								$cur_values[] = PFValuesUtils::labelToValue(
									$val,
									$this->mPossibleValues
								);
							}
						}

						// This part is needed to map the values back to the original page titles.
						// The form is submitted with "displaytitle (title)" format, so we need to map it back.
						if ( $this->hasFieldArg( 'remote autocompletion' ) ) {
							$hasList = $cur_values['is_list'] ?? false;
							// The key containing the actual title of the page
							$cur_values = array_keys( PFMappingUtils::getLabelsForTitles( $cur_values, true ) );
							if ( $hasList ) {
								$cur_values['is_list'] = $hasList;
							}
						}

					} else {
						foreach ( $field_query_val as $key => $val ) {
							$cur_values[$key] = $val;
						}
					}
					return PFFormPrinter::getStringFromPassedInArray( $cur_values, $delimiter, $is_autoedit );
				} else {
					$field_query_val = trim( $field_query_val );
					if ( $map_field && $this->mPossibleValues !== null ) {
						// this should be replaced with an input type neutral way of
						// figuring out if this scalar input type is a list
						if ( $this->mInputType == "tokens" ) {
							$this->mIsList = true;
						}
						if ( $this->mIsList ) {
							$cur_values = array_map( 'trim', explode( $delimiter, $field_query_val ) );
							foreach ( $cur_values as $key => $val ) {
								$cur_values[$key] = PFValuesUtils::labelToValue( $val, $this->mPossibleValues );
							}
							return implode( $delimiter, $cur_values );
						}
						return PFValuesUtils::labelToValue( $field_query_val, $this->mPossibleValues );
					}
					return $field_query_val;
				}
			}
			if ( !$form_submitted && $field_query_val != '' ) {
				if ( is_array( $field_query_val ) ) {
					return PFFormPrinter::getStringFromPassedInArray( $field_query_val, $delimiter );
				}
				return $field_query_val;
			}
		}

		// Default values in new instances of multiple-instance
		// templates should always be set, even for existing pages.
		$part_of_multiple = array_key_exists( 'part_of_multiple', $this->mFieldArgs );
		$printing_starter_instance = $part_of_multiple && $all_instances_printed;
		if ( ( !$source_is_page || $printing_starter_instance ) && !$form_submitted ) {
			if ( $this->mDefaultValue !== null ) {
				// Set to the default value specified in the form, if it's there.
				return $this->mDefaultValue;
			} elseif ( $this->mPreloadPage ) {
				return PFFormUtils::getPreloadedText( $this->mPreloadPage );
			}
		}

		// We're still here...
		return null;
	}

	public function valueStringToLabels( $valueString, $delimiter, $formSubmitted ) {
		if ( $valueString === null || trim( $valueString ) === '' ||
			$this->mPossibleValues === null ) {
			return $valueString;
		}
		if ( $delimiter !== null ) {
			$values = array_map( 'trim', explode( $delimiter, $valueString ) );
		} else {
			$values = [ $valueString ];
		}

		$maxValues = PFValuesUtils::getMaxValuesToRetrieve();
		if ( $formSubmitted && ( count( $this->mPossibleValues ) >= $maxValues ) ) {
			// Remote autocompletion.
			$mappedValues = PFMappingUtils::getMappedValuesForInput( $values, $this->getFieldArgs() );
			return array_values( $mappedValues );
		}

		$labels = [];
		foreach ( $values as $value ) {
			if ( $value != '' ) {
				if ( array_key_exists( $value, $this->mPossibleValues ) ) {
					$labels[] = $this->mPossibleValues[$value];
				} else {
					$labels[] = $value;
				}
			}
		}

		// Most form input types expect a string, and not an array.
		if ( count( $labels ) == 1 ) {
			return $labels[0];
		}

		return $labels;
	}

	function getArgumentsForInputCall( ?array $default_args = null ) {
		$parser = PFUtils::getParser();

		// start with the arguments array already defined
		$other_args = $this->mFieldArgs;
		// a value defined for the form field should always supersede
		// the coresponding value for the template field
		if ( $this->mPossibleValues != null ) {
			$other_args['possible_values'] = $this->mPossibleValues;
		} else {
			$other_args['possible_values'] = $this->template_field->getPossibleValues();
			if ( $this->hasFieldArg( 'mapping using translate' ) ) {
				$mappedValues = PFMappingUtils::getValuesWithTranslateMapping( $other_args['possible_values'], $other_args['mapping using translate'] );
				$other_args['value_labels'] = array_values( $mappedValues );
			} else {
				$other_args['value_labels'] = $this->template_field->getValueLabels();
			}
		}
		$other_args['is_list'] = ( $this->mIsList || $this->template_field->isList() );
		if ( $this->template_field->isMandatory() ) {
			$other_args['mandatory'] = true;
		}
		if ( $this->template_field->isUnique() ) {
			$other_args['unique'] = true;
		}

		// Now add some extension-specific arguments to the input call.
		if ( defined( 'CARGO_VERSION' ) ) {
			$this->getArgumentsForInputCallCargo( $other_args );
		}
		if ( defined( 'SMW_VERSION' ) ) {
			$this->getArgumentsForInputCallSMW( $other_args );
		}

		// Now merge in the default values set by PFFormPrinter, if
		// there were any - put the default values first, so that if
		// there's a conflict they'll be overridden.
		if ( $default_args != null ) {
			$other_args = array_merge( $default_args, $other_args );
		}

		foreach ( $other_args as $argname => $argvalue ) {
			if ( is_string( $argvalue ) ) {
				$other_args[$argname] =
					PFFormPrinter::getParsedValue( $parser, $argvalue );
			}
		}

		return $other_args;
	}

	public function additionalHTMLForInput( $cur_value, $field_name, $template_name ) {
		$text = '';

		// Add a field just after the hidden field, within the HTML, to
		// locate where the multiple-templates HTML, stored in
		// $multipleTemplateString, should be inserted.
		if ( $this->mHoldsTemplate ) {
			$text .= PFFormPrinter::makePlaceholderInFormHTML( PFFormPrinter::placeholderFormat( $template_name, $field_name ) );
		}

		// If this field is disabled, add a hidden field holding
		// the value of this field, because disabled inputs for some
		// reason don't submit their value.
		if ( $this->mIsDisabled ) {
			if ( $field_name == 'free text' || $field_name == '#freetext#' ) {
				$text .= Html::hidden( 'pf_free_text', '!free_text!' );
			} else {
				if ( is_array( $cur_value ) ) {
					$delimiter = $this->mFieldArgs['delimiter'];
					$text .= Html::hidden( $this->mInputName, implode( $delimiter, $cur_value ) );
				} else {
					$text .= Html::hidden( $this->mInputName, $cur_value );
				}
			}
		}

		if ( $this->hasFieldArg( 'mapping template' ) ||
			$this->hasFieldArg( 'mapping property' ) ||
			( $this->hasFieldArg( 'mapping cargo table' ) &&
			$this->hasFieldArg( 'mapping cargo field' ) ) ||
			$this->mUseDisplayTitle ) {
			if ( $this->hasFieldArg( 'part_of_multiple' ) ) {
				$text .= Html::hidden( $template_name . '[num][map_field][' . $field_name . ']', 'true' );
			} else {
				$text .= Html::hidden( $template_name . '[map_field][' . $field_name . ']', 'true' );
			}
		}

		if ( $this->hasFieldArg( 'unique' ) ) {
			global $wgPageFormsFieldNum;

			$semantic_property = $this->template_field->getSemanticProperty();
			if ( $semantic_property != null ) {
				$text .= Html::hidden( 'input_' . $wgPageFormsFieldNum . '_unique_property', $semantic_property );
			}
			$fullCargoField = $this->template_field->getFullCargoField();
			if ( $fullCargoField != null ) {
				// It's inefficient to get these values via
				// text parsing, but oh well.
				[ $cargo_table, $cargo_field ] = explode( '|', $fullCargoField, 2 );
				$text .= Html::hidden( 'input_' . $wgPageFormsFieldNum . '_unique_cargo_table', $cargo_table );
				$text .= Html::hidden( 'input_' . $wgPageFormsFieldNum . '_unique_cargo_field', $cargo_field );
			}
			if ( $this->hasFieldArg( 'unique_for_category' ) ) {
				$text .= Html::hidden( 'input_' . $wgPageFormsFieldNum . '_unique_for_category', $this->getFieldArg( 'unique_for_category' ) );
			}
			if ( $this->hasFieldArg( 'unique_for_namespace' ) ) {
				$text .= Html::hidden( 'input_' . $wgPageFormsFieldNum . '_unique_for_namespace', $this->getFieldArg( 'unique_for_namespace' ) );
			}
			if ( $this->hasFieldArg( 'unique_for_concept' ) ) {
				$text .= Html::hidden( 'input_' . $wgPageFormsFieldNum . '_unique_for_concept', $this->getFieldArg( 'unique_for_concept' ) );
			}
		}
		return $text;
	}

}
