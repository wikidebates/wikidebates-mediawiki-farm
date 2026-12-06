<?php

declare(strict_types=1);

require_once __DIR__ . '/ProtocolPatch.php';

// Only a CI-created private SQLite wiki, after the successful CLI lab.
$lab = realpath( $argv[1] ?? '' );
$temp = realpath( (string)getenv( 'RUNNER_TEMP' ) . '/wd-category-home' );
if ( getenv( 'GITHUB_ACTIONS' ) !== 'true' || !$lab || !$temp ||
	dirname( $lab ) !== $temp || !str_starts_with( basename( $lab ), 'wd-category-lab15.' ) ||
	file_get_contents( $lab . '/lab-marker' ) !== "WD-CATEGORY-LAB-15B\n" ||
	!in_array( trim( file_get_contents( $lab . '/backend' ) ), [ 'sqlite', 'mariadb' ], true ) ) {
	throw new RuntimeException( 'Refusing non-disposable HTTP lab.' );
}
if ( trim( file_get_contents( $lab . '/backend' ) ) === 'mariadb' &&
	( is_link( $lab . '/mysql.sock' ) || filetype( $lab . '/mysql.sock' ) !== 'socket' ||
		!is_dir( $lab . '/mariadb-data' ) ) ) {
	throw new RuntimeException( 'Unexpected private MariaDB socket.' );
}
$pf = $lab . '/core/extensions/PageFormsWikidebates';
if ( realpath( $pf ) !== $pf || !is_file( $pf . '/extension.json' ) ) {
	throw new RuntimeException( 'Unexpected extension root.' );
}
$original = $lab . '/prepared/PageFormsWikidebates';
$edits = [];
foreach ( [ 'includes/PF_FormField.php' => null, 'includes/forminputs/PF_TokensInput.php' => 'tokens',
	'includes/forminputs/PF_ComboBoxInput.php' => 'combobox' ] as $path => $kind ) {
	$source = file_get_contents( $pf . '/' . $path );
	if ( $source !== file_get_contents( $original . '/' . $path ) ) {
		throw new RuntimeException( 'Original PHP differs: ' . $path );
	}
	$edits[$path] = $kind === null ? ProtocolPatch::build( $source, true ) : ProtocolPatch::buildWidget( $source, $kind );
}
$hashes = [
	'PF_ComboBoxInput.js' => '34e654a7573a9ad7be3e67ece9b84bdadc67a26e8d3afc441ad4f3c657e6f708',
	'PF_drafts.js' => '5b6d707697b98d04e3f314a01dcb33f7cc4858ff8a52cf64d82b428d7e5238dc',
	'PF_formSubmission.js' => 'ea865fa0a40392bf834c88110c0476709a8a07d08ae801243de8a5c76594d752',
	'ext.pf.select2.base.js' => 'd0d46e254280648aa4925e06e3dec1fd65a119d060236c2ce62b73d8b1fc3bdd',
	'ext.pf.select2.tokens.js' => 'ae629ebdbf699bf676cf95c364ecea2d0053cb7fd208987015380e379abd31f2',
];
foreach ( $hashes as $name => $hash ) {
	$path = 'libs/' . $name;
	$source = file_get_contents( __DIR__ . '/http-assets/' . $name );
	if ( !hash_equals( $hash, hash( 'sha256', $source ) ) ||
		file_get_contents( $pf . '/' . $path ) !== file_get_contents( $original . '/' . $path ) ) {
		throw new RuntimeException( 'Unexpected JavaScript bytes: ' . $name );
	}
	$edits[$path] = $source;
}
foreach ( $edits as $path => $source ) {
	if ( realpath( $pf . '/' . $path ) !== $pf . '/' . $path ) {
		throw new RuntimeException( 'Unexpected file path: ' . $path );
	}
}
foreach ( $edits as $path => $source ) {
	if ( file_put_contents( $pf . '/' . $path, $source ) !== strlen( $source ) ) {
		throw new RuntimeException( 'Failed to write private candidate: ' . $path );
	}
	echo $path . ' ' . hash( 'sha256', $source ) . "\n";
}
