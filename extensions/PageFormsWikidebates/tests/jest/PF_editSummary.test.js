'use strict';

const { $, setup, settle, loadSave } = require( './helpers/form' );
const fr = require( '../../i18n/fr.json' );
const config = {
	section: 'Présentation',
	rules: [ { id: 'name', kind: 'scalar', selector: '#unique', label: 'le nom', showValues: true, replace: true } ]
};
let context;

async function start( enabled = true, extra = {} ) {
	context = await setup( Object.assign( enabled ? { wgPageFormsNetSummary: config } : {}, extra ) );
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

test( 'restoring owned automatic text recalculates it against the current baseline', async () => {
	await start();
	$( '#unique' ).val( 'Draft title' );
	$( '#wpSummary' ).val( replace( 'Previous revision', 'Draft title' ) + ' + Note' );
	mw.pageFormsSummary.restoreDraft( context.$form, {
		version: 1, automatic: replace( 'Previous revision', 'Draft title' ),
		manual: 'Note', separator: ' + ', override: false
	} );
	expect( $( '#wpSummary' ).val() ).toBe( replace( 'Original', 'Draft title' ) + ' + Note' );
	expect( change( 'Original' ) ).toBe( 'Note' );
} );

test( 'legacy drafts retain their complete comment without a duplicate automatic prefix', async () => {
	await start();
	$( '#unique' ).val( 'Draft title' );
	const legacy = replace( 'Previous revision', 'Draft title' ) + ' + Note';
	$( '#wpSummary' ).val( legacy );
	mw.pageFormsSummary.restoreDraft( context.$form );
	expect( change( 'New title' ) ).toBe( legacy );
} );

test( 'inconsistent draft ownership cannot discard any comment text', async () => {
	await start();
	$( '#wpSummary' ).val( 'My own comment' );
	mw.pageFormsSummary.restoreDraft( context.$form, {
		version: 1, automatic: 'My own', manual: 'other', separator: ' + ', override: false
	} );
	expect( change( 'New title' ) ).toBe( 'My own comment' );
} );

test( 'manual overrides remain manual after draft restoration', async () => {
	await start();
	$( '#wpSummary' ).val( 'My own comment' );
	mw.pageFormsSummary.restoreDraft( context.$form, {
		version: 1, automatic: '', manual: 'My own comment', separator: ' + ', override: true
	} );
	expect( change( 'New title' ) ).toBe( 'My own comment' );
} );

test( 'a re-rendered submitted form never uses the posted fields as a trusted baseline', async () => {
	await start( true, { wgPageFormsNetSummaryReposted: true } );
	expect( change( 'New title' ) ).toBe( 'A & B + C' );
	$( '#wpSummary' ).val( 'Corrected retry comment' );
	expect( change( 'Retry' ) ).toBe( 'Corrected retry comment' );
	const ticket = mw.pageFormsEditState.ticket( context.$form );
	expect( mw.pageFormsEditState.saved( context.$form, ticket ) ).toBe( false );
	expect( change( 'Next edit' ) ).toBe( replace( 'Retry', 'Next edit' ) );
} );

test( 'a rejected submission leaves the original baseline and manual comment intact', async () => {
	await start();
	change( 'Failed edit' );
	jest.spyOn( window, 'validateAll' ).mockResolvedValue( false );
	expect( await mw.pageFormsSubmission.prepare( context.$form ) ).toBe( false );
	expect( change( 'Retry' ) ).toBe( replace( 'Original', 'Retry' ) + ' + A & B + C' );
} );

test( 'save-and-continue cannot acknowledge a response without a confirmed revision', async () => {
	await start();
	const $button = await loadSave();
	jest.spyOn( window, 'validateAll' ).mockResolvedValue( true );
	change( 'Attempted' );
	$button.trigger( 'click' );
	await settle();
	expect( context.requests ).toHaveLength( 1 );
	const response = { status: 200, target: 'Original page', form: { title: 'Item' } };
	context.requests[ 0 ].deferred.resolve( response );
	await settle();
	expect( change( 'Retry' ) ).toBe( replace( 'Original', 'Retry' ) + ' + A & B + C' );
	$button.trigger( 'click' );
	await settle();
	context.requests[ 1 ].deferred.resolve( { ...response, revision: 42 } );
	await settle();
	expect( $( '#wpSummary' ).val() ).toBe( '' );
	expect( change( 'Next' ) ).toBe( replace( 'Retry', 'Next' ) );
} );

test( 'the save-and-continue suffix cannot truncate the manual comment', async () => {
	await start();
	const $button = await loadSave();
	jest.spyOn( window, 'validateAll' ).mockResolvedValue( true );
	$( '#wpSummary' ).attr( 'maxlength', 50 );
	// The HTML limit is read at bind. Here the manual override deliberately
	// uses all 50 characters; the submission must not append a suffix.
	const manual = 'x'.repeat( 50 );
	change( 'Attempted' );
	$( '#wpSummary' ).val( manual ).trigger( 'input' );
	$button.trigger( 'click' );
	await settle();
	expect( new URLSearchParams( context.requests[ 0 ].options.data.query ).get( 'wpSummary' ) ).toBe( manual );
	context.requests[ 0 ].deferred.resolve( { status: 200, target: 'Original page', form: { title: 'Item' }, revision: 42 } );
	await settle();
} );

test( 'a preloaded site message uses the correct parameters and literal dollar signs', async () => {
	await start( true, { wgPageFormsNetSummary: {
		rules: [ { id: 'name', kind: 'scalar', selector: '#unique', label: 'name', showValues: true, replace: true,
			messages: { replace: 'site-replace' } } ],
		messageTexts: { 'site-replace': 'De « $1 » à « $2 »' }
	} } );
	expect( change( 'New $1 & text' ) ).toBe( 'De « Original » à « New $1 & text » + A & B + C' );
} );

test( 'a focused section prefix is presentation, not an unsaved contribution', async () => {
	await start( false );
	$( '#wpSummary' ).val( '' );
	const $form = context.$form;
	$form.removeData( 'pfEditState' ).off( '.pfEditState' );
	context.values.wgPageFormsNetSummary = { ...config, fixedSection: true };
	mw.pageFormsEditState.bind( $form );
	expect( $( '#wpSummary' ).val() ).toBe( '/* Présentation */ ' );
	expect( mw.pageFormsEditState.isDirty( $form ) ).toBe( false );
	$( '#wpSummary' ).val( '/* Présentation */ Manual' );
	expect( change( 'Final' ) ).toBe( replace( 'Original', 'Final' ) + ' + Manual' );
	expect( change( 'Original' ) ).toBe( '/* Présentation */ Manual' );
} );
