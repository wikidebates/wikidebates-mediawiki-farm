'use strict';

// Temporary, bounded, anonymous production observation. No authentication,
// synthetic cache-busting URLs, cache purges, route interception, or retries.
// Only report allowlisted cache/compression metadata for actual loader requests.
const { chromium } = require( 'playwright-core' );

const targets = [
	[ 'fr', 'https://fr.wikidebates.org/wiki/Dieu_existe-t-il_%3F' ],
	[ 'en', 'https://en.wikidebates.org/wiki/Does_God_exist%3F' ]
];
const names = [ 'jquery', 'vue' ];
const allowedCDN = [ 'HIT', 'MISS', 'DYNAMIC', 'BYPASS', 'EXPIRED', 'STALE', 'REVALIDATED', 'UPDATING' ];
const encodingValues = [ 'gzip', 'br', 'zstd', 'deflate', 'identity' ];
const digits = value => /^\d{1,10}$/.test( String( value ?? '' ) ) ? Number( value ) : null;
function metadata( response ) {
	const headers = Object.fromEntries( Object.entries( response.headers ).map( ( [ k, v ] ) => [ k.toLowerCase(), String( v ) ] ) );
	const control = ( headers['cache-control'] || '' ).toLowerCase().split( ',' ).map( s => s.trim() );
	const seconds = key => digits( control.find( s => s.startsWith( key + '=' ) )?.split( '=' )[1] );
	const encoding = ( headers['content-encoding'] || 'identity' ).toLowerCase().trim();
	const vary = ( headers.vary || '' ).toLowerCase().split( ',' ).map( s => s.trim() );
	return {
		status: response.status, disk: !!response.fromDiskCache, serviceWorker: !!response.fromServiceWorker,
		encoding: encodingValues.includes( encoding ) ? encoding : 'other',
		public: control.includes( 'public' ), private: control.includes( 'private' ),
		noStore: control.includes( 'no-store' ), noCache: control.includes( 'no-cache' ),
		maxAge: seconds( 'max-age' ), sharedMaxAge: seconds( 's-maxage' ),
		varyEncoding: vary.includes( 'accept-encoding' ), varyCookie: vary.includes( 'cookie' ),
		varyWildcard: vary.includes( '*' ), age: digits( headers.age ),
		cdn: allowedCDN.includes( headers['cf-cache-status'] ) ? headers['cf-cache-status'] : null
	};
}

async function sample( context, url, expectedSkin, round ) {
	const origin = new URL( url ).origin;
	const page = await context.newPage();
	const session = await context.newCDPSession( page );
	const rows = new Map();
	const cached = new Set();
	let truncated = false;
	session.on( 'Network.requestWillBeSent', event => {
		if ( rows.has( event.requestId ) ) {
			rows.get( event.requestId ).redirected = true;
			return;
		}
		if ( event.redirectResponse || event.request.method !== 'GET' ) return;
		const address = new URL( event.request.url );
		if ( address.origin !== origin || !/\/load\.php$/.test( address.pathname ) ) return;
		if ( address.searchParams.get( 'only' ) === 'styles' ) return;
		const modules = address.searchParams.get( 'modules' ) || '';
		if ( modules.length > 4096 || !/^[A-Za-z0-9_.|,-]+$/.test( modules ) ) return;
		// ResourceLoader packs multiple suffixes after a shared prefix; bare
		// modules can also share the empty prefix (e.g. jquery,vue).
		const unpacked = modules.split( '|' ).flatMap( group => {
			const [ first, ...rest ] = group.split( ',' );
			const prefix = first.slice( 0, first.lastIndexOf( '.' ) + 1 );
			return [ first, ...rest.map( suffix => prefix + suffix ) ];
		} );
		const matching = names.filter( name => unpacked.includes( name ) );
		if ( !matching.length ) return;
		if ( rows.size >= 32 ) { truncated = true; return; }
		const version = address.searchParams.get( 'version' ) || '';
		rows.set( event.requestId, {
			modules, matching, version: /^[a-z0-9]{1,40}$/i.test( version ) ? version : null,
			redirected: false, response: null, encodedBytes: null
		} );
	} );
	session.on( 'Network.responseReceived', event => {
		const row = rows.get( event.requestId );
		if ( row && !row.redirected ) row.response = metadata( event.response );
	} );
	session.on( 'Network.responseReceivedExtraInfo', event => {
		const row = rows.get( event.requestId );
		if ( row && !row.redirected ) row.networkStatus = event.statusCode;
	} );
	session.on( 'Network.requestServedFromCache', event => cached.add( event.requestId ) );
	session.on( 'Network.loadingFinished', event => {
		const row = rows.get( event.requestId );
		if ( row && !row.redirected ) row.encodedBytes = event.encodedDataLength;
	} );
	try {
		await session.send( 'Network.enable' );
		const response = await page.goto( url, { waitUntil: 'load', timeout: 30000 } );
		const http = response?.status() ?? null;
		if ( http !== 200 || new URL( page.url() ).origin !== origin ) {
			return { round, http, status: 'unverified-navigation' };
		}
		await page.waitForFunction( () => window.mw?.config && mw.loader?.getState( 'mediawiki.base' ) === 'ready', null, { timeout: 12000 } );
		const identity = await page.evaluate( () => ( {
			skin: mw.config.get( 'skin' ), anonymous: !mw.config.get( 'wgUserName' ),
			modules: Object.fromEntries( ['jquery', 'vue'].map( name => [name, mw.loader.getState( name )] ) )
		} ) );
		if ( !identity.anonymous || identity.skin !== expectedSkin ) {
			return { round, http, status: 'unverified-skin-or-session' };
		}
		// Real lazy search interaction only; no search text, forced module
		// loads, API calls or form submissions. Observe whatever the UI loads.
		const search = page.locator( '.vector-search-box input[name="search"]:visible' ).first();
		if ( !await search.isVisible() ) return { round, http, status: 'unverified-search-control' };
		await search.click( { timeout: 5000 } );
		await page.waitForFunction( () => mw.loader.getState( 'skins.vector.search' ) === 'ready',
			null, { timeout: 10000 } );
		const moduleStates = await page.evaluate( () => Object.fromEntries(
			[ 'jquery', 'vue' ].map( name => [ name, mw.loader.getState( name ) ] ) ) );
		// Natural module-store debounce; never force a module.
		await page.waitForTimeout( 3500 );
		const bundles = Array.from( rows, ( [ id, row ] ) => ( {
			...row,
			source: row.redirected || !row.response ? 'unverified' :
				row.networkStatus === 304 ? 'revalidated' :
				row.response.serviceWorker ? 'service-worker' :
				row.response.disk || cached.has( id ) ? 'browser-cache' : 'network'
		} ) );
		return { round, http, status: 'observed', skin: identity.skin, moduleStates, truncated, bundles };
	} catch ( error ) {
		// Browser failures can contain URLs, headers or other context. Never dump them.
		return { round, status: 'unverified', reason: error.name === 'TimeoutError' ? 'timeout' : 'browser-error' };
	} finally {
		await session.detach().catch( () => {} );
		await page.close();
	}
}

( async () => {
	const browser = await chromium.launch( { headless: true,
		executablePath: process.env.CHROMIUM_PATH || chromium.executablePath(), args: [ '--no-sandbox' ] } );
	const results = [];
	try {
		for ( const [ language, url ] of targets ) {
			for ( const skin of [ 'vector-2022' ] ) {
				const mobile = skin === 'minerva';
				const context = await browser.newContext( {
					viewport: mobile ? { width: 390, height: 844 } : { width: 1280, height: 800 },
					isMobile: mobile, hasTouch: mobile,
					userAgent: mobile ? 'Mozilla/5.0 (Linux; Android 12; Mobile) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36' : undefined
				} );
				try {
					const first = await sample( context, url, skin, 1 );
					const samples = [ first ];
					if ( first.status === 'observed' ) samples.push( await sample( context, url, skin, 2 ) );
					results.push( { language, skin, samples } );
				} finally {
					await context.close();
				}
			}
		}
		console.log( 'WD_PUBLIC_LOADER_HEADERS ' + JSON.stringify( {
			browser: browser.version(), measuredAt: new Date().toISOString(),
			scenario: 'real-vector-search-focus', maxNavigations: 4, results
		} ) );
	} finally {
		await browser.close();
	}
} )().catch( () => {
	console.error( 'Public loader audit could not run' );
	process.exitCode = 1;
} );
