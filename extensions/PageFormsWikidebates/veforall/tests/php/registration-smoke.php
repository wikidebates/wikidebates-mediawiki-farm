<?php
/**
 * Test mutually exclusive registration without a MediaWiki installation.
 * The real combined-extension and browser jobs exercise the MediaWiki path.
 */

namespace MediaWiki\Parser\Parsoid {
	class ParsoidParserFactory {
	}
}

namespace MediaWiki\ResourceLoader {
	class ResourceLoader {
		public array $modules = [];

		public function register( array $modules ): void {
			if ( array_intersect_key( $this->modules, $modules ) ) {
				throw new \RuntimeException( 'Duplicate module registration' );
			}
			$this->modules += $modules;
		}
	}
}

namespace {
	class ExtensionRegistry {
		public static array $loaded = [];
		public static function getInstance(): self {
			return new self();
		}
		public function isLoaded( string $name ): bool {
			return in_array( $name, self::$loaded, true );
		}
	}

	class AutoLoader {
		public static array $classes = [];
		public static function registerClasses( array $classes ): void {
			self::$classes += $classes;
		}
	}

	spl_autoload_register( static function ( $class ) {
		if ( isset( AutoLoader::$classes[$class] ) ) {
			require AutoLoader::$classes[$class];
		}
	} );

	require dirname( __DIR__, 3 ) . '/includes/PF_VisualEditorIntegration.php';

	function check( bool $condition, string $message ): void {
		if ( !$condition ) {
			throw new \RuntimeException( $message );
		}
	}

	$loader = new \MediaWiki\ResourceLoader\ResourceLoader();
	$wgAutoloadClasses = [];
	$wgAPIModules = [];
	$wgMessagesDirs = [];
	foreach ( [ [], [ 'VisualEditor', 'VEForAll' ] ] as $loaded ) {
		ExtensionRegistry::$loaded = $loaded;
		check( !PFVisualEditorIntegration::isActive(), 'Unexpected internal provider' );
		PFVisualEditorIntegration::register();
		PFVisualEditorIntegration::registerModules( $loader );
		check( $loader->modules === [], 'Inactive provider registered modules' );
		check( AutoLoader::$classes === [], 'Inactive provider registered classes' );
		check( $wgAPIModules === [], 'Inactive provider registered API' );
		check( !isset( $wgVEForAllLazyPageForms, $wgVEForAllMaxConversionBytes ),
			'Inactive provider supplied configuration defaults' );
		check( $wgMessagesDirs === [], 'Inactive provider registered translations' );
		$vars = [];
		PFVisualEditorIntegration::onMakeGlobalVariablesScript( $vars, null );
		PFVisualEditorIntegration::onBeforePageDisplay( null, null );
		check( $vars === [], 'Inactive provider registered JS config' );
	}

	ExtensionRegistry::$loaded = [ 'VisualEditor' ];
	check( PFVisualEditorIntegration::isActive(), 'Internal provider not enabled' );
	PFVisualEditorIntegration::register();
	check( $wgVEForAllLazyPageForms === true, 'Missing lazy default' );
	check( $wgVEForAllMaxConversionBytes === 4194304, 'Missing conversion limit' );
	check( is_file( $wgMessagesDirs['VEForAll'][0] . '/fr.json' ), 'Missing translations' );
	$wgVEForAllLazyPageForms = false;
	$wgVEForAllMaxConversionBytes = 0;
	PFVisualEditorIntegration::register();
	check( $wgVEForAllLazyPageForms === false, 'Explicit lazy setting overwritten' );
	check( $wgVEForAllMaxConversionBytes === 0, 'Explicit unlimited conversion overwritten' );
	PFVisualEditorIntegration::registerModules( $loader );
	check( $wgAPIModules['veforall-parsoid-utils'] === \VEForAll\ApiParsoidUtils::class,
		'Missing Parsoid API' );
	check( is_file( $wgAutoloadClasses[\VEForAll\ApiParsoidUtils::class] ),
		'Missing Parsoid class file' );
	check( count( $loader->modules ) === 5, 'Unexpected module count' );
	foreach ( $loader->modules as $name => $module ) {
		check( str_starts_with( $name, 'ext.veforall.' ), 'Unexpected module ' . $name );
		check( $module['remoteExtPath'] === 'PageFormsWikidebates/veforall', 'Wrong public path' );
		foreach ( array_merge( $module['scripts'] ?? [], $module['styles'] ?? [] ) as $file ) {
			check( is_file( $module['localBasePath'] . '/' . $file ), 'Missing ' . $file );
		}
	}

	echo "Internal and standalone provider exclusivity checks passed.\n";
}
