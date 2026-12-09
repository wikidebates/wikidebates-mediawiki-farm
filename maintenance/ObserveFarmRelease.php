<?php

use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphValidationContext;
use MediaWiki\MediaWikiServices;

if ( PHP_SAPI !== 'cli' ) {
	throw new RuntimeException( 'CLI only' );
}
$root = getenv( 'MW_INSTALL_PATH' );
if ( !is_string( $root ) || realpath( $root ) !== $root ||
	getenv( 'WD_RELEASE_STAGE' ) !== $root ) {
	throw new RuntimeException( 'Expected a canonical private staged root' );
}
require_once $root . '/extensions/Wikidebates/maintenance/RunArgumentGraphCampaign.php';

/** Prevent approval of staged absolute closure paths that cannot survive installation. */
final class ObserveFarmRelease extends RunArgumentGraphCampaign {
	public function execute() {
		if ( $this->getOption( 'mode' ) !== 'preflight' ||
			!$this->hasOption( 'observe-review-installation' ) ) {
			throw new RuntimeException( 'Read-only preflight required' );
		}
		parent::execute();
		$root = getenv( 'WD_RELEASE_STAGE' );
		$hooks = MediaWikiServices::getInstance()->getHookContainer();
		$handlers = ( new ReflectionProperty( $hooks, 'handlers' ) )->getValue( $hooks );
		$extra = ( new ReflectionProperty( $hooks, 'extraHandlers' ) )->getValue( $hooks );
		$registry = ( new ReflectionProperty( $hooks, 'registry' ) )->getValue( $hooks );
		$count = 0;
		foreach ( $hooks->getHookNames() as $name ) {
			$raw = $handlers[$name] ?? array_merge(
				$registry->getGlobalHooks()[$name] ?? [],
				$registry->getExtensionHooks()[$name] ?? [],
				$extra[$name] ?? []
			);
			foreach ( $raw as $handler ) {
				$closure = $handler instanceof Closure ? $handler :
					( is_array( $handler ) ? ( $handler['callback'] ?? $handler[0] ?? null ) : null );
				if ( !$closure instanceof Closure ) {
					continue;
				}
				$r = new ReflectionFunction( $closure );
				$paths = [ $r->getFileName(), $r->getClosureScopeClass()?->getFileName(),
					$r->getClosureCalledClass()?->getFileName() ];
				foreach ( $paths as $path ) {
					if ( is_string( $path ) && str_starts_with( $path, $root . '/' ) ) {
						$count++;
					}
				}
			}
		}
		// Path-bearing settings are not portable observations. Retain only a
		// count; never emit the values, private paths or closure captures.
		$config = MediaWikiServices::getInstance()->getMainConfig();
		$containsPath = static function ( mixed $value ) use ( &$containsPath, $root ): bool {
			if ( is_array( $value ) ) {
				foreach ( $value as $key => $entry ) {
					if ( $containsPath( $key ) || $containsPath( $entry ) ) {
						return true;
					}
				}
				return false;
			}
			return is_string( $value ) && str_contains( $value, $root . '/' );
		};
		$settingPaths = 0;
		foreach ( ( new ReflectionClass( GraphValidationContext::class ) )->getConstant( 'SETTINGS' ) as $key ) {
			if ( $config->has( $key ) && $containsPath( $config->get( $key ) ) ) {
				$settingPaths++;
			}
		}
		$runtime = GraphValidationContext::runtime();
		if ( $runtime['status'] !== 'runtime-observed' ) {
			throw new RuntimeException( 'Candidate runtime incomplete' );
		}
		$this->output( json_encode( [
			'event' => 'release-paths',
			'runtime_sha256' => $runtime['runtime_sha256'],
			'staged_closure_paths' => $count,
			'staged_setting_paths' => $settingPaths,
			'contract_certified' => false,
		], JSON_THROW_ON_ERROR ) . "\n" );
	}
}

$maintClass = ObserveFarmRelease::class;
return $maintClass;
