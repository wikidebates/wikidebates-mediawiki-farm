<?php

declare(strict_types=1);

/** Previous, validated candidate, retained for exact comparison only. */
final class SelectedCategoryLabelsReference {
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
		$mapped = PFMappingUtils::getMappedValuesForInput( $values, $args );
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
}
