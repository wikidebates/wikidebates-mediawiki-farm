<?php

namespace MediaWiki\Extension\MinervaFileCache;

/** Targeted CLI pacing only. No cache admission or HTTP response handling. */
final class TargetedHttpPacing {
	// Core may use this capability only when this version is available.
	public const VERSION = 1;
	private const FIELDS = [
		'page_id', 'page_namespace', 'page_title', 'page_content_model',
		'page_is_redirect', 'page_latest', 'page_touched'
	];

	/**
	 * Called exclusively on a local miss, with the original PRIMARY row.
	 * Do not use a pre-delay title after a concurrent edit/move/redirect.
	 */
	public static function waitAndConfirm($primary, object $before, int $delayMs): bool {
		if ($delayMs < 250 || $delayMs > 60000 ||
			(int)($before->page_id ?? 0) < 1 || (int)($before->page_latest ?? 0) < 1 ||
			(int)($before->page_is_redirect ?? 1) !== 0) {
			return false;
		}
		foreach (self::FIELDS as $field) {
			if (!property_exists($before, $field)) { return false; }
		}
		$deadline = hrtime(true) + $delayMs * 1000000;
		do {
			$remaining = $deadline - hrtime(true);
			if ($remaining <= 0) { break; }
			usleep((int)ceil($remaining / 1000));
		} while (true);
		$after = $primary->selectRow('page', self::FIELDS,
			['page_id' => (int)$before->page_id], __METHOD__);
		if (!$after) { return false; }
		foreach (self::FIELDS as $field) {
			if (!property_exists($after, $field) ||
				($after->$field === null) !== ($before->$field === null) ||
				(string)$after->$field !== (string)$before->$field) {
				return false;
			}
		}
		return true;
	}
}
