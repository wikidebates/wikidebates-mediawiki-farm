<?php

/** Lexical inventory only: no expansion, replacement, archival or write authority. */
final class WikidebatesSmwContentInventory {
	// Historical SMW ranges. Form (106/107) is intentionally NOT included.
	// These are candidates even when the namespace is no longer registered.
	public const LEGACY_NAMESPACES = [ 102, 103, 104, 105, 108, 109, 112, 113 ];
	public const ARCHIVE_NAMESPACES = [ 3200, 3201 ];

	public static function signals( string $source ): array {
		$patterns = [
			'semantic_query' => '~\{\{\s*(?:(?:safe)?subst\s*:\s*)?#\s*(?:ask|show)\s*:~iu',
			'semantic_annotation' => '~\[\[\s*[^\[\]\r\n|<>]{1,250}?::~u',
			'semantic_write' => '~\{\{\s*(?:(?:safe)?subst\s*:\s*)?#\s*(?:set|subobject|set_internal|set_recurring_event|declare|concept)\s*:~iu',
			'semantic_other_function' => '~\{\{\s*(?:(?:safe)?subst\s*:\s*)?#\s*(?:smwdoc|info|smw|property|askquery)\s*:~iu',
			'semantic_namespace_reference' => '~(?:\[\[\s*:?\s*|\{\{\s*:?\s*|[|=]\s*)(?:Property|Attribut|Propriété|Eigenschaft|Propiedad|Proprietà|Propriedade|Concept|Konzept|Concepto|Concetto|Conceito)\s*:~iu',
			'semantic_special_reference' => '~(?:Special|Spécial|Spezial|Especial|Speciale)\s*:\s*(?:Ask|Browse|SearchByProperty|Properties|UnusedProperties|WantedProperties|Concepts|SMWAdmin|SemanticMediaWiki|SemanticStatistics|Types|Recherche_par_propriété|Recherche_par_attribut|Attributs|Propriétés)(?![\p{L}\p{N}_-])~iu',
			'pageforms_property_parameter' => '~(?:\||\{\{\{\s*field\s*\|[^{}\r\n]*\|)\s*(?:property|values[ _]+from[ _]+property|values[ _]+from[ _]+concept|autocomplete[ _]+on[ _]+property)\s*=~iu',
			'maps_function' => '~\{\{\s*(?:(?:safe)?subst\s*:\s*)?#\s*(?:display_map|display_points|geocode|coordinates|distance|finddestination)\s*:~iu',
			'maps_tag' => '~<\s*(?:display_map|display_points|mapframe|maplink|googlemap)\b~iu',
			'semantic_lua' => '~\bmw\s*(?:\.\s*smw\b|\[\s*["\x27]smw["\x27]\s*\])~iu',
			'dynamic_parser_name' => '~\{\{\s*(?:(?:safe)?subst\s*:\s*)?#\s*(?:[\p{L}_-]+\s*)?\{\{~iu',
			'extension_documentation' => '~\b(?:Semantic[ _]*MediaWiki|Semantic[ _]*Result[ _]*Formats|Semantic[ _]*Extra[ _]*Special[ _]*Properties|Semantic[ _]*Scribunto|SMW_NS_[A-Z_]+|smwg[A-Z]\w*|srfg[A-Z]\w*|smw[._]update)\b~iu',
		];
		// Comments can split names. Compare the original with a lexical view
		// stripped of explicit examples; neither is an execution proof.
		$uncommented = preg_replace( '~<!--.*?-->~s', '', $source );
		if ( $uncommented === null ) {
			throw new RuntimeException( 'Cannot normalize comments' );
		}
		$visible = preg_replace( '~<(nowiki|pre|source|syntaxhighlight|code)\b[^>]*>.*?</\1\s*>~isu', '', $uncommented );
		if ( $visible === null ) {
			throw new RuntimeException( 'Cannot normalize examples' );
		}
		$visible = html_entity_decode( $visible, ENT_QUOTES | ENT_HTML5, 'UTF-8' );
		$raw = $source . "\n" . html_entity_decode( $uncommented, ENT_QUOTES | ENT_HTML5, 'UTF-8' );
		$result = [ 'lexical' => [], 'example_or_comment' => [] ];
		foreach ( $patterns as $name => $pattern ) {
			$active = preg_match( $pattern, $visible );
			$any = preg_match( $pattern, $raw );
			if ( $active === false || $any === false ) {
				throw new RuntimeException( 'Cannot scan source' );
			}
			if ( $active ) {
				$result['lexical'][] = $name;
			} elseif ( $any ) {
				$result['example_or_comment'][] = $name;
			}
		}
		return $result;
	}

	public static function archived( int $namespace, array $nonincludable ): bool {
		return in_array( $namespace, self::ARCHIVE_NAMESPACES, true ) &&
			in_array( $namespace, $nonincludable, true );
	}

	public static function templateCandidate( array $signals ): bool {
		// A dynamic parser name alone is not evidence that a template is obsolete.
		// Even a semantic query does not make the entire template disposable.
		return (bool)array_diff( $signals['lexical'], [ 'dynamic_parser_name', 'extension_documentation' ] );
	}
}
