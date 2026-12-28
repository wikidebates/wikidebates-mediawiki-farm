'use strict';

const { $, setup } = require( './helpers/form' );

let context;

beforeEach( async () => {
	context = await setup();
	require( '../../libs/PF_argumentTitles.js' );
	// Any attempted API lookup is a test failure, not a simulated redirect.
	mw.Api = jest.fn( () => { throw new Error( 'No title API lookup allowed' ); } );
} );

function row( template, field, index, page, label = '' ) {
	const prefix = template + '[' + index + ']';
	const $row = $( '<div class="multipleTemplateInstance"><select multiple class="pfTokens"></select><textarea></textarea></div>' );
	const $page = $row.find( 'select' ).attr( 'name', prefix + '[page][]' );
	$page.append( new Option( 'Widget label (not the page name)', page, true, true ) );
	$row.find( 'textarea' ).attr( 'name', prefix + '[' + field + ']' ).val( label );
	$row.appendTo( context.$form );
	return $row;
}

function marker( $row ) {
	const input = $row.find( 'input[name$="[_wdAutomaticTitle]"]' );
	return input.length ? JSON.parse( input.val() ) : null;
}

test.each( [
	[ 'Argument pour', 'titre-affiché' ], [ 'Argument contre', 'titre-affiché' ],
	[ 'Pro argument', 'displayed-title' ], [ 'Con argument', 'displayed-title' ],
	[ 'Justification', 'titre-affiché' ], [ 'Objection', 'titre-affiché' ],
	[ 'Justification', 'displayed-title' ], [ 'Objection', 'displayed-title' ]
] )( 'uses the literal page for an absent %s label (%s), without a lookup', ( template, field ) => {
	const $row = row( template, field, '1a', 'Old alias' );
	mw.pageFormsArgumentTitles.init();
	expect( $row.find( 'textarea' ).val() ).toBe( 'Old alias' );
	expect( $row.find( 'textarea' ).attr( 'data-pf-summary-derived' ) ).toBe( 'Old alias' );
	expect( marker( $row ) ).toEqual( { page: 'Old alias', label: 'Old alias' } );
	expect( mw.Api ).not.toHaveBeenCalled();
	expect( context.requests ).toHaveLength( 0 );
} );

test( 'retains a stored explicit label, including an explicit alias identical to page', () => {
	const $custom = row( 'Objection', 'titre-affiché', '1a', 'Old alias', 'Custom wording' );
	const $equal = row( 'Objection', 'titre-affiché', '2a', 'Old alias', 'Old alias' );
	mw.pageFormsArgumentTitles.init();
	for ( const $row of [ $custom, $equal ] ) {
		$row.find( 'select' ).append( new Option( 'New target', 'New target', true, true ) ).val( [ 'New target' ] ).trigger( 'change' );
		expect( marker( $row ) ).toBeNull();
	}
	expect( $custom.find( 'textarea' ).val() ).toBe( 'Custom wording' );
	expect( $equal.find( 'textarea' ).val() ).toBe( 'Old alias' );
	expect( mw.Api ).not.toHaveBeenCalled();
} );

test( 'synchronizes new rows, user changes and clearing, with a synchronous preparation', () => {
	mw.pageFormsArgumentTitles.init();
	const $row = row( 'Objection', 'displayed-title', '1a', 'Old alias' );
	mw.hook( 'pf.addTemplateInstance' ).fire( $row );
	const label = $row.find( 'textarea' );
	const page = $row.find( 'select' );
	expect( label.val() ).toBe( 'Old alias' );
	page.append( new Option( 'Next', 'Next', true, true ) ).val( [ 'Next' ] ).trigger( 'change' );
	expect( label.val() ).toBe( 'Next' );
	label.val( 'Explicit' ).trigger( 'input' );
	expect( marker( $row ) ).toBeNull();
	label.val( '' ).trigger( 'input' ).trigger( 'blur' );
	expect( label.val() ).toBe( 'Next' );
	expect( marker( $row ) ).toEqual( { page: 'Next', label: 'Next' } );
	const pending = [];
	mw.hook( 'pf.formPreparation' ).fire( context.$form, pending );
	expect( pending ).toHaveLength( 0 );
	expect( mw.Api ).not.toHaveBeenCalled();
} );

test( 'does not initialize starter controls or unrelated fields', () => {
	const $starter = row( 'Objection', 'titre-affiché', '1a', 'Old alias' ).addClass( 'multipleTemplateStarter' );
	const $unrelated = row( 'Reference', 'titre-affiché', '2a', 'Other page' );
	mw.pageFormsArgumentTitles.init();
	expect( $starter.find( 'textarea' ).val() ).toBe( '' );
	expect( $unrelated.find( 'textarea' ).val() ).toBe( '' );
	expect( marker( $starter ) ).toBeNull();
	expect( marker( $unrelated ) ).toBeNull();
} );
