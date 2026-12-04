#!/usr/bin/env python3
"""Read only public FR CSS; no account, token, edit, or production login."""
import hashlib
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

origin = 'https://fr.wikidebates.org/w/'
out = Path('pageforms-public-css-audit')
out.mkdir(exist_ok=True)
report = {}
headers = {
	'User-Agent': 'Wikidebates public read-only stylesheet audit (GitHub Actions)',
	'Accept': 'application/json, text/css, */*',
}


def get(endpoint, query):
	url = origin + endpoint + '?' + urlencode(query)
	request = Request(url, headers=headers)
	with urlopen(request, timeout=20) as response:
		data = response.read(2_000_001)
		if len(data) > 2_000_000:
			raise ValueError('Public response exceeds audit limit')
		return response.status, response.headers.get('Content-Type', ''), data


try:
	status, mime, body = get('api.php', {
		'action': 'query', 'prop': 'revisions',
		'titles': 'MediaWiki:Common.css|MediaWiki:Vector.css|MediaWiki:Vector-2022.css|MediaWiki:Minerva.css',
		'rvprop': 'ids|content', 'rvslots': 'main', 'formatversion': '2', 'format': 'json',
	})
	pages = json.loads(body)['query']['pages']
	for page in pages:
		title = page['title']
		entry = {'missing': bool(page.get('missing'))}
		if page.get('revisions'):
			revision = page['revisions'][0]
			content = revision['slots']['main']['content']
			(out / title.replace(':', '-')).write_text(content, encoding='utf-8')
			entry.update(revision=revision['revid'], bytes=len(content.encode()))
		report[title] = entry
except Exception as error:
	report['public-css-pages'] = {'error': str(error)}

for skin in ('vector-2022', 'minerva'):
	for module in ('ext.pageforms.main.styles', 'site.styles'):
		label = skin + '-' + module
		try:
			status, mime, body = get('load.php', {
				'modules': module, 'only': 'styles', 'skin': skin, 'lang': 'fr'
			})
			if 'text/css' not in mime:
				raise ValueError('Unexpected public content type: ' + mime)
			css = body.decode('utf-8')
			(out / (label + '.css')).write_text(css, encoding='utf-8')
			report[label] = {
				'status': status, 'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(),
				'has_instance_actions': '.pf-instance-actions' in css,
				'has_instance_control': '.pf-instance-control' in css,
				'has_field_layout': '.pf-formlayout' in css,
				'has_legacy_wrapper': '.instanceAddAbove' in css,
			}
		except Exception as error:
			report[label] = {'error': str(error)}

(out / 'report.json').write_text(json.dumps(report, indent='\t', ensure_ascii=False), encoding='utf-8')
print(json.dumps(report, indent='\t', ensure_ascii=False))
if any('error' in entry for entry in report.values()):
	raise SystemExit('Some public CSS endpoints were unavailable; audit incomplete')
