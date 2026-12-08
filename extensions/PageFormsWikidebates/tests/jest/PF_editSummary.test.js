'use strict';

const { $, setup } = require( './helpers/form' );
const fr = require( '../../i18n/fr.json' );
const config = {
	section: 'Présentation',
	rules: [ { id: 'name', kind: 'scalar', selector: '#unique', label: 'le nom', showValues: true, replace: true } ]
};
let context;

async function start( enabled = true ) {
	context = await setup( enabled ? { wgPageFormsNetSummary: config } : {} );
	mw.msg = ( key, ...args ) => ( fr[ key ] || key ).replace( /\$(\d+)/g, ( match, index ) => String( args[ Number( index ) - 1 ] ) );
}

function refresh() {
	mw.pageFormsSummary.refresh( context.$form, true );
	return $( '#wpSummary' ).val();
}

function change( value ) {
	$( '#unique' ).val( value ).trigger( 'input' );
	return refresh();
}

const replace = ( before, after ) => '/* Présentation */ Remplacement de « ' + before + ' » par « ' + after + ' »';

afterEach( () => {
	jest.restoreAllMocks();
} );

test( 'is opt-in and leaves an unconfigured form untouched', async () => {
	await start( false );
	expect( change( 'New' ) ).toBe( 'A & B + C' );
	expect( mw.pageFormsSummary.ticket( context.$form ) ).toBeNull();
} );

test( 'recomputes net changes and retains the original manual comment', async () => {
	await start();
	expect( change( 'Intermediate' ) ).toBe( replace( 'Original', 'Intermediate' ) + ' + A & B + C' );
	expect( change( 'Final' ) ).toBe( replace( 'Original', 'Final' ) + ' + A & B + C' );
	expect( change( 'Original' ) ).toBe( 'A & B + C' );
} );

test( 'keeps user-appended manual text on subsequent changes', async () => {
	await start();
	const first = change( 'First' );
	$( '#wpSummary' ).val( first + ' + manual detail' ).trigger( 'input' );
	expect( change( 'Final' ) ).toBe( replace( 'Original', 'Final' ) + ' + A & B + C + manual detail' );
	expect( change( 'Original' ) ).toBe( 'A & B + C + manual detail' );
} );

test( 'respects manual corrections of the automatic text, including clearing it', async () => {
	await start();
	change( 'First' );
	$( '#wpSummary' ).val( 'My own comment' ).trigger( 'input' );
	expect( change( 'Final' ) ).toBe( 'My own comment' );
	$( '#wpSummary' ).val( '' ).trigger( 'input' );
	expect( change( 'Last' ) ).toBe( '' );
} );

test( 'quick comments append to the manual part rather than the generated history', async () => {
	await start();
	change( 'First' );
	expect( mw.pageFormsSummary.appendManual( context.$form, 'Correction' ) ).toBe( true );
	expect( change( 'Final' ) ).toBe( replace( 'Original', 'Final' ) + ' + A & B + C + Correction' );
} );

test( 'acknowledgement clears the submitted comment and advances the baseline', async () => {
	await start();
	change( 'Saved' );
	const ticket = mw.pageFormsEditState.ticket( context.$form );
	expect( mw.pageFormsEditState.saved( context.$form, ticket ) ).toBe( false );
	expect( $( '#wpSummary' ).val() ).toBe( '' );
	expect( change( 'New' ) ).toBe( replace( 'Saved', 'New' ) );
} );

test( 'acknowledgement never marks newer local edits as saved', async () => {
	await start();
	change( 'Saved' );
	const ticket = mw.pageFormsEditState.ticket( context.$form );
	change( 'New' );
	$( '#wpSummary' ).val( $( '#wpSummary' ).val() + ' + newer comment' );
	expect( mw.pageFormsEditState.saved( context.$form, ticket ) ).toBe( true );
	expect( $( '#wpSummary' ).val() ).toBe( replace( 'Saved', 'New' ) + ' + A & B + C + newer comment' );
} );

test( 'recomputes after extension preparation but before validation reads the form', async () => {
	await start();
	mw.hook( 'pf.formPreparation' ).add( ( $form, pending ) => {
		pending.push( Promise.resolve().then( () => { $form.find( '#unique' ).val( 'Prepared' ); } ) );
	} );
	const validate = jest.spyOn( window, 'validateAll' ).mockImplementation( () => {
		expect( $( '#wpSummary' ).val() ).toBe( replace( 'Original', 'Prepared' ) + ' + A & B + C' );
		return Promise.resolve( true );
	} );
	expect( await mw.pageFormsSubmission.prepare( context.$form ) ).toBe( true );
	expect( validate ).toHaveBeenCalledTimes( 1 );
} );

test( 'an unavailable message never retains stale automatic text or blocks editing', async () => {
	await start();
	change( 'First' );
	mw.messages = { exists: () => false };
	expect( change( 'Final' ) ).toBe( 'A & B + C' );
} );
