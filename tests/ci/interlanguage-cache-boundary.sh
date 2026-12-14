#!/usr/bin/env bash
# Test-only continuation of the existing disposable Interlanguage integration.
# Never invoke on an installed wiki or without the parent lab's configuration.
[[ "${CI:-}" == true && "${GITHUB_ACTIONS:-}" == true ]]
[[ "${WD_INTERLANGUAGE_CACHE_BOUNDARY:-}" == 1 ]]
[[ "${GITHUB_HEAD_REF:-}" == test/398-interlanguage-cache-boundary ]]
[[ "${langs[*]}" == 'fr en' && -d "$config/fr" && -d "$config/en" ]]
test ! -e LocalSettings.php
test -f "$root/extensions/Wikidebates/src/Reading/FileTransclusionWitness.php"
for lang in fr en; do
	cat >> "$config/$lang/LocalSettings.php" <<'PHP'
$wgParserCacheType = CACHE_DB;
$wgDebugLogGroups['ParserCache'] = __DIR__ . '/boundary-parser.log';
require_once "$IP/extensions/Wikidebates/src/ArgumentGraph/GraphRenderCache.php";
require_once "$IP/extensions/Wikidebates/src/Reading/FileTransclusionWitness.php";
$wgHooks['ParserAfterParse'][] = static function ( $parser, &$text, $stripState ) {
	$name = $parser->getTitle()?->getDBkey() ?? '';
	if ( str_starts_with( $name, 'WD_cache_boundary_' ) ) {
		file_put_contents( __DIR__ . '/boundary-parses.log', $name . "\n", FILE_APPEND | LOCK_EX );
	}
};
$wgHooks['OutputPageParserOutput'][] = static function ( $out, $po ) {
	$name = $out->getTitle()?->getDBkey() ?? '';
	if ( !str_starts_with( $name, 'WD_cache_boundary_' ) ) { return true; }
	$witness = \MediaWiki\Extension\Wikidebates\Reading\FileTransclusionWitness::class;
	$rows = $out->getProperty( 'wd-ci-boundary-rows' ) ?? [];
	$rows[] = [
		'revision' => $po->getCacheRevisionId(),
		'cacheable' => $po->isCacheable(),
		'module' => in_array( 'ext.Interlanguage', $po->getModules(), true ),
		'links' => $witness::languageLinks( $po ),
		'capture' => $witness::capture( $po ) !== null,
		'body_sha256' => hash( 'sha256', $po->getRawText() ),
		'cache_time' => $po->getCacheTime(),
	];
	$out->setProperty( 'wd-ci-boundary-rows', $rows );
	return true;
};
$wgHooks['BeforePageDisplay'][] = static function ( $out, $skin ) {
	$name = $out->getTitle()?->getDBkey() ?? '';
	if ( !str_starts_with( $name, 'WD_cache_boundary_' ) ) { return true; }
	$witness = \MediaWiki\Extension\Wikidebates\Reading\FileTransclusionWitness::class;
	$rows = $out->getProperty( 'wd-ci-boundary-rows' ) ?? [];
	foreach ( $rows as &$row ) {
		$row['output_boundary'] = $witness::matchesOutputBoundary( $out, $row['links'] );
	}
	unset( $row );
	file_put_contents( __DIR__ . '/boundary-output.json', json_encode( [
		'title' => $name, 'skin' => $skin->getSkinName(),
		'outputs' => $rows, 'final_links' => $witness::languageLinks( $out )
	], JSON_THROW_ON_ERROR ) );
	return true;
};
PHP
done

# Native edit paths on both sides; do not manufacture ParserOutput metadata.
edit_page fr 'WD cache boundary central' 'French source [[en:WD cache boundary dependent]]'
edit_page en 'WD cache boundary dependent' 'English source'
edit_page fr 'WD cache boundary fallback' 'French fallback'
edit_page en 'WD cache boundary fallback' 'English fallback'
edit_page en 'WD cache boundary unlinked' 'No central mapping'
edit_page en 'WD cache boundary magic' '{{interlanguage:WD cache boundary central}}'
edit_page en 'WD cache boundary replacement' 'Replacement peer'
test "$(sql ill_ci_fr -e "SELECT COUNT(*) FROM langlinks JOIN page ON page_id=ll_from WHERE page_title='WD_cache_boundary_central' AND ll_lang='en' AND ll_title='WD cache boundary dependent'")" = 1 || \
	test "$(sql ill_ci_fr -e "SELECT COUNT(*) FROM langlinks JOIN page ON page_id=ll_from WHERE page_title='WD_cache_boundary_central' AND ll_lang='en' AND REPLACE(ll_title,'_',' ')='WD cache boundary dependent'")" = 1
test "$(sql ill_ci_fr -e "SELECT COUNT(*) FROM interlanguage_links JOIN page ON page_id=ill_from WHERE page_title='WD_cache_boundary_fallback' AND ill_lang='en'")" = 1
for lang in fr en; do
	MW_CONFIG_FILE="$config/$lang/LocalSettings.php" php -S "127.0.0.1:${ports[$lang]}" -t "$root" >"$config/$lang.log" 2>&1 &
	pids+=("$!")
done
for lang in fr en; do
	curl --fail --silent --show-error --retry 20 --retry-connrefused --retry-delay 1 \
		"http://127.0.0.1:${ports[$lang]}/api.php?action=query&meta=siteinfo&format=json" >/dev/null
done
# Independent HTTP processes, no fabricated proof, no cache admission change.
export WD_BOUNDARY_CONFIG="$config"
python3 - <<'PY'
import json
import os
import pathlib
import urllib.parse
import urllib.request
from html.parser import HTMLParser

root = pathlib.Path(os.environ['WD_BOUNDARY_CONFIG'])
ports = {'fr': 18782, 'en': 18781}

class Head(HTMLParser):
	def __init__(self):
		super().__init__()
		self.in_head = False
		self.alternates = []
	def handle_starttag(self, tag, attrs):
		a = dict(attrs)
		if tag == 'head':
			self.in_head = True
		elif self.in_head and tag == 'link' and a.get('rel') == 'alternate':
			self.alternates.append(a.get('hreflang'))
	def handle_endtag(self, tag):
		if tag == 'head':
			self.in_head = False

def observe(lang, name, skin):
	directory = root / lang
	for file in ('boundary-output.json', 'boundary-parser.log', 'boundary-parses.log'):
		(directory / file).unlink(missing_ok=True)
	url = f'http://127.0.0.1:{ports[lang]}/index.php?' + urllib.parse.urlencode({
		'title': name.replace('_', ' '), 'useskin': skin
	})
	with urllib.request.urlopen(url, timeout=30) as response:
		html = response.read().decode()
	assert 'mw-parser-output' in html and 'errorbox' not in html, (lang, name, skin)
	facts = json.loads((directory / 'boundary-output.json').read_text())
	assert facts['title'] == name and facts['skin'] == skin, facts
	assert facts['outputs'], facts
	head = Head()
	head.feed(html)
	log = directory / 'boundary-parser.log'
	parses = directory / 'boundary-parses.log'
	facts['native_hit_logged'] = log.exists() and 'ParserOutput cache found' in log.read_text()
	facts['subject_parsed'] = parses.exists() and name in parses.read_text().splitlines()
	facts['hreflang'] = sorted(x for x in head.alternates if x)
	return facts

cases = [
	('en', 'dependent', 'automatic'),
	('en', 'fallback', 'automatic'),
	('en', 'magic', 'magic'),
	('en', 'unlinked', 'none'),
	('fr', 'central', 'native'),
	('fr', 'fallback', 'supplemental'),
]
for lang, subject, kind in cases:
	for skin in ('vector', 'minerva'):
		name = 'WD_cache_boundary_' + subject
		first = observe(lang, name, skin)
		warm = observe(lang, name, skin)
		# Distinguish a real native hit from a second successful parse.
		for label, facts in (('first', first), ('warm', warm)):
			rows = facts['outputs']
			main = [row for row in rows if type(row['revision']) is int and row['revision'] > 0]
			assert main, (lang, subject, skin, label, facts)
			if kind in ('automatic', 'magic'):
				assert any(row['module'] and not row['capture'] for row in main), facts
			if kind == 'none':
				assert any(row['capture'] and row['output_boundary'] for row in main), facts
			if kind == 'supplemental':
				assert any(not row['output_boundary'] for row in main), facts
			print('WD_INTERLANGUAGE_BOUNDARY ' + json.dumps({
				'wiki': lang, 'case': kind, 'skin': skin, 'phase': label,
				'outputs': len(rows), 'native_hit_logged': facts['native_hit_logged'],
				'subject_parsed': facts['subject_parsed'],
				'module': any(row['module'] for row in main),
				'capture_refused': any(not row['capture'] for row in main),
				'boundary_refused': any(not row['output_boundary'] for row in main),
				'hreflang': facts['hreflang'],
			}, separators=(',', ':')), flush=True)
		# Native link UI and SEO are independently observed, not inferred
		# from the module flag. A cache miss is never reported as a native hit.
		assert any(warm['final_links']) if kind in ('automatic', 'native', 'supplemental') else True, warm
print('WD_INTERLANGUAGE_BOUNDARY=PASS')
PY
