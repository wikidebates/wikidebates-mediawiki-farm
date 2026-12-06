'use strict';

const { $, setup, settle, submit, loadSave } = require( './helpers/form.js' );

let env;
beforeEach( async () => {
	env = await setup();
} );
afterEach( () => { jest.restoreAllMocks(); } );

function restoredField() {
	const $select = $( '<select multiple name="Item[page][]" data-wd-category-title="v2">' +
		'<option selected value="Canonical (A)">Visible label</option></select>' ).appendTo( env.$form );
	const $marker = $( '<input type="hidden" name="Item[map_field][page]" value="pending">' ).appendTo( env.$form );
	$select.data( 'wdCategoryDraftRestored', true );
	let finishCategory;
	let finishTitle;
	const title = $( '<input name="Item[displayed-title]" value="">' ).appendTo( env.$form );
	const category = new Promise( ( resolve ) => { finishCategory = resolve; } );
	const titleReady = new Promise( ( resolve ) => { finishTitle = resolve; } );
	mw.pageFormsLazyWidgets.run = jest.fn( async () => {
		await category;
		$marker.val( 'wd-category-title-v2' );
	} );
	const prepareTitle = jest.fn( ( $form, pending ) => {
		expect( $form[0] ).toBe( env.$form[0] );
		expect( $marker.val() ).toBe( 'wd-category-title-v2' );
		pending.push( titleReady.then( ( ready ) => {
			if ( !ready ) { return false; }
			title.val( $select.val()[0] );
			$( '<input type="hidden" name="Item[_wdAutomaticTitle]">' )
				.val( JSON.stringify( { page: $select.val()[0], label: title.val() } ) ).appendTo( $form );
			return true;
		} ) );
	} );
	mw.hook( 'pf.formPreparation' ).add( prepareTitle );
	return { finishCategory, finishTitle, prepareTitle };
}

test.each( [ '#save', '#wpPreview', '#diff', 'ajax' ] )( 'both asynchronous preparations precede %s serialization', async ( action ) => {
	const field = restoredField();
	if ( action === 'ajax' ) {
		const button = await loadSave();
		button.trigger( 'click' );
	} else {
		submit( action );
	}
	await settle();
	expect( mw.pageFormsLazyWidgets.run ).toHaveBeenCalledTimes( 1 );
	expect( field.prepareTitle ).not.toHaveBeenCalled();
	expect( env.submitted ).toHaveLength( 0 );
	expect( env.requests ).toHaveLength( 0 );
	field.finishCategory();
	await settle();
	expect( field.prepareTitle ).toHaveBeenCalledTimes( 1 );
	expect( env.submitted ).toHaveLength( 0 );
	expect( env.requests ).toHaveLength( 0 );
	field.finishTitle( true );
	await settle();
	const data = action === 'ajax' ? env.requests[0].options.data.query : env.submitted[0].data;
	const query = new URLSearchParams( data );
	expect( query.getAll( 'Item[page][]' ) ).toEqual( [ 'Canonical (A)' ] );
	expect( query.get( 'Item[map_field][page]' ) ).toBe( 'wd-category-title-v2' );
	expect( JSON.parse( query.get( 'Item[_wdAutomaticTitle]' ) ) ).toEqual( {
		page: 'Canonical (A)', label: 'Canonical (A)'
	} );
	if ( action === 'ajax' ) {
		env.requests[0].deferred.resolve( { status: 200, target: 'Original page', form: { title: 'Item' } } );
		await settle();
	}
} );

test( 'a refused automatic title preparation cannot submit a restored category', async () => {
	const field = restoredField();
	submit();
	await settle();
	field.finishCategory();
	await settle();
	field.finishTitle( false );
	await settle();
	expect( env.requests ).toHaveLength( 0 );
	expect( env.submitted ).toHaveLength( 0 );
	expect( env.$form.data( 'pfSubmissionPending' ) ).toBeUndefined();
} );
