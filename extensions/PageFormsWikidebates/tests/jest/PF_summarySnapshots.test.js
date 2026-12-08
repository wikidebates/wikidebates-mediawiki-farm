'use strict';

const { $, setup } = require( './helpers/form' );
let context, snapshots;

beforeEach( async () => {
	context = await setup();
	require( '../../libs/PF_summaryDiff.js' );
	require( '../../libs/PF_summarySnapshots.js' );
	snapshots = mw.pageFormsSummarySnapshots;
} );

afterEach( () => {
	jest.restoreAllMocks();
} );

function capture( rules ) {
	return snapshots.capture( context.$form, rules );
}

function compare( before, rules ) {
	return snapshots.compare( before, capture( rules ), rules );
}

function row( value, index, body = '' ) {
	return $( '<div class="multipleTemplateInstance"><input class="key" name="Item[' + index + '][Page]">' +
		'<textarea name="Item[' + index + '][Body]"></textarea></div>' )
		.find( 'input' ).val( value ).end().find( 'textarea' ).val( body ).end();
}

function list( ...rows ) {
	return $( '<div class="multipleTemplateList"></div>' ).append( rows ).appendTo( context.$form );
}

const scalarRule = { id: 'name', kind: 'scalar', selector: '#unique', label: 'Name', replace: true };
const instanceRule = {
	id: 'items', kind: 'instances', selector: '.multipleTemplateList',
	label: 'Items', keySelector: '.key', labelSelector: '.key', replaceKey: true, replaceSingle: true
};

test( 'compares only the declared scalar, excluding manual summary and intermediate operations', () => {
	const rules = [ scalarRule ];
	const before = capture( rules );
	$( '#unique' ).val( 'Intermediate' );
	$( '#unique' ).val( 'Final' );
	$( '#wpSummary' ).val( 'Manual note' );
	$( '#body' ).val( 'Not covered by this rule' );
	expect( compare( before, rules )[ 0 ].operations ).toEqual( [
		{ type: 'replace', before: 'Original', after: 'Final' }
	] );
	$( '#unique' ).val( 'Original' );
	expect( compare( before, rules ) ).toEqual( [] );
} );

test( 'ambiguous, hidden, and missing controls do not invent removals or additions', () => {
	const rules = [ scalarRule ];
	const before = capture( rules );
	$( '#unique' ).addClass( 'hiddenByPF' );
	expect( compare( before, rules ) ).toEqual( [] );
	$( '#unique' ).removeClass( 'hiddenByPF' ).prop( 'disabled', true );
	expect( compare( before, rules ) ).toEqual( [] );
	$( '#unique' ).prop( 'disabled', false );
	const $other = $( '<input name="Other" class="same">' ).appendTo( context.$form );
	$( '#unique' ).addClass( 'same' );
	expect( capture( [ Object.assign( {}, scalarRule, { selector: '.same' } ) ] ) ).toEqual( [] );
	$other.remove();
} );

test( 'compares checked values and cancels checkbox toggles', () => {
	const $checks = $( '<div class="checks"><input name="Tag[]" type="checkbox" value="A" checked>' +
		'<input name="Tag[]" type="checkbox" value="B"></div>' ).appendTo( context.$form );
	const rules = [ { id: 'tags', kind: 'collection', selector: '.checks', label: 'Tags', ordered: false, replaceSingle: true } ];
	const before = capture( rules );
	$checks.find( 'input' ).eq( 0 ).prop( 'checked', false );
	$checks.find( 'input' ).eq( 1 ).prop( 'checked', true );
	expect( compare( before, rules )[ 0 ].operations ).toEqual( [
		{ type: 'replace', before: { value: 'A', label: 'A' }, after: { value: 'B', label: 'B' } }
	] );
	$checks.find( 'input' ).eq( 0 ).prop( 'checked', true );
	$checks.find( 'input' ).eq( 1 ).prop( 'checked', false );
	expect( compare( before, rules ) ).toEqual( [] );
} );

test( 'select2-compatible native values are compared independently of labels', () => {
	const $select = $( '<select name="Tags[]" multiple class="tags"><option value="A" selected>Label A</option>' +
		'<option value="B">Label B</option></select>' ).appendTo( context.$form );
	const rules = [ { id: 'tags', kind: 'collection', selector: '.tags', label: 'Tags', ordered: false, useOptionLabels: true } ];
	const before = capture( rules );
	$select.find( 'option' ).first().text( 'Changed label' );
	expect( compare( before, rules ) ).toEqual( [] );
	$select.val( [ 'B' ] );
	const operations = compare( before, rules )[ 0 ].operations;
	expect( operations ).toEqual( [
		{ type: 'remove', before: { value: 'A', label: 'Label A' } },
		{ type: 'add', after: { value: 'B', label: 'Label B' } }
	] );
} );

test( 'row renumbering and recreated identical content do not change the summary', () => {
	const $list = list( row( 'A', '0a', 'body' ), row( 'B', '1a' ) );
	const rules = [ instanceRule ];
	const before = capture( rules );
	$list.children().first().replaceWith( row( 'A', '9b', 'body' ) );
	expect( compare( before, rules ) ).toEqual( [] );
} );

test( 'actual field changes in a row are classified separately from replacement of its key', () => {
	const $row = row( 'A', '0a', 'body' );
	list( $row );
	const rules = [ instanceRule ];
	const before = capture( rules );
	$row.find( 'textarea' ).val( 'corrected body' );
	let operations = compare( before, rules )[ 0 ].operations;
	expect( operations.map( ( change ) => change.type ) ).toEqual( [ 'modify' ] );
	expect( operations[ 0 ].after.label ).toBe( 'A' );
	$row.find( 'input' ).val( 'B' );
	operations = compare( before, rules )[ 0 ].operations;
	expect( operations.map( ( change ) => change.type ) ).toEqual( [ 'replace' ] );
	expect( operations[ 0 ].before.label ).toBe( 'A' );
	expect( operations[ 0 ].after.label ).toBe( 'B' );
} );

test( 'insertion is not a reorder; an actual reorder is detected and can be reverted', () => {
	const $a = row( 'A', '0a' ), $b = row( 'B', '1a' );
	const $list = list( $a, $b );
	const rules = [ instanceRule ];
	const before = capture( rules );
	const $new = row( 'C', '2b' ).prependTo( $list );
	expect( compare( before, rules )[ 0 ].operations.map( ( change ) => change.type ) ).toEqual( [ 'add' ] );
	$new.remove();
	$b.insertBefore( $a );
	expect( compare( before, rules )[ 0 ].operations ).toEqual( [ { type: 'reorder' } ] );
	$a.insertBefore( $b );
	expect( compare( before, rules ) ).toEqual( [] );
} );

test( 'empty lists capture later additions, while starters are excluded', () => {
	const $list = list();
	$( '<div class="multipleTemplateStarter"><input name="Item[num][Page]" value="Starter"></div>' ).appendTo( $list );
	const rules = [ instanceRule ];
	const before = capture( rules );
	expect( before[ 0 ].value ).toEqual( [] );
	const $new = row( 'A', '0b' ).appendTo( $list );
	expect( compare( before, rules )[ 0 ].operations.map( ( item ) => item.type ) ).toEqual( [ 'add' ] );
	$new.remove();
	expect( compare( before, rules ) ).toEqual( [] );
} );

test( 'same rule applied to two lists does not match records across lists', () => {
	const $a = row( 'A', '0a' );
	const $first = list( $a );
	const $second = list( row( 'B', '0a' ) );
	const rules = [ instanceRule ];
	const before = capture( rules );
	$a.appendTo( $second );
	const changes = compare( before, rules );
	expect( changes.map( ( group ) => group.operations.map( ( item ) => item.type ) ) ).toEqual( [ [ 'remove' ], [ 'add' ] ] );
	expect( $first.children() ).toHaveLength( 0 );
} );

test( 'nested lists contribute content without duplicating their fields in the parent', () => {
	const $parent = row( 'Parent', '0a' );
	const $outer = list( $parent ).addClass( 'outer' );
	const $nested = $( '<div class="multipleTemplateList"></div>' ).append( row( 'Child', '1a', 'Nested' ) ).appendTo( $parent );
	const rules = [ Object.assign( {}, instanceRule, { selector: '.outer' } ) ];
	const before = capture( rules );
	expect( before[ 0 ].value[ 0 ].value.fields ).toHaveLength( 2 );
	$nested.find( 'textarea' ).val( 'Changed' );
	expect( compare( before, rules )[ 0 ].operations.map( ( item ) => item.type ) ).toEqual( [ 'modify' ] );
	expect( $outer.children() ).toHaveLength( 1 );
} );

test( 'a derived field is ignored only while its exact value is marked by the declared controller', () => {
	const $row = row( 'A', '0a' );
	list( $row );
	const rules = [ Object.assign( {}, instanceRule, { derivedSelector: 'textarea' } ) ];
	const before = capture( rules );
	$row.find( 'textarea' ).val( 'Automatic title' ).attr( 'data-pf-summary-derived', 'Automatic title' );
	expect( compare( before, rules ) ).toEqual( [] );
	$row.find( 'textarea' ).val( 'Custom title' );
	expect( compare( before, rules )[ 0 ].operations.map( ( change ) => change.type ) ).toEqual( [ 'modify' ] );
	$row.find( 'textarea' ).attr( 'data-pf-summary-derived', 'Custom title' );
	expect( compare( before, [ instanceRule ] )[ 0 ].operations.map( ( change ) => change.type ) ).toEqual( [ 'modify' ] );
} );

function moveSetup( ...names ) {
	const left = list( ...names.map( ( name, index ) => row( name, index + 'a', 'body' ) ) )
		.attr( 'data-pf-template', 'Item' ).addClass( 'left' );
	const right = list().attr( 'data-pf-template', 'Other' ).addClass( 'right' );
	const rules = [
		Object.assign( {}, instanceRule, { id: 'left', selector: '.left', label: 'left', moveGroup: 'roles' } ),
		Object.assign( {}, instanceRule, { id: 'right', selector: '.right', label: 'right', moveGroup: 'roles' } )
	];
	function destination( name, text = 'body' ) {
		const $row = row( name, '0b', text );
		$row.find( '[name]' ).each( function () { this.name = this.name.replace( /^Item/, 'Other' ); } );
		return $row.appendTo( right );
	}
	return { left, right, rules, destination };
}

test( 'a unique unchanged record moving between declared roles is reported once, before replacement inference', () => {
	const { left, rules, destination } = moveSetup( 'A', 'B' );
	const before = capture( rules );
	left.children().first().remove();
	destination( 'A' );
	row( 'C', '9b' ).prependTo( left );
	const changes = compare( before, rules );
	expect( changes.map( ( group ) => group.operations.map( ( change ) => change.type ) ) ).toEqual( [ [ 'add' ], [ 'move' ] ] );
	expect( changes[ 1 ].operations[ 0 ] ).toMatchObject( { from: 'left', to: 'right', after: { key: 'A' } } );
} );

test( 'a duplicated identity never establishes a cross-role move', () => {
	const { left, rules, destination } = moveSetup( 'A', 'A' );
	const before = capture( rules );
	left.children().first().remove();
	destination( 'A' );
	expect( compare( before, rules ).map( ( group ) => group.operations.map( ( change ) => change.type ) ) )
		.toEqual( [ [ 'remove' ], [ 'add' ] ] );
} );

test( 'a moved record with a different payload is not silently described as a pure move', () => {
	const { left, rules, destination } = moveSetup( 'A' );
	const before = capture( rules );
	left.children().first().remove();
	destination( 'A', 'changed' );
	expect( compare( before, rules ).map( ( group ) => group.operations.map( ( change ) => change.type ) ) )
		.toEqual( [ [ 'remove' ], [ 'add' ] ] );
} );

test( 'an empty placeholder and ordered label fallbacks are opt-in', () => {
	const $list = list( row( '', '0a' ), row( 'A', '1a', 'Book title' ) );
	const rules = [ Object.assign( {}, instanceRule, {
		ignoreEmptyInstances: true, labelSelectors: [ '.missing', 'textarea', '.key' ]
	} ) ];
	const before = capture( rules );
	expect( before[ 0 ].value ).toHaveLength( 1 );
	expect( before[ 0 ].value[ 0 ].label ).toBe( 'Book title' );
	$list.children().first().remove();
	expect( compare( before, rules ) ).toEqual( [] );
} );

test( 'verified original derived values normalize only the matching instance and key', () => {
	const $a = row( 'A', '0a', 'A' ), $b = row( 'B', '1a', 'Custom' );
	list( $a, $b );
	const rules = [ Object.assign( {}, instanceRule, { derivedSelector: 'textarea' } ) ];
	const before = capture( rules );
	const field = $a.find( 'textarea' )[ 0 ];
	field.setAttribute( 'data-pf-summary-derived', 'A' );
	expect( snapshots.confirmDerivedInitial( before, rules, field, 'A', 'B' ) ).toBe( false );
	expect( snapshots.confirmDerivedInitial( before, rules, field, 'wrong', 'A' ) ).toBe( false );
	expect( snapshots.confirmDerivedInitial( before, rules, field, 'A', 'A' ) ).toBe( true );
	expect( compare( before, rules ) ).toEqual( [] );
	$a.find( 'textarea' ).val( 'New custom' );
	expect( compare( before, rules )[ 0 ].operations.map( ( change ) => change.type ) ).toEqual( [ 'modify' ] );
	$a.find( 'textarea' ).val( 'A' );
	$b.find( 'textarea' ).val( 'Another custom' );
	expect( compare( before, rules )[ 0 ].operations[ 0 ].after.key ).toBe( 'B' );
} );

test( 'asynchronous confirmation of a derived baseline does not acknowledge another change', () => {
	const $row = row( 'A', '0a', 'A' );
	list( $row );
	const rules = [ Object.assign( {}, instanceRule, { derivedSelector: 'textarea' } ) ];
	const before = capture( rules );
	const field = $row.find( 'textarea' )[ 0 ];
	$row.find( 'input' ).val( 'B' );
	field.value = 'B';
	field.setAttribute( 'data-pf-summary-derived', 'B' );
	expect( snapshots.confirmDerivedInitial( before, rules, field, 'A', 'A' ) ).toBe( true );
	expect( compare( before, rules )[ 0 ].operations ).toHaveLength( 1 );
	expect( compare( before, rules )[ 0 ].operations[ 0 ] ).toMatchObject( { type: 'replace', before: { key: 'A' }, after: { key: 'B' } } );
} );
