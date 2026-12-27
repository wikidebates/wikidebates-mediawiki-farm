<?php

namespace MediaWiki\Extension\CrawlerProtection;

use MediaWiki\MediaWikiServices;

/**
 * Lightweight optional early refusal. Keep the main protection service lazy.
 */
class EarlyHooks {

	public function onBeforeInitialize( $title, $unused, $output, $user, $request, $entryPoint ) {
		if ( !$title || !$title->isSpecialPage() || $title->isExternal()
			|| $request->getMethod() !== 'GET'
		) {
			return;
		}
		$services = MediaWikiServices::getInstance();
		$config = $services->getMainConfig();
		if ( !$config->get( 'CrawlerProtectionEarlyRecentChanges' )
			|| !$config->get( 'CrawlerProtectionRawDenial' )
			|| $services->getHookContainer()->isRegistered( 'CrawlerProtectionShouldDeny' )
		) {
			return;
		}
		[ $name ] = $services->getSpecialPageFactory()->resolveAlias( $title->getDBkey() );
		if ( $name === 'Recentchanges' && !$user->isRegistered() ) {
			$services->getService( 'CrawlerProtection.CrawlerProtectionService' )
				->checkSpecialPage( $name, $output, $user, $request );
		}
	}
}
