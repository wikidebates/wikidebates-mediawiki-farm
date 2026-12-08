'use strict';

const record = ( value, id, key ) => ( { value, id, key } );
const list = ( ...values ) => values.map( ( value ) => record( value ) );
const types = ( operations ) => operations.map( ( item ) => item.type ).sort();
let diff;

beforeAll( () => {
	global.mediaWiki = {};
	require( '../../libs/PF_summaryDiff.js' );
	diff = mediaWiki.pageFormsSummaryDiff;
} );

afterAll( () => {
	delete global.mediaWiki;
} );

describe( 'scalar net changes', () => {
	test.each( [
		[ '', 'A', {}, [ { type: 'add', after: 'A' } ] ],
		[ 'A', '', {}, [ { type: 'remove', before: 'A' } ] ],
		[ 'A', 'C', { replace: true }, [ { type: 'replace', before: 'A', after: 'C' } ] ],
		[ 'A', 'B', {}, [ { type: 'modify', before: 'A', after: 'B' } ] ],
		[ 'A', 'A', {}, [] ],
		[ '', '', {}, [] ],
		[ null, '', {}, [] ],
		[ false, true, {}, [ { type: 'modify', before: false, after: true } ] ],
		[ '0', '', {}, [ { type: 'remove', before: '0' } ] ],
		[ 'A', 'A ', {}, [ { type: 'modify', before: 'A', after: 'A ' } ] ],
		[ { a: 1, b: 2 }, { b: 2, a: 1 }, {}, [] ]
	] )( 'compares %j with %j', ( before, after, options, expected ) => {
		expect( diff.scalar( before, after, options ) ).toEqual( expected );
	} );
} );

describe( 'collection net changes', () => {
	test( 'a recreated identical instance is not an edit', () => {
		expect( diff.collection( [ record( 'A', 1 ) ], [ record( 'A', 2 ) ] ) ).toEqual( [] );
	} );

	test( 'a label change alone is not a content change', () => {
		expect( diff.collection(
			[ { value: 'A', label: 'Old display label' } ],
			[ { value: 'A', label: 'New display label' } ]
		) ).toEqual( [] );
	} );

	test( 'additions and removals retain the actual values', () => {
		const before = list( 'A', 'B' );
		const after = list( 'A', 'C' );
		expect( diff.collection( before, after ) ).toEqual( [
			{ type: 'remove', before: before[ 1 ] },
			{ type: 'add', after: after[ 1 ] }
		] );
	} );

	test( 'one unmatched record in the same gap can be a configured replacement', () => {
		const before = list( 'A', 'B', 'C' );
		const after = list( 'A', 'X', 'C' );
		expect( diff.collection( before, after, { replaceSingle: true } ) ).toEqual( [
			{ type: 'replace', before: before[ 1 ], after: after[ 1 ] }
		] );
	} );

	test( 'does not invent pairings for multiple unmatched records', () => {
		expect( types( diff.collection( list( 'A', 'B' ), list( 'C', 'D' ), { replaceSingle: true } ) ) )
			.toEqual( [ 'add', 'add', 'remove', 'remove' ] );
	} );

	test( 'does not pair unmatched records in different gaps', () => {
		expect( types( diff.collection( list( 'A', 'B', 'C' ), list( 'X', 'A', 'B' ), { replaceSingle: true } ) ) )
			.toEqual( [ 'add', 'remove' ] );
	} );

	test( 'unordered replacement requires explicit opt-in', () => {
		expect( types( diff.collection( list( 'A', 'B' ), list( 'C', 'A' ), { ordered: false, replaceSingle: true } ) ) )
			.toEqual( [ 'replace' ] );
	} );

	test( 'reordering does not report additions or removals', () => {
		expect( diff.collection( list( 'A', 'B', 'C' ), list( 'C', 'A', 'B' ) ) )
			.toEqual( [ { type: 'reorder' } ] );
		expect( diff.collection( list( 'A', 'B' ), list( 'B', 'A' ), { ordered: false } ) ).toEqual( [] );
	} );

	test( 'insertion and removal do not report reordering', () => {
		expect( types( diff.collection( list( 'A', 'B' ), list( 'X', 'A', 'B' ) ) ) ).toEqual( [ 'add' ] );
		expect( types( diff.collection( list( 'A', 'B', 'C' ), list( 'B', 'C' ) ) ) ).toEqual( [ 'remove' ] );
	} );

	test( 'a genuine reorder with another addition is reported once', () => {
		expect( types( diff.collection( list( 'A', 'B' ), list( 'B', 'X', 'A' ) ) ) ).toEqual( [ 'add', 'reorder' ] );
	} );

	test( 'duplicate occurrences are counted, not deduplicated', () => {
		expect( types( diff.collection( list( 'A' ), list( 'A', 'A' ) ) ) ).toEqual( [ 'add' ] );
		expect( types( diff.collection( list( 'A', 'B', 'A' ), list( 'B', 'A' ) ) ) ).toEqual( [ 'remove' ] );
		expect( types( diff.collection( list( 'A', 'B', 'A' ), list( 'A', 'A', 'B' ) ) ) ).toEqual( [ 'reorder' ] );
	} );

	test( 'swapping identical instances is not a reorder even with another change', () => {
		const before = [ record( 'A', 1 ), record( 'B', 2 ), record( 'A', 3 ), record( 'C', 4 ) ];
		const after = [ record( 'A', 3 ), record( 'B', 2 ), record( 'A', 1 ), record( 'D', 4 ) ];
		expect( types( diff.collection( before, after ) ) ).toEqual( [ 'modify' ] );
	} );

	test( 'a surviving duplicate with a known identity is matched before a changed duplicate', () => {
		const before = [ record( 'A', 1 ), record( 'A', 2 ) ];
		const after = [ record( 'B', 1 ), record( 'A', 2 ) ];
		expect( diff.collection( before, after ) ).toEqual( [ { type: 'modify', before: before[ 0 ], after: after[ 0 ] } ] );
	} );

	test( 'an identity can match an edited instance', () => {
		const before = [ record( { text: 'Before' }, 1 ) ];
		const after = [ record( { text: 'After' }, 1 ) ];
		expect( diff.collection( before, after ) ).toEqual( [ { type: 'modify', before: before[ 0 ], after: after[ 0 ] } ] );
	} );

	test( 'a changed semantic key can be a replacement', () => {
		const before = [ record( 'A', 1, 'A' ) ];
		const after = [ record( 'B', 1, 'B' ) ];
		expect( diff.collection( before, after, { replaceKey: true } ) ).toEqual( [ { type: 'replace', before: before[ 0 ], after: after[ 0 ] } ] );
	} );

	test( 'a unique semantic key matches a recreated edited instance', () => {
		expect( types( diff.collection(
			[ record( { text: 'Before' }, 1, 'same' ) ],
			[ record( { text: 'After' }, 2, 'same' ) ]
		) ) ).toEqual( [ 'modify' ] );
	} );

	test( 'matching one identical duplicate must not make an ambiguous key unique', () => {
		expect( types( diff.collection(
			[ record( 'A', 1, 'same' ), record( 'B', 2, 'same' ) ],
			[ record( 'A', 3, 'same' ), record( 'C', 4, 'same' ) ]
		) ) ).toEqual( [ 'add', 'remove' ] );
	} );

	test( 'a change reverted before submission has no operations', () => {
		const original = list( 'A', 'B', 'C' );
		expect( diff.collection( original, list( 'A', 'B', 'C' ), { replaceSingle: true } ) ).toEqual( [] );
	} );
} );
