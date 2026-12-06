<?php

declare(strict_types=1);

require_once __DIR__ . '/ProbeDiagnostics.php';

// Pure diagnostic tests; no OOUI doubles or MediaWiki runtime.
function checkProbe( bool $value, string $reason ): void {
	if ( !$value ) {
		throw new RuntimeException( $reason );
	}
}
$message = 'OOUI\\Exception: OOUI\\Theme::singleton was called with no singleton theme set. in /private/path/Theme.php:31' . "\n" .
	"Stack trace:\n#0 /private/path/Element.php(241): OOUI\\Theme::singleton()\n" .
	"#1 /private/path/Tag.php(512): OOUI\\Element->toString('SECRET')\n";
$d = ProbeDiagnostics::describe( $message );
checkProbe( $d['ooui_missing_theme'] && $d['exception_class_in_message'] === 'OOUI\\Exception', 'Theme diagnostic' );
checkProbe( count( $d['stack_frames'] ) === 2 && $d['stack_frames'][1]['call'] === 'OOUI\\Element->toString', 'Stack functions' );
checkProbe( !str_contains( json_encode( $d ), 'SECRET' ) && !str_contains( json_encode( $d ), '/private/' ), 'No paths or arguments' );
checkProbe( ProbeDiagnostics::describe( 'private data' )['exception_class_in_message'] === null, 'No invented exception' );
checkProbe( !ProbeDiagnostics::describe( 'Theme::singleton another error' )['ooui_missing_theme'], 'No misclassification' );
checkProbe( ProbeDiagnostics::describe( 'TypeError: private data' )['exception_class_in_message'] === 'TypeError', 'TypeError class' );
checkProbe( !str_contains( json_encode( ProbeDiagnostics::describe( 'TypeError: private data' ) ), 'private data' ), 'No raw exception text' );
checkProbe( ProbeDiagnostics::describe( 'Uncaught Error: private data' )['exception_class_in_message'] === 'Error', 'Generic Error class' );
echo "8 diagnostic checks passed. Real OOUI preflight remains a server test.\n";
