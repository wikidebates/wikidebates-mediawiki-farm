<?php

use MediaWiki\ResourceLoader\ResourceLoader;

/**
 * Internal provider of the VEForAll interfaces used by Page Forms.
 * The standalone extension takes precedence during the deployment transition.
 */
final class PFVisualEditorIntegration {

	public static function isActive(): bool {
		$registry = ExtensionRegistry::getInstance();
		return $registry->isLoaded( 'VisualEditor' ) && !$registry->isLoaded( 'VEForAll' );
	}

	public static function register(): void {
		if ( !self::isActive() ) {
			return;
		}
		// ExtensionProcessor rejects two manifests defining the same settings
		// even before registration callbacks run. Only the active provider may
		// supply these defaults and translations. Preserve LocalSettings values.
		$GLOBALS['wgVEForAllLazyPageForms'] ??= true;
		$GLOBALS['wgVEForAllMaxConversionBytes'] ??= 4194304;
		$GLOBALS['wgMessagesDirs']['VEForAll'] = [ self::sourceDirectory() . '/i18n' ];

		AutoLoader::registerClasses( [
			\VEForAll\VEForAllHooks::class => self::sourceDirectory() . '/includes/VEForAllHooks.php',
		] );
		\VEForAll\VEForAllHooks::registerClasses();
	}

	public static function registerModules( ResourceLoader $loader ): void {
		if ( !self::isActive() ) {
			return;
		}
		$modules = json_decode(
			file_get_contents( self::sourceDirectory() . '/resource-modules.json' ),
			true,
			512,
			JSON_THROW_ON_ERROR
		);
		foreach ( $modules as &$module ) {
			$module['localBasePath'] = self::sourceDirectory();
			$module['remoteExtPath'] = 'PageFormsWikidebates/veforall';
		}
		unset( $module );
		$loader->register( $modules );
	}

	public static function onBeforePageDisplay( $output, $skin ): void {
		if ( self::isActive() ) {
			\VEForAll\VEForAllHooks::onBeforePageDisplay( $output, $skin );
		}
	}

	public static function onMakeGlobalVariablesScript( &$vars, $output ): void {
		if ( self::isActive() ) {
			\VEForAll\VEForAllHooks::onMakeGlobalVariablesScript( $vars, $output );
		}
	}

	private static function sourceDirectory(): string {
		return dirname( __DIR__ ) . '/veforall';
	}

}
