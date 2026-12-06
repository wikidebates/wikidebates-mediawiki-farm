#!/usr/bin/env python3
"""Real FormEdit, real category API and ResourceLoader on a private wiki."""
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlencode, urlparse
import shutil
from playwright.sync_api import sync_playwright, expect

lab, lang, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
assert lang in ('fr', 'en')
assert (lab / 'lab-marker').read_text().strip() == 'WD-CATEGORY-LAB-15B'
fixture = json.loads((lab / 'prepared' / (lang + '.json')).read_text())
origin = 'http://127.0.0.1:8765'
api_url = origin + '/api.php'
SKIN = os.environ.get('WD_LAB_SKIN', 'vector-2022')
BACKEND = (lab / 'backend').read_text().strip()
assert SKIN in ('vector-2022', 'minerva') and BACKEND in ('sqlite', 'mariadb')
assert SKIN != 'minerva' or os.environ.get('GITHUB_REPOSITORY') == 'wikidebates/MinervaNeue'
A = 'WD lab Alpha (A)'
B = "WD lab Beta's (B)"
F = 'WD lab New (C)'
E = 'WD lab Missing (red link)'
SIBLING = 'WD lab Untouched sibling'
LABEL = 'titre-affiché' if lang == 'fr' else 'displayed-title'
SELECT = 'select.pfTokens[data-wd-category-title="v2"]'
ACTIVE = '#pfForm ' + SELECT + ':not(.multipleTemplateStarter *):not(.pf-removed-instance *)'


def browser_context(browser):
	if SKIN == 'minerva':
		return browser.new_context(viewport={'width': 390, 'height': 850}, has_touch=True, is_mobile=True)
	return browser.new_context(viewport={'width': 1280, 'height': 850})


def form_url(role, target):
	params = {'title': 'Special:FormEdit', 'form': role['title'], 'target': target, 'useskin': SKIN}
	if SKIN == 'minerva':
		params['useformat'] = 'mobile'
	return origin + '/index.php?' + urlencode(params)


def check_skin(page):
	assert page.evaluate("mw.config.get('skin')") == SKIN, 'Unexpected skin'
	assert page.locator('body').evaluate("(body, skin) => body.classList.contains('skin-' + skin)", SKIN)
	if SKIN == 'minerva':
		assert page.evaluate('navigator.maxTouchPoints > 0'), 'Not a touch context'


def api(context, action, method='get', **params):
	params.update(action=action, format='json', formatversion='2')
	if method == 'post':
		response = context.request.post(api_url, form=params)
	else:
		response = context.request.get(api_url, params=params)
	assert response.ok, ('API status', action, response.status)
	data = response.json()
	assert 'error' not in data, ('API error', action, data.get('error', {}).get('code'))
	return data


def login(context):
	token = api(context, 'query', meta='tokens', type='login')['query']['tokens']['logintoken']
	result = api(context, 'login', method='post', lgname='WDLabAdmin',
		lgpassword=(lab / lang / 'pass.txt').read_text().strip(), lgtoken=token)
	assert result['login']['result'] == 'Success', 'Disposable login failed'
	return api(context, 'query', meta='tokens')['query']['tokens']['csrftoken']


def read(context, target):
	data = api(context, 'query', prop='revisions', titles=target, rvprop='ids|content', rvslots='main')
	revision = data['query']['pages'][0]['revisions'][0]
	return revision['revid'], revision['slots']['main']['content']


def values(source, child):
	return [m.strip() for m in re.findall(r'\{\{\s*' + re.escape(child) + r'\s*\|[^{}]*?\bpage\s*=([^|{}]*)', source)]


def fields(page):
	return page.locator(ACTIVE)


def state(page):
	return fields(page).evaluate_all("""els => els.map(el => {
		const match = /^(.*)\[([^\[\]]+)\](?:\[\])?$/.exec(el.name);
		const marker = match && el.form.elements.namedItem(match[1] + '[map_field][' + match[2] + ']');
		return {name: el.name, values: Array.from(el.selectedOptions, o => o.value),
			labels: Array.from(el.selectedOptions, o => o.textContent),
			marker: marker && marker.value, initialized: !!jQuery(el).data('select2')};
	})""")


def instance(page, index):
	return fields(page).nth(index).locator('xpath=ancestor::div[contains(concat(" ", normalize-space(@class), " "), " multipleTemplateInstance ")][1]')


def choose(page, index, term, title, requests, check_short=False):
	row = instance(page, index)
	row.scroll_into_view_if_needed()
	field = fields(page).nth(index)
	expect(field).to_have_class(re.compile(r'pf-tokens-initialized'), timeout=15000)
	search = row.locator('.select2-search__field')
	expect(search).to_be_visible()
	if check_short:
		before = len(requests)
		search.fill('W')
		page.wait_for_timeout(650)
		assert len(requests) == before, 'One-character request was sent'
	search.fill(term)
	option = page.locator('.select2-results__option').filter(has_text=title)
	expect(option).to_have_count(1, timeout=15000)
	option.click()
	assert state(page)[index]['values'] == [title], state(page)
	assert state(page)[index]['marker'] == 'wd-category-title-v2', state(page)


def run_case(browser, index, role):
	context = browser_context(browser)
	context.route('**/*', lambda route: route.continue_()
		if urlparse(route.request.url).hostname in ('127.0.0.1', None) else route.abort())
	page = context.new_page()
	page.set_default_timeout(12000)
	errors, requests, posts = [], [], []
	page.on('pageerror', lambda e: errors.append(str(e)[:800]))
	def request(req):
		if 'pfautocomplete' in req.url:
			requests.append(req.url[:400])
		if req.method == 'POST' and 'wpSave' in (req.post_data or ''):
			posts.append(urlparse(req.url).path)
	page.on('request', request)
	record = {'form': role['title'], 'language': lang, 'skin': SKIN, 'backend': BACKEND, 'completed': False}
	try:
		token = login(context)
		target = 'WD http parent ' + str(index)
		other = fixture['forms'][index ^ 1]
		C = 'WD lab Titre ' + role['delimiter'] + ' séparé'
		initial = [A, B, C, E]
		key = ('sujet' if lang == 'fr' else 'topic') if index < 2 else ('résumé' if lang == 'fr' else 'summary')
		source = '{{' + role['parent'] + '\n|' + key + '=WD lab retained text\n|' + role['field'] + '=\n'
		for i, value in enumerate(initial):
			source += '{{' + role['child'] + '|page=' + value + '|' + LABEL + '=Relation label ' + str(i) + '}}\n'
		source += '|' + other['field'] + '={{' + other['child'] + '|page=' + SIBLING + '|' + LABEL + '=Sibling label}}\n}}'
		assert api(context, 'edit', method='post', title=target, text=source, token=token)['edit']['result'] == 'Success'
		before, old = read(context, target)
		assert values(old, role['child']) == initial
		record['stage'] = 'real-autocomplete-api'
		results = api(context, 'pfautocomplete', category='Arguments', substr='WD lab Shared label')['pfautocomplete']
		assert {A, B}.issubset({r['title'] for r in results}), results
		record['stage'] = 'real-form-and-resourceloader'
		url = form_url(role, target)
		response = page.goto(url, wait_until='load')
		assert response and response.ok, 'Form HTTP error'
		page.wait_for_function("window.mw && mw.loader.getState('ext.pageforms.main') === 'ready' && mw.pageFormsDrafts && mw.pageFormsDrafts.categoryWireVersion === 2", timeout=25000)
		check_skin(page)
		expect(fields(page)).to_have_count(4)
		page.wait_for_timeout(650)
		st = state(page)
		record['initial'] = st
		assert [x['values'] for x in st] == [[v] for v in initial], st
		assert all('WD lab Shared label' in x['labels'][0] for x in st[:2]), st
		assert not requests, ('Unexpected autocomplete before typing', requests)
		record['stage'] = 'real-add-remove-and-selection'
		instance(page, 1).locator('.removeButton').click()
		expect(fields(page)).to_have_count(3)
		instance(page, 0).locator('.addAboveButton').click()
		expect(fields(page)).to_have_count(4)
		choose(page, 0, 'WD lab Shared label', B, requests, True)
		instance(page, 0).locator('textarea[name$="[' + LABEL + ']"]').fill('New relation label')
		# Remove the old A; preserve delimiter and red-link rows.
		instance(page, 1).locator('.removeButton').click()
		expect(fields(page)).to_have_count(3)
		instance(page, 1).locator('.addAboveButton').click()
		expect(fields(page)).to_have_count(4)
		choose(page, 1, 'WD lab New', F, requests)
		instance(page, 1).locator('textarea[name$="[' + LABEL + ']"]').fill('Second new relation label')
		instance(page, 2).locator('.pf-instance-up').click()
		expected = [B, C, F, E]
		assert [x['values'] for x in state(page)] == [[v] for v in expected], state(page)
		record['stage'] = 'actual-browser-post'
		record['before_save'] = state(page)
		assert page.evaluate("mw.loader.getState('ext.pageforms.select2')") == 'ready'
		page.locator('#pfForm [name=wpSummary]').fill('Disposable browser category test')
		page.locator('#pfForm [name=wpSave]:visible').click()
		saved = before
		for _ in range(25):
			saved, text = read(context, target)
			if saved != before:
				break
			page.wait_for_timeout(400)
		assert saved != before and posts, ('No saved revision or no form POST', saved, before, posts)
		assert values(text, role['child']) == expected, text
		assert values(text, other['child']) == [SIBLING], text
		assert 'WD lab retained text' in text and 'New relation label' in text and 'Second new relation label' in text, text
		record.update(completed=True, stage='saved', revision=saved, values=expected, form_posts=len(posts))
	except Exception as exc:
		record['error'] = str(exc)[:2500]
		try:
			record['body_excerpt'] = page.locator('body').inner_text(timeout=2000)[:2500]
			record['last_fields'] = state(page)
		except Exception:
			pass
	finally:
		record['autocomplete_requests'] = len(requests)
		record['page_errors'] = errors[:12]
		context.close()
		print(json.dumps(record, ensure_ascii=False), flush=True)
	return record



if __name__ == '__main__':
	with sync_playwright() as pw:
		executable = shutil.which('google-chrome') or shutil.which('chromium')
		assert executable, 'No Chromium-compatible browser found on hosted runner'
		browser = pw.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
		records = []
		try:
			for i, role in enumerate(fixture['forms']):
				records.append(run_case(browser, i, role))
				(out / (lang + '.json')).write_text(json.dumps(records, ensure_ascii=False, indent='\t') + '\n')
		finally:
			browser.close()
	assert len(records) == 4 and all(r['completed'] for r in records), 'HTTP integration failed'
