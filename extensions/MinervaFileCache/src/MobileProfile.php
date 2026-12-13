<?php

namespace MediaWiki\Extension\MinervaFileCache;

use MediaWiki\MediaWikiServices;
use MobileFrontend\Devices\DeviceDetectorService;

/**
 * An explicitly enabled standard mobile rendering profile, not a proof of
 * public visibility or permission to publish a response. Existing exact
 * keys and their files remain distinct; no old bytes are migrated or signed.
 */
final class MobileProfile {
	public const CONFIG = 'MinervaFileCacheSharedMobileProfile';
	private const DOMAIN = 'minerva-standard-mobile-v1';

	public static function enabled($config): bool {
		return $config->get(self::CONFIG) === true;
	}

	/**
	 * The standalone and reviewed adapters keep their respective namespaces
	 * and URL/origin dimensions. Only replace the two browser/language fields.
	 * Callers must establish the effective standard Minerva context first.
	 */
	public static function sharedVariant(string $exact): ?string {
		$parts = json_decode($exact, true, 16);
		if (!is_array($parts) || !array_is_list($parts)) { return null; }
		$offset = count($parts) === 8 ? 0 :
			(count($parts) === 10 && $parts[1] === 'minerva' && is_string($parts[0]) ? 2 : null);
		if ($offset === null) { return null; }
		for ($i = 0; $i < 5; $i++) {
			if (!is_string($parts[$offset + $i]) || $parts[$offset + $i] === '') { return null; }
		}
		if ($parts[$offset + 7] !== false || !is_string($parts[$offset + 5]) ||
			$parts[$offset + 5] === '' ||
			(!is_string($parts[$offset + 6]) && $parts[$offset + 6] !== false)) {
			return null;
		}
		$parts[$offset + 5] = [self::DOMAIN];
		$parts[$offset + 6] = ['effective-language', $parts[$offset + 3]];
		return json_encode($parts, JSON_THROW_ON_ERROR);
	}

	/** After ordinary anonymous request, extension and page checks. */
	public static function forRequest($context, string $exact): ?string {
		try {
			$config = $context->getConfig();
			$request = $context->getRequest();
			$language = $config->get('LanguageCode');
			if (!self::enabled($config) || $context->getSkin()->getSkinName() !== 'minerva' ||
				$context->getLanguage()->getCode() !== $language ||
				$context->getUser()->isRegistered() || $request->getSession()->isPersistent() ||
				$request->getHeader('Cookie') || $request->getHeader('Authorization') ||
				!empty($_SERVER['REMOTE_USER']) || !empty($_SERVER['PHP_AUTH_USER']) ||
				$request->getMethod() !== 'GET' || $request->getHeader('X-Subdomain')) {
				return null;
			}
			// Client hints are normal on Chrome. Explicit proxy/device overrides
			// are not part of this standard phone profile.
			foreach (['X-Device', 'X-Device-Type', 'X-WAP-Profile', 'Profile'] as $header) {
				if ($request->getHeader($header) !== false) { return null; }
			}
			$custom = $config->get('MFMobileHeader');
			if ($custom && (!is_string($custom) || $request->getHeader($custom) !== false)) {
				return null;
			}
			foreach ($_SERVER as $name => $unused) {
				if (str_starts_with($name, 'AMF_DEVICE_')) { return null; }
			}
			$pageLanguage = $context->getTitle()->getPageLanguage();
			$services = MediaWikiServices::getInstance();
			if ($pageLanguage->getCode() !== $language ||
				$services->getLanguageConverterFactory()->getLanguageConverter($pageLanguage)->hasVariants()) {
				return null;
			}
			$mobile = $services->getService('MobileFrontend.Context');
			$device = DeviceDetectorService::factory($config)->detectDeviceProperties($request, $_SERVER);
			if (!$device || !$device->isMobileDevice() || $device->isTabletDevice() ||
				!$mobile->shouldDisplayMobileView() || $mobile->isBetaGroupMember() ||
				$services->getService('MobileFrontend.AMC.UserMode')->isEnabled()) {
				return null;
			}
			return self::sharedVariant($exact);
		} catch (\Throwable $error) {
			return null;
		}
	}

	/** CLI lookup only: an original admitted file is still required. */
	public static function forPrewarm($config, string $exact): ?string {
		if (!self::enabled($config)) { return null; }
		$parts = json_decode($exact, true, 16);
		if (!is_array($parts) || !array_is_list($parts) || !in_array(count($parts), [8, 10], true)) {
			return null;
		}
		$offset = count($parts) - 8;
		if ($parts[$offset + 3] !== $config->get('LanguageCode') ||
			$parts[$offset + 6] !== $parts[$offset + 3] ||
			!in_array($parts[$offset + 5], [Prewarm::userAgent('android'), Prewarm::userAgent('iphone')], true)) {
			return null;
		}
		return self::sharedVariant($exact);
	}
}
