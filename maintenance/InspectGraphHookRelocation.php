<?php

// CLI-only evidence: prove a path relocation without weakening the runtime
// fingerprint or invoking a registered handler. No raw captures are exported.
use MediaWiki\Extension\Wikidebates\ArgumentGraph\GraphHookFingerprint;
use MediaWiki\HookContainer\HookContainer;
use MediaWiki\MediaWikiServices;

final class WDGraphHookRelocationEvidence {
	private static function check( bool $ok, string $message ): void {
		if ( !$ok ) {
			throw new RuntimeException( $message );
		}
	}

	private static function mapPath( string $path, string $from, string $to, int &$count ): string {
		if ( $from === $to || !str_starts_with( $path, $from . '/' ) ) {
			return $path;
		}
		$other = $to . substr( $path, strlen( $from ) );
		self::check( is_file( $other ) && realpath( $other ) === $other &&
			hash_file( 'sha256', $path ) === hash_file( 'sha256', $other ),
			'Relocated defining file does not match installed bytes' );
		$count++;
		return $other;
	}

	private static function scope( ?ReflectionClass $class ): ?array {
		$method = new ReflectionMethod( GraphHookFingerprint::class, 'scope' );
		return $method->invoke( null, $class );
	}

	public static function closurePair( Closure $callback, array $args, string $from, string $to, int &$count ): array {
		$method = new ReflectionMethod( GraphHookFingerprint::class, 'closureDigest' );
		$official = $method->invoke( null, $callback, $args );
		self::check( is_string( $official ), 'Unattestable callback' );
		$r = new ReflectionFunction( $callback );
		$path = $r->getFileName();
		$scope = self::scope( $r->getClosureScopeClass() );
		$called = self::scope( $r->getClosureCalledClass() );
		self::check( is_string( $path ) && is_array( $scope ) && is_array( $called ),
			'Unknown closure source or scope' );
		$data = [
			'closure-v1', $path, hash_file( 'sha256', $path ), $r->getStartLine(), $r->getEndLine(),
			$r->isStatic(), $scope, $called, $r->getClosureUsedVariables(), $args,
		];
		self::check( hash( 'sha256', serialize( $data ) ) === $official,
			'Diagnostic does not reproduce the official closure digest' );
		$data[1] = self::mapPath( $data[1], $from, $to, $count );
		foreach ( [ 6, 7 ] as $key ) {
			if ( count( $data[$key] ) === 3 ) {
				$data[$key][1] = self::mapPath( $data[$key][1], $from, $to, $count );
			}
		}
		// Captures and extra arguments are deliberately NOT normalized.
		return [ $official, hash( 'sha256', serialize( $data ) ) ];
	}

	public static function inspect( HookContainer $hooks, string $from, string $to ): array {
		$names = $hooks->getHookNames();
		sort( $names, SORT_STRING );
		$raw = $mapped = $parts = $anonymous = [];
		$count = 0;
		foreach ( $names as $name ) {
			$descriptions = $hooks->getHandlerDescriptions( $name );
			$stable = GraphHookFingerprint::stableForHook( $hooks, $name, $descriptions );
			self::check( is_array( $stable ), 'Unattestable hook: ' . $name );
			$normal = $stable;
			$hasClosure = false;
			foreach ( $stable as $entry ) {
				$hasClosure = $hasClosure || is_array( $entry );
			}
			if ( $hasClosure ) {
				$handlers = ( new ReflectionProperty( HookContainer::class, 'handlers' ) )->getValue( $hooks );
				$extra = ( new ReflectionProperty( HookContainer::class, 'extraHandlers' ) )->getValue( $hooks );
				$registry = ( new ReflectionProperty( HookContainer::class, 'registry' ) )->getValue( $hooks );
				$normalized = isset( $handlers[$name] );
				$registrations = $normalized ? $handlers[$name] : array_merge(
					$registry->getGlobalHooks()[$name] ?? [],
					$registry->getExtensionHooks()[$name] ?? [],
					$extra[$name] ?? []
				);
				$callbacks = [];
				foreach ( $registrations as $registration ) {
					$args = [];
					$callback = null;
					if ( $normalized ) {
						$callback = $registration['callback'] ?? null;
						$args = $registration['args'] ?? [];
						if ( ( $registration['functionName'] ?? null ) === HookContainer::NOOP ) {
							continue;
						}
					} elseif ( $registration instanceof Closure ) {
						$callback = $registration;
					} elseif ( is_array( $registration ) && ( $registration[0] ?? null ) instanceof Closure ) {
						$callback = array_shift( $registration );
						$args = $registration;
					}
					if ( $callback instanceof Closure ) {
						$callbacks[] = [ $callback, $args ];
					}
				}
				$i = 0;
				foreach ( $stable as $key => $entry ) {
					if ( !is_array( $entry ) ) {
						continue;
					}
					self::check( isset( $callbacks[$i] ), 'Missing closure registration' );
					[ $callback, $args ] = $callbacks[$i++];
					[ $official, $replacement ] = self::closurePair( $callback, $args, $from, $to, $count );
					self::check( $entry === [ 'closure-v1', $official ], 'Closure order differs' );
					$normal[$key] = [ 'closure-v1', $replacement ];
					$r = new ReflectionFunction( $callback );
					// Private operator evidence, never the captured values or source text.
					$anonymous[] = [
						'hook' => $name, 'index' => $key, 'source' => $r->getFileName(),
						'source_sha256' => hash_file( 'sha256', $r->getFileName() ),
						'start' => $r->getStartLine(), 'end' => $r->getEndLine(),
						'scope' => self::scope( $r->getClosureScopeClass() ),
						'called_scope' => self::scope( $r->getClosureCalledClass() ),
						'captures_count' => count( $r->getClosureUsedVariables() ),
						'extra_arguments_count' => count( $args ), 'digest' => $official,
					];
				}
				self::check( $i === count( $callbacks ), 'Closure count differs' );
			}
			$raw[$name] = $stable;
			$mapped[$name] = $normal;
			$parts[$name] = [
				hash( 'sha256', serialize( $stable ) ),
				hash( 'sha256', serialize( $normal ) ),
			];
		}
		return [
			'raw' => hash( 'sha256', serialize( [ GraphHookFingerprint::PROFILE, $raw ] ) ),
			'mapped' => hash( 'sha256', serialize( [ GraphHookFingerprint::PROFILE, $mapped ] ) ),
			'paths_mapped' => $count, 'hooks' => $parts,
			'registered' => $raw, 'anonymous' => $anonymous,
		];
	}
}

if ( getenv( 'WD_GRAPH_RELOCATION_LIBRARY_ONLY' ) === '1' ) {
	return;
}
if ( PHP_SAPI !== 'cli' ) {
	throw new RuntimeException( 'CLI only' );
}
$root = getenv( 'WD_GRAPH_RELOCATION_ROOT' );
if ( !is_string( $root ) || realpath( $root ) !== $root ) {
	throw new RuntimeException( 'Expected a canonical Core root' );
}
require_once $root . '/maintenance/RunArgumentGraphCampaign.php';

final class WDGraphHookRelocationProbe extends RunArgumentGraphCampaign {
	public function execute() {
		if ( $this->getOption( 'mode' ) !== 'preflight' ||
			!$this->hasOption( 'observe-review-installation' ) ) {
			throw new RuntimeException( 'Read-only preflight required' );
		}
		parent::execute();
		$from = getenv( 'WD_GRAPH_RELOCATION_ROOT' );
		$to = getenv( 'WD_GRAPH_RELOCATION_CANONICAL' );
		if ( !is_string( $from ) || !is_string( $to ) ||
			realpath( $from ) !== $from || realpath( $to ) !== $to ) {
			throw new RuntimeException( 'Expected canonical roots' );
		}
		$result = WDGraphHookRelocationEvidence::inspect(
			MediaWikiServices::getInstance()->getHookContainer(), $from, $to
		);
		$this->output( json_encode( [ 'event' => 'hook-relocation' ] + $result, JSON_THROW_ON_ERROR ) . "\n" );
	}
}

$maintClass = WDGraphHookRelocationProbe::class;
return $maintClass;
