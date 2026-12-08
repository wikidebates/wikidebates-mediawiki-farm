/** Pure, opt-in comparison of initial and final form values. */
( function ( mw ) {
	'use strict';

	const diff = mw.pageFormsSummaryDiff = {};

	// Values are JSON data, not DOM elements or labels. Object property order
	// is not semantic; array order is. Never infer equivalence by trimming
	// arbitrary text or by comparing the labels of autocomplete suggestions.
	function signature( value ) {
		if ( value === null || typeof value === 'string' || typeof value === 'boolean' ||
			( typeof value === 'number' && Number.isFinite( value ) ) ) {
			return JSON.stringify( value );
		}
		if ( Array.isArray( value ) ) {
			return '[' + value.map( signature ).join( ',' ) + ']';
		}
		if ( value && typeof value === 'object' ) {
			return '{' + Object.keys( value ).sort().map( ( key ) =>
				JSON.stringify( key ) + ':' + signature( value[ key ] )
			).join( ',' ) + '}';
		}
		throw new TypeError( 'Expected a JSON-compatible summary value' );
	}

	diff.equal = ( before, after ) => signature( before ) === signature( after );

	function empty( value ) {
		return value === null || value === '';
	}

	diff.scalar = function ( before, after, options = {} ) {
		if ( diff.equal( before, after ) || ( empty( before ) && empty( after ) ) ) {
			return [];
		}
		if ( empty( before ) ) {
			return [ { type: 'add', after } ];
		}
		if ( empty( after ) ) {
			return [ { type: 'remove', before } ];
		}
		return [ { type: options.replace ? 'replace' : 'modify', before, after } ];
	};

	function usableKey( value ) {
		return ( typeof value === 'string' && value !== '' ) || Number.isSafeInteger( value );
	}

	function bucket( records, indices, key ) {
		const buckets = new Map();
		for ( const index of indices ) {
			const value = key( records[ index ], index );
			if ( value === null ) {
				continue;
			}
			if ( !buckets.has( value ) ) {
				buckets.set( value, [] );
			}
			buckets.get( value ).push( index );
		}
		return buckets;
	}

	function recordKey( record, property ) {
		return usableKey( record[ property ] ) ? signature( record[ property ] ) : null;
	}

	/**
	 * Compare one collection in isolation. Each record has a JSON-compatible
	 * value, an optional stable id, semantic key and display label. Labels do
	 * not affect equality. A semantic key must uniquely identify a record
	 * within both snapshots before it can establish correspondence.
	 *
	 * Ordered collections report changes in the relative order of surviving
	 * elements, not absolute indices. An inferred replacement is opt-in and
	 * requires exactly one unmatched record on each side in the same gap
	 * between survivors (or an explicitly unordered collection).
	 *
	 * @param {Object[]} before
	 * @param {Object[]} after
	 * @param {Object} [options]
	 * @return {Object[]} Net operations, never interaction history
	 */
	diff.collection = function ( before, after, options = {} ) {
		const oldSignatures = before.map( ( record ) => signature( record.value ) );
		const newSignatures = after.map( ( record ) => signature( record.value ) );
		if ( diff.equal( oldSignatures, newSignatures ) ) {
			return [];
		}

		const left = new Set( before.map( ( record, index ) => index ) );
		const right = new Set( after.map( ( record, index ) => index ) );
		const pairs = [];
		const changes = [];

		function pair( i, j, certainOrder ) {
			left.delete( i );
			right.delete( j );
			pairs.push( { i, j, certainOrder } );
			if ( oldSignatures[ i ] !== newSignatures[ j ] ) {
				const oldKey = recordKey( before[ i ], 'key' );
				const newKey = recordKey( after[ j ], 'key' );
				const type = options.replaceKey && oldKey !== null && newKey !== null && oldKey !== newKey ?
					'replace' : 'modify';
				changes.push( { type, before: before[ i ], after: after[ j ] } );
			}
		}

		function uniquePairs( property ) {
			// Count keys over the original snapshots, not the remaining
			// subset: matching an identical duplicate must not make another
			// originally ambiguous key appear unique.
			const key = ( record ) => recordKey( record, property );
			const a = bucket( before, before.keys(), key );
			const b = bucket( after, after.keys(), key );
			for ( const [ value, indices ] of a ) {
				const other = b.get( value );
				if ( indices.length !== 1 || !other || other.length !== 1 ) {
					continue;
				}
				const i = indices[ 0 ];
				const j = other[ 0 ];
				if ( left.has( i ) && right.has( j ) ) {
					pair( i, j, true );
				}
			}
		}

		// Identical content is indistinguishable in the saved form, even when
		// its DOM identities changed. Match identical occurrences in order.
		// When multiplicities differ, do not assert which duplicate survived.
		// Remaining changed records need an unambiguous identity.
		const oldBuckets = bucket( before, left, ( record, i ) => oldSignatures[ i ] );
		const newBuckets = bucket( after, right, ( record, i ) => newSignatures[ i ] );
		const oldIds = bucket( before, before.keys(), ( record ) => recordKey( record, 'id' ) );
		const newIds = bucket( after, after.keys(), ( record ) => recordKey( record, 'id' ) );
		for ( const [ value, indices ] of oldBuckets ) {
			const other = newBuckets.get( value ) || [];
			const balanced = indices.length === other.length;
			if ( !balanced ) {
				// Preserve a known surviving identity before matching the
				// remaining indistinguishable duplicates by occurrence.
				for ( const i of indices ) {
					const id = recordKey( before[ i ], 'id' );
					const a = oldIds.get( id );
					const b = newIds.get( id );
					if ( a && a.length === 1 && b && b.length === 1 && right.has( b[ 0 ] ) &&
						newSignatures[ b[ 0 ] ] === value ) {
						pair( i, b[ 0 ], false );
					}
				}
			}
			const remainingOld = indices.filter( ( i ) => left.has( i ) );
			const remainingNew = other.filter( ( j ) => right.has( j ) );
			for ( let n = 0; n < Math.min( remainingOld.length, remainingNew.length ); n++ ) {
				// If multiplicities differ, which identical occurrence
				// survived may be ambiguous. Do not assert a reorder.
				pair( remainingOld[ n ], remainingNew[ n ], balanced );
			}
		}
		uniquePairs( 'id' );
		uniquePairs( 'key' );

		const ordered = options.ordered !== false;
		if ( ordered ) {
			const certain = pairs.filter( ( item ) => item.certainOrder ).sort( ( a, b ) => a.i - b.i );
			if ( certain.some( ( item, index ) => index > 0 && item.j < certain[ index - 1 ].j ) ) {
				changes.push( { type: 'reorder' } );
			}
		}

		if ( options.replaceSingle && left.size === 1 && right.size === 1 ) {
			const i = left.values().next().value;
			const j = right.values().next().value;
			const sameGap = pairs.every( ( item ) => item.certainOrder && ( item.i < i ) === ( item.j < j ) );
			if ( !ordered || sameGap ) {
				changes.push( { type: 'replace', before: before[ i ], after: after[ j ] } );
				left.delete( i );
				right.delete( j );
			}
		}

		for ( const i of left ) {
			changes.push( { type: 'remove', before: before[ i ] } );
		}
		for ( const j of right ) {
			changes.push( { type: 'add', after: after[ j ] } );
		}
		return changes;
	};
}( mediaWiki ) );
