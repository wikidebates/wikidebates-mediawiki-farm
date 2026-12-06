'use strict';

// Exercise the exact candidate functions, including old recorded names.
// No DOM substitute is used for the integration suite itself.
const assert = require( 'node:assert/strict' );
const fs = require( 'node:fs' );
const vm = require( 'node:vm' );
const source = fs.readFileSync( process.argv[ 2 ], 'utf8' );
const start = source.indexOf( '\tfunction nameOf( field ) {' );
const end = source.indexOf( '\n\tfunction ownFields(', start );
assert.ok( start >= 0 && end > start );
const context = { $: ( field ) => ( { attr: ( name ) => name === 'origname' ? field.original : undefined } ) };
vm.runInNewContext( source.slice( start, end ) + '\nthis.nameOf = nameOf; this.matchesFieldName = matchesFieldName;', context );
const cases = [
	[ 'Justification[0a][page][]', 'Justification[page]', 'select-multiple', 'Justification[page][]', 'Justification[page]', true ],
	[ 'Justification[1b][page][]', 'Justification[page][]', 'select-multiple', 'Justification[page][]', 'Justification[page]', true ],
	[ 'Justification[num][page][]', 'Justification[page]', 'select-multiple', 'Justification[page][]', 'Justification[page][]', true ],
	[ 'Justification[0a][page][]', undefined, 'select-multiple', 'Justification[page][]', 'Justification[other]', false ],
	[ 'Justification[0a][page][]', 'Justification[page]', 'select-multiple', 'Justification[page][]', 'Objection[page]', false ],
	[ 'Justification[0a][page][]', 'Justification[page]', 'select-multiple', 'Justification[page][]', 'Justification[page][][]', false ],
	[ 'Justification[0a][page]', 'Justification[page]', 'select-one', 'Justification[page]', 'Justification[page][]', false ],
	[ 'Justification[0a][page]', undefined, 'textarea', 'Justification[page]', 'Justification[page]', true ],
	[ 'Justification[0a][warnings][2]', undefined, 'checkbox', 'Justification[warnings][2]', 'Justification[warnings][1]', false ],
	[ 'Other[0a][page][]', 'Justification[page]', 'select-multiple', 'Justification[page]', 'Other[page]', false ],
	[ 'wpSummary', undefined, 'textarea', 'wpSummary', 'wpSummary', true ],
	[ 'T[1a][foo][]', 'T[bar][]', 'select-multiple', 'T[bar][]', 'T[bar]', false ],
];
for ( const [ name, original, type, canonical, saved, matches ] of cases ) {
	const field = { name, original, type };
	assert.equal( context.nameOf( field ), canonical );
	assert.equal( context.matchesFieldName( field, saved ), matches, JSON.stringify( field ) );
	assert.equal( context.matchesFieldName( field, canonical ), true );
}
console.log( cases.length + ' exact candidate draft-name cases passed.' );
