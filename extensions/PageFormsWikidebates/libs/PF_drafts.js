/** Local recovery drafts. Structured user values only; never tokens or form HTML. */
( function ( $, mw ) {
	'use strict';

	const drafts = mw.pageFormsDrafts = { categoryWireVersion: 2 };
	const ttl = 7 * 24 * 60 * 60 * 1000;
	const maxBytes = 1024 * 1024;
	const maxInstances = 500;
	const maxDepth = 6;
	const receiptName = 'pfDraftSaved';
	const receiptPattern = /^[0-9a-f]{32}$/;

	// A normal form POST navigates away. A short, bounded host-only receipt
	// confirms only the submitted snapshot, never a newer local edit.
	function receipts() {
		const cookie = document.cookie.split( ';' ).map( ( value ) => value.trim() )
			.find( ( value ) => value.startsWith( receiptName + '=' ) );
		try {
			return new Set( cookie ? decodeURIComponent( cookie.slice( receiptName.length + 1 ) )
				.split( ',' ).filter( ( value ) => receiptPattern.test( value ) ).slice( -16 ) : [] );
		} catch ( error ) {
			return new Set();
		}
	}

	function consumeReceipts( consumed ) {
		if ( !consumed.size ) {
			return;
		}
		const remaining = Array.from( receipts() ).filter( ( value ) => !consumed.has( value ) );
		document.cookie = receiptName + '=' + encodeURIComponent( remaining.join( ',' ) ) +
			'; Path=/; SameSite=Lax; Max-Age=' + ( remaining.length ? ttl / 1000 : 0 ) +
			( location.protocol === 'https:' ? '; Secure' : '' );
	}

	drafts.prepareNavigation = function ( $form, submitter ) {
		const controller = $form.data( 'pfDraftController' );
		return controller && submitter && submitter.name === 'wpSave' ? controller.prepareNavigation() : $();
	};

	function bounded( operation ) {
		let timer;
		return Promise.race( [ Promise.resolve().then( operation ), new Promise( ( resolve, reject ) => {
			timer = setTimeout( () => reject( new Error( 'Draft operation timed out' ) ), 30000 );
		} ) ] ).finally( () => clearTimeout( timer ) );
	}

	function nameOf( field ) {
		const normalize = ( name ) => name.replace( /^([^\[]+)\[(?:num|\d+[ab])\]/, '$1' );
		const name = normalize( $( field ).attr( 'origname' ) || field.name || '' );
		const submitted = normalize( field.name || '' );
		// The PHP-rendered tokens input omits [] from origName, while
		// addInstance() retains it. Keep the actual list name in both cases.
		return field.type === 'select-multiple' && submitted === name + '[]' ? submitted : name;
	}

	function matchesFieldName( field, savedName ) {
		const name = nameOf( field );
		if ( savedName === name ) {
			return true;
		}
		// Recover older drafts with the missing list suffix, but only for
		// a real multiple select with the exact same submitted field name.
		return field.type === 'select-multiple' && name.endsWith( '[]' ) &&
			( field.name || '' ).replace( /^([^\[]+)\[(?:num|\d+[ab])\]/, '$1' ) === name &&
			savedName === name.slice( 0, -2 );
	}

	function ownFields( $scope, starter = false ) {
		let $fields = $scope.find( 'input, select, textarea' ).filter( function () {
			return mw.pageFormsEditState.isField( this, starter ) && !this.readOnly;
		} );
		$fields = $fields.filter( function () {
			const instance = $( this ).closest( '.multipleTemplateInstance, .multipleTemplateStarter' )[ 0 ];
			return $scope.is( '.multipleTemplateInstance, .multipleTemplateStarter' ) ? instance === $scope[ 0 ] : !instance;
		} );
		return $fields;
	}

	function ownGroups( $scope ) {
		return $scope.find( '.multipleTemplateWrapper' ).filter( function () {
			const instance = $( this ).closest( '.multipleTemplateInstance, .multipleTemplateStarter' )[ 0 ];
			return $scope.is( '.multipleTemplateInstance, .multipleTemplateStarter' ) ? instance === $scope[ 0 ] : !instance;
		} );
	}

	function listOf( $group ) {
		return $group.find( '.multipleTemplateList' ).filter( function () {
			return $( this ).closest( '.multipleTemplateWrapper' )[ 0 ] === $group[ 0 ];
		} ).first();
	}

	// Old tokens stored display labels as option values. Do not silently restore
	// them into canonical inputs. Existing draft recovery keeps incompatible
	// records exportable, rather than deleting or guessing their contents.
	function categoryMarker( element ) {
		const match = /^(.*)\[([^\[\]]+)\](?:\[\])?$/.exec( element.name || '' );
		if ( !match ) { return null; }
		const expected = match[1] + '[map_field][' + match[2] + ']';
		const marker = element.form && element.form.elements.namedItem( expected );
		return marker && marker.name === expected && marker.type === 'hidden' ? marker : null;
	}

	function categoryValueProtocol( element ) {
		const field = $( element );
		if ( element.tagName !== 'SELECT' || field.attr( 'autocompletedatatype' ) !== 'category' ||
			!field.is( '.pfTokens, .pfComboBox' ) || field.attr( 'data-wd-category-title' ) !== 'v2' ) {
			return undefined;
		}
		const marker = categoryMarker( element );
		if ( !marker ) { return 'unconfirmed-v2'; }
		if ( marker.value === 'wd-category-title-v2' ||
			( /^wd-category-pending-v2:[a-f0-9]{64}$/.test( marker.value ) && !field.data( 'select2' ) ) ) {
			return 'v2';
		}
		return 'unconfirmed-v2';
	}

	drafts.capture = function ( $scope, depth = 0, quota = { remaining: maxInstances } ) {
		if ( depth > maxDepth ) {
			throw new Error( 'Draft nesting limit' );
		}
		return {
			fields: ownFields( $scope ).map( function () {
				const result = { name: nameOf( this ), type: this.type, value: mw.pageFormsEditState.read( this, false ) };
				const wire = categoryValueProtocol( this );
				if ( wire !== undefined ) { result.categoryValueProtocol = wire; }
				if ( this.tagName === 'SELECT' ) {
					result.options = $( this ).find( 'option:selected' ).map( function () {
						return { value: this.value, label: this.textContent };
					} ).get();
				}
				return result;
			} ).get(),
			groups: ownGroups( $scope ).map( function () {
				const $list = listOf( $( this ) );
				const $items = $list.children( '.multipleTemplateInstance' );
				if ( $items.length > maxInstances || $items.length > quota.remaining ) {
					throw new Error( 'Draft instance limit' );
				}
				quota.remaining -= $items.length;
				return { instances: $items.map( function () { return drafts.capture( $( this ), depth + 1, quota ); } ).get() };
			} ).get()
		};
	};

	function treeElement( element ) {
		const $field = $( element );
		return element.type === 'hidden' && $field.hasClass( 'PFTree_data' ) ?
			$field.prev( '.pfTreeInput' ) : $();
	}

	function treeChoices( $tree ) {
		const params = JSON.parse( $tree.attr( 'params' ) || 'null' );
		const source = JSON.parse( $tree.attr( 'data' ) || 'null' );
		if ( !params || !Array.isArray( source ) || typeof params.delimiter !== 'string' || !params.delimiter ) {
			throw new Error( 'Invalid tree schema' );
		}
		const labels = new Map();
		let remaining = 2500;
		function visit( nodes, depth ) {
			if ( depth > 30 || !Array.isArray( nodes ) ) {
				throw new Error( 'Invalid tree depth' );
			}
			nodes.forEach( ( node ) => {
				if ( !node || typeof node.text !== 'string' || --remaining < 0 ) {
					throw new Error( 'Invalid tree node' );
				}
				labels.set( node.text, ( labels.get( node.text ) || 0 ) + 1 );
				if ( node.children !== undefined ) {
					visit( node.children, depth + 1 );
				}
			} );
		}
		visit( source, 0 );
		return { params, labels };
	}

	function ratingElement( element ) {
		const $field = $( element );
		return element.type === 'hidden' && $field.parent().hasClass( 'pfRatingWrapper' ) ?
			$field.siblings( '.pfRating' ).first() : $();
	}

	function validateField( element, saved ) {
		if ( !saved || saved.type !== element.type || !matchesFieldName( element, saved.name ) ) {
			throw new Error( 'Form field schema changed' );
		}
		if ( element.type === 'hidden' ) {
			const $rating = ratingElement( element );
			if ( $rating.length ) {
				const max = Number( $rating.attr( 'data-numstars' ) || 5 );
				const value = saved.value === '' ? 0 : Number( saved.value );
				const step = $rating.is( '[data-allows-half]' ) ? 2 : 1;
				if ( typeof saved.value !== 'string' || !Number.isFinite( value ) ||
					!Number.isFinite( max ) || max <= 0 || value < 0 || value > max ||
					!Number.isInteger( value * step ) ) {
					throw new Error( 'Invalid rating value' );
				}
			} else {
				const $tree = treeElement( element );
				if ( !$tree.length || typeof saved.value !== 'string' ) {
					throw new Error( 'This widget requires manual draft recovery' );
				}
				const choices = treeChoices( $tree );
				const values = saved.value === '' ? [] : saved.value.split( choices.params.delimiter );
				if ( ( !choices.params.multiple && values.length > 1 ) ||
					values.some( ( value ) => choices.labels.get( value ) !== 1 ) ||
					new Set( values ).size !== values.length ) {
					// Ambiguous names, renamed nodes and invalid values stay export-only.
					throw new Error( 'Draft tree selection cannot be restored safely' );
				}
			}
		}
		if ( element.type === 'checkbox' || element.type === 'radio' ) {
			if ( !saved.value || typeof saved.value.checked !== 'boolean' || saved.value.value !== element.value ) {
				throw new Error( 'Choice schema changed' );
			}
		} else if ( typeof saved.value !== 'string' && saved.value !== null &&
			!( Array.isArray( saved.value ) && saved.value.every( ( value ) => typeof value === 'string' ) ) ) {
			throw new Error( 'Invalid saved value' );
		}
		if ( element.tagName === 'SELECT' ) {
			const wire = categoryValueProtocol( element );
			if ( wire !== saved.categoryValueProtocol || wire === 'unconfirmed-v2' ) {
				throw new Error( 'Category draft value protocol changed; manual recovery required' );
			}
			if ( !Array.isArray( saved.options ) || !saved.options.every( ( option ) => option && typeof option.value === 'string' && typeof option.label === 'string' ) ) {
				throw new Error( 'Invalid saved choices' );
			}
			if ( !$( element ).is( '.pfTokens, .pfComboBox' ) ) {
				const available = Array.from( element.options ).map( ( option ) => option.value );
				const values = Array.isArray( saved.value ) ? saved.value : [ saved.value ];
				if ( values.some( ( value ) => value !== null && !available.includes( value ) ) ) {
					throw new Error( 'An enum choice is no longer available' );
				}
			}
		}
	}

	// Preflight the entire tree before modifying a single value. New instances
	// are validated against the current server-rendered starter, never saved HTML.
	drafts.validate = function ( $scope, saved, depth = 0, starter = false, quota = { remaining: maxInstances } ) {
		if ( depth > maxDepth || !saved || !Array.isArray( saved.fields ) || !Array.isArray( saved.groups ) ) {
			throw new Error( 'Invalid draft shape' );
		}
		const $fields = ownFields( $scope, starter );
		const $groups = ownGroups( $scope );
		if ( $fields.length !== saved.fields.length || $groups.length !== saved.groups.length ) {
			throw new Error( 'Form schema changed' );
		}
		$fields.each( function ( index ) { validateField( this, saved.fields[ index ] ); } );
		$groups.each( function ( index ) {
			const $list = listOf( $( this ) );
			const group = saved.groups[ index ];
			const maximum = Number( $list.attr( 'maximumInstances' ) ) || maxInstances;
			if ( !group || !Array.isArray( group.instances ) ||
				group.instances.length > Math.min( maxInstances, maximum ) || group.instances.length > quota.remaining ) {
				throw new Error( 'Draft exceeds instance limit' );
			}
			const $items = $list.children( '.multipleTemplateInstance' );
			const $starter = $list.children( '.multipleTemplateStarter' ).first();
			if ( group.instances.length > $items.length && !$( this ).find( '.multipleTemplateAdder' ).length ) {
				throw new Error( 'Form does not allow new instances' );
			}
			if ( group.instances.length < $items.length && $items.slice( group.instances.length ).filter( function () { return !$( this ).find( '.removeButton' ).length; } ).length ) {
				throw new Error( 'Form does not allow removing instances' );
			}
			quota.remaining -= group.instances.length;
			group.instances.forEach( ( instance, i ) => {
				const $target = $items.eq( i );
				if ( !$target.length && !$starter.length ) {
					throw new Error( 'No starter for missing instance' );
				}
				drafts.validate( $target.length ? $target : $starter, instance, depth + 1, !$target.length, quota );
			} );
		} );
	};

	function replaceEditor( $field ) {
		const target = $field.data( 'veForAllTarget' );
		if ( !target ) {
			return;
		}
		if ( typeof $.fn.getVEInstances === 'function' ) {
			const editors = $.fn.getVEInstances();
			for ( let i = editors.length - 1; i >= 0; i-- ) {
				if ( editors[ i ].$node && editors[ i ].$node[ 0 ] === $field[ 0 ] ) {
					editors.splice( i, 1 );
				}
			}
		}
		if ( typeof target.destroy === 'function' ) {
			target.destroy();
		}
		$field.removeData( 'veForAllTarget veForAllInitializing' ).removeClass( 've-for-all-waiting-for-update' ).prop( 'disabled', false ).show();
	}

	function applyScope( $scope, saved, changedFields ) {
		ownFields( $scope ).each( function ( index ) {
			const $field = $( this );
			const item = saved.fields[ index ];
			// A restored value may differ from the server's pending digest even
			// if the widget has never been initialized (offscreen / new instance).
			if ( item.categoryValueProtocol === 'v2' &&
				JSON.stringify( $field.val() ) !== JSON.stringify( item.value ) ) {
				$field.data( 'wdCategoryDraftRestored', true );
			}
			replaceEditor( $field );
			if ( this.type === 'checkbox' || this.type === 'radio' ) {
				$field.prop( 'checked', item.value.checked );
			} else {
				if ( this.tagName === 'SELECT' ) {
					item.options.forEach( ( option ) => {
						let $option = $field.find( 'option' ).filter( function () { return this.value === option.value; } ).first();
						if ( !$option.length ) {
							$option = $( new Option( option.label, option.value ) ).appendTo( $field );
						}
						if ( $field.hasClass( 'pfTokens' ) ) {
							$option.appendTo( $field );
						}
					} );
				}
				$field.val( item.value );
				const $tree = treeElement( this );
				if ( $tree.length ) {
					const choices = treeChoices( $tree );
					choices.params.cur_value = item.value;
					$tree.attr( 'params', JSON.stringify( choices.params ) );
					const widget = $tree.data( 'jstree' );
					if ( widget && typeof widget.get_json === 'function' &&
						typeof widget.deselect_all === 'function' && typeof widget.select_node === 'function' ) {
						const nodes = widget.get_json( '#', { flat: true } );
						const values = item.value === '' ? [] : item.value.split( choices.params.delimiter );
						widget.deselect_all( true );
						values.forEach( ( label ) => {
							const node = nodes.find( ( candidate ) => candidate.text === label );
							widget.select_node( node.id, true, true );
						} );
					}
				}
				const $rating = ratingElement( this );
				if ( $rating.length ) {
					$rating.attr( 'data-curvalue', item.value );
					if ( $rating.data( 'rateYo' ) && typeof $.fn.rateYo === 'function' ) {
						$rating.rateYo( 'rating', Number( item.value || 0 ) );
					}
				}
				if ( $field.hasClass( 'pfComboBox' ) ) {
					$field.attr( { 'data-value': item.value || '', 'data-label': $field.find( 'option:selected' ).text() } );
				}
			}
			changedFields.push( this );
		} );
		ownGroups( $scope ).each( function ( index ) {
			const $group = $( this );
			const $list = listOf( $group );
			const data = saved.groups[ index ].instances;
			$list.children( '.multipleTemplateInstance' ).slice( data.length ).each( function () {
				mw.pageFormsInstances.dispose( $( this ) );
			} );
			while ( $list.children( '.multipleTemplateInstance' ).length < data.length ) {
				const $adder = $group.find( '.multipleTemplateAdder' ).filter( function () {
					return $( this ).closest( '.multipleTemplateWrapper' )[ 0 ] === $group[ 0 ];
				} ).first();
				const added = $adder.addInstance( false );
				if ( !added || !added.length ) {
					throw new Error( 'Could not restore a new instance' );
				}
			}
			$list.children( '.multipleTemplateInstance' ).each( function ( i ) { applyScope( $( this ), data[ i ], changedFields ); } );
		} );
	}

	drafts.restore = function ( $form, saved, summaryOwnership ) {
		drafts.validate( $form, saved );
		const changedFields = [];
		$form.data( 'pfRestoringDraft', true );
		try {
			applyScope( $form, saved, changedFields );
			changedFields.forEach( ( element ) => $( element ).trigger( 'change' ) );
			if ( mw.pageFormsSummary ) {
				mw.pageFormsSummary.restoreDraft( $form, summaryOwnership );
			}
		} finally {
			$form.removeData( 'pfRestoringDraft' );
			mw.pageFormsInstances.update( $form );
			mw.pageFormsInitializeWidgets( $form );
			if ( typeof $.fn.applyVisualEditor === 'function' ) {
				$form.find( '.visualeditor' ).not( '.multipleTemplateStarter .visualeditor' ).applyVisualEditor();
			}
			mw.pageFormsEditState.touch( $form );
		}
	};

	// Called by shared form preparation before serialization. Only changed
	// restored canonical fields need initialization; untouched lazy fields
	// keep their pending digest and incur no widget or autocomplete work.
	drafts.prepareCategoryFields = async function ( $form ) {
		const fields = $form.find( 'select[data-wd-category-title="v2"]' ).filter( function () {
			return $( this ).data( 'wdCategoryDraftRestored' ) && !this.disabled &&
				!$( this ).closest( '.multipleTemplateStarter, .pf-removed-instance' ).length;
		} ).get();
		await Promise.all( fields.map( async ( element ) => {
			let marker = categoryMarker( element );
			if ( marker && marker.value === 'wd-category-title-v2' ) {
				return;
			}
			if ( !marker || !mw.pageFormsLazyWidgets || typeof mw.pageFormsLazyWidgets.run !== 'function' ) {
				throw new Error( 'Canonical category draft field is not ready' );
			}
			await mw.pageFormsLazyWidgets.run( element );
			marker = categoryMarker( element );
			if ( !marker || marker.value !== 'wd-category-title-v2' ) {
				throw new Error( 'Canonical category draft field is not ready' );
			}
		} ) );
	};

	function parseRecord( text, identity, context ) {
		if ( !text || text.length > maxBytes ) {
			return null;
		}
		try {
			const record = JSON.parse( text );
			return record.version === 1 && record.identity === identity && record.context === context &&
				Number.isFinite( record.time ) && Date.now() - record.time < ttl && record.time <= Date.now() + 60000 &&
				record.data && typeof record.data === 'object' ? record : null;
		} catch ( error ) {
			return null;
		}
	}

	// Compare actual values and instance order, not rendered HTML,
	// transient instance IDs or option display labels. Unknown shapes stay
	// recoverable. Only ignore publication metadata for a newer revision.
	function sameValues( left, right, ignoreMetadata = false, depth = 0 ) {
		if ( depth > maxDepth || !left || !right || !Array.isArray( left.fields ) ||
			!Array.isArray( right.fields ) || !Array.isArray( left.groups ) || !Array.isArray( right.groups ) ) {
			return false;
		}
		const metadata = new Set( [ 'wpSummary', 'wpMinoredit', 'wpWatchthis' ] );
		const fields = ( scope ) => scope.fields.filter( ( field ) =>
			!( ignoreMetadata && depth === 0 && field && metadata.has( field.name ) ) );
		const a = fields( left );
		const b = fields( right );
		return a.length === b.length && left.groups.length === right.groups.length &&
			a.every( ( field, i ) => field && b[ i ] && field.name === b[ i ].name &&
				field.type === b[ i ].type && JSON.stringify( field.value ) === JSON.stringify( b[ i ].value ) ) &&
			left.groups.every( ( group, i ) => {
				const other = right.groups[ i ];
				return group && other && Array.isArray( group.instances ) && Array.isArray( other.instances ) &&
					group.instances.length === other.instances.length && group.instances.every( ( instance, j ) =>
						sameValues( instance, other.instances[ j ], false, depth + 1 ) );
			} );
	}

	drafts.bind = function ( $form ) {
		const context = mw.config.get( 'wgPageFormsDraftContext' );
		if ( !$form.length || $form.data( 'pfDraftController' ) || !context || !context.enabled || !context.form ) {
			return;
		}
		const identity = JSON.stringify( [ context.wiki, context.user ] );
		const prefix = 'pageforms-draft-v1:' + encodeURIComponent( identity ) + ':';
		const enabledKey = prefix + 'enabled';
		const id = ( window.crypto && window.crypto.randomUUID ) ? window.crypto.randomUUID() : Date.now() + '-' + Math.random().toString( 36 ).slice( 2 );
		const key = prefix + id;
		let contextKey = JSON.stringify( [ context.form, context.target ] );
		let baseRevision = Number( context.targetRevision );
		let offer;
		let adopted;
		let recoveryNotice;
		let recoveryFailed = false;
		let timer;
		let pending = false;
		let pendingSave;
		let recovering = false;
		let enabled = false;
		let generation = 0;
		let lastPayload;
		const accountEnabled = context.accountEnabled !== false;
		const defaultEnabled = Number( context.user ) > 0 && accountEnabled;
		const $panel = $( '<div>' ).addClass( 'pf-drafts' ).prop( 'hidden', true ).prependTo( $form );
		const $title = $( '<strong>' ).addClass( 'pf-draft-heading' )
			.text( mw.msg( 'pf-draft-title' ) ).prop( 'hidden', true ).appendTo( $panel );
		const $status = $( '<div>' ).addClass( 'pf-draft-message' ).attr( 'role', 'status' ).appendTo( $panel );
		const $actions = $( '<div>' ).addClass( 'pf-draft-recovery' ).prop( 'hidden', true ).appendTo( $panel );
		const $toggle = $( '<input>' ).attr( 'type', 'checkbox' );
		const $settings = $( '<label>' ).append( $toggle, document.createTextNode( mw.msg( 'pf-draft-enable' ) ) )
			.prop( 'hidden', true ).appendTo( $panel );
		const visibleMessages = new Set( [ 'pf-draft-found', 'pf-draft-storage-error', 'pf-draft-reload', 'pf-draft-restore-error', 'pf-draft-browser-disabled' ] );

		function message( keyName ) {
			const visibleKey = visibleMessages.has( keyName ) ? keyName :
				( offer ? recoveryNotice || 'pf-draft-found' : ( $settings.prop( 'hidden' ) ? null : 'pf-draft-browser-disabled' ) );
			$title.prop( 'hidden', !offer );
			const text = visibleKey ? mw.msg( visibleKey ) : '';
			if ( $status.text() !== text ) {
				$status.text( text );
			}
			$status.prop( 'hidden', !visibleKey );
			$actions.prop( 'hidden', !offer );
			$actions.find( '.pf-draft-export' ).prop( 'hidden', !recoveryFailed );
			$panel.prop( 'hidden', !visibleKey && !offer && $settings.prop( 'hidden' ) );
		}

		function removeSnapshot( snapshot ) {
			// A different tab can have updated this record since it was offered.
			// Never deliberately delete a newer value using an old snapshot.
			if ( snapshot && localStorage.getItem( snapshot.key ) === snapshot.text ) {
				localStorage.removeItem( snapshot.key );
			}
		}

		function closeOffer() {
			offer = undefined;
			recoveryNotice = undefined;
			recoveryFailed = false;
			$actions.empty();
			message( 'pf-draft-cleared' );
		}
		function storageError() {
			message( 'pf-draft-storage-error' );
		}
		function clearOwn() {
			localStorage.removeItem( key );
			lastPayload = undefined;
		}
		function unsyncedEditors() {
			return mw.pageFormsEditState.fields( $form ).filter( 'textarea.visualeditor' ).toArray().some( ( element ) => {
				const $field = $( element );
				const target = $field.data( 'veForAllTarget' );
				return $field.hasClass( 've-for-all-waiting-for-update' ) ||
					$field.data( 'veForAllPendingPromise' ) || $field.data( 'veForAllInitializing' ) ||
					( target && target.pendingUpdatePromise );
			} );
		}
		function summaryOwnership() {
			return mw.pageFormsSummary ? mw.pageFormsSummary.draftState( $form ) : undefined;
		}

		function put( data, receipt ) {
			const summary = summaryOwnership();
			const payload = JSON.stringify( { context: contextKey, baseRevision, formRevision: context.formRevision, data, summary } );
			if ( !receipt && payload === lastPayload && localStorage.getItem( key ) !== null ) {
				if ( adopted ) {
					removeSnapshot( adopted );
					adopted = undefined;
				}
				message( 'pf-draft-saved' );
				return;
			}
			const value = JSON.stringify( {
				version: 1, identity, context: contextKey, time: Date.now(),
				baseRevision, formRevision: context.formRevision, data, receipt, summary
			} );
			if ( value.length * 2 > maxBytes ) {
				throw new Error( 'Draft size limit' );
			}
			localStorage.setItem( key, value );
			lastPayload = payload;
			if ( adopted ) {
				removeSnapshot( adopted );
				adopted = undefined;
			}
			message( 'pf-draft-saved' );
		}

		function prepareNavigation() {
			if ( !enabled || recovering || unsyncedEditors() || !mw.pageFormsEditState.isDirty( $form ) ||
				!window.crypto || typeof window.crypto.getRandomValues !== 'function' ) {
				return $();
			}
			try {
				const receipt = Array.from( window.crypto.getRandomValues( new Uint8Array( 16 ) ),
					( value ) => value.toString( 16 ).padStart( 2, '0' ) ).join( '' );
				put( drafts.capture( $form ), receipt );
				return $( '<input>' ).attr( { type: 'hidden', name: 'pfDraftAck', value: receipt } ).appendTo( $form );
			} catch ( error ) {
				// Draft storage must never block publication.
				storageError();
				return $();
			}
		}

		function save() {
			if ( pendingSave ) {
				return pendingSave;
			}
			pendingSave = saveOnce().finally( () => { pendingSave = undefined; } );
			return pendingSave;
		}

		async function saveOnce() {
			clearTimeout( timer );
			if ( !enabled || recovering || pending || $form.data( 'pfRestoringDraft' ) || $form.data( 'pfSubmissionPending' ) ) {
				return;
			}
			if ( !mw.pageFormsEditState.isDirty( $form ) ) {
				try { clearOwn(); message( 'pf-draft-cleared' ); } catch ( error ) { storageError(); }
				return;
			}
			pending = true;
			const started = generation;
			try {
				// Only dirty VEForAll fields need conversion; never write editor HTML.
				await bounded( () => mw.pageFormsActivateVEFields( undefined, $form ) );
				if ( enabled && !recovering && !$form.data( 'pfSubmissionPending' ) ) {
					if ( unsyncedEditors() ) {
						throw new Error( 'VisualEditor still has unsynchronized content' );
					}
					if ( mw.pageFormsEditState.isDirty( $form ) ) {
						put( drafts.capture( $form ) );
					} else {
						clearOwn();
						message( 'pf-draft-cleared' );
					}
				}
			} catch ( error ) {
				// A newer edit will retry; otherwise keep the last complete copy.
				storageError();
			} finally {
				pending = false;
				if ( generation !== started && enabled && !recovering ) {
					schedule();
				}
			}
		}
		function schedule() {
			generation++;
			clearTimeout( timer );
			if ( enabled && !recovering ) {
				timer = setTimeout( save, 2500 );
			}
		}

		async function currentRevisions() {
			const titles = [ context.form ];
			if ( context.target ) {
				titles.push( context.target );
			}
			const response = await new mw.Api().get( { action: 'query', prop: 'info', titles: titles.join( '|' ), formatversion: 2 }, { timeout: 15000 } );
			if ( !response || response.error || !response.query || !Array.isArray( response.query.pages ) ) {
				throw new Error( 'Cannot verify current revisions' );
			}
			const find = ( title ) => response.query.pages.find( ( page ) => page.title === title );
			const form = find( context.form );
			const target = context.target ? find( context.target ) : { missing: true };
			if ( !form || !target || form.invalid || target.invalid ) {
				throw new Error( 'Cannot resolve the draft context' );
			}
			return { form: Number( form.lastrevid || 0 ), target: Number( target.lastrevid || 0 ) };
		}

		async function recover( candidate ) {
			if ( recovering || $form.data( 'pfSubmissionPending' ) ) {
				return;
			}
			recovering = true;
			$actions.find( 'button' ).prop( 'disabled', true );
			const selected = offer && ( candidate === offer.record ||
				JSON.stringify( candidate ) === offer.text ) ? offer : undefined;
			try {
				if ( pendingSave ) {
					await pendingSave;
				}
				drafts.validate( $form, candidate.data );
				const revisions = await bounded( currentRevisions );
				if ( revisions.target !== baseRevision || revisions.form !== Number( context.formRevision ) ) {
					recoveryNotice = 'pf-draft-reload';
					message( recoveryNotice );
					return;
				}
				const old = revisions.target !== Number( candidate.baseRevision ) || revisions.form !== Number( candidate.formRevision );
				if ( !window.confirm( mw.msg( old ? 'pf-draft-confirm-old' : 'pf-draft-confirm' ) ) ) {
					return;
				}
				if ( !mw.pageFormsSubmission.begin( $form ) ) {
					return;
				}
				try {
					await bounded( () => mw.pageFormsActivateVEFields( undefined, $form ) );
					if ( unsyncedEditors() ) {
						throw new Error( 'Current VisualEditor content is not synchronized' );
					}
					const hadEdits = mw.pageFormsEditState.isDirty( $form );
					// Keep a separate pre-restore recovery copy if a third-party
					// initializer throws after schema preflight. Fail closed on quota.
					const backupKey = key + '-before-restore-' + Date.now();
					const backup = JSON.stringify( { version: 1, identity, context: contextKey, time: Date.now(),
						baseRevision, formRevision: context.formRevision, data: drafts.capture( $form ), summary: summaryOwnership() } );
					if ( backup.length * 2 > maxBytes ) { throw new Error( 'Recovery backup too large' ); }
					localStorage.setItem( backupKey, backup );
					drafts.restore( $form, candidate.data, candidate.summary );
					// Preserve the previous unsaved entries after a successful
					// restore. A clean baseline needs no extra recovery copy.
					if ( !hadEdits ) {
						localStorage.removeItem( backupKey );
					}
					adopted = selected;
					closeOffer();
				} finally {
					mw.pageFormsSubmission.end( $form );
				}
			} catch ( error ) {
				// Retain the record, including when a schema no longer matches.
				recoveryNotice = 'pf-draft-restore-error';
				recoveryFailed = true;
				message( recoveryNotice );
			} finally {
				recovering = false;
				$actions.find( 'button' ).prop( 'disabled', false );
				schedule();
			}
		}

		try {
			const preference = localStorage.getItem( enabledKey );
			enabled = accountEnabled && ( preference === 'true' || ( preference === null && defaultEnabled ) );
			// Explicit previous opt-outs must not be silently reversed by the new default.
			if ( defaultEnabled && preference === 'false' ) {
				$settings.prop( 'hidden', false );
				message( 'pf-draft-browser-disabled' );
			}
			// Compare with the untouched displayed server form. Remove exact
			// duplicates only when the server confirms a published baseline.
			let displayed;
			try {
				if ( baseRevision > 0 && !mw.pageFormsEditState.isDirty( $form ) && !unsyncedEditors() ) {
					displayed = drafts.capture( $form );
				}
			} catch ( error ) { /* Keep recovery candidates. */ }
			const acknowledged = receipts();
			const consumed = new Set();
			for ( let i = localStorage.length - 1; i >= 0; i-- ) {
				const storedKey = localStorage.key( i );
				if ( !storedKey || !storedKey.startsWith( prefix ) || storedKey === enabledKey ) {
					continue;
				}
				const text = localStorage.getItem( storedKey );
				try {
					const stored = JSON.parse( text );
					const age = stored.time;
					if ( stored.version === 1 && stored.identity === identity && acknowledged.has( stored.receipt ) ) {
						localStorage.removeItem( storedKey );
						consumed.add( stored.receipt );
						continue;
					}
					if ( !Number.isFinite( age ) || Date.now() - age >= ttl ) {
						localStorage.removeItem( storedKey );
						continue;
					}
				} catch ( error ) {
					localStorage.removeItem( storedKey );
					continue;
				}
				const candidate = parseRecord( text, identity, contextKey );
				if ( !candidate ) {
					continue;
				}
				const snapshot = { key: storedKey, text, record: candidate };
				if ( displayed && Number( candidate.formRevision ) === Number( context.formRevision ) ) {
					if ( sameValues( candidate.data, displayed ) ) {
						if ( context.publishedBaseline === true && JSON.stringify( candidate.data ) === JSON.stringify( displayed ) &&
							Number( candidate.baseRevision ) <= baseRevision ) {
							removeSnapshot( snapshot );
						}
						continue;
					}
					if ( baseRevision > Number( candidate.baseRevision ) && sameValues( candidate.data, displayed, true ) ) {
						continue;
					}
				}
				if ( !offer || candidate.time > offer.record.time ) {
					offer = snapshot;
				}
			}
			consumeReceipts( consumed );
			if ( offer ) {
				$( '<button>' ).attr( 'type', 'button' ).addClass( 'pf-draft-restore' )
					.text( mw.msg( 'pf-draft-restore' ) ).appendTo( $actions )
					.on( 'click', () => { if ( offer ) { recover( offer.record ); } } );
				$( '<button>' ).attr( 'type', 'button' ).addClass( 'pf-draft-discard' )
					.text( mw.msg( 'pf-draft-discard' ) ).appendTo( $actions ).on( 'click', () => {
						if ( recovering || !offer || $form.data( 'pfSubmissionPending' ) ) {
							return;
						}
						try {
							removeSnapshot( offer );
							closeOffer();
							schedule();
						} catch ( error ) { storageError(); }
					} );
				// Export remains available only if recovery actually fails.
				$( '<button>' ).attr( 'type', 'button' ).addClass( 'pf-draft-export' )
					.prop( 'hidden', true ).text( mw.msg( 'pf-draft-export' ) )
					.appendTo( $actions ).on( 'click', () => {
						if ( !offer || !recoveryFailed ) {
							return;
						}
						const url = URL.createObjectURL( new Blob( [ JSON.stringify( offer.record.data, null, '\t' ) ], { type: 'application/json' } ) );
						const link = document.createElement( 'a' );
						link.href = url;
						link.download = 'pageforms-draft.json';
						link.click();
						setTimeout( () => URL.revokeObjectURL( url ), 1000 );
					} );
				message( 'pf-draft-found' );
			}
		} catch ( error ) { storageError(); }
		$toggle.prop( 'checked', enabled ).on( 'change', () => {
			try {
				enabled = accountEnabled && $toggle.prop( 'checked' );
				localStorage.setItem( enabledKey, String( enabled ) );
				if ( enabled ) {
					$settings.prop( 'hidden', true );
					message( 'pf-draft-saved' );
					schedule();
				} else {
					clearTimeout( timer );
					clearOwn();
					message( 'pf-draft-disabled' );
				}
			} catch ( error ) { storageError(); }
		} );
		$form.data( 'pfDraftController', { save, recover, key, prepareNavigation } );
		mw.hook( 'pf.editStateChanged' ).add( ( $changedForm ) => { if ( $changedForm[ 0 ] === $form[ 0 ] ) { schedule(); } } );
		mw.hook( 'pf.formSaved' ).add( ( $savedForm, ticket ) => {
			if ( $savedForm[ 0 ] !== $form[ 0 ] ) {
				return;
			}
			if ( ticket.result && ticket.result.target ) {
				context.target = ticket.result.target;
				baseRevision = Number( ticket.result.revision || baseRevision );
				contextKey = JSON.stringify( [ context.form, context.target ] );
			}
			try {
				// Only this tab's acknowledged draft is removed, never another tab's.
				if ( !mw.pageFormsEditState.isDirty( $form ) ) {
					clearOwn();
					if ( adopted ) {
						removeSnapshot( adopted );
						adopted = undefined;
					}
					if ( offer && sameValues( offer.record.data, drafts.capture( $form ), true ) ) {
						if ( JSON.stringify( offer.record.data ) === JSON.stringify( drafts.capture( $form ) ) ) {
							removeSnapshot( offer );
						}
						closeOffer();
					}
					message( 'pf-draft-cleared' );
				} else {
					schedule();
				}
			} catch ( error ) { storageError(); }
		} );
		$( window ).on( 'storage.pfDrafts', ( event ) => {
			const change = event.originalEvent || event;
			if ( change.key !== enabledKey ) {
				return;
			}
			enabled = accountEnabled && ( change.newValue === 'true' || ( change.newValue === null && defaultEnabled ) );
			$toggle.prop( 'checked', enabled );
			clearTimeout( timer );
			if ( enabled ) {
				$settings.prop( 'hidden', true );
				message( 'pf-draft-saved' ); schedule();
			} else {
				try { clearOwn(); } catch ( error ) { storageError(); return; }
				if ( defaultEnabled ) {
					$settings.prop( 'hidden', false );
					message( offer ? 'pf-draft-found' : 'pf-draft-browser-disabled' );
				}
			}
		} );
		$( window ).on( 'pagehide.pfDrafts', () => {
			clearTimeout( timer );
			if ( enabled && !recovering && !pending && !unsyncedEditors() ) {
				try {
					if ( mw.pageFormsEditState.isDirty( $form ) ) {
						put( drafts.capture( $form ) );
					} else {
						clearOwn();
					}
				} catch ( error ) { /* Keep the previous complete record. */ }
			}
		} );
	};
}( jQuery, mediaWiki ) );
