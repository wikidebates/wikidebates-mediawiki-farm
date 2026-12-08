<?php

/**
 * Optional LocalSettings helper for the private reviewed graph descriptor.
 *
 * The same atomic JSON file is consumed by the reviewed CLI launcher and
 * the HTTP runtime. Do not copy the descriptor into a second PHP array.
 * An unavailable or malformed file returns a NON-FALSE invalid review so
 * the native reader and old cache admission both fail closed.
 * This helper neither grants reader authority nor changes any settings.
 */
final class WikidebatesGraphReviewSettings {
	private const MAX_BYTES = 16384;

	public static function read( string $path, string $language ): array {
		if ( !in_array( $language, [ 'fr', 'en' ], true ) || !str_starts_with( $path, '/' ) ) {
			return [];
		}
		$parent = dirname( $path );
		clearstatcache( true, $parent );
		clearstatcache( true, $path );
		$root = realpath( dirname( __DIR__ ) );
		$directory = @lstat( $parent );
		$named = @lstat( $path );
		if ( $root === false || $path === $root || str_starts_with( $path, $root . '/' ) ||
			realpath( $parent ) !== $parent || realpath( $path ) !== $path ||
			!is_array( $directory ) || ( $directory['mode'] & 0177777 ) !== 0040700 ||
			!is_array( $named ) || ( $named['mode'] & 0177777 ) !== 0100600 ||
			$named['nlink'] !== 1 || $named['uid'] !== $directory['uid'] ||
			( function_exists( 'posix_geteuid' ) && $named['uid'] !== posix_geteuid() ) ||
			$named['size'] < 2 || $named['size'] > self::MAX_BYTES ) {
			return [];
		}
		$file = @fopen( $path, 'rb' );
		if ( $file === false ) {
			return [];
		}
		try {
			$before = fstat( $file );
			if ( $before === false || $before['dev'] !== $named['dev'] ||
				$before['ino'] !== $named['ino'] || $before['uid'] !== $named['uid'] ||
				$before['mode'] !== $named['mode'] || $before['nlink'] !== 1 ||
				$before['size'] !== $named['size'] ) {
				return [];
			}
			$bytes = stream_get_contents( $file, self::MAX_BYTES + 1 );
			$after = fstat( $file );
			if ( !is_string( $bytes ) || strlen( $bytes ) !== $before['size'] ||
				$after === false || $after['size'] !== $before['size'] ||
				$after['mtime'] !== $before['mtime'] || $after['ctime'] !== $before['ctime'] ) {
				return [];
			}
			$review = json_decode( $bytes, true, 32, JSON_THROW_ON_ERROR );
			if ( !is_array( $review ) || ( $review['language'] ?? null ) !== $language ) {
				return [];
			}
			// GraphReadReview validates the exact full descriptor and its
			// separate reader domain after extension registration.
			return $review;
		} catch ( \JsonException $error ) {
			return [];
		} finally {
			fclose( $file );
		}
	}

	/** Load once from LocalSettings, recording the source for CLI preflight. */
	public static function load( string $path, string $language ): array {
		$review = self::read( $path, $language );
		if ( $review !== [] ) {
			$source = hash( 'sha256', $path );
			if ( defined( 'WD_GRAPH_READ_REVIEW_SOURCE_SHA256' ) ) {
				if ( constant( 'WD_GRAPH_READ_REVIEW_SOURCE_SHA256' ) !== $source ) {
					return [];
				}
			} else {
				define( 'WD_GRAPH_READ_REVIEW_SOURCE_SHA256', $source );
			}
		}
		return $review;
	}
}
