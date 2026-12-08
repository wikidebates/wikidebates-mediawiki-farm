<?php
/**
 * @file
 * @ingroup PF
 */

use MediaWiki\Language\RawMessage;

/**
 * Adds and handles the 'pfautocomplete' action to the MediaWiki API.
 *
 * @ingroup PF
 *
 * @author Sergey Chernyshev
 * @author Yaron Koren
 */
class PFAutocompleteAPI extends ApiBase {

	public function __construct( $query, $moduleName ) {
		parent::__construct( $query, $moduleName );
	}

	public function execute() {
		$params = $this->extractRequestParams();
		$substr = $params['substr'];
		$namespace = $params['namespace'];
		$property = $params['property'];
		$debateTopics = $params['debate_topics'];
		$pageTitles = $params['page_titles'];
		$pageMetadata = $params['page_metadata'];
		$category = $params['category'];
		$wikidata = $params['wikidata'];
		$concept = $params['concept'];
		$query = $params['semantic_query'];
		$cargo_table = $params['cargo_table'];
		$cargo_field = $params['cargo_field'];
		$cargo_where = $params['cargo_where'];
		$external_url = $params['external_url'];
		$baseprop = $params['baseprop'];
		$base_cargo_table = $params['base_cargo_table'];
		$base_cargo_field = $params['base_cargo_field'];
		$basevalue = $params['basevalue'];
		$limit = (int)$params['limit'];

		if ( $baseprop === null && $base_cargo_table === null && strlen( (string)$substr ) == 0 ) {
			$this->dieWithError( [ 'apierror-missingparam', 'substr' ], 'param_substr' );
		}

		global $wgPageFormsUseDisplayTitle;
		$map = false;
		$nativeMore = false;
		if ( $baseprop !== null ) {
			if ( $property !== null ) {
				$data = $this->getAllValuesForProperty( $property, null, $baseprop, $basevalue );
			}
		} elseif ( $pageMetadata !== null ) {
			$this->getMain()->setCacheMode( 'private' );
			$provider = \MediaWiki\Extension\Wikidebates\Search\MetadataIndex::class;
			if ( !is_callable( [ $provider, 'suggest' ] ) ) {
				$this->dieWithError( 'apierror-pf-page-metadata-unavailable', 'page-metadata-unavailable' );
			}
			try {
				$window = min( 500, max( 20, $limit ) );
				$data = $provider::suggest( $this->getContext(), $pageMetadata, (string)$substr, $window + 1 );
				$nativeMore = count( $data ) > $window;
				$data = array_slice( $data, 0, $window );
			} catch ( \RuntimeException | \InvalidArgumentException $e ) {
				wfDebugLog( 'PageForms', 'Native page metadata unavailable: ' . get_class( $e ) );
				$this->dieWithError( 'apierror-pf-page-metadata-unavailable', 'page-metadata-unavailable' );
			}
		} elseif ( $pageTitles !== null ) {
			$this->getMain()->setCacheMode( 'private' );
			$provider = \MediaWiki\Extension\Wikidebates\Search\PageTitleSuggestions::class;
			if ( !is_callable( [ $provider, 'find' ] ) ) {
				$this->dieWithError( 'apierror-pf-page-titles-unavailable', 'page-titles-unavailable' );
			}
			try {
				// Preserve the legacy 20-candidate ranking window for ordinary
				// token requests, but request one extra to report truncation.
				$window = min( 500, max( 20, $limit ) );
				$data = $provider::find( $this->getContext(), $pageTitles, (string)$substr, $window + 1 );
				$nativeMore = count( $data ) > $window;
				// The sentinel is for truncation only, never for ranking.
				$data = array_slice( $data, 0, $window );
			} catch ( \RuntimeException | \InvalidArgumentException $e ) {
				wfDebugLog( 'PageForms', 'Native page titles unavailable: ' . get_class( $e ) );
				$this->dieWithError( 'apierror-pf-page-titles-unavailable', 'page-titles-unavailable' );
			}
		} elseif ( $debateTopics !== null ) {
			$provider = \MediaWiki\Extension\Wikidebates\DebatePortal::class;
			if ( !is_callable( [ $provider, 'nativeTopicSuggestions' ] ) ) {
				$this->dieWithError( 'apierror-pf-debate-topics-unavailable', 'debate-topics-unavailable' );
			}
			try {
				$data = $provider::nativeTopicSuggestions( (string)$substr );
			} catch ( \RuntimeException $e ) {
				wfDebugLog( 'PageForms', 'Native debate topics unavailable: ' . get_class( $e ) );
				$this->dieWithError( 'apierror-pf-debate-topics-unavailable', 'debate-topics-unavailable' );
			}
		} elseif ( $property !== null ) {
			$data = $this->getAllValuesForProperty( $property, $substr );
		} elseif ( $wikidata !== null ) {
			$data = PFValuesUtils::getAllValuesFromWikidata( urlencode( $wikidata ), $substr );
		} elseif ( $category !== null ) {
			$data = $this->getAllValuesForCategory( $category, $substr, 3 );
			$map = $wgPageFormsUseDisplayTitle;
			if ( $map ) {
				$data = PFMappingUtils::createDisplayTitleLabels( $data );
			}
		} elseif ( $concept !== null ) {
			$data = PFValuesUtils::getAllPagesForConcept( $concept, $substr );
			$map = $wgPageFormsUseDisplayTitle;
			if ( $map ) {
				$data = PFMappingUtils::createDisplayTitleLabels( $data );
			}
		} elseif ( $query !== null ) {
			$query = PFValuesUtils::processSemanticQuery( $query, $substr );
			$data = PFValuesUtils::getAllPagesForQuery( $query );
			$map = $wgPageFormsUseDisplayTitle;
			if ( $map ) {
				$data = PFMappingUtils::createDisplayTitleLabels( $data );
			}
		} elseif ( $cargo_table !== null && $cargo_field !== null ) {
			$data = self::getAllValuesForCargoField( $cargo_table, $cargo_field, $cargo_where, $substr, $base_cargo_table, $base_cargo_field, $basevalue );
		} elseif ( $namespace !== null ) {
			$data = PFValuesUtils::getAllPagesForNamespace( $namespace, $substr );
			$map = $wgPageFormsUseDisplayTitle;
			if ( $map ) {
				$data = PFMappingUtils::createDisplayTitleLabels( $data );
			}
		} elseif ( $external_url !== null ) {
			$data = PFValuesUtils::getValuesFromExternalURL( $external_url, $substr );
			$map = true;
		} else {
			$data = [];
		}

		// If we got back an error message, exit with that message.
		if ( !is_array( $data ) ) {
			if ( is_callable( [ $this, 'dieWithError' ] ) ) {
				if ( !$data instanceof Message ) {
					$data = ApiMessage::create( new RawMessage( '$1', [ $data ] ), 'unknownerror' );
				}
				$this->dieWithError( $data );
			} else {
				$code = 'unknownerror';
				if ( $data instanceof Message ) {
					$code = $data instanceof IApiMessage ? $data->getApiCode() : $data->getKey();
					$data = $data->inLanguage( 'en' )->useDatabase( false )->text();
				}
				$this->dieWithError( $data, $code );
			}
		}
		// Exact and prefix matches outrank shorter, less relevant labels.
		$data = $substr !== null && $substr !== '' ?
			PFAutocompleteSearch::rank( $data, $substr, $map ) : self::sortValuesByLength( $data );
		$hasMore = $nativeMore || count( $data ) > $limit ||
			( $debateTopics === null && $pageTitles === null && $pageMetadata === null && count( $data ) >= PFValuesUtils::getMaxValuesToRetrieve(
				$baseprop !== null || $base_cargo_table !== null ? null : $substr ) );
		if ( $limit > 0 ) {
			$data = array_slice( $data, 0, $limit, true );
		}

		// to prevent JS parsing problems, display should be the same
		// even if there are no results
		/*
		if ( count( $data ) <= 0 ) {
			return;
		}
		*/

		// Format data as the API requires it - in the case of "values
		// from url", it's a little odd because we are re-adding the
		// "title" key after having removed it, but the removal was
		// needed for the sorting.
		$formattedData = [];
		foreach ( $data as $key => $value ) {
			if ( $map ) {
				$formattedData[] = [ 'title' => $key, 'displaytitle' => $value ];
			} else {
				$formattedData[] = [ 'title' => $value ];
			}
		}

		// Set top-level elements.
		$result = $this->getResult();
		$result->setIndexedTagName( $formattedData, 'p' );
		$result->addValue( null, $this->getModuleName(), $formattedData );
		$result->addValue( null, 'pfautocomplete_more', $hasMore );
	}

	protected function getAllowedParams() {
		return [
			'limit' => [
				ApiBase::PARAM_TYPE => 'limit',
				ApiBase::PARAM_DFLT => 10,
				ApiBase::PARAM_MIN => 1,
				ApiBase::PARAM_MAX => ApiBase::LIMIT_BIG1,
				ApiBase::PARAM_MAX2 => ApiBase::LIMIT_BIG2
			],
			'substr' => null,
			'property' => null,
			'debate_topics' => [ ApiBase::PARAM_TYPE => [ '1' ] ],
			'page_titles' => [ ApiBase::PARAM_TYPE => [ 'arguments', 'debates' ] ],
			'page_metadata' => [ ApiBase::PARAM_TYPE => [ 'keywords', 'authors', 'work', 'article', 'publisher', 'place', 'site' ] ],
			'category' => null,
			'concept' => null,
			'wikidata' => null,
			'semantic_query' => null,
			'cargo_table' => null,
			'cargo_field' => null,
			'cargo_where' => null,
			'namespace' => null,
			'external_url' => null,
			'baseprop' => null,
			'base_cargo_table' => null,
			'base_cargo_field' => null,
			'basevalue' => null,
		];
	}

	protected function getParamDescription() {
		return [
			'substr' => 'Search substring',
			'property' => 'Semantic property for which to search values',
			'debate_topics' => 'Search native Wikidebates topic values',
			'page_titles' => 'Search native Wikidebates argument or debate titles',
			'page_metadata' => 'Search native Wikidebates page metadata values',
			'category' => 'Category for which to search values',
			'concept' => 'Concept for which to search values',
			'wikidata' => 'Search string for getting values from wikidata',
			'semantic_query' => 'Query for which to search values',
			'namespace' => 'Namespace for which to search values',
			'external_url' => 'Alias for external URL from which to get values',
			'baseprop' => 'A previous property in the form to check against',
			'basevalue' => 'The value to check for the previous property',
			// 'limit' => 'Limit how many entries to return',
		];
	}

	protected function getDescription() {
		return 'Autocompletion call used by the Page Forms extension (https://www.mediawiki.org/Extension:Page_Forms)';
	}

	protected function getExamples() {
		return [
			'api.php?action=pfautocomplete&substr=te',
			'api.php?action=pfautocomplete&substr=te&property=Has_author',
			'api.php?action=pfautocomplete&substr=te&category=Authors',
			'api.php?action=pfautocomplete&semantic_query=((Category:Test)) ((MyProperty::Something))',
		];
	}


	private function getAllValuesForCategory( $category, $substring, $numLevels = 3 ) {
		global $wgPageFormsCacheAutocompleteValues, $wgPageFormsAutocompleteCacheTimeout;
		$compute = static function () use ( $category, $numLevels, $substring ) {
			return PFValuesUtils::getAllPagesForCategory( $category, $numLevels, $substring );
		};
		try {
			if ( !$wgPageFormsCacheAutocompleteValues ) {
				return $compute();
			}
			$cache = PFFormUtils::getFormCache();
			$key = $cache->makeKey( 'pf-autocomplete-category-v2', md5( json_encode( [
				$category, $numLevels, $substring,
				$GLOBALS['wgPageFormsUseDisplayTitle'],
				$GLOBALS['wgPageFormsAutocompleteWordFallback'] ?? true,
				$GLOBALS['wgPageFormsCategoryTraversalLimit'] ?? 2000,
				PFValuesUtils::getMaxValuesToRetrieve( $substring ),
			] ) ) );
			return $cache->getWithSetCallback( $key, $wgPageFormsAutocompleteCacheTimeout, $compute );
		} catch ( LengthException $e ) {
			$this->dieWithError( [ 'pf-category-search-limit', $GLOBALS['wgPageFormsCategoryTraversalLimit'] ?? 2000 ], 'category-limit' );
		}
	}

	private function getAllValuesForProperty(
		$property_name,
		$substring,
		$basePropertyName = null,
		$baseValue = null
	) {
		global $wgPageFormsCacheAutocompleteValues, $wgPageFormsAutocompleteCacheTimeout;
		global $smwgDefaultStore;

		if ( $smwgDefaultStore == null ) {
			$this->dieWithError( 'Semantic MediaWiki must be installed to query on "property"', 'param_property' );
		}

		$property_name = str_replace( ' ', '_', $property_name );

		// Use cache if allowed
		if ( !$wgPageFormsCacheAutocompleteValues ) {
			return $this->computeAllValuesForProperty( $property_name, $substring, $basePropertyName, $baseValue );
		}

		$cache = PFFormUtils::getFormCache();
		// Remove trailing whitespace to avoid unnecessary database selects
		$cacheKeyString = $property_name . '::' . rtrim( $substring );
		if ( $basePropertyName !== null ) {
			$cacheKeyString .= ',' . $basePropertyName . ',' . $baseValue;
		}
		$cacheKey = $cache->makeKey( 'pf-autocomplete-v4', md5( $cacheKeyString ) );
		return $cache->getWithSetCallback(
			$cacheKey,
			$wgPageFormsAutocompleteCacheTimeout,
			function () use ( $property_name, $substring, $basePropertyName, $baseValue ) {
				return $this->computeAllValuesForProperty( $property_name, $substring, $basePropertyName, $baseValue );
			}
		);
	}


	private function getFastPropertyPrefixCondition( $db, $column, $substring, $replaceSpaces = false ) {
		if ( $substring === null || $substring === '' ) {
			return null;
		}

		if ( $replaceSpaces ) {
			$substring = str_replace( ' ', '_', $substring );
		}

		if ( $db->getType() === 'mysql' ) {
			return $column . $db->buildLike( $substring, $db->anyString() );
		}

		return PFValuesUtils::getSQLConditionForAutocompleteAtStartOfColumn(
			$column,
			$substring,
			false
		);
	}

	/**
	 * @param string $property_name
	 * @param string $substring
	 * @param string|null $basePropertyName
	 * @param mixed $baseValue
	 * @return array
	 */
	private function computeAllValuesForProperty(
		$property_name,
		$substring,
		$basePropertyName = null,
		$baseValue = null
	) {
		$db = PFUtils::getReadDB();
		$tables = [];
		$joinConds = [];
		$sqlOptions = [
			'LIMIT' => PFValuesUtils::getMaxValuesToRetrieve( $substring )
		];

		$property = SMW\DataValueFactory::getInstance()->newPropertyValueByLabel( $property_name );
		$propertyHasTypePage = ( $property->getPropertyTypeID() == '_wpg' );
		$store = PFUtils::getSMWStore();
		if ( $store instanceof SMW\SQLStore\SQLStore ) {
			$inceptiveProperty = $property->getInceptiveProperty();
			$propertyTableId = $store->findPropertyTableID( $inceptiveProperty );
			$isFixedProperty = preg_match( '/smw_fpt_/', $propertyTableId );
		} else {
			$isFixedProperty = false;
		}

		$idsTable = 'smw_object_ids';
		$tables['p_ids'] = $idsTable;

		if ( $isFixedProperty ) {
			$propsTable = $propertyTableId;
		} else {
			$conditions = [ 'p_ids.smw_title' => $property_name ];
			if ( $propertyHasTypePage ) {
				$propsTable = 'smw_di_wikipage';
			} else {
				$propsTable = 'smw_di_blob';
			}

		}
		$tables['p'] = $propsTable;
		$joinConds['p_ids'] = [ 'JOIN', 'p.p_id = p_ids.smw_id' ];

		if ( $propertyHasTypePage ) {
			$tables['o_ids'] = $idsTable;
			$joinConds['o_ids'] = [ 'JOIN', 'p.o_id = o_ids.smw_id' ];
			$valueField = 'o_ids.smw_title';
		} else {
			$valueField = 'p.o_hash';
		}

		if ( $basePropertyName !== null ) {
			$baseProperty = SMW\DataValueFactory::getInstance()->newPropertyValueByLabel( $basePropertyName );
			$basePropertyHasTypePage = ( $baseProperty->getPropertyTypeID() == '_wpg' );

			$basePropertyName = str_replace( ' ', '_', $basePropertyName );
			$conditions['base_p_ids.smw_title'] = $basePropertyName;
			if ( $basePropertyHasTypePage ) {
				$propsTable = 'smw_di_wikipage';
				$baseValue = str_replace( ' ', '_', $baseValue );
			} else {
				$propsTable = 'smw_di_blob';
				$conditions['p_base.o_hash'] = $baseValue;
			}
			$tables['p_base'] = $propsTable;
			$joinConds['p_base'] = [ 'JOIN', 'p.s_id = p_base.s_id' ];
			$tables['base_p_ids'] = $idsTable;
			$joinConds['base_p_ids'] = [ 'JOIN', 'p_base.p_id = base_p_ids.smw_id' ];
			if ( $basePropertyHasTypePage ) {
				$tables['base_o_ids'] = $idsTable;
				$joinConds['base_o_ids'] = [ 'JOIN', 'p_base.o_id = base_o_ids.smw_id' ];
				$conditions['base_o_ids.smw_title'] = $baseValue;
			}
		}

		if ( $substring !== null ) {
			$prefixCondition = $this->getFastPropertyPrefixCondition(
				$db,
				$valueField,
				$substring,
				$propertyHasTypePage
			);
			if ( $prefixCondition !== null ) {
				$conditions[] = $prefixCondition;
			}
		}

		$sqlOptions['ORDER BY'] = $valueField;
		$res = $db->select( $tables, [ 'value' => "DISTINCT $valueField" ],
			$conditions, __METHOD__, $sqlOptions, $joinConds );

		$values = [];
		while ( $row = $res->fetchRow() ) {
			$values[] = str_replace( '_', ' ', $row['value'] );
		}
		$res->free();
		return $values;
	}

	private static function getAllValuesForCargoField( $cargoTable, $cargoField, $cargoWhere, $substring, $baseCargoTable = null, $baseCargoField = null, $baseValue = null ) {
		global $wgPageFormsCacheAutocompleteValues, $wgPageFormsAutocompleteCacheTimeout;

		if ( !$wgPageFormsCacheAutocompleteValues ) {
			return self::computeAllValuesForCargoField(
				$cargoTable, $cargoField, $cargoWhere, $substring, $baseCargoTable, $baseCargoField, $baseValue );
		}

		$cache = PFFormUtils::getFormCache();
		// Remove trailing whitespace to avoid unnecessary database selects
		$cacheKeyString = json_encode( [ $cargoTable, $cargoField, $cargoWhere, rtrim( (string)$substring ) ] );
		if ( $baseCargoTable !== null ) {
			$cacheKeyString .= '|' . $baseCargoTable . '|' . $baseCargoField . '|' . $baseValue;
		}
		$cacheKey = $cache->makeKey( 'pf-autocomplete-v4', md5( $cacheKeyString ) );
		return $cache->getWithSetCallback(
			$cacheKey,
			$wgPageFormsAutocompleteCacheTimeout,
			function () use ( $cargoTable, $cargoField, $cargoWhere, $substring, $baseCargoTable, $baseCargoField, $baseValue ) {
				return self::computeAllValuesForCargoField(
					$cargoTable, $cargoField, $cargoWhere, $substring, $baseCargoTable, $baseCargoField, $baseValue );
			}
		);
	}

	private static function computeAllValuesForCargoField(
		$cargoTable,
		$cargoField,
		$cargoWhere,
		$substring,
		$baseCargoTable,
		$baseCargoField,
		$baseValue
	) {
		global $wgPageFormsAutocompleteOnAllChars;

		$tablesStr = $cargoTable;
		$fieldsStr = $cargoField;
		$joinOnStr = '';
		$whereStr = '';

		if ( $cargoWhere !== null ) {
			$whereStr = '(' . stripslashes( $cargoWhere ) . ')';
		}

		if ( $baseCargoTable !== null && $baseCargoField !== null ) {
			if ( $whereStr != '' ) {
				$whereStr .= " AND ";
			}
			if ( $baseCargoTable != $cargoTable ) {
				$tablesStr .= ", $baseCargoTable";
				$joinOnStr = "$cargoTable._pageName = $baseCargoTable._pageName";
			}
			$whereStr .= "$baseCargoTable.$baseCargoField = \"$baseValue\"";
		}

		if ( $substring !== null ) {
			if ( $whereStr != '' ) {
				$whereStr .= " AND ";
			}
			// @TODO - this is duplicate work; the schema is retrieved
			// again when the CargoSQLQuery object is created. There should
			// be some way of avoiding that duplicate retrieval.
			$fieldDesc = PFUtils::getCargoFieldDescription( $cargoTable, $cargoField );

			if ( $fieldDesc !== null && $fieldDesc->mIsList ) {
				// If it's a list field, we query directly on
				// the "helper table" for that field. We could
				// instead use "HOLDS LIKE", but this would
				// return false positives - other values that
				// have been listed alongside the values we're
				// looking for - at least for Cargo >= 2.6.
				$fieldTableName = $cargoTable . '__' . $cargoField;
				// Because of the way Cargo querying works, the
				// field table has to be listed first for only
				// the right values to show up.
				$tablesStr = $fieldTableName . ', ' . $tablesStr;
				if ( $joinOnStr != '' ) {
					$joinOnStr = ', ' . $joinOnStr;
				}
				$joinOnStr = $fieldTableName . '._rowID=' .
					$cargoTable . '._ID' . $joinOnStr;

				$fieldsStr = $cargoField = '_value';
			}

			$cdb = CargoUtils::getDB();
			$quotedCargoField = $cdb->addIdentifierQuotes( $cargoField );

			// LIKE is almost always case-insensitive for MySQL,
			// usually (?) case-sensitive for PostgreSQL, and
			// case-insensitive (though only for ASCII characters)
			// in SQLite. In order to make this check consistenly
			// case-sensitive everywhere, we call LOWER() on all
			// the fields. There are other ways to accomplish this,
			// but this one works consistently across the different
			// DB systems.
			if ( $wgPageFormsAutocompleteOnAllChars ) {
				$whereStr .= "(LOWER($quotedCargoField) LIKE LOWER('%$substring%'))";
			} else {
				$whereStr .= "(LOWER($quotedCargoField) LIKE LOWER('$substring%')";
				// Also look for the substring after any word
				// separator (most commonly, a space). In theory,
				// any punctuation can be a word separator,
				// but we will just look for the most common
				// ones.
				// This would be much easier to do with the
				// REGEXP operator, but its presence is
				// inconsistent between MySQL, PostgreSQL and
				// SQLite.
				$wordSeparators = [ ' ', '/', '(', ')', '-', '|', "\'", '"' ];
				foreach ( $wordSeparators as $wordSeparator ) {
					$whereStr .= " OR LOWER($quotedCargoField) LIKE LOWER('%$wordSeparator$substring%')";
				}
				$whereStr .= ')';
			}
		}

		$sqlQuery = CargoSQLQuery::newFromValues(
			$tablesStr,
			$fieldsStr,
			$whereStr,
			$joinOnStr,
			$cargoField,
			$havingStr = null,
			$cargoField,
			PFValuesUtils::getMaxValuesToRetrieve( $substring ),
			$offsetStr = 0,
			true
		);
		$queryResults = $sqlQuery->run();

		if ( $cargoField[0] != '_' ) {
			$cargoFieldAlias = str_replace( '_', ' ', $cargoField );
		} else {
			$cargoFieldAlias = $cargoField;
		}

		$values = [];
		foreach ( $queryResults as $row ) {
			$value = $row[$cargoFieldAlias];
			// @TODO - this check should not be necessary.
			if ( $value == '' ) {
				continue;
			}
			// Cargo HTML-encodes everything - let's decode double
			// quotes, at least.
			$values[] = str_replace( '&quot;', '"', $value );
		}
		return $values;
	}

	/**
	 * Sort the values of an array by their lengths (shortest to longest)
	 *
	 * @param array $values
	 * @return array $values
	 */
	static function sortValuesByLength( $values ) {
		if ( empty( $values ) ) {
			return $values;
		}
		uasort( $values, static function ( $a, $b ) {
			return strlen( $a ) - strlen( $b );
		} );
		return $values;
	}
}
