<?php

declare(strict_types=1);

/** Export only technical classifications, never arbitrary exception text or arguments. */
final class ProbeDiagnostics {
	public static function describe( string $message ): array {
		$first = strtok( $message, "\n" );
		$first = $first === false ? '' : $first;
		$exception = null;
		if ( preg_match( '/^(?:Uncaught )?((?:[A-Za-z_][A-Za-z0-9_]*\\\\)*[A-Za-z_][A-Za-z0-9_]*): /D', $first, $m ) ) {
			if ( str_ends_with( $m[1], 'Exception' ) || str_ends_with( $m[1], 'Error' ) ) {
				$exception = $m[1];
			}
		}
		$missingTheme = str_contains( $first, 'Theme::singleton' ) &&
			str_contains( strtolower( $first ), 'no singleton theme set' );
		$frames = [];
		foreach ( explode( "\n", $message ) as $line ) {
			// Only standard PHP stack-frame locations and method names. Never copy
			// the arguments, paths, source HTML, or arbitrary error messages.
			if ( preg_match( '/^#\d+ (?:[^\r\n]*[\/\\\\])?([A-Za-z0-9_.-]+\.php)\((\d+)\): ((?:[A-Za-z_][A-Za-z0-9_]*\\\\)*[A-Za-z_][A-Za-z0-9_]*(?:(?:::|->)[A-Za-z_][A-Za-z0-9_]*)?)\(/D', $line, $m ) ) {
				$frames[] = [ 'file' => $m[1], 'line' => (int)$m[2], 'call' => $m[3] ];
				if ( count( $frames ) >= 12 ) {
					break;
				}
			}
		}
		return [ 'exception_class_in_message' => $exception, 'ooui_missing_theme' => $missingTheme,
			'message_sha256' => hash( 'sha256', $message ), 'stack_frames' => $frames ];
	}

	/** The real OOUI context is normally initialized by the web entry point. */
	public static function initializeOOUI( $output ): array {
		$before = null;
		try {
			$before = get_class( \OOUI\Theme::singleton() );
		} catch ( \OOUI\Exception $e ) {
			if ( !self::describe( $e->getMessage() )['ooui_missing_theme'] ) {
				throw $e;
			}
		}
		$output->enableOOUI();
		$after = get_class( \OOUI\Theme::singleton() );
		$widget = new \OOUI\ButtonInputWidget( [ 'label' => 'WD test', 'type' => 'button' ] );
		$html = $widget->toString();
		if ( !is_string( $html ) || !str_contains( $html, 'WD test' ) ) {
			throw new RuntimeException( 'OOUI preflight widget did not render' );
		}
		$tagFile = ( new ReflectionClass( \OOUI\Tag::class ) )->getFileName();
		return [ 'type' => 'ooui-preflight', 'theme_before' => $before, 'theme_after' => $after,
			'widget_rendered' => true, 'tag_sha256' => $tagFile ? hash_file( 'sha256', $tagFile ) : null ];
	}
}
