<?php

require dirname(__DIR__) . '/src/Prewarm.php';
require dirname(__DIR__) . '/src/MobileProfile.php';

use MediaWiki\Extension\MinervaFileCache\{MobileProfile, Prewarm};

function expect(bool $ok, string $message): void {
	if (!$ok) { throw new RuntimeException($message); }
}

$config = new class {
	public bool $enabled = true;
	public function get(string $key): mixed {
		return match ($key) {
			MobileProfile::CONFIG => $this->enabled,
			'LanguageCode' => 'fr',
			default => throw new RuntimeException('Unexpected config key'),
		};
	}
};
$exact = static fn(string $device, string $page = 'Test', string $lang = 'fr') =>
	Prewarm::targetVariant('https://wiki.example.test/wiki/' . $page,
		'https://wiki.example.test', $lang, Prewarm::userAgent($device));
$android = $exact('android');
$iphone = $exact('iphone');
$key = MobileProfile::forPrewarm($config, $android);
expect($key !== null && $key === MobileProfile::forPrewarm($config, $iphone), 'Common canonical CLI key');
expect($android !== $iphone && $key !== $android && $key !== $iphone, 'No reinterpretation of old keys');
$parts = json_decode($android, true, 16, JSON_THROW_ON_ERROR);
$parts[5] = 'Mozilla/5.0 (Android 14; Mobile; rv:132.0) Gecko/132.0 Firefox/132.0';
$parts[6] = 'fr-FR,fr;q=0.9';
$firefox = json_encode($parts, JSON_THROW_ON_ERROR);
expect(MobileProfile::sharedVariant($firefox) === $key, 'Shared key does not encode browser or raw language');
expect(MobileProfile::forPrewarm($config, $firefox) === null, 'CLI shortcut only checks canonical warmers');
expect(MobileProfile::forPrewarm($config, $exact('android', 'Other')) !== $key, 'URL remains distinct');
expect(MobileProfile::forPrewarm($config, $exact('android', 'Test', 'en')) === null, 'Different wiki language');
$parts[7] = 'mobile';
expect(MobileProfile::sharedVariant(json_encode($parts)) === null, 'Explicit subdomain excluded');
$reviewed = static fn(string $raw, string $skin = 'minerva') =>
	json_encode(['WikidebatesReviewedGraphHTML-1', $skin, ...json_decode($raw, true)], JSON_THROW_ON_ERROR);
$reviewedKey = MobileProfile::forPrewarm($config, $reviewed($android));
expect($reviewedKey !== null && $reviewedKey === MobileProfile::forPrewarm($config, $reviewed($iphone)),
	'Same shared policy in the reviewed adapter');
expect($reviewedKey !== $key && MobileProfile::sharedVariant($reviewed($android, 'vector')) === null,
	'Separate format/skin domains');
expect(MobileProfile::sharedVariant($key) === null && MobileProfile::sharedVariant('{}') === null,
	'Only exact input shapes');
$config->enabled = false;
expect(MobileProfile::forPrewarm($config, $android) === null, 'Disabled is unchanged');
echo "WD_MINERVA_SHARED_PROFILE_UNIT=PASS\n";
