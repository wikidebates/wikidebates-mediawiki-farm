<?php

/* Hooks privés de Wikidébats : garder ce fichier stable. */
if ( !defined( 'MEDIAWIKI' ) ) {
	exit;
}

/* Lien vers le formulaire de contact. */
function wikidebatesRegisterContactFooterHook(): void {
	global $wgHooks;

	$wgHooks['SkinAddFooterLinks'][] = function( Skin $skin, string $key, array &$footerlinks ) {
		if ( $key === 'places' ) {
			$href = trim( $skin->msg( 'contactpage-url' )->inContentLanguage()->text() );

			$footerlinks['contact'] = Html::element( 'a',
				[
					'href' => $href,
					'rel' => 'noreferrer noopener'  // not required, but recommended for security reasons
				],
			$skin->msg( 'contactpage-label' )->text()
			);
		};
	};
}

/* Google Analytics 4, sauf pages spéciales et comptes administrateurs ou bots. */
function wikidebatesRegisterAnalyticsHook(): void {
	global $wgHooks;

	$wgHooks['BeforePageDisplay'][] = static function ( \OutputPage $out, \Skin $skin ) {
		global $wgWikidebatesGA4Id;

		$title = $out->getTitle();
		$user = $out->getUser();

		if ( !$title || $wgWikidebatesGA4Id === '' ) {
			return true;
		}

		if ( $title->isSpecialPage() ) {
			return true;
		}

		if ( $user ) {
			$groups = MediaWiki\MediaWikiServices::getInstance()
				->getUserGroupManager()
				->getUserEffectiveGroups( $user );

			if (
				in_array( 'sysop', $groups, true ) ||
				in_array( 'bot', $groups, true )
			) {
				return true;
			}
		}

		$ga4IdAttr = htmlspecialchars( $wgWikidebatesGA4Id, ENT_QUOTES );
		$ga4IdJs = json_encode(
			$wgWikidebatesGA4Id,
			JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE
		);

		$out->addHeadItem(
			'wikidebates-ga4-loader',
			'<script async src="https://www.googletagmanager.com/gtag/js?id=' . $ga4IdAttr . '"></script>'
		);

		$out->addHeadItem(
			'wikidebates-ga4-config',
			'<script>'
			. 'window.dataLayer=window.dataLayer||[];'
			. 'function gtag(){dataLayer.push(arguments);}'
			. 'gtag("js",new Date());'
			. 'gtag("config",' . $ga4IdJs . ');'
			. '</script>'
		);

		return true;
	};
}

/* Directives robots pour les pages spéciales et URL techniques. */
function wikidebatesRegisterNoindexHook(): void {
	global $wgHooks;

	$wgHooks['BeforePageDisplay'][] = static function ( \MediaWiki\Output\OutputPage $out, $skin ) {
		$request = $out->getRequest();
		$title = $out->getTitle();

		if ( !$title ) {
			return true;
		}

		# Pages spéciales : pas d’indexation
		if ( $title->isSpecialPage() ) {
			$out->getMetadata()->setIndexPolicy( 'noindex' );
			return true;
		}

		# URLs techniques / dupliquées : pas d’indexation
		foreach ( [ 'oldid', 'diff', 'action', 'printable' ] as $param ) {
			if ( $request->getVal( $param ) !== null ) {
				$out->getMetadata()->setIndexPolicy( 'noindex' );
				return true;
			}
		}

		return true;
	};
}