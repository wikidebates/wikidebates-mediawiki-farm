'use strict';

const en = require( '../../i18n/en.json' );
const fr = require( '../../i18n/fr.json' );
let format;

function translator( catalogue ) {
	return ( key, ...args ) => {
		if ( !catalogue[ key ] ) {
			throw new Error( 'Missing summary message: ' + key );
		}
		return catalogue[ key ].replace( /\$(\d+)/g, ( match, index ) => String( args[ Number( index ) - 1 ] ) );
	};
}

function group( operations, overrides = {} ) {
	return Object.assign( {
		kind: 'scalar', label: 'la présentation', section: 'Présentation', showValues: true, operations
	}, overrides );
}

beforeAll( () => {
	global.mediaWiki = {};
	require( '../../libs/PF_summaryFormat.js' );
	format = mediaWiki.pageFormsSummaryFormat;
} );

afterAll( () => {
	delete global.mediaWiki;
} );

test( 'FR and EN use the correct quotation marks and value ordering', () => {
	const changes = [ group( [ { type: 'replace', before: 'A', after: 'B' } ] ) ];
	expect( format.render( changes, {}, translator( fr ) ).text )
		.toBe( '/* Présentation */ Remplacement de « A » par « B »' );
	expect( format.render( changes, {}, translator( en ) ).text )
		.toBe( '/* Présentation */ Replaced “A” with “B”' );
} );

test( 'generates no automatic text when there is no net change', () => {
	expect( format.render( [ group( [] ) ], { manual: 'Comment + precision' }, translator( en ) ) )
		.toEqual( { automatic: '', text: 'Comment + precision', omitted: 0 } );
} );

test( 'preserves manual text verbatim, including separators', () => {
	const changes = [ group( [ { type: 'add', after: 'A' } ] ) ];
	const manual = 'Comment + precision';
	expect( format.render( changes, { manual }, translator( fr ) ).text )
		.toBe( '/* Présentation */ Ajout de « A » + ' + manual );
} );

test( 'a long text field is described without quoting its contents by default', () => {
	const changes = [ group( [ { type: 'modify', before: 'Old private text', after: 'New private text' } ], { showValues: false } ) ];
	expect( format.render( changes, {}, translator( fr ) ).text )
		.toBe( '/* Présentation */ Modification de la présentation' );
} );

test( 'a replacement without quoted values uses a generic modification message', () => {
	const changes = [ group( [ { type: 'replace', before: 'A', after: 'B' } ], { showValues: false, label: 'la référence' } ) ];
	expect( format.render( changes, {}, translator( fr ) ).text )
		.toBe( '/* Présentation */ Modification de la référence' );
} );

test( 'groups multiple operations within a section, retaining other sections', () => {
	const changes = [
		group( [ { type: 'add', after: 'A' } ] ),
		group( [ { type: 'remove', before: 'B' } ], { section: 'Sources' } ),
		group( [ { type: 'modify', before: 'C', after: 'D' } ] )
	];
	expect( format.render( changes, {}, translator( fr ) ).text )
		.toBe( '/* Présentation */ Ajout de « A » + Modification de « D » + Sources: Suppression de « B »' );
} );

test( 'supports plural and replacement messages supplied by the site', () => {
	const changes = [ group( [
		{ type: 'add', after: { value: 'A', label: 'A' } },
		{ type: 'add', after: { value: 'B', label: 'B' } },
		{ type: 'replace', before: { value: 'C' }, after: { value: 'D' } }
	], { kind: 'collection', messages: { addMany: 'example-add-many', replace: 'example-replace' } } ) ];
	const catalogue = Object.assign( {}, en, {
		'example-add-many': 'Added $2 items: $1',
		'example-replace': '$1 → $2'
	} );
	expect( format.render( changes, { separator: '; ' }, translator( catalogue ), ( values ) => values.join( ' and ' ) ).text )
		.toBe( '/* Présentation */ Added 2 items: A and B; C → D' );
} );

test( 'does not cut Unicode surrogate pairs or create false section markers', () => {
	const changes = [ group( [ { type: 'add', after: 'A😀B😀C' } ], { valueLimit: 4, section: 'A */ B' } ) ];
	expect( format.render( changes, {}, translator( en ) ).text )
		.toBe( '/* A ∗/ B */ Added “A😀…”' );
} );

test( 'uses display labels without serializing structured record contents', () => {
	const changes = [ group( [
		{ type: 'modify', before: { value: { text: 'secret old' } }, after: { value: { text: 'secret new' }, label: 'Book' } }
	], { kind: 'instances' } ) ];
	expect( format.render( changes, {}, translator( en ) ).text )
		.toBe( '/* Présentation */ Modified “Book”' );
} );

test( 'leaves room for manual text and never cuts automatic operations in half', () => {
	const changes = [ group( [ { type: 'add', after: 'A' }, { type: 'add', after: 'B'.repeat( 100 ) } ], { section: '' } ) ];
	const result = format.render( changes, { manual: 'Manual', limit: 36 }, translator( en ) );
	expect( result.text ).toBe( 'Added “A” + … (1 more) + Manual' );
	expect( result.omitted ).toBe( 1 );
	expect( result.text.length ).toBeLessThanOrEqual( 36 );
} );

test( 'a manual comment exceeding the limit is not silently shortened', () => {
	const changes = [ group( [ { type: 'add', after: 'A' } ] ) ];
	expect( format.render( changes, { manual: 'Manual comment', limit: 4 }, translator( en ) ) )
		.toEqual( { automatic: '', text: 'Manual comment', omitted: 1 } );
} );

test( 'formats a movement with both roles, in each language', () => {
	const changes = [ group( [ {
		type: 'move', before: { value: 'A' }, after: { value: 'A' },
		from: 'arguments pour', to: 'arguments contre'
	} ], { kind: 'instances', section: '' } ) ];
	expect( format.render( changes, {}, translator( fr ) ).text )
		.toBe( 'Déplacement de « A » de arguments pour vers arguments contre' );
	expect( format.render( changes, {}, translator( en ) ).text )
		.toBe( 'Moved “A” from arguments pour to arguments contre' );
} );

test( 'plural grouping can quote each label with a localized site message', () => {
	const changes = [ group( [
		{ type: 'add', after: { value: 'A' } },
		{ type: 'add', after: { value: 'B' } }
	], { kind: 'collection', section: '', messages: { addMany: 'site-many', quote: 'site-quote' } } ) ];
	const catalogue = Object.assign( {}, fr, { 'site-many': 'Ajout : $1', 'site-quote': '« $1 »' } );
	expect( format.render( changes, {}, translator( catalogue ), ( values ) => values.join( ' et ' ) ).text )
		.toBe( 'Ajout : « A » et « B »' );
} );
