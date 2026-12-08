/** Localized, bounded rendering of structured net summary changes. */
( function ( mw ) {
	'use strict';

	const format = mw.pageFormsSummaryFormat = {};
	const defaults = {
		add: 'pf-summary-net-add',
		remove: 'pf-summary-net-remove',
		modify: 'pf-summary-net-modify',
		replace: 'pf-summary-net-replace',
		reorder: 'pf-summary-net-reorder',
		move: 'pf-summary-net-move'
	};

	// The comment box is plain text, but MediaWiki interprets section markers.
	// Do not let a value or section label create a new marker by accident.
	function singleLine( text ) {
		return String( text ).replace( /[\u0000-\u001f\u007f]+/g, ' ' )
			.replace( /\/\*/g, '/∗' ).replace( /\*\//g, '∗/' ).replace( /\s+/g, ' ' ).trim();
	}

	function shorten( text, limit ) {
		if ( text.length <= limit ) {
			return text;
		}
		let result = '';
		for ( const char of text ) {
			if ( result.length + char.length >= limit ) {
				break;
			}
			result += char;
		}
		return result.trimEnd() + '…';
	}

	function display( value, group ) {
		const fallback = singleLine( group.label );
		if ( !group.showValues ) {
			return fallback;
		}
		let label = value;
		if ( group.kind !== 'scalar' ) {
			label = value && ( value.label !== undefined ? value.label : value.value );
		}
		if ( typeof label !== 'string' && typeof label !== 'number' && typeof label !== 'boolean' ) {
			return fallback;
		}
		const limit = Number.isSafeInteger( group.valueLimit ) && group.valueLimit > 0 ?
			Math.min( group.valueLimit, 500 ) : 100;
		return shorten( singleLine( label ), limit ) || fallback;
	}

	function entries( groups, translate, joinList ) {
		const result = [];
		for ( const group of groups ) {
			const messages = group.messages || {};
			const label = singleLine( group.label );
			const section = group.section ? singleLine( group.section ) : '';
			const grouped = new Set();

			for ( const operation of group.operations ) {
				const type = operation.type;
				const manyKey = ( type === 'add' || type === 'remove' ) && messages[ type + 'Many' ];
				if ( manyKey ) {
					if ( grouped.has( type ) ) {
						continue;
					}
					const matching = group.operations.filter( ( item ) => item.type === type );
					if ( matching.length > 1 ) {
						grouped.add( type );
						const labels = matching.map( ( item ) => {
							const value = display( item[ type === 'add' ? 'after' : 'before' ], group );
							return messages.quote && group.showValues ? translate( messages.quote, value ) : value;
						} );
						const text = translate( manyKey, joinList( labels ), matching.length, label );
						if ( text ) {
							result.push( { section, text, count: matching.length } );
						}
						continue;
					}
				}
				const fallback = type === 'move' ? defaults.move : type === 'replace' && !group.showValues ? defaults.modify :
					( group.showValues && type !== 'reorder' ? defaults[ type ] + '-value' : defaults[ type ] );
				const key = messages[ type ] || fallback;
				if ( !key ) {
					continue;
				}
				const oldLabel = display( operation.before, group );
				const newLabel = display( operation.after, group );
				const params = type === 'move' ? [ newLabel, singleLine( operation.from ), singleLine( operation.to ) ] :
					type === 'reorder' ? [ label ] :
					type === 'add' ? [ newLabel, label ] :
						type === 'remove' ? [ oldLabel, label ] :
							type === 'replace' ? [ oldLabel, newLabel, label ] :
								[ newLabel, oldLabel, label ];
				const text = translate( key, ...params );
				if ( text ) {
					result.push( { section, text, count: 1 } );
				}
			}
		}
		return result;
	}

	function combine( items, separator ) {
		const sections = new Map();
		for ( const item of items ) {
			if ( !sections.has( item.section ) ) {
				sections.set( item.section, [] );
			}
			sections.get( item.section ).push( item.text );
		}
		return Array.from( sections, ( [ section, texts ], index ) =>
			( section ? ( index === 0 ? '/* ' + section + ' */ ' : section + ': ' ) : '' ) + texts.join( separator )
		).join( separator );
	}

	format.join = function ( automatic, manual, separator ) {
		return [ automatic, manual ].filter( ( value ) => value !== '' ).join( separator );
	};

	/**
	 * Produce one bounded automatic comment, reserving room for manual text.
	 * Never shorten the manual text or cut an automatic operation in half.
	 * The result includes the automatic substring so the editor can keep
	 * ownership of automatic and manual text distinct.
	 */
	format.render = function ( groups, options = {}, translate = mw.msg, joinList = ( values ) => values.join( ', ' ) ) {
		const manual = typeof options.manual === 'string' ? options.manual : '';
		const separator = typeof options.separator === 'string' && options.separator !== '' ? options.separator : ' + ';
		const limit = Number.isSafeInteger( options.limit ) && options.limit > 0 ? options.limit : 500;
		const items = entries( groups, translate, joinList );
		const accepted = [];
		let omitted = 0;
		const fits = ( automatic ) => format.join( automatic, manual, separator ).length <= limit;
		for ( const item of items ) {
			accepted.push( item );
			if ( !fits( combine( accepted, separator ) ) ) {
				accepted.pop();
				omitted += item.count;
			}
		}

		let automatic = combine( accepted, separator );
		if ( omitted ) {
			// Indicate omissions when space permits, dropping a complete
			// operation if necessary to fit the localized omission notice.
			while ( true ) {
				const notice = translate( 'pf-summary-net-omitted', omitted );
				const candidate = format.join( automatic, notice, separator );
				if ( fits( candidate ) ) {
					automatic = candidate;
					break;
				}
				if ( !accepted.length ) {
					automatic = '';
					break;
				}
				omitted += accepted.pop().count;
				automatic = combine( accepted, separator );
			}
		}
		return { automatic, text: format.join( automatic, manual, separator ), omitted };
	};
}( mediaWiki ) );
