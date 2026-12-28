/** Literal argument display titles for the Wikidebates Page Forms fork. */
( function ( $, mw ) {
	'use strict';

	const selector = 'select.pfTokens, input.pfTokens';
	const pages = new WeakMap();
	const labels = new WeakMap();
	let initialized = false;

	function pair( page ) {
		const match = /^(Argument pour|Argument contre|Pro argument|Con argument|Justification|Objection)\[(\d+[ab]?)\]\[page\](?:\[\])?$/.exec( page.name || '' );
		const excluded = '.multipleTemplateStarter, .pf-removed-instance, .hiddenByPF';
		if ( !match || !page.form || page.disabled || page.closest( excluded ) ) {
			return null;
		}
		const names = match[1] === 'Argument pour' || match[1] === 'Argument contre' ? [ 'titre-affiché' ] :
			match[1] === 'Pro argument' || match[1] === 'Con argument' ? [ 'displayed-title' ] : [ 'titre-affiché', 'displayed-title' ];
		const candidates = names.map( ( name ) => page.form.elements.namedItem( match[1] + '[' + match[2] + '][' + name + ']' ) ).filter( Boolean );
		if ( candidates.length !== 1 ) {
			return null;
		}
		const label = candidates[0];
		const instance = '.multipleTemplateInstance, .multipleTemplateInstanceTable';
		if ( !label.tagName || !( label.tagName === 'TEXTAREA' || ( label.tagName === 'INPUT' && label.type === 'text' ) ) ||
			label.disabled || label.readOnly || label.form !== page.form || label.closest( excluded ) ||
			!page.closest( instance ) || page.closest( instance ) !== label.closest( instance ) ) {
			return null;
		}
		return label;
	}

	function whitespace( value ) {
		return String( value || '' ).replace( /^[ \t\r\n\v\f]+|[ \t\r\n\v\f]+$/g, '' );
	}

	function pageValue( page ) {
		let value = $( page ).val();
		if ( Array.isArray( value ) ) {
			value = value.length === 1 ? value[0] : '';
		}
		return whitespace( value );
	}

	function active( state ) {
		return state.page.isConnected && pages.get( state.page ) === state &&
			labels.get( state.label ) === state && pair( state.page ) === state.label;
	}

	// The generated value is presentation only. The serialization hook verifies
	// the marker against the literal page and label before omitting the parameter.
	function syncMarker( state ) {
		const name = state.page.name.replace( /\[page\](?:\[\])?$/, '[_wdAutomaticTitle]' );
		const isActive = active( state );
		if ( isActive ) {
			const found = state.page.form.elements.namedItem( name );
			const candidates = !found ? [] : found.tagName ? [ found ] : Array.from( found );
			candidates.forEach( ( field ) => {
				if ( field !== state.marker && field.tagName === 'INPUT' && field.type === 'hidden' && field.name === name ) {
					field.remove();
				}
			} );
		}
		if ( state.marker && !state.marker.isConnected ) {
			state.marker = null;
		}
		const enabled = isActive && state.automatic && !state.editingBlank && state.target !== '' &&
			pageValue( state.page ) === state.target && state.label.value === state.target;
		if ( !enabled ) {
			state.label.removeAttribute( 'data-pf-summary-derived' );
			if ( state.marker ) {
				state.marker.remove();
				state.marker = null;
			}
			return;
		}
		state.label.setAttribute( 'data-pf-summary-derived', state.label.value );
		if ( !state.marker ) {
			if ( state.page.form.elements.namedItem( name ) ) {
				return;
			}
			state.marker = document.createElement( 'input' );
			state.marker.type = 'hidden';
			state.label.parentNode.appendChild( state.marker );
		}
		state.marker.name = name;
		state.marker.value = JSON.stringify( { page: state.target, label: state.label.value } );
	}

	function render( state ) {
		if ( active( state ) && state.automatic && !state.editingBlank && state.label.value !== state.target ) {
			state.writing = true;
			try {
				state.label.value = state.target;
				syncMarker( state );
				state.label.dispatchEvent( new Event( 'input', { bubbles: true } ) );
			} finally {
				state.writing = false;
			}
		}
		syncMarker( state );
	}

	function register( page ) {
		const label = pair( page );
		if ( !label ) {
			return null;
		}
		const existing = pages.get( page );
		if ( existing && existing.label === label ) {
			return existing;
		}
		// A stored nonempty label is explicit, even if it equals an old alias.
		// No network request or classification of the destination is needed.
		const state = {
			page, label, target: pageValue( page ), automatic: !whitespace( label.value ),
			editingBlank: false, writing: false, marker: null
		};
		pages.set( page, state );
		labels.set( label, state );
		render( state );
		return state;
	}

	function updateTarget( state ) {
		const value = pageValue( state.page );
		if ( value === state.target ) {
			return;
		}
		// A restored draft may have assigned both controls before emitting change.
		// Never overwrite a distinct restored label with a generated value.
		if ( state.automatic && whitespace( state.label.value ) &&
			state.label.value !== state.target && state.label.value !== value ) {
			state.automatic = false;
		}
		state.target = value;
		state.editingBlank = false;
		render( state );
	}

	function scan( root ) {
		if ( !root || !root.querySelectorAll ) {
			return;
		}
		Array.from( root.querySelectorAll( selector ) ).forEach( ( page ) => {
			const state = register( page );
			if ( state ) {
				updateTarget( state );
				syncMarker( state );
			}
		} );
	}

	// Explicit opt-in by the Wikidebates client lets the fork ship before
	// the Core client stops binding its previous title controller.
	mw.pageFormsArgumentTitles = {
		init: function () {
			if ( initialized ) {
				return;
			}
			initialized = true;
			const $document = $( document );
			$document.off( '.pfArgumentTitles' );
			$document.on( 'change.pfArgumentTitles select2:select.pfArgumentTitles select2:unselect.pfArgumentTitles select2:clear.pfArgumentTitles', selector, function () {
				const state = register( this );
				if ( state ) {
					updateTarget( state );
				}
			} );
			$document.on( 'input.pfArgumentTitles change.pfArgumentTitles', 'textarea, input[type=text]', function () {
				const state = labels.get( this );
				if ( !state || state.writing || !active( state ) ) {
					return;
				}
				state.target = pageValue( state.page );
				state.editingBlank = !whitespace( this.value );
				state.automatic = state.editingBlank || this.value === state.target;
				syncMarker( state );
			} );
			$document.on( 'blur.pfArgumentTitles', 'textarea, input[type=text]', function () {
				const state = labels.get( this );
				if ( state && state.editingBlank ) {
					state.editingBlank = false;
					render( state );
				}
			} );
			mw.hook( 'pf.addTemplateInstance' ).add( ( $instance ) => scan( $instance && $instance[0] ) );
			mw.hook( 'pf.formSetupAfter' ).add( () => scan( document ) );
			mw.hook( 'pf.formPreparation' ).add( ( $form ) => scan( $form[0] ) );
			mw.hook( 'pf.formValidationBefore' ).add( () => scan( document ) );
			scan( document );
		}
	};
}( jQuery, mediaWiki ) );
