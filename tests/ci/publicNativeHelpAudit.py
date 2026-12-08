#!/usr/bin/env python3
"""Bounded public technical-source inventory for the SMW help cutover.

No authentication, writes, purge, parse requests, article/user content or
source-text output. Lexical evidence only; not a full wikitext parser.
"""
import argparse
import collections
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

FUNCTION = re.compile(r'\{\{\s*#\s*(info|infos|pfinfo|wkinfo)\s*:', re.I)
MARKERS = {
    'smw-highlighter': re.compile(r'\bsmw-highlighter\b', re.I),
    'smw-tooltip-module': re.compile(r'\bext\.smw\.tooltip\b', re.I),
    'smw-tooltip-init': re.compile(r'\bsmw\.tooltip\b', re.I),
    'legacy-help-class': re.compile(r'\blogo-aide\b', re.I),
    'native-help-class': re.compile(r'\bwk-help-tooltip\b', re.I),
}
INERT = re.compile(
    r'<!--.*?(?:-->|$)|<(nowiki|pre|syntaxhighlight|source)\b[^>]*>.*?</\1\s*>',
    re.I | re.S,
)


def inspect(source):
    active = INERT.sub('', source)
    counts = collections.Counter('#' + match.lower() for match in FUNCTION.findall(active))
    for label, pattern in MARKERS.items():
        count = len(pattern.findall(active))
        if count:
            counts[label] = count
    return dict(sorted(counts.items()))


def read_api(language, params):
    if language not in ('fr', 'en'):
        raise ValueError('Unexpected wiki language')
    params = {**params, 'formatversion': 2, 'format': 'json', 'maxlag': 5,
              'maxage': 0, 'smaxage': 0}
    request = Request(
        'https://' + language + '.wikidebates.org/w/api.php?' + urlencode(params),
        headers={
            'User-Agent': 'Wikidebates technical native-help audit (read-only GitHub Actions)',
            'Accept': 'application/json',
        },
    )
    with urlopen(request, timeout=20) as response:
        payload = response.read(4_000_001)
    if len(payload) > 4_000_000:
        raise ValueError('Public response exceeds byte budget')
    result = json.loads(payload)
    if 'error' in result:
        raise RuntimeError('API returned ' + str(result['error'].get('code', 'unknown error')))
    return result


def read_batch(language, namespace, continuation):
    return read_api(language, {
        'action': 'query', 'generator': 'allpages', 'gapnamespace': namespace,
        'gaplimit': 50, 'prop': 'revisions', 'rvprop': 'ids|content',
        'rvslots': 'main', **continuation,
    })


def extension_status(language, fetch=read_api):
    # Public siteinfo is a bounded observation of extension registration,
    # not proof that all runtime paths or historical caches are migrated.
    result = fetch(language, {
        'action': 'query', 'meta': 'siteinfo', 'siprop': 'general|extensions',
    })
    query = result.get('query', {})
    extensions = query.get('extensions')
    generator = query.get('general', {}).get('generator', '')
    if ('error' in result or 'warnings' in result or 'continue' in result
            or not isinstance(generator, str) or not generator.startswith('MediaWiki ')
            or not isinstance(extensions, list) or not extensions
            or any(not isinstance(item, dict) or not isinstance(item.get('name'), str)
                   or not item['name'].strip() for item in extensions)):
        raise ValueError('Incomplete public extension inventory')
    names = {re.sub(r'[^a-z0-9]', '', item['name'].lower()) for item in extensions}
    if not names.intersection({'pageformswikidebates', 'pageforms'}):
        raise ValueError('Expected PageForms extension missing from inventory')
    return {
        'language': language,
        'smw': 'present' if 'semanticmediawiki' in names else 'absent',
        'pageforms': 'wikidebates' if 'pageformswikidebates' in names else 'upstream',
    }


def inventory(language, namespace, fetch=read_batch):
    continuation = {}
    seen = set()
    totals = collections.Counter()
    matches = []
    missing = 0
    complete = False
    for _ in range(8):
        result = fetch(language, namespace, continuation)
        for page in result.get('query', {}).get('pages', []):
            if page.get('ns') != namespace:
                raise ValueError('Unexpected namespace')
            if page['pageid'] in seen:
                continue
            seen.add(page['pageid'])
            revisions = page.get('revisions') or []
            revision = revisions[0] if revisions else {}
            source = revision.get('slots', {}).get('main', {}).get('content')
            if not isinstance(source, str):
                missing += 1
                continue
            counts = inspect(source)
            if counts:
                totals.update(counts)
                matches.append({
                    'title': page['title'], 'revision': revision['revid'],
                    'markers': counts,
                })
        continuation = result.get('continue')
        if not continuation:
            complete = True
            break
    return {
        'language': language, 'namespace': namespace, 'pages': len(seen),
        'missing_source': missing, 'complete': complete and not missing and bool(seen),
        'counts': dict(sorted(totals.items())), 'matches': matches,
    }


def self_test():
    assert inspect('<!-- {{#info:x}} --><nowiki>{{#infos:y}}</nowiki>'
                   '{{ #Info:a|note}}{{#infos: b}}{{#pfinfo:c}}'
                   '{{#wkinfo:d}}<span class="smw-highlighter logo-aide">x</span>') == {
        '#info': 1, '#infos': 1, '#pfinfo': 1, '#wkinfo': 1,
        'legacy-help-class': 1, 'smw-highlighter': 1,
    }
    assert inspect('{{#information:x}} ordinary text') == {}
    def fake(language, namespace, continuation):
        return {'query': {'pages': [
            {'ns': namespace, 'pageid': 1, 'title': 'Form:Fixture', 'revisions': [
                {'revid': 2, 'slots': {'main': {'content': '{{#info:private example}}'}}}
            ]}
        ]}}
    row = inventory('fr', 106, fake)
    assert row['complete'] and row['counts'] == {'#info': 1}
    assert 'private example' not in json.dumps(row)
    def truncated(language, namespace, continuation):
        return {**fake(language, namespace, continuation), 'continue': {'gapcontinue': 'next'}}
    assert not inventory('en', 10, truncated)['complete']


    def siteinfo(names, **extra):
        return {'query': {'general': {'generator': 'MediaWiki 1.43.12'},
                          'extensions': [{'name': name} for name in names]}, **extra}
    for name in ('Semantic MediaWiki', 'SemanticMediaWiki'):
        assert extension_status('fr', lambda *_: siteinfo(
            ['PageForms Wikidebates', name]))['smw'] == 'present'
    assert extension_status('en', lambda *_: siteinfo(
        ['PageForms Wikidebates', 'MobileFrontend'])) == {
            'language': 'en', 'smw': 'absent', 'pageforms': 'wikidebates',
        }
    for invalid in (siteinfo([]), siteinfo(['MobileFrontend']),
                    siteinfo(['PageForms'], warnings={'siteinfo': 'partial'}),
                    siteinfo(['PageForms'], **{'continue': {'continue': '-||'}}),
                    {'query': {'extensions': [{'name': 'PageForms'}]}}):
        try:
            extension_status('fr', lambda *_: invalid)
        except ValueError:
            pass
        else:
            raise AssertionError('Incomplete siteinfo cannot establish SMW absence')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--require-smw-disabled', action='store_true',
                        help='Fail unless both public registries report SMW absent')
    args = parser.parse_args()
    self_test()
    if args.self_test:
        print('Native-help lexical and coverage checks passed')
        return
    incomplete = False
    smw_absent = True
    # Public technical sources and extension registration only.
    # At most 34 sequential GET requests.
    for language in ('fr', 'en'):
        try:
            status = extension_status(language)
        except Exception as error:
            status = {'language': language, 'smw': 'unknown',
                      'error_type': type(error).__name__}
        smw_absent &= status['smw'] == 'absent'
        print('SMW_STATUS ' + json.dumps(status, ensure_ascii=False))
        for namespace in (106, 10):
            try:
                row = inventory(language, namespace)
            except Exception as error:
                row = {'language': language, 'namespace': namespace,
                       'complete': False, 'error_type': type(error).__name__}
            incomplete |= not row['complete']
            print('HELP_INVENTORY ' + json.dumps(row, ensure_ascii=False))
    if incomplete:
        raise SystemExit('Incomplete source inventory; do not infer SMW removal readiness')
    if args.require_smw_disabled and not smw_absent:
        raise SystemExit('SMW absence not established for both public wikis')


if __name__ == '__main__':
    main()
