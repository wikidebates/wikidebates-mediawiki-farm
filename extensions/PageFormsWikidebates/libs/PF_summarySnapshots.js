/** Declarative snapshots of actual PageForms field values and model instances. */
( function ( $, mw ) {
	'use strict';

	const snapshots = mw.pageFormsSummarySnapshots = {};
	const identities = new WeakMap();
	let nextIdentity = 0;
	const controls = 'input, select, textarea';
	const inactive = '.multipleTemplateStarter, .pf-removed-instance, .hiddenByPF';
	const metadata = new Set( [ 'wpSummary', 'wpMinoredit', 'wpWatchthis' ] );

	function identity( node ) {
		if ( !identities.has( node ) ) {
			identities.set( node, ++nextIdentity );
		}
		return identities.get( node );
	}

	function eligible( element ) {
		return mw.pageFormsEditState.isField( element ) && !metadata.has( element.name ) &&
			!$( element ).closest( inactive ).length &&
			( !element.disabled || $( element ).hasClass( 'visualeditor' ) );
	}

	function fields( $scope, selector ) {
		if ( !selector ) {
			return mw.pageFormsEditState.fields( $scope ).filter( function () { return eligible( this ); } );
		}
		const $matches = $scope.find( selector ).addBack( selector );
		return $matches.filter( controls ).add( $matches.find( controls ) ).filter( function () {
			return eligible( this );
		} );
	}

	function rawValues( field, delimiter ) {
		// Read submitted source values, not the editor HTML or the displayed
		// autocomplete label. VisualEditor synchronizes source before saving.
		const read = mw.pageFormsEditState.read( field, false );
		if ( field.type === 'checkbox' || field.type === 'radio' ) {
			return read.checked ? [ read.value ] : [];
		}
		if ( Array.isArray( read ) ) {
			return read.filter( ( value ) => value !== '' && value !== null );
		}
		if ( read === null || read === undefined || read === '' ) {
			return [];
		}
		if ( typeof delimiter === 'string' && delimiter !== '' && typeof read === 'string' ) {
			return read.split( delimiter ).map( ( value ) => value.trim() ).filter( ( value ) => value !== '' );
		}
		return [ read ];
	}

	function itemLabel( field, value, rule ) {
		if ( rule.useOptionLabels && field.tagName === 'SELECT' ) {
			const option = Array.from( field.selectedOptions ).find( ( item ) => item.value === value );
			if ( option ) {
				return option.textContent;
			}
		}
		return value;
	}

	function records( $fields, rule ) {
		const result = [];
		$fields.each( function () {
			for ( const value of rawValues( this, rule.delimiter ) ) {
				result.push( { value, label: itemLabel( this, value, rule ) } );
			}
		} );
		return result;
	}

	function oneValue( $fields, rule ) {
		// An ambiguous selector is not a license to silently pick a field.
		if ( !$fields.length ) {
			return undefined;
		}
		if ( $fields.length > 1 ) {
			const first = $fields[ 0 ];
			if ( first.type !== 'radio' || !$fields.toArray().every( ( field ) =>
				field.type === 'radio' && field.name === first.name
			) ) {
				return undefined;
			}
		}
		const values = records( $fields, rule );
		return values.length > 1 ? undefined : ( values.length ? values[ 0 ].value : null );
	}

	function ownFields( $instance, selector ) {
		return fields( $instance, selector ).filter( function () {
			return $( this ).closest( '.multipleTemplateInstance' )[ 0 ] === $instance[ 0 ];
		} );
	}

	function nameOf( element ) {
		// Match the draft name convention; PageForms adds a/b instance
		// indices to control names. Those indices are not saved content.
		const normalize = ( name ) => name.replace( /^([^\[]+)\[(?:num|\d+[ab])\]/, '$1' );
		const submitted = normalize( element.name );
		const original = normalize( $( element ).attr( 'origname' ) || element.name );
		return element.type === 'select-multiple' && submitted === original + '[]' ? submitted : original;
	}

	function activeLists( $scope ) {
		return $scope.find( '.multipleTemplateList' ).filter( function () {
			return !$( this ).closest( inactive ).length;
		} );
	}

	function content( $instance, rule, depth, quota ) {
		if ( depth > 16 || --quota.remaining < 0 ) {
			throw new Error( 'Summary snapshot exceeds the instance limit' );
		}
		const values = new Map();
		const ignored = new Set( rule.ignoreFields || [] );
		ownFields( $instance ).each( function () {
			const name = nameOf( this );
			if ( ignored.has( name ) ) {
				return;
			}
			if ( !values.has( name ) ) {
				values.set( name, [] );
			}
			values.get( name ).push( ...rawValues( this ) );
		} );
		const nested = activeLists( $instance ).filter( function () {
			return $( this ).closest( '.multipleTemplateInstance' )[ 0 ] === $instance[ 0 ];
		} ).map( function () {
			return { instances: $( this ).children( '.multipleTemplateInstance' ).filter( function () {
				return !$( this ).closest( inactive ).length;
			} ).map( function () {
				return content( $( this ), rule, depth + 1, quota );
			} ).get() };
		} ).get();
		return {
			fields: Array.from( values ).sort( ( a, b ) => a[ 0 ] < b[ 0 ] ? -1 : ( a[ 0 ] > b[ 0 ] ? 1 : 0 ) ),
			nested
		};
	}

	function instances( $list, rule, quota ) {
		return $list.children( '.multipleTemplateInstance' ).filter( function () {
			return !$( this ).closest( inactive ).length;
		} ).map( function () {
			const $instance = $( this );
			const record = {
				id: identity( this ),
				value: content( $instance, rule, 0, quota )
			};
			if ( rule.keySelector ) {
				record.key = oneValue( ownFields( $instance, rule.keySelector ), {} );
			}
			if ( rule.labelSelector ) {
				const labels = records( ownFields( $instance, rule.labelSelector ), rule );
				if ( labels.length === 1 ) {
					record.label = labels[ 0 ].label;
				}
			}
			if ( record.label === undefined && record.key !== undefined && record.key !== null ) {
				record.label = record.key;
			}
			return record;
		} ).get();
	}

	/**
	 * Capture only declared fields/lists, never the editable comment or
	 * widget interaction history. Each list has a separate identity, so
	 * repeated or nested lists cannot be accidentally compared together.
	 * An absent or ambiguous scalar/group is not assumed to be empty.
	 */
	snapshots.capture = function ( $form, rules ) {
		const ruleIds = new Set();
		for ( const rule of rules ) {
			if ( !rule || typeof rule.id !== 'string' || !rule.id || ruleIds.has( rule.id ) ||
				![ 'scalar', 'collection', 'instances' ].includes( rule.kind ) ||
				typeof rule.selector !== 'string' || !rule.selector ||
				typeof rule.label !== 'string' || !rule.label ) {
				throw new TypeError( 'Invalid net summary rule' );
			}
			ruleIds.add( rule.id );
		}
		const result = [];
		const quota = { remaining: 10000 };
		for ( const rule of rules ) {
			if ( rule.kind === 'instances' ) {
				activeLists( $form ).filter( rule.selector ).each( function () {
					result.push( { rule: rule.id, scope: identity( this ), value: instances( $( this ), rule, quota ) } );
				} );
				continue;
			}
			const $fields = fields( $form, rule.selector );
			if ( !$fields.length ) {
				continue;
			}
			const value = rule.kind === 'scalar' ? oneValue( $fields, rule ) : records( $fields, rule );
			if ( value !== undefined ) {
				result.push( { rule: rule.id, scope: 0, value } );
			}
		}
		return result;
	};

	snapshots.compare = function ( before, after, rules ) {
		const key = ( item ) => JSON.stringify( [ item.rule, item.scope ] );
		const previous = new Map( before.map( ( item ) => [ key( item ), item ] ) );
		const byRule = new Map( rules.map( ( rule ) => [ rule.id, rule ] ) );
		const result = [];
		for ( const current of after ) {
			const old = previous.get( key( current ) );
			const rule = byRule.get( current.rule );
			if ( !old || !rule ) {
				continue;
			}
			const operations = rule.kind === 'scalar' ?
				mw.pageFormsSummaryDiff.scalar( old.value, current.value, rule ) :
				mw.pageFormsSummaryDiff.collection( old.value, current.value, rule );
			if ( operations.length ) {
				result.push( Object.assign( {}, rule, { operations } ) );
			}
		}
		return result;
	};
}( jQuery, mediaWiki ) );
