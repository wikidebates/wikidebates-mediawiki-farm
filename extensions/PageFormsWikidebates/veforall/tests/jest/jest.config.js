'use strict';

module.exports = {
	testEnvironment: 'jsdom',
	testMatch: [ '<rootDir>/**/*.test.js' ],
	moduleNameMapper: {
		'^jquery$': '<rootDir>/../../../../../resources/lib/jquery/jquery.js'
	},
	clearMocks: true
};
