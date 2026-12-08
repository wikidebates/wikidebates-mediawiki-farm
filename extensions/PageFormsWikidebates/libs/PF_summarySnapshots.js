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
		const normalize = ( name ) => name.replace( /^([^\[]+)\[(?:num|\d+[ab]?)(?=\]\[)\]/, '$1' );
		const submitted = normalize( element.name );
		const original = normalize( $( element ).attr( 'origname' ) || element.name );
		return element.type === 'select-multiple' && submitted === original + '[]' ? submitted : original;
	}

	function fieldName( element, $instance, rule ) {
		const original = nameOf( element );
		const template = $instance.parent( '.multipleTemplateList' ).attr( 'data-pf-template' );
		return rule.moveGroup && template && original.startsWith( template + '[' ) ?
			original.slice( template.length ) : original;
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
			const original = nameOf( this );
			// A move family explicitly opts into comparing the same parameter
			// schema across differently named templates.
			const name = fieldName( this, $instance, rule );
			if ( ignored.has( original ) || ignored.has( name ) ) {
				return;
			}
			if ( !values.has( name ) ) {
				values.set( name, [] );
			}
			// Derived values are opted in by selector and an exact marker
			// installed by the site's field controller. Never drop a custom
			// value just because it happens to resemble another field.
			const derived = rule.derivedSelector && $( this ).is( rule.derivedSelector ) &&
				this.hasAttribute( 'data-pf-summary-derived' ) &&
				this.getAttribute( 'data-pf-summary-derived' ) === this.value;
			if ( !derived ) {
				values.get( name ).push( ...rawValues( this ) );
			}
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
			for ( const selector of rule.labelSelectors || ( rule.labelSelector ? [ rule.labelSelector ] : [] ) ) {
				const labels = records( ownFields( $instance, selector ), rule );
				if ( labels.length === 1 ) {
					record.label = labels[ 0 ].label;
					break;
				}
			}
			if ( record.label === undefined && record.key !== undefined && record.key !== null ) {
				record.label = record.key;
			}
			return record;
		} ).get().filter( ( record ) => !rule.ignoreEmptyInstances ||
			record.value.fields.some( ( entry ) => entry[ 1 ].length ) ||
			record.value.nested.some( ( entry ) => entry.instances.length ) );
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

	/**
	 * A field controller may asynchronously verify that an initially stored
	 * value was already the derived default. Normalize only the exact old
	 * value of the exact old instance and semantic key. This is not a new
	 * baseline capture: changes to every other field remain visible.
	 */
	snapshots.confirmDerivedInitial = function ( baseline, rules, element, oldValue, oldKey ) {
		if ( !element || typeof oldValue !== 'string' || !oldValue ||
			typeof oldKey !== 'string' || !oldKey ) {
			return false;
		}
		const $instance = $( element ).closest( '.multipleTemplateInstance' );
		const $list = $instance.parent( '.multipleTemplateList' );
		if ( !$instance.length || !$list.length ) {
			return false;
		}
		let changed = false;
		for ( const rule of rules ) {
			if ( rule.kind !== 'instances' || !rule.derivedSelector ||
				!$( element ).is( rule.derivedSelector ) || !$list.is( rule.selector ) ) {
				continue;
			}
			const scope = baseline.find( ( item ) => item.rule === rule.id && item.scope === identity( $list[ 0 ] ) );
			const record = scope && scope.value.find( ( item ) => item.id === identity( $instance[ 0 ] ) && item.key === oldKey );
			const name = fieldName( element, $instance, rule );
			const field = record && record.value.fields.find( ( item ) => item[ 0 ] === name );
			if ( field && field[ 1 ].length === 1 && field[ 1 ][ 0 ] === oldValue ) {
				field[ 1 ] = [];
				changed = true;
			}
		}
		return changed;
	};

	snapshots.compare = function ( before, after, rules ) {
		const key = ( item ) => JSON.stringify( [ item.rule, item.scope ] );
		const previous = new Map( before.map( ( item ) => [ key( item ), item ] ) );
		const byRule = new Map( rules.map( ( rule ) => [ rule.id, rule ] ) );
		const result = [];
		// Count identities over every comparable scope in a configured move
		// family, BEFORE inferring local replacements. A duplicate anywhere
		// makes the move ambiguous; changed payloads also remain add/remove.
		const comparable = new Set( after.filter( ( item ) => previous.has( key( item ) ) ).map( key ) );
		function inventory( items ) {
			const index = new Map();
			for ( const item of items ) {
				const rule = byRule.get( item.rule );
				if ( !rule || rule.kind !== 'instances' || !rule.moveGroup ) {
					continue;
				}
				for ( const record of item.value ) {
					if ( typeof record.key !== 'string' || !record.key ) {
						continue;
					}
					const id = JSON.stringify( [ rule.moveGroup, record.key ] );
					if ( !index.has( id ) ) {
						index.set( id, [] );
					}
					index.get( id ).push( { item, rule, record } );
				}
			}
			return index;
		}
		const oldIndex = inventory( before );
		const newIndex = inventory( after );
		const movedOld = new Set();
		const movedNew = new Set();
		const moves = new Map();
		for ( const [ id, entries ] of oldIndex ) {
			const other = newIndex.get( id );
			if ( entries.length !== 1 || !other || other.length !== 1 ) {
				continue;
			}
			const a = entries[ 0 ], b = other[ 0 ];
			if ( a.item.rule === b.item.rule || !comparable.has( key( a.item ) ) ||
				!comparable.has( key( b.item ) ) ||
				!mw.pageFormsSummaryDiff.equal( a.record.value, b.record.value ) ) {
				continue;
			}
			movedOld.add( a.record );
			movedNew.add( b.record );
			const destination = key( b.item );
			if ( !moves.has( destination ) ) {
				moves.set( destination, [] );
			}
			moves.get( destination ).push( {
				type: 'move', before: a.record, after: b.record,
				from: a.rule.moveLabel || a.rule.label, to: b.rule.moveLabel || b.rule.label
			} );
		}
		for ( const current of after ) {
			const old = previous.get( key( current ) );
			const rule = byRule.get( current.rule );
			if ( !old || !rule ) {
				continue;
			}
			const operations = rule.kind === 'scalar' ?
				mw.pageFormsSummaryDiff.scalar( old.value, current.value, rule ) :
				mw.pageFormsSummaryDiff.collection(
					old.value.filter( ( record ) => !movedOld.has( record ) ),
					current.value.filter( ( record ) => !movedNew.has( record ) ),
					rule
				);
			operations.push( ...( moves.get( key( current ) ) || [] ) );
			if ( operations.length ) {
				result.push( Object.assign( {}, rule, { operations } ) );
			}
		}
		return result;
	};
}( jQuery, mediaWiki ) );
