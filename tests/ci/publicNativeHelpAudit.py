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


def read_batch(language, namespace, continuation):
    params = {
        'action': 'query', 'generator': 'allpages', 'gapnamespace': namespace,
        'gaplimit': 50, 'prop': 'revisions', 'rvprop': 'ids|content',
        'rvslots': 'main', 'formatversion': 2, 'format': 'json', 'maxlag': 5,
        **continuation,
    }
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    self_test()
    if args.self_test:
        print('Native-help lexical and coverage checks passed')
        return
    incomplete = False
    # Public technical sources only. At most 32 sequential GET requests.
    for language in ('fr', 'en'):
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


if __name__ == '__main__':
    main()
