'use strict';

// Executed from the disposable Core nativeSearchHttp harness, never on a live wiki.
const assert = require( 'node:assert/strict' );
const fs = require( 'node:fs' );
const path = require( 'node:path' );
const { chromium } = require( 'playwright-core' );
const { captureLoaderStore, observeLoaderCache } = require( '../../maintenance/pagePerformanceLoaderCache.cjs' );

const origin = 'http://127.0.0.1:8767';
const root = process.env.WD_NATIVE_SEARCH_LAB;
const mw = fs.realpathSync( process.env.MW_INSTALL_PATH );
assert.equal( process.env.GITHUB_ACTIONS, 'true' );
assert.equal( process.env.GITHUB_REPOSITORY, 'wikidebates/wikidebates-mediawiki-farm' );
assert.equal( mw, path.join( process.env.GITHUB_WORKSPACE, '.loader-lab/mediawiki' ) );
assert.equal( process.env.WD_NATIVE_SEARCH_DISPOSABLE, '1' );
assert.equal( process.env.WD_LOADER_STORE_MODE, 'isolated' );
assert.equal( process.env.WD_NATIVE_SEARCH_SKIN, 'vector-2022' );
assert.ok( root && path.basename( root ).startsWith( 'wd-native-search-http.' ) &&
	fs.readFileSync( path.join( root, '.disposable' ), 'utf8' ) === 'native-search-http' );
const names = [ 'jquery', 'vue' ];
const titles = [ 'Zebralab_home', 'Zebralab_topic_ordinary' ];
const libraryPaths = [ 'resources/lib/jquery/jquery.js', 'resources/lib/vue/vue.global.prod.js' ]
	.map( file => path.join( mw, file ) );

async function login( context ) {
	const token = await context.request.get( origin + '/api.php', {
		params: { action: 'query', meta: 'tokens', type: 'login', format: 'json' }
	} );
	assert.equal( token.status(), 200 );
	const { query } = await token.json();
	const response = await context.request.post( origin + '/api.php', {
		form: { action: 'login', lgname: 'Admin', lgpassword: 'Disposable-search-lab-only-2026!',
			lgtoken: query.tokens.logintoken, format: 'json' }
	} );
	assert.equal( response.status(), 200 );
	assert.equal( ( await response.json() ).login.result, 'Success' );
}

async function sample( context, title, authenticated ) {
	const page = await context.newPage();
	const observer = await observeLoaderCache( context, page, origin );
	try {
		const response = await page.goto( origin + '/index.php?title=' + title + '&useskin=vector-2022' );
		assert.equal( response.status(), 200 );
		await page.waitForFunction( () => window.mw?.loader?.getState( 'mediawiki.base' ) === 'ready' );
		assert.equal( await page.evaluate( () => !!mw.config.get( 'wgUserName' ) ), authenticated );
		await page.locator( '.vector-search-box input[name="search"]:visible' ).first().click();
		await page.waitForFunction( () => mw.loader.getState( 'skins.vector.search' ) === 'ready' );
		await page.evaluate( () => mw.loader.using( [ 'jquery', 'vue', 'mediawiki.util' ] ) );
		await page.waitForFunction( () => {
			const store = mw.loader.store;
			const version = mw.loader.moduleRegistry['mediawiki.util'].version;
			try {
				const data = JSON.parse( localStorage.getItem( store.key ) );
				return store.queue.length === 0 && data?.vary === store.vary &&
					Object.hasOwn( data.items || {}, 'mediawiki.util@' + version );
			} catch ( _ ) { return false; }
		}, null, { timeout: 15000 } );
		const storage = await page.evaluate( captureLoaderStore );
		assert.equal( storage.storageStatus, 'valid' );
		const network = observer.snapshot();
		assert.equal( network.status, 'observed' );
		assert.equal( network.truncated, false );
		const bundles = {};
		for ( const name of names ) {
			const rows = network.requests.filter( row => row.packedModules === name );
			assert.equal( rows.length, 1, name + ': exactly one standalone HTTP bundle' );
			const row = rows[0];
			assert.equal( row.responseStatus, 200 );
			assert.equal( row.failed, false );
			assert.ok( row.version, name + ': versioned URL' );
			assert.ok( row.cache?.public && !row.cache.private && !row.cache.noStore &&
				row.cache.maxAge > 0, name + ': public cache policy' );
			assert.equal( storage.modules[name].state, 'ready' );
			assert.equal( storage.modules[name].persistedCurrentVersion, false );
			bundles[name] = { version: row.version, source: row.source, encodedBytes: row.encodedBytes,
				language: row.language, skin: row.skin, maxAge: row.cache.maxAge };
		}
		return bundles;
	} finally {
		await observer.close();
		await page.close();
	}
}

async function sequence( browser, authenticated ) {
	const context = await browser.newContext( { viewport: { width: 1280, height: 800 } } );
	try {
		if ( authenticated ) await login( context );
		const first = await sample( context, titles[0], authenticated );
		const second = await sample( context, titles[1], authenticated );
		for ( const name of names ) {
			assert.equal( first[name].source, 'network' );
			for ( const key of [ 'version', 'language', 'skin' ] ) {
				assert.equal( second[name][key], first[name][key], name + ': stable public identity' );
			}
			assert.ok( [ 'disk-cache', 'browser-cache', 'revalidated' ].includes( second[name].source ),
				name + ': warm cross-page reuse ' + JSON.stringify( second[name] ) );
		}
		return { first, second };
	} finally {
		await context.close();
	}
}

( async () => {
	const browser = await chromium.launch( { headless: true, args: [ '--no-sandbox' ] } );
	try {
		const anonymous = await sequence( browser, false );
		const authenticated = await sequence( browser, true );
		for ( const name of names ) {
			assert.equal( authenticated.first[name].version, anonymous.first[name].version,
				name + ': public version independent of user identity' );
		}
		// Simulate a release in this isolated installation. A fresh browser
		// fetches startup normally; this is not a test of startup's existing TTL.
		const originals = libraryPaths.map( file => fs.readFileSync( file ) );
		const mtimes = libraryPaths.map( file => fs.statSync( file ) );
		let changed;
		try {
			for ( const file of libraryPaths ) {
				fs.appendFileSync( file, '\n;window.wdLoaderBundleRevisionFixture = true;\n' );
			}
			changed = await sequence( browser, false );
			for ( const name of names ) {
				assert.notEqual( changed.first[name].version, anonymous.first[name].version,
					name + ': changed library must produce a new versioned public URL' );
			}
		} finally {
			for ( let i = 0; i < libraryPaths.length; i++ ) {
				fs.writeFileSync( libraryPaths[i], originals[i] );
				fs.utimesSync( libraryPaths[i], mtimes[i].atime, mtimes[i].mtime );
			}
		}
		console.log( 'WD_LOADER_CROSS_PAGE ' + JSON.stringify( {
			language: process.env.WD_NATIVE_SEARCH_LANGUAGE, browser: browser.version(),
			anonymous, authenticated, changed
		} ) );
	} finally {
		await browser.close();
	}
} )().catch( error => {
	console.error( error );
	process.exitCode = 1;
} );
