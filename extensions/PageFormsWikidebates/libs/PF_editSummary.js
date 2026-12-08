/** Opt-in form lifecycle for automatic net edit summaries. */
( function ( $, mw ) {
	'use strict';

	const summaries = mw.pageFormsSummary = {};
	const states = new WeakMap();
	const selector = 'input[name="wpSummary"], textarea[name="wpSummary"]';
	const sectionMarker = /^\/\* ([^*]+) \*\/\s*$/;

	function stateFor( $form ) {
		return $form.length ? states.get( $form[ 0 ] ) : undefined;
	}

	// Allows a site adapter to avoid starting a second automatic generator.
	summaries.isBound = ( $form ) => !!stateFor( $form );

	function observeManual( state ) {
		const value = state.field.value;
		if ( value === state.lastText ) {
			return;
		}
		state.manualVersion++;
		if ( !state.override && state.automatic && value === state.automatic ) {
			state.manual = '';
		} else if ( !state.override && state.automatic && value.startsWith( state.automatic + state.separator ) ) {
			state.manual = value.slice( state.automatic.length + state.separator.length );
		} else if ( !state.override && !state.automatic && state.prefix && value.startsWith( state.prefix ) ) {
			state.manual = value.slice( state.prefix.length );
		} else {
			// A contributor can freely edit or clear generated text. Its
			// ownership then becomes manual: never reconstruct what they
			// deleted or overwrite a correction in the generated part.
			if ( state.automatic ) {
				state.override = true;
			}
			state.manual = value;
		}
		state.lastText = value;
	}

	function write( state, text, automatic ) {
		state.automatic = automatic;
		state.lastText = text;
		if ( state.field.value !== text ) {
			state.field.value = text;
			state.field.dispatchEvent( new Event( 'input', { bubbles: true } ) );
		}
	}

	function warning() {
		if ( mw.log && typeof mw.log.warn === 'function' ) {
			mw.log.warn( 'PageForms automatic edit summary unavailable; manual comment preserved' );
		}
	}

	function capture( $form, state ) {
		return mw.pageFormsSummarySnapshots.capture( $form, state.rules );
	}

	function render( $form, state ) {
		observeManual( state );
		if ( state.override || !state.baselineTrusted ) {
			return;
		}
		try {
			const groups = mw.pageFormsSummarySnapshots.compare( state.baseline, capture( $form, state ), state.rules );
			const changes = groups.map( ( group ) => Object.assign( {}, group, {
				section: state.section && state.fixedSection ? state.section : ( group.section === undefined ? state.section : group.section )
			} ) );
			const translated = ( key, ...args ) => {
				if ( Object.prototype.hasOwnProperty.call( state.messages, key ) ) {
					return state.messages[ key ].replace( /\$(\d+)/g, ( match, index ) =>
						args[ Number( index ) - 1 ] === undefined ? match : String( args[ Number( index ) - 1 ] ) );
				}
				if ( mw.messages && typeof mw.messages.exists === 'function' && !mw.messages.exists( key ) ) {
					throw new Error( 'Missing summary message' );
				}
				return mw.msg( key, ...args );
			};
			const joinList = ( values ) => mw.language && typeof mw.language.listToText === 'function' ?
				mw.language.listToText( values ) : values.join( ', ' );
			const result = mw.pageFormsSummaryFormat.render( changes, {
				manual: state.manual, separator: state.separator, limit: state.limit
			}, translated, joinList );
			// Preserve a prefilled section marker until actual changes or a
			// manual comment exist. It is not part of the manual comment.
			write( state, result.automatic ? result.text : state.prefix + state.manual, result.automatic );
		} catch ( error ) {
			// Advisory feature only: a missing/invalid rule or message must
			// never prevent saving or retain an obsolete automatic comment.
			write( state, state.prefix + state.manual, '' );
			warning();
		}
	}

	summaries.refresh = function ( $form, force = false ) {
		const state = stateFor( $form );
		if ( !state || !document.documentElement.contains( state.field ) ) {
			return;
		}
		const editState = $form.data( 'pfEditState' );
		if ( !force && ( document.activeElement === state.field || ( editState && editState.phase ) ) ) {
			return;
		}
		render( $form, state );
	};

	/**
	 * Opt-in only. A server-provided declaration must be available before
	 * PageForms binds its initial edit state. Do not initialize lazily after
	 * the contributor has already started making changes.
	 */
	summaries.bind = function ( $form, config = mw.config.get( 'wgPageFormsNetSummary' ) ) {
		if ( !$form.length || stateFor( $form ) || !config || !Array.isArray( config.rules ) || !config.rules.length ) {
			return false;
		}
		const $field = $form.find( selector );
		if ( $field.length !== 1 || $field[ 0 ].disabled || $field[ 0 ].readOnly ) {
			return false;
		}
		try {
			// Config is JSON data supplied by the site, not arbitrary
			// executable callbacks or content from the edited page.
			const rules = JSON.parse( JSON.stringify( config.rules ) );
			const field = $field[ 0 ];
			const initial = field.value;
			const sectionControl = config.sectionSelector && $form.find( config.sectionSelector ).first()[ 0 ];
			const configuredSection = ( sectionControl && sectionControl.getAttribute( 'data-section' ) ) ||
				( config.fixedSection && typeof config.section === 'string' ? config.section : '' );
			const prefix = !initial && configuredSection ? '/* ' + configuredSection.replace( /\/\*|\*\//g, '' ) + ' */ ' : '';
			const marker = sectionMarker.exec( initial || prefix );
			const context = mw.config.get( 'wgPageFormsNetSummaryContext' );
			const replayed = mw.config.get( 'wgPageFormsNetSummaryReposted' ) === true || !!( context && context.reposted );
			const state = {
				field,
				rules,
				baseline: mw.pageFormsSummarySnapshots.capture( $form, rules ),
				baselineTrusted: !replayed,
				fixedSection: config.fixedSection === true || !!configuredSection,
				section: configuredSection || ( typeof config.section === 'string' ? config.section : ( marker ? marker[ 1 ] : '' ) ),
				prefix: marker ? ( initial || prefix ) : '',
				messages: Object.fromEntries( Object.entries( config.messageTexts || {} )
					.filter( ( entry ) => typeof entry[ 1 ] === 'string' ) ),
				separator: typeof config.separator === 'string' && config.separator ? config.separator : ' + ',
				limit: field.maxLength > 0 ? field.maxLength : 500,
				manual: marker && !replayed ? '' : initial,
				manualVersion: 0,
				automatic: '',
				lastText: initial,
				override: replayed
			};
			states.set( $form[ 0 ], state );
			if ( prefix && !replayed ) {
				write( state, prefix, '' );
			}
			$form.on( 'pfEditStateChange.pfNetSummary', () => summaries.refresh( $form ) );
			$field.on( 'blur.pfNetSummary', () => summaries.refresh( $form ) );
			return true;
		} catch ( error ) {
			warning();
			return false;
		}
	};

	// Advisory normalization of a verified original derived field. The
	// controller supplies its original value/key, never an edited snapshot.
	summaries.confirmDerivedInitial = function ( $form, element, oldValue, oldKey ) {
		const state = stateFor( $form );
		if ( !state || !state.baselineTrusted || !element || element.form !== $form[ 0 ] ) {
			return false;
		}
		const changed = mw.pageFormsSummarySnapshots.confirmDerivedInitial(
			state.baseline, state.rules, element, oldValue, oldKey
		);
		if ( changed ) {
			summaries.refresh( $form );
		}
		return changed;
	};

	/**
	 * Persist ownership, not the initial comparison snapshot. This metadata
	 * accompanies the existing local draft and is never sent to the server.
	 * A stale automatic substring can be recalculated against a fresh baseline.
	 */
	summaries.draftState = function ( $form ) {
		const state = stateFor( $form );
		if ( !state ) {
			return undefined;
		}
		observeManual( state );
		return {
			version: 1,
			automatic: state.override ? '' : state.automatic,
			manual: state.manual,
			override: state.override,
			separator: state.separator
		};
	};

	summaries.restoreDraft = function ( $form, ownership ) {
		const state = stateFor( $form );
		if ( !state ) {
			return;
		}
		const text = state.field.value;
		// Treat unknown/legacy ownership conservatively. Never strip text
		// just because it looks like a translated automatic summary.
		const valid = state.baselineTrusted && ownership && ownership.version === 1 &&
			typeof ownership.automatic === 'string' && typeof ownership.manual === 'string' &&
			typeof ownership.override === 'boolean' &&
			typeof ownership.separator === 'string' && ownership.separator !== '' &&
			( !ownership.override || ownership.automatic === '' ) &&
			( text === mw.pageFormsSummaryFormat.join( ownership.automatic, ownership.manual, ownership.separator ) ||
				( !ownership.override && !ownership.automatic && ( text === state.prefix + ownership.manual ||
					( !ownership.manual && sectionMarker.test( text ) ) ) ) );
		const markerOnly = state.baselineTrusted && ( text === '' || text === state.prefix );
		state.manual = valid ? ownership.manual : ( markerOnly ? '' : text );
		state.override = valid ? ownership.override : !markerOnly;
		state.manualVersion++;
		state.automatic = '';
		state.lastText = text;
		if ( !state.override ) {
			render( $form, state );
		}
	};

	// Used by site-provided quick comment buttons without parsing arbitrary
	// separators inside the user's text.
	summaries.appendManual = function ( $form, comment ) {
		const state = stateFor( $form );
		if ( !state || typeof comment !== 'string' || !comment ) {
			return false;
		}
		observeManual( state );
		state.manual = mw.pageFormsSummaryFormat.join( state.manual, comment, state.separator );
		state.manualVersion++;
		if ( state.override ) {
			write( state, state.manual, '' );
		} else {
			render( $form, state );
		}
		return true;
	};

	summaries.ticket = function ( $form ) {
		const state = stateFor( $form );
		if ( !state ) {
			return null;
		}
		try {
			observeManual( state );
			return { baseline: capture( $form, state ), manualVersion: state.manualVersion };
		} catch ( error ) {
			warning();
			return null;
		}
	};

	summaries.saved = function ( $form, ticket ) {
		const state = stateFor( $form );
		if ( !state || !ticket ) {
			return undefined;
		}
		observeManual( state );
		state.baseline = ticket.baseline;
		state.baselineTrusted = true;
		// Only acknowledge the exact manual comment that was sent; a newer
		// comment written during the request remains unsaved.
		if ( state.manualVersion === ticket.manualVersion ) {
			state.manual = '';
			state.override = false;
		}
		state.automatic = '';
		state.lastText = state.field.value;
		if ( state.override ) {
			write( state, state.manual, '' );
		} else {
			render( $form, state );
		}
		return state.prefix;
	};
}( jQuery, mediaWiki ) );
