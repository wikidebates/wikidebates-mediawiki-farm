<?php
class PFFormPrinter {
	public function createField() { return PFFormField::newFromFormFieldTag( [], null, null, false, null ); }
	function formFieldHTML( $form_field, $cur_value ) {
		global $wgPageFormsFieldNum;

		// Also get the actual field, with all the semantic information
		// (type is PFTemplateField, instead of PFFormField)
		$template_field = $form_field->getTemplateField();
		$class_name = null;

		if ( $form_field->isHidden() ) {
			$attribs = [];
			if ( $form_field->hasFieldArg( 'class' ) ) {
				$attribs['class'] = $form_field->getFieldArg( 'class' );
			}
			$text = Html::hidden( $form_field->getInputName(), $cur_value, $attribs );
		} elseif ( $form_field->getInputType() !== '' &&
				array_key_exists( $form_field->getInputType(), $this->mInputTypeHooks ) &&
				$this->mInputTypeHooks[$form_field->getInputType()] != null ) {
			// Last argument to constructor should be a hash,
			// merging the default values for this input type with
			// all other properties set in the form definition, plus
			// some semantic-related arguments.
			$hook_values = $this->mInputTypeHooks[$form_field->getInputType()];
			$class_name = $hook_values[0];
			$other_args = $form_field->getArgumentsForInputCall( $hook_values[1] );
		} else {
			// The input type is not defined in the form.
			$cargo_field_type = $template_field->getFieldType();
			$property_type = $template_field->getPropertyType();
			$is_list = ( $form_field->isList() || $template_field->isList() );
			if ( $cargo_field_type !== '' &&
				array_key_exists( $cargo_field_type, $this->mCargoTypeHooks ) &&
				isset( $this->mCargoTypeHooks[$cargo_field_type][$is_list] ) ) {
				$hook_values = $this->mCargoTypeHooks[$cargo_field_type][$is_list];
				$class_name = $hook_values[0];
				$other_args = $form_field->getArgumentsForInputCall( $hook_values[1] );
			} elseif ( $property_type !== '' &&
				array_key_exists( $property_type, $this->mSemanticTypeHooks ) &&
				isset( $this->mSemanticTypeHooks[$property_type][$is_list] ) ) {
				$hook_values = $this->mSemanticTypeHooks[$property_type][$is_list];
				$class_name = $hook_values[0];
				$other_args = $form_field->getArgumentsForInputCall( $hook_values[1] );
			} else {
				// Anything else.
				$class_name = 'PFTextInput';
				$other_args = $form_field->getArgumentsForInputCall();
				// Set default size for list inputs.
				if ( $form_field->isList() ) {
					if ( !array_key_exists( 'size', $other_args ) ) {
						$other_args['size'] = 100;
					}
				}
			}
		}

		if ( $class_name !== null ) {
			$form_input = new $class_name( $wgPageFormsFieldNum, $cur_value, $form_field->getInputName(), $form_field->isDisabled(), $other_args );

			// If a regex was defined, make this a "regexp" input that wraps
			// around the real one.
			if ( $template_field->getRegex() !== null ) {
				$other_args['regexp'] = $template_field->getRegex();
				$form_input = PFRegExpInput::newFromInput( $form_input );
			}
			$form_input->addJavaScript();
			$text = $form_input->getHtmlText();
		}

		$this->addTranslatableInput( $form_field, $text );
		return $text;
	}
}
