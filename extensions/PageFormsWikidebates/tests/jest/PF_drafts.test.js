'use strict';

const { $, setup, settle } = require( './helpers/form' );
let context;
let controller;
const base = { enabled: true, wiki: 'frwikidebates', user: 42, form: 'Form:Argument', formRevision: 5, target: 'Argument', targetRevision: 10, publishedBaseline: true };
const identity = JSON.stringify( [ base.wiki, base.user ] );
const prefix = 'pageforms-draft-v1:' + encodeURIComponent( identity ) + ':';

beforeEach( async () => {
	localStorage.clear();
	document.cookie = 'pfDraftSaved=; Path=/; Max-Age=0';
	context = await setup( { wgPageFormsDraftContext: Object.assign( {}, base ) } );
	mw.Api = jest.fn( () => ( { get: jest.fn().mockResolvedValue( { query: { pages: [
		{ title: base.form, lastrevid: 5 }, { title: base.target, lastrevid: 10 }
	] } } ) } ) );
	jest.spyOn( window, 'confirm' ).mockReturnValue( true );
} );
afterEach( () => {
	jest.restoreAllMocks();
	delete $.fn.applyVisualEditor;
	delete $.fn.getVEInstances;
} );
function bind( enable = false ) {
	if ( enable ) { localStorage.setItem( prefix + 'enabled', 'true' ); }
	mw.pageFormsDrafts.bind( context.$form );
	controller = context.$form.data( 'pfDraftController' );
	return controller;
}
function record( options = {} ) {
	return Object.assign( { version: 1, identity, context: JSON.stringify( [ base.form, base.target ] ),
		time: Date.now(), baseRevision: 10, formRevision: 5, data: mw.pageFormsDrafts.capture( context.$form ) }, options );
}
function draftRecords() {
	return Object.keys( localStorage ).filter( ( key ) => key.startsWith( prefix ) && key !== prefix + 'enabled' );
}
function multiple() {
	return $( '<div class="multipleTemplateWrapper"><div class="multipleTemplateList" maximumInstances="3">' +
		'<div class="multipleTemplateInstance"><div class="multipleTemplateInstanceTable"><div class="instanceMain">' +
		'<textarea id="input_11" name="Quote[0a][Text]" origname="Quote[Text]">First</textarea>' +
		'</div><a class="removeButton"></a></div></div>' +
		'<div class="multipleTemplateStarter pf-hidden"><div class="multipleTemplateInstanceTable"><div class="instanceMain">' +
		'<textarea id="input_12" name="Quote[num][Text]" origname="Quote[Text]"></textarea>' +
		'</div><a class="removeButton"></a></div></div></div>' +
		'<button type="button" class="multipleTemplateAdder">Add</button></div>' ).appendTo( context.$form );
}

test( 'registered users get silent drafts by default', async () => {
	bind();
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
	$( '#body' ).val( 'Unsaved text' );
	await controller.save();
	expect( draftRecords() ).toHaveLength( 1 );
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
	expect( $( '.pf-drafts input' ).prop( 'checked' ) ).toBe( true );
} );

test( 'an account opt-out cannot be overridden by a browser opt-in', async () => {
	context.values.wgPageFormsDraftContext.accountEnabled = false;
	bind( true );
	$( '#body' ).val( 'Private' );
	await controller.save();
	expect( draftRecords() ).toHaveLength( 0 );
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
} );

test( 'honors an existing browser opt-out and allows re-enabling', async () => {
	localStorage.setItem( prefix + 'enabled', 'false' );
	bind();
	$( '#body' ).val( 'Private' );
	await controller.save();
	expect( draftRecords() ).toHaveLength( 0 );
	expect( $( '.pf-drafts input' ).prop( 'checked' ) ).toBe( false );
	$( '.pf-drafts input' ).prop( 'checked', true ).trigger( 'change' );
	await controller.save();
	expect( draftRecords() ).toHaveLength( 1 );
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
} );

test( 'ordinary edit tracking never inserts a footer message', async () => {
	bind();
	expect( $( '.pf-edit-state' ) ).toHaveLength( 0 );
	$( '#body' ).val( 'Changed' ).trigger( 'input' );
	await controller.save();
	mw.pageFormsEditState.saved( context.$form, mw.pageFormsEditState.ticket( context.$form ) );
	expect( $( '.pf-edit-state' ) ).toHaveLength( 0 );
	expect( context.$form.text() ).not.toContain( 'pf-edit-unchanged' );
} );

test( 'identical published contents are silent and distinct records remain recoverable', () => {
	const identical = record();
	const different = record();
	different.data.fields.find( ( field ) => field.name === 'Item[Body]' ).value = 'Real unsaved edit';
	localStorage.setItem( prefix + 'identical', JSON.stringify( identical ) );
	localStorage.setItem( prefix + 'different', JSON.stringify( different ) );
	bind();
	expect( localStorage.getItem( prefix + 'identical' ) ).toBeNull();
	expect( localStorage.getItem( prefix + 'different' ) ).not.toBeNull();
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( false );
	expect( $( '.pf-draft-recovery button:not([hidden])' ) ).toHaveLength( 2 );
	expect( $( '.pf-draft-export' ).prop( 'hidden' ) ).toBe( true );
} );

test( 'a matching prefilled form suppresses the prompt but cannot delete the saved record', () => {
	context.values.wgPageFormsDraftContext.publishedBaseline = false;
	const saved = record();
	localStorage.setItem( prefix + 'prefill', JSON.stringify( saved ) );
	bind();
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
	expect( localStorage.getItem( prefix + 'prefill' ) ).toBe( JSON.stringify( saved ) );
} );

test( 'a changed publication revision and identical content ignore only publication metadata', () => {
	const saved = record( { baseRevision: 9 } );
	saved.data.fields.find( ( field ) => field.name === 'wpSummary' ).value = 'Previous edit summary';
	localStorage.setItem( prefix + 'oldSummary', JSON.stringify( saved ) );
	bind();
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
	expect( localStorage.getItem( prefix + 'oldSummary' ) ).not.toBeNull();
} );

test( 'an unsaved summary in the same revision is still recoverable', () => {
	const saved = record();
	saved.data.fields.find( ( field ) => field.name === 'wpSummary' ).value = 'New summary';
	localStorage.setItem( prefix + 'summary', JSON.stringify( saved ) );
	bind();
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( false );
} );

test( 'discard does not remove a record changed by another tab since the offer', () => {
	const saved = record();
	const field = saved.data.fields.find( ( item ) => item.name === 'Item[Body]' );
	field.value = 'Older edit';
	localStorage.setItem( prefix + 'other', JSON.stringify( saved ) );
	bind();
	field.value = 'Newer edit in other tab';
	localStorage.setItem( prefix + 'other', JSON.stringify( saved ) );
	$( '.pf-draft-discard' ).trigger( 'click' );
	expect( localStorage.getItem( prefix + 'other' ) ).toBe( JSON.stringify( saved ) );
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
} );

test( 'export is available after incompatible recovery and the data is retained', async () => {
	const saved = record();
	saved.data.fields[ 0 ].name = 'Changed schema';
	localStorage.setItem( prefix + 'incompatible', JSON.stringify( saved ) );
	bind();
	expect( $( '.pf-draft-export' ).prop( 'hidden' ) ).toBe( true );
	await controller.recover( saved );
	expect( $( '.pf-draft-export' ).prop( 'hidden' ) ).toBe( false );
	expect( localStorage.getItem( prefix + 'incompatible' ) ).toBe( JSON.stringify( saved ) );
} );

test( 'publication while an older draft is offered still creates a receipt for this tab', () => {
	const saved = record();
	saved.data.fields.find( ( field ) => field.name === 'Item[Body]' ).value = 'Earlier recovery';
	localStorage.setItem( prefix + 'other', JSON.stringify( saved ) );
	bind();
	$( '#body' ).val( 'New publication' );
	const receipt = mw.pageFormsDrafts.prepareNavigation( context.$form, { name: 'wpSave' } );
	expect( receipt.val() ).toMatch( /^[0-9a-f]{32}$/ );
	expect( localStorage.getItem( prefix + 'other' ) ).toBe( JSON.stringify( saved ) );
	expect( JSON.parse( localStorage.getItem( controller.key ) ).receipt ).toBe( receipt.val() );
} );

test( 'recovering a prior draft keeps the current unsaved entries in a separate backup', async () => {
	const saved = record();
	saved.data.fields.find( ( field ) => field.name === 'Item[Body]' ).value = 'Prior recovery';
	localStorage.setItem( prefix + 'old', JSON.stringify( saved ) );
	bind();
	$( '#body' ).val( 'New unsaved entries' );
	await controller.recover( saved );
	expect( $( '#body' ).val() ).toBe( 'Prior recovery' );
	await controller.save();
	const backups = draftRecords().filter( key => key.includes( '-before-restore-' ) );
	expect( backups ).toHaveLength( 1 );
	expect( localStorage.getItem( backups[ 0 ] ) ).toContain( 'New unsaved entries' );
	expect( localStorage.getItem( prefix + 'old' ) ).toBeNull();
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
} );

test( 'anonymous users are not opted in by default', async () => {
	context.values.wgPageFormsDraftContext.user = 0;
	bind();
	$( '#body' ).val( 'Anonymous text' );
	await controller.save();
	expect( Object.keys( localStorage ) ).toHaveLength( 0 );
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
} );

test( 'stores structured text but excludes hidden fields, secrets, files and starter values', async () => {
	context.$form.append( '<input name="password" type="password" value="secret"><input name="secretField" value="private"><input type="file" name="upload"><input type="hidden" name="returnto" value="sensitive"><div class="multipleTemplateStarter"><input name="Starter[Text]" value="template"></div>' );
	bind( true );
	$( '#body' ).val( 'A <script> string' );
	await controller.save();
	const text = localStorage.getItem( controller.key );
	expect( text ).toContain( 'A <script> string' );
	for ( const forbidden of [ 'test-token', 'wpEditToken', 'secretField', 'password', 'returnto', 'Starter[Text]', 'upload' ] ) {
		expect( text ).not.toContain( forbidden );
	}
	expect( context.requests ).toHaveLength( 0 );
} );

test( 'an unchanged form does not create a recovery copy', async () => {
	bind( true );
	await controller.save();
	expect( draftRecords() ).toHaveLength( 0 );
} );

test( 'retains the previous complete draft on a storage quota exception', async () => {
	bind( true );
	$( '#body' ).val( 'First local version' );
	await controller.save();
	const previous = localStorage.getItem( controller.key );
	jest.spyOn( Storage.prototype, 'setItem' ).mockImplementation( () => { throw new Error( 'Quota' ); } );
	$( '#body' ).val( 'Later version' );
	await controller.save();
	expect( localStorage.getItem( controller.key ) ).toBe( previous );
	expect( $( '.pf-drafts [role="status"]' ).text() ).toBe( 'pf-draft-storage-error' );
} );

test( 'unavailable browser storage does not break form editing', () => {
	jest.spyOn( Storage.prototype, 'getItem' ).mockImplementation( () => { throw new Error( 'Denied' ); } );
	expect( () => bind() ).not.toThrow();
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( false );
	$( '#body' ).val( 'Still editable' );
	expect( mw.pageFormsEditState.isDirty( context.$form ) ).toBe( true );
} );

test( 'does not offer records from another wiki, user, page or form', () => {
	localStorage.setItem( prefix + 'otherPage', JSON.stringify( record( { context: JSON.stringify( [ base.form, 'Other page' ] ) } ) ) );
	localStorage.setItem( prefix + 'otherUser', JSON.stringify( record( { identity: JSON.stringify( [ base.wiki, 99 ] ) } ) ) );
	localStorage.setItem( 'pageforms-draft-v1:other:record', JSON.stringify( record() ) );
	bind();
	expect( $( '.pf-draft-recovery button' ) ).toHaveLength( 0 );
} );

test( 'expires old drafts and safely ignores malformed records', () => {
	localStorage.setItem( prefix + 'old', JSON.stringify( record( { time: Date.now() - 8 * 86400000 } ) ) );
	localStorage.setItem( prefix + 'malformed', '{' );
	bind();
	expect( localStorage.getItem( prefix + 'old' ) ).toBeNull();
	expect( localStorage.getItem( prefix + 'malformed' ) ).toBeNull();
	expect( $( '.pf-draft-recovery button' ) ).toHaveLength( 0 );
} );

test( 'finding a recovery copy preserves it while autosaving current entries separately', async () => {
	const saved = record();
	saved.data.fields.find( ( field ) => field.name === 'Item[Body]' ).value = 'Recovered';
	localStorage.setItem( prefix + 'olderTab', JSON.stringify( saved ) );
	bind( true );
	expect( context.$form.children().first().hasClass( 'pf-drafts' ) ).toBe( true );
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( false );
	$( '#body' ).val( 'Current unsaved' );
	await controller.save();
	expect( $( '#body' ).val() ).toBe( 'Current unsaved' );
	expect( draftRecords().sort() ).toEqual( [ prefix + 'olderTab', controller.key ].sort() );
	expect( JSON.parse( localStorage.getItem( controller.key ) ).data.fields.find( ( field ) => field.name === 'Item[Body]' ).value ).toBe( 'Current unsaved' );
	expect( localStorage.getItem( prefix + 'olderTab' ) ).toBe( JSON.stringify( saved ) );
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( false );
} );

test( 'restoration checks revisions, asks consent and only restores permitted values', async () => {
	const saved = record();
	saved.data.fields.find( ( field ) => field.name === 'Item[Body]' ).value = '<script>restored text</script>';
	localStorage.setItem( prefix + 'olderTab', JSON.stringify( saved ) );
	bind( true );
	await controller.recover( saved );
	expect( window.confirm ).toHaveBeenCalledWith( 'pf-draft-confirm' );
	expect( $( '#body' ).val() ).toBe( '<script>restored text</script>' );
	expect( $( '[name="wpEditToken"]' ).val() ).toBe( 'test-token' );
	expect( context.$form.find( 'script' ) ).toHaveLength( 0 );
	expect( context.$form.data( 'pfSubmissionPending' ) ).toBeUndefined();
	expect( mw.pageFormsEditState.isDirty( context.$form ) ).toBe( true );
} );

test( 'cancelling restoration preserves both current entries and the recovery copy', async () => {
	const saved = record();
	saved.data.fields.find( ( field ) => field.name === 'Item[Body]' ).value = 'Earlier edits';
	localStorage.setItem( prefix + 'olderTab', JSON.stringify( saved ) );
	bind();
	$( '#body' ).val( 'Do not replace' );
	window.confirm.mockReturnValue( false );
	await controller.recover( saved );
	expect( $( '#body' ).val() ).toBe( 'Do not replace' );
	expect( localStorage.getItem( prefix + 'olderTab' ) ).not.toBeNull();
} );

test( 'requires a reload when the wiki changed after the current form was opened', async () => {
	const saved = record();
	bind();
	mw.Api = jest.fn( () => ( { get: () => Promise.resolve( { query: { pages: [ { title: base.form, lastrevid: 5 }, { title: base.target, lastrevid: 11 } ] } } ) } ) );
	await controller.recover( saved );
	expect( window.confirm ).not.toHaveBeenCalled();
	expect( $( '.pf-drafts [role="status"]' ).text() ).toBe( 'pf-draft-reload' );
} );

test( 'an old draft needs a distinct explicit conflict confirmation', async () => {
	const saved = record( { baseRevision: 8 } );
	bind();
	await controller.recover( saved );
	expect( window.confirm ).toHaveBeenCalledWith( 'pf-draft-confirm-old' );
} );

test( 'revision network failure cannot mutate any current field', async () => {
	bind();
	mw.Api = jest.fn( () => ( { get: () => Promise.reject( new Error( 'Offline' ) ) } ) );
	const before = context.$form.serialize();
	await controller.recover( record() );
	expect( context.$form.serialize() ).toBe( before );
	expect( $( '.pf-drafts [role="status"]' ).text() ).toBe( 'pf-draft-restore-error' );
} );

test( 'schema preflight prevents partial restoration when a later field is incompatible', () => {
	const data = mw.pageFormsDrafts.capture( context.$form );
	data.fields[ 0 ].value = 'Should not be written';
	data.fields[ 1 ].name = 'No longer the same field';
	expect( () => mw.pageFormsDrafts.restore( context.$form, data ) ).toThrow();
	expect( $( '#unique' ).val() ).toBe( 'Original' );
} );

test( 'unsupported enum choices are rejected rather than silently cleared', () => {
	$( '<select name="Item[Kind]"><option value="one">One</option></select>' ).appendTo( context.$form );
	const data = mw.pageFormsDrafts.capture( context.$form );
	data.fields[ data.fields.length - 1 ].value = 'gone';
	expect( () => mw.pageFormsDrafts.validate( context.$form, data ) ).toThrow();
} );

test( 'recreates a removed instance using the server starter and keeps order/text', () => {
	const $group = multiple();
	const data = mw.pageFormsDrafts.capture( context.$form );
	data.groups[ 0 ].instances.push( JSON.parse( JSON.stringify( data.groups[ 0 ].instances[ 0 ] ) ) );
	data.groups[ 0 ].instances[ 1 ].fields[ 0 ].value = 'Second restored block';
	mw.pageFormsDrafts.restore( context.$form, data );
	const $items = $group.find( '.multipleTemplateInstance' );
	expect( $items ).toHaveLength( 2 );
	expect( $items.eq( 0 ).find( 'textarea' ).val() ).toBe( 'First' );
	expect( $items.eq( 1 ).find( 'textarea' ).val() ).toBe( 'Second restored block' );
	expect( $items.eq( 1 ).find( 'textarea' ).attr( 'name' ) ).toMatch( /^Quote\[\d+b\]\[Text\]$/ );
} );

test( 'draft instance counts obey current server limits before changing anything', () => {
	multiple();
	const data = mw.pageFormsDrafts.capture( context.$form );
	data.groups[ 0 ].instances = Array( 4 ).fill( data.groups[ 0 ].instances[ 0 ] );
	expect( () => mw.pageFormsDrafts.restore( context.$form, data ) ).toThrow();
	expect( context.$form.find( '.multipleTemplateInstance' ) ).toHaveLength( 1 );
} );

test( 'waits for VisualEditor conversion before storing wikitext, never editor HTML', async () => {
	bind( true );
	let finish;
	mw.pageFormsActivateVEFields = jest.fn( () => new Promise( ( resolve ) => { finish = resolve; } ) );
	$( '#body' ).val( 'Before conversion' );
	const saving = controller.save();
	await settle();
	expect( localStorage.getItem( controller.key ) ).toBeNull();
	$( '#body' ).val( "'''Wikitext'''" );
	finish();
	await saving;
	expect( localStorage.getItem( controller.key ) ).toContain( "'''Wikitext'''" );
} );

test( 'a rejected VisualEditor conversion keeps the last local copy', async () => {
	bind( true );
	$( '#body' ).val( 'Prior copy' );
	await controller.save();
	const previous = localStorage.getItem( controller.key );
	mw.pageFormsActivateVEFields = jest.fn().mockRejectedValue( new Error( 'Conversion failed' ) );
	$( '#body' ).val( 'New contents' );
	await controller.save();
	expect( localStorage.getItem( controller.key ) ).toBe( previous );
} );

test( 'unchanged editor fields do not trigger draft conversions or duplicate writes', async () => {
	bind();
	const $body = $( '#body' ).addClass( 'visualeditor' );
	const target = { $node: $body, contentRevision: 0, getSurface: () => ( { getHtml: () => '<p>Original</p>' } ), updateContent: jest.fn().mockResolvedValue() };
	$body.data( 'veForAllTarget', target );
	$( '#unique' ).val( 'New value' );
	await controller.save();
	expect( target.updateContent ).not.toHaveBeenCalled();
	const first = localStorage.getItem( controller.key );
	const spy = jest.spyOn( Storage.prototype, 'setItem' );
	await controller.save();
	expect( spy ).not.toHaveBeenCalled();
	expect( localStorage.getItem( controller.key ) ).toBe( first );
} );

test( 'a tracked dirty editor is converted before draft capture', async () => {
	bind();
	const $body = $( '#body' ).addClass( 'visualeditor ve-for-all-waiting-for-update' );
	const target = { $node: $body, contentRevision: 1, getSurface: () => ( { getHtml: () => '<p>Changed</p>' } ),
		updateContent: jest.fn( () => { $body.val( 'Changed wiki text' ).removeClass( 've-for-all-waiting-for-update' ); return Promise.resolve(); } ) };
	$body.data( 'veForAllTarget', target );
	$( '#unique' ).val( 'New value' );
	await controller.save();
	expect( target.updateContent ).toHaveBeenCalledTimes( 1 );
	expect( localStorage.getItem( controller.key ) ).toContain( 'Changed wiki text' );
} );

test( 'a dirty editor at pagehide never overwrites a complete local draft with stale source', async () => {
	bind();
	$( '#body' ).val( 'Last complete copy' );
	await controller.save();
	const before = localStorage.getItem( controller.key );
	$( '#body' ).addClass( 'visualeditor ve-for-all-waiting-for-update' ).val( 'Stale source' );
	window.dispatchEvent( new Event( 'pagehide' ) );
	expect( localStorage.getItem( controller.key ) ).toBe( before );
} );

test( 'undoing all edits clears the tab draft silently', async () => {
	bind();
	const original = $( '#body' ).val();
	$( '#body' ).val( 'Changed' );
	await controller.save();
	expect( localStorage.getItem( controller.key ) ).not.toBeNull();
	$( '#body' ).val( original );
	await controller.save();
	expect( localStorage.getItem( controller.key ) ).toBeNull();
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( true );
} );

test( 'normal save stores a receipt for the submitted snapshot and never for preview', () => {
	bind();
	$( '#body' ).val( 'Ready for publication' );
	expect( mw.pageFormsDrafts.prepareNavigation( context.$form, { name: 'wpPreview' } ) ).toHaveLength( 0 );
	const $receipt = mw.pageFormsDrafts.prepareNavigation( context.$form, { name: 'wpSave' } );
	expect( $receipt.val() ).toMatch( /^[0-9a-f]{32}$/ );
	const submitted = JSON.parse( localStorage.getItem( controller.key ) );
	expect( submitted.receipt ).toBe( $receipt.val() );
	window.dispatchEvent( new Event( 'pagehide' ) );
	expect( JSON.parse( localStorage.getItem( controller.key ) ).receipt ).toBe( submitted.receipt );
	$( '#body' ).val( 'New edit after submission' );
	window.dispatchEvent( new Event( 'pagehide' ) );
	expect( JSON.parse( localStorage.getItem( controller.key ) ).receipt ).toBeUndefined();
	$receipt.remove();
} );

test( 'only the matching acknowledged native draft is discarded on the next form load', () => {
	const receipt = 'a'.repeat( 32 );
	localStorage.setItem( prefix + 'published', JSON.stringify( record( { receipt } ) ) );
	const other = record( { receipt: 'b'.repeat( 32 ) } );
	other.data.fields.find( ( field ) => field.name === 'Item[Body]' ).value = 'Other tab edits';
	localStorage.setItem( prefix + 'otherTab', JSON.stringify( other ) );
	document.cookie = 'pfDraftSaved=' + receipt + '; Path=/';
	bind();
	expect( localStorage.getItem( prefix + 'published' ) ).toBeNull();
	expect( localStorage.getItem( prefix + 'otherTab' ) ).not.toBeNull();
	expect( document.cookie ).not.toContain( receipt );
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( false );
} );

test( 'normal submission without confirmation does not destroy the recovery copy', () => {
	const receipt = 'c'.repeat( 32 );
	const unsaved = record( { receipt } );
	unsaved.data.fields.find( ( field ) => field.name === 'Item[Body]' ).value = 'Unconfirmed edit';
	localStorage.setItem( prefix + 'unconfirmed', JSON.stringify( unsaved ) );
	bind();
	expect( localStorage.getItem( prefix + 'unconfirmed' ) ).not.toBeNull();
	expect( $( '.pf-drafts' ).prop( 'hidden' ) ).toBe( false );
} );

test( 'acknowledged saves remove only this tab draft, never another tab copy', async () => {
	bind( true );
	$( '#body' ).val( 'Saved' );
	await controller.save();
	localStorage.setItem( prefix + 'otherTab', JSON.stringify( record() ) );
	mw.pageFormsEditState.saved( context.$form, mw.pageFormsEditState.ticket( context.$form ) );
	expect( localStorage.getItem( controller.key ) ).toBeNull();
	expect( localStorage.getItem( prefix + 'otherTab' ) ).not.toBeNull();
} );

test( 'disabling local drafts removes this tab copy and stops future writes', async () => {
	bind( true );
	$( '#body' ).val( 'Private draft' );
	await controller.save();
	$( '.pf-drafts input' ).prop( 'checked', false ).trigger( 'change' );
	await controller.save();
	expect( localStorage.getItem( controller.key ) ).toBeNull();
} );

test( 'disabling the preference in another tab stops this tab too', async () => {
	bind( true );
	window.dispatchEvent( new StorageEvent( 'storage', { key: prefix + 'enabled', newValue: 'false' } ) );
	$( '#body' ).val( 'Do not store' );
	await controller.save();
	expect( localStorage.getItem( controller.key ) ).toBeNull();
	expect( $( '.pf-drafts input' ).prop( 'checked' ) ).toBe( false );
} );

test( 'the feature can be disabled by site configuration', () => {
	context.values.wgPageFormsDraftContext.enabled = false;
	bind();
	expect( controller ).toBeUndefined();
	expect( $( '.pf-drafts' ) ).toHaveLength( 0 );
} );


function nested() {
	const $outer = multiple();
	const $instance = $outer.find( '.multipleTemplateList > .multipleTemplateInstance' ).first();
	const $inner = $( '<div class="multipleTemplateWrapper"><div class="multipleTemplateList" maximumInstances="3">' +
		'<div class="multipleTemplateInstance"><div class="instanceMain">' +
		'<textarea name="Citation[0a][Detail]" origname="Citation[Detail]">Nested original</textarea>' +
		'</div><a class="removeButton"></a></div>' +
		'<div class="multipleTemplateStarter pf-hidden"><div class="instanceMain">' +
		'<textarea name="Citation[num][Detail]" origname="Citation[Detail]"></textarea>' +
		'</div><a class="removeButton"></a></div></div>' +
		'<button class="multipleTemplateAdder" type="button">Add</button></div>' );
	$instance.children( '.multipleTemplateInstanceTable' ).find( '.instanceMain' ).first().append( $inner );
	return $inner;
}

test( 'nested repeating instances can be restored without saved HTML', () => {
	const $inner = nested();
	const saved = mw.pageFormsDrafts.capture( context.$form );
	const nestedInstances = saved.groups[ 0 ].instances[ 0 ].groups[ 0 ].instances;
	expect( nestedInstances ).toHaveLength( 1 );
	nestedInstances[ 0 ].fields[ 0 ].value = 'Restored nested value';
	nestedInstances.push( JSON.parse( JSON.stringify( nestedInstances[ 0 ] ) ) );
	nestedInstances[ 1 ].fields[ 0 ].value = 'Restored second nested value';
	mw.pageFormsDrafts.restore( context.$form, saved );
	const $items = $inner.children( '.multipleTemplateList' ).children( '.multipleTemplateInstance' );
	expect( $items ).toHaveLength( 2 );
	expect( $items.eq( 0 ).find( 'textarea' ).val() ).toBe( 'Restored nested value' );
	expect( $items.eq( 1 ).find( 'textarea' ).val() ).toBe( 'Restored second nested value' );
	expect( $items.eq( 1 ).find( 'textarea' ).attr( 'name' ) ).toMatch( /^Citation\[\d+[ab]\]\[Detail\]$/ );
} );

test( 'invalid nested schema rejects the entire restore without partial changes', () => {
	nested();
	const saved = mw.pageFormsDrafts.capture( context.$form );
	saved.fields[ 0 ].value = 'Do not write this';
	saved.groups[ 0 ].instances[ 0 ].groups[ 0 ].instances[ 0 ].fields[ 0 ].name = 'Different';
	const before = context.$form.serialize();
	expect( () => mw.pageFormsDrafts.restore( context.$form, saved ) ).toThrow();
	expect( context.$form.serialize() ).toBe( before );
} );

test( 'rating draft restoration preserves both input and visual widget state', () => {
	const $widget = $( '<div class="pfRatingWrapper"><div class="pfRating" data-curvalue="2" ' +
		'data-numstars="5" data-starwidth="24px"></div>' +
		'<input type="hidden" name="Item[Rating]" value="2"></div>' ).appendTo( context.$form );
	const saved = mw.pageFormsDrafts.capture( context.$form );
	const rating = saved.fields.find( ( field ) => field.name === 'Item[Rating]' );
	expect( rating.value ).toBe( '2' );
	rating.value = '4';
	mw.pageFormsDrafts.restore( context.$form, saved );
	expect( $widget.find( 'input' ).val() ).toBe( '4' );
	expect( $widget.find( '.pfRating' ).attr( 'data-curvalue' ) ).toBe( '4' );
} );

test( 'invalid rating values fail closed before changing any field', () => {
	$( '<div class="pfRatingWrapper"><div class="pfRating" data-curvalue="2" ' +
		'data-numstars="5"></div><input type="hidden" name="Item[Rating]" value="2"></div>' )
		.appendTo( context.$form );
	const saved = mw.pageFormsDrafts.capture( context.$form );
	saved.fields[ 0 ].value = 'Must remain unchanged';
	saved.fields.find( ( field ) => field.name === 'Item[Rating]' ).value = '4.3';
	expect( () => mw.pageFormsDrafts.restore( context.$form, saved ) ).toThrow();
	expect( $( '#unique' ).val() ).toBe( 'Original' );
} );


function treeWidget( labels = [ 'Alpha', 'Beta' ], multiple = false ) {
	const $wrapper = $( '<div class="pfTreeInputWrapper"></div>' ).appendTo( context.$form );
	const $tree = $( '<div class="pfTreeInput"></div>' ).attr( {
		data: JSON.stringify( labels.map( ( text ) => ( { text } ) ) ),
		params: JSON.stringify( { delimiter: ',', multiple, cur_value: 'Alpha' } )
	} ).appendTo( $wrapper );
	const $hidden = $( '<input type="hidden" name="Item[Tree]" class="PFTree_data" value="Alpha">' ).appendTo( $wrapper );
	return { $tree, $hidden };
}

test( 'restores an unambiguous tree selection and refreshes its lazy source parameters', () => {
	const { $tree, $hidden } = treeWidget();
	const draft = mw.pageFormsDrafts.capture( context.$form );
	const item = draft.fields.find( ( field ) => field.name === 'Item[Tree]' );
	expect( item.value ).toBe( 'Alpha' );
	item.value = 'Beta';
	mw.pageFormsDrafts.restore( context.$form, draft );
	expect( $hidden.val() ).toBe( 'Beta' );
	expect( JSON.parse( $tree.attr( 'params' ) ).cur_value ).toBe( 'Beta' );
	expect( $tree.data( 'jstree' ) ).toBeUndefined();
} );

test( 'restoring a tree updates the already initialized visual selection', () => {
	const { $tree, $hidden } = treeWidget();
	const widget = {
		get_json: jest.fn( () => [ { id: 'a', text: 'Alpha' }, { id: 'b', text: 'Beta' } ] ),
		deselect_all: jest.fn(),
		select_node: jest.fn()
	};
	$tree.data( 'jstree', widget );
	const draft = mw.pageFormsDrafts.capture( context.$form );
	draft.fields.find( ( field ) => field.name === 'Item[Tree]' ).value = 'Beta';
	mw.pageFormsDrafts.restore( context.$form, draft );
	expect( $hidden.val() ).toBe( 'Beta' );
	expect( widget.deselect_all ).toHaveBeenCalledWith( true );
	expect( widget.select_node ).toHaveBeenCalledWith( 'b', true, true );
} );

test( 'unknown or ambiguous tree choices fail before modifying any fields', () => {
	const { $hidden } = treeWidget( [ 'Alpha', 'Beta', 'Beta' ] );
	const draft = mw.pageFormsDrafts.capture( context.$form );
	draft.fields[ 0 ].value = 'Must remain unchanged';
	draft.fields.find( ( field ) => field.name === 'Item[Tree]' ).value = 'Beta';
	expect( () => mw.pageFormsDrafts.restore( context.$form, draft ) ).toThrow();
	expect( $( '#unique' ).val() ).toBe( 'Original' );
	expect( $hidden.val() ).toBe( 'Alpha' );
	draft.fields.find( ( field ) => field.name === 'Item[Tree]' ).value = 'Missing';
	expect( () => mw.pageFormsDrafts.restore( context.$form, draft ) ).toThrow();
} );

function repeatedSelects() {
	const $group = multiple();
	for ( const [ kind, id ] of [ [ 'Instance', '0a' ], [ 'Starter', 'num' ] ] ) {
		$( '<select multiple>' ).attr( {
			id: 'input_' + ( kind === 'Instance' ? 13 : 14 ),
			name: 'Quote[' + id + '][Page][]',
			origname: 'Quote[Page]'
		} ).append( '<option value="A">Alpha</option><option value="B">Beta</option>' )
			.val( kind === 'Instance' ? [ 'A' ] : [] )
			.appendTo( $group.find( '.multipleTemplate' + kind + ' .instanceMain' ) );
	}
	return $group;
}

test( 'captures a stable list name for both server-rendered and newly added instances', () => {
	const $group = repeatedSelects();
	const $added = $group.find( '.multipleTemplateAdder' ).addInstance( false );
	expect( $added.length ).toBe( 1 );
	$added.find( 'select' ).val( [ 'B' ] );
	const items = mw.pageFormsDrafts.capture( context.$form ).groups[ 0 ].instances;
	expect( items ).toHaveLength( 2 );
	expect( items.map( ( item ) => item.fields[ 1 ].name ) ).toEqual( [ 'Quote[Page][]', 'Quote[Page][]' ] );
	expect( items.map( ( item ) => item.fields[ 1 ].value ) ).toEqual( [ [ 'A' ], [ 'B' ] ] );
} );

test( 'restores legacy mixed list names to existing instances and the current starter', () => {
	const $group = repeatedSelects();
	const draft = mw.pageFormsDrafts.capture( context.$form );
	const items = draft.groups[ 0 ].instances;
	items[ 0 ].fields[ 1 ].name = 'Quote[Page]';
	const second = JSON.parse( JSON.stringify( items[ 0 ] ) );
	second.fields[ 0 ].value = 'Second';
	second.fields[ 1 ].name = 'Quote[Page][]';
	second.fields[ 1 ].value = [ 'B' ];
	second.fields[ 1 ].options = [ { value: 'B', label: 'Beta' } ];
	items.unshift( second );
	mw.pageFormsDrafts.restore( context.$form, draft );
	const $items = $group.find( '.multipleTemplateInstance' );
	expect( $items ).toHaveLength( 2 );
	expect( $items.map( function () { return [ $( this ).find( 'select' ).val() ]; } ).get() ).toEqual( [ [ 'B' ], [ 'A' ] ] );
	expect( $items.eq( 0 ).find( 'textarea' ).val() ).toBe( 'Second' );
	expect( mw.pageFormsDrafts.capture( context.$form ).groups[ 0 ].instances.map( ( item ) => item.fields[ 1 ].name ) )
		.toEqual( [ 'Quote[Page][]', 'Quote[Page][]' ] );
} );

test.each( [ 'Quote[Other]', 'Other[Page]', 'Quote[Page][][]' ] )( 'rejects a different list identity %s without changing current values', ( name ) => {
	const $group = repeatedSelects();
	const draft = mw.pageFormsDrafts.capture( context.$form );
	draft.groups[ 0 ].instances[ 0 ].fields[ 0 ].value = 'Do not write';
	draft.groups[ 0 ].instances[ 0 ].fields[ 1 ].name = name;
	expect( () => mw.pageFormsDrafts.restore( context.$form, draft ) ).toThrow( 'Form field schema changed' );
	expect( $group.find( '.multipleTemplateInstance textarea' ).val() ).toBe( 'First' );
	expect( $group.find( '.multipleTemplateInstance select' ).val() ).toEqual( [ 'A' ] );
} );

test( 'does not accept an extra list suffix on a single select', () => {
	const $select = $( '<select name="Item[Kind]"><option value="one">One</option><option value="two">Two</option></select>' )
		.appendTo( context.$form );
	const draft = mw.pageFormsDrafts.capture( context.$form );
	draft.fields.find( ( item ) => item.name === 'Item[Kind]' ).name = 'Item[Kind][]';
	expect( () => mw.pageFormsDrafts.restore( context.$form, draft ) ).toThrow( 'Form field schema changed' );
	expect( $select.val() ).toBe( 'one' );
} );

test( 'stores summary ownership with local recovery data and recomputes on recovery', async () => {
	mw.pageFormsSummary.bind( context.$form, {
		rules: [ { id: 'name', kind: 'scalar', selector: '#unique', label: 'name', replace: true, showValues: true } ]
	} );
	bind();
	$( '#unique' ).val( 'Draft title' );
	mw.pageFormsSummary.refresh( context.$form, true );
	await controller.save();
	const saved = JSON.parse( localStorage.getItem( controller.key ) );
	expect( saved.summary ).toEqual( {
		version: 1, automatic: 'pf-summary-net-replace-value:Original:Draft title:name',
		manual: 'A & B + C', override: false, separator: ' + '
	} );
	expect( saved.data.fields.find( ( item ) => item.name === 'wpSummary' ).value ).toBe(
		saved.summary.automatic + ' + ' + saved.summary.manual
	);
	$( '#unique' ).val( 'Other title' );
	mw.pageFormsSummary.refresh( context.$form, true );
	await controller.recover( saved );
	expect( $( '#unique' ).val() ).toBe( 'Draft title' );
	expect( $( '#wpSummary' ).val() ).toBe( saved.summary.automatic + ' + A & B + C' );
	$( '#unique' ).val( 'Original' );
	mw.pageFormsSummary.refresh( context.$form, true );
	expect( $( '#wpSummary' ).val() ).toBe( 'A & B + C' );
} );

test( 'legacy category labels are not restored into canonical fields; changed v2 drafts prepare only their own marker', async () => {
	const pending = 'wd-category-pending-v2:' + 'a'.repeat( 64 );
	function addField( name ) {
		const $field = $( '<select multiple class="pfTokens" autocompletedatatype="category" data-wd-category-title="v2">' +
			'<option value="A" selected>Label A</option></select>' )
			.attr( 'name', 'Item[' + name + '][]' ).appendTo( context.$form );
		const $marker = $( '<input type="hidden">' ).attr( 'name', 'Item[map_field][' + name + ']' )
			.val( pending ).appendTo( context.$form );
		return { $field, $marker };
	}
	const changed = addField( 'Category' );
	const untouched = addField( 'OtherCategory' );
	const saved = mw.pageFormsDrafts.capture( context.$form );
	const item = saved.fields.find( field => field.name === 'Item[Category][]' );
	expect( item.categoryValueProtocol ).toBe( 'v2' );
	const legacy = JSON.parse( JSON.stringify( saved ) );
	delete legacy.fields.find( field => field.name === 'Item[Category][]' ).categoryValueProtocol;
	expect( () => mw.pageFormsDrafts.restore( context.$form, legacy ) ).toThrow( 'Category draft value protocol changed' );
	expect( changed.$field.val() ).toEqual( [ 'A' ] );
	item.value = [ 'B' ];
	item.options = [ { value: 'B', label: 'Label B' } ];
	mw.pageFormsDrafts.restore( context.$form, saved );
	expect( changed.$field.val() ).toEqual( [ 'B' ] );
	expect( changed.$marker.val() ).toBe( pending );
	mw.pageFormsLazyWidgets.run = jest.fn( async element => {
		expect( element ).toBe( changed.$field[ 0 ] );
		changed.$marker.val( 'wd-category-title-v2' );
	} );
	await mw.pageFormsDrafts.prepareCategoryFields( context.$form );
	expect( mw.pageFormsLazyWidgets.run ).toHaveBeenCalledTimes( 1 );
	expect( changed.$marker.val() ).toBe( 'wd-category-title-v2' );
	expect( untouched.$marker.val() ).toBe( pending );
} );
