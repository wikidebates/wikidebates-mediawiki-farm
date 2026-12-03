<?php
/**
 * @author Yaron Koren
 * @file
 * @ingroup PF
 */

/**
 * Represents a single template call within a wiki page.
 */
class PFWikiPageTemplate {
	private $mName;
	private $mParams = [];
	private $mAddUnhandledParams;
	private $mQueryFunction;

	function __construct( $name, $addUnhandledParams, $queryFunction = null ) {
		$this->mName = $name;
		$this->mAddUnhandledParams = $addUnhandledParams;
		$this->mQueryFunction = $queryFunction;
	}

	function addParam( $paramName, $value ) {
		$this->mParams[] = new PFWikiPageTemplateParam( $paramName, $value );
	}

	function addUnhandledParam( $paramName, $value ) {
		// See if there's already a value for this parameter, and
		// if it's blank, replace it.
		// This only happens if values are coming in from both the
		// page and the form submission, i.e. for #autoedit.
		foreach ( $this->mParams as $i => $param ) {
			if ( $param->getName() == $paramName ) {
				if ( $param->getValue() == '' ) {
					$this->mParams[$i]->setValue( $value );
				}
				return;
			}
		}

		// All other cases, probably.
		$this->addParam( $paramName, $value );
	}

	function addUnhandledParams() {
		global $wgRequest;

		if ( !$this->mAddUnhandledParams ) {
			return;
		}

		$templateName = str_replace( ' ', '_', $this->mName );
		$prefix = '_unhandled_' . $templateName . '_';
		$prefixSize = strlen( $prefix );
		foreach ( $wgRequest->getValues() as $key => $value ) {
			if ( strpos( $key, $prefix ) === 0 ) {
				$paramName = urldecode( substr( $key, $prefixSize ) );
				$this->addUnhandledParam( $paramName, $value );
			}
		}
	}

	function getName() {
		return $this->mName;
	}

	/** Keep the template name as the input group key, even for native queries. */
	function getCallName( $isQuery ) {
		return $isQuery && $this->mQueryFunction !== null ? $this->mQueryFunction : $this->mName;
	}

	function getParams() {
		return $this->mParams;
	}
}
