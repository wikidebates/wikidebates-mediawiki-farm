#!/usr/bin/env python3
"""Exercise cached-client upgrades, decoder-only rollback and real local drafts.

Switch exact files in the private CI wiki only, never on a production checkout.
Every page load obtains the chosen version from the real ResourceLoader.
"""
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode, urlparse
from playwright.sync_api import sync_playwright, expect

# http-browser uses argv for the common lab, language and report directory.
b = importlib.import_module('http-browser')
lab, lang, out = b.lab.resolve(), b.lang, b.out
assert os.environ.get('GITHUB_ACTIONS') == 'true'
assert lab.parent == (Path(os.environ['RUNNER_TEMP']) / 'wd-category-home').resolve()
assert lab.name.startswith('wd-category-lab15.')
assert (lab / 'backend').read_text().strip() in ('sqlite', 'mariadb')
if b.BACKEND == 'mariadb':
	assert (lab / 'mysql.sock').is_socket() and not (lab / 'mysql.sock').is_symlink()
assert (lab / 'lab-marker').read_text().strip() == 'WD-CATEGORY-LAB-15B'
pf = lab / 'core/extensions/PageFormsWikidebates'
original = lab / 'prepared/PageFormsWikidebates'
php = 'includes/PF_FormField.php'
js = ['libs/' + name for name in ('PF_ComboBoxInput.js', 'PF_drafts.js',
	'PF_formSubmission.js', 'ext.pf.select2.base.js', 'ext.pf.select2.tokens.js')]
paths = [php, *js]
assert all((pf / path).resolve() == pf / path for path in paths)
candidate = {path: (pf / path).read_bytes() for path in paths}
legacy = {path: (original / path).read_bytes() for path in paths}
decoder = subprocess.check_output([str(lab / 'php-lab'), '-r',
	'require $argv[1]; echo ProtocolPatch::build(file_get_contents($argv[2]), false);',
	str(Path(__file__).with_name('ProtocolPatch.php')), str(original / php)])
assert decoder != candidate[php] and decoder != legacy[php]
assert all(candidate[path] != legacy[path] for path in js)
# Lint the exact decoder before serving it.
decoder_path = lab / 'decoder-check.php'
decoder_path.write_bytes(decoder)
subprocess.run([str(lab / 'php-lab'), '-l', str(decoder_path)], check=True)
role = b.fixture['forms'][2]
other = b.fixture['forms'][3]
READY = 'wd-category-title-v2'
PENDING = 'wd-category-pending-v2:'
b.ACTIVE = '#pfForm select.pfTokens[name$="[page][]"]:not(.multipleTemplateStarter *):not(.pf-removed-instance *)'

def switch(emitter, new_js):
	(pf / php).write_bytes(candidate[php] if emitter else decoder)
	for path in js:
		(pf / path).write_bytes(candidate[path] if new_js else legacy[path])

def seed(context, token, target, titles):
	key = 'résumé' if lang == 'fr' else 'summary'
	source = '{{' + role['parent'] + '\n|' + key + '=WD lab retained text\n|' + role['field'] + '=\n'
	for value in titles:
		source += '{{' + role['child'] + '|page=' + value + '|' + b.LABEL + '=Existing label}}\n'
	source += '|' + other['field'] + '={{' + other['child'] + '|page=' + b.SIBLING + '|' + b.LABEL + '=Sibling label}}\n}}'
	assert b.api(context, 'edit', method='post', title=target, text=source, token=token)['edit']['result'] == 'Success'
	return b.read(context, target)

def open_form(page, target, emitter, new_js, count):
	url = b.form_url(role, target)
	response = page.goto(url, wait_until='load')
	assert response and response.ok
	page.wait_for_function("window.mw && mw.loader.getState('ext.pageforms.main') === 'ready' && !!mw.pageFormsDrafts", timeout=25000)
	assert page.evaluate("mw.pageFormsDrafts.categoryWireVersion === 2") == new_js
	b.check_skin(page)
	expect(b.fields(page)).to_have_count(count)
	assert b.fields(page).first.get_attribute('data-wd-category-title') == ('v2' if emitter else None)
	page.wait_for_function("!!jQuery('#pfForm').data('pfDraftController')")
	assert page.evaluate("mw.config.get('wgPageFormsDraftContext').user > 0")
	return url

def add_choice(page, emitter, new_js):
	b.instance(page, 0).locator('.addAboveButton').click()
	row = b.instance(page, 0)
	row.scroll_into_view_if_needed()
	field = b.fields(page).first
	expect(field).to_have_class(re.compile(r'pf-tokens-initialized'), timeout=15000)
	row.locator('.select2-search__field').fill('WD lab Shared label')
	option = page.locator('.select2-results__option').filter(has_text=b.B)
	expect(option).to_have_count(1, timeout=15000)
	option.click()
	state = b.state(page)[0]
	if emitter and new_js:
		assert state['values'] == [b.B] and state['marker'] == READY, state
	elif emitter:
		assert state['values'] != [b.B] and b.B in state['values'][0], state
		assert state['marker'].startswith(PENDING), state
	else:
		assert state['marker'] == 'true', state
		assert b.B in state['values'][0], state
	row.locator('textarea[name$="[' + b.LABEL + ']"]').fill('New compatibility label')
	return state

def submit(page, context, target, before, expected, reject=False):
	page.locator('#pfForm [name=wpSummary]').fill('Disposable compatibility test')
	with page.expect_response(lambda response: response.request.method == 'POST' and
			'wpSave' in (response.request.post_data or ''), timeout=30000) as response:
		page.locator('#pfForm [name=wpSave]:visible').click()
	res = response.value
	if reject:
		body = res.text()
		assert 'Category input protocol mismatch' in body, ('Unexpected failure response', res.status, body[:1000])
		after, text = b.read(context, target)
		assert after == before[0] and text == before[1], 'A rejected form changed the page'
		return {'http_status': res.status, 'revision_unchanged': True}
	for _ in range(25):
		after, text = b.read(context, target)
		if after != before[0]:
			break
		page.wait_for_timeout(400)
	assert after != before[0], ('No new revision', res.status)
	assert b.values(text, role['child']) == expected, text
	assert b.values(text, other['child']) == [b.SIBLING], text
	assert 'WD lab retained text' in text and 'New compatibility label' in text, text
	return {'http_status': res.status, 'revision': after, 'values': expected}

def draft_save(page):
	key = page.evaluate("""async () => {
		const controller = jQuery('#pfForm').data('pfDraftController');
		await controller.save();
		return controller.key;
	}""")
	assert key and page.evaluate("(key) => localStorage.getItem(key) !== null", key)
	return key

def probe_recovery(page, raw):
	# The production UI deliberately catches restore errors. Keep the actual
	# exception and recursive validation scope in this synthetic lab only.
	return page.evaluate("""raw => {
		const $form = jQuery('#pfForm');
		const draft = JSON.parse(raw);
		const drafts = mw.pageFormsDrafts;
		const original = drafts.validate;
		const failures = [];
		function fields(scope, starter) {
			return scope.find('input,select,textarea').filter(function () {
				if (!mw.pageFormsEditState.isField(this, starter) || this.readOnly) { return false; }
				const parent = jQuery(this).closest('.multipleTemplateInstance,.multipleTemplateStarter')[0];
				return scope.is('.multipleTemplateInstance,.multipleTemplateStarter') ? parent === scope[0] : !parent;
			}).get().map(el => {
				const match = /^(.*)\\[([^\\[\\]]+)\\](?:\\[\\])?$/.exec(el.name || '');
				const name = match && match[1] + '[map_field][' + match[2] + ']';
				const marker = name && el.form && el.form.elements.namedItem(name);
				return {name: el.name, origName: el.getAttribute('origname'), type: el.type,
					disabled: el.disabled, readOnly: el.readOnly, classes: el.className,
					category: el.getAttribute('data-wd-category-title'), marker: marker && marker.value,
					markerCount: name ? Array.from(el.form.elements).filter(x => x.name === name).length : 0,
					initialized: !!jQuery(el).data('select2')};
			});
		}
		drafts.validate = function (scope, data, depth = 0, starter = false, ...rest) {
			try {
				return original.call(this, scope, data, depth, starter, ...rest);
			} catch (error) {
				failures.push({message: error.message, depth, starter, fields: fields(scope, starter),
					savedFields: data.fields.map(f => ({name:f.name,type:f.type,protocol:f.categoryValueProtocol})),
					savedGroupSizes: data.groups.map(g => g.instances.length)});
				throw error;
			}
		};
		let preflight;
		try { drafts.validate($form, draft.data); preflight = 'pass'; }
		catch (error) { preflight = error.message; }
		finally { drafts.validate = original; }
		window.wdDraftDiagnostic = {preflight, failures};
		// Record errors the normal UI catches, without swallowing or changing them.
		for (const [obj, method] of [[drafts, 'validate'], [drafts, 'restore'],
			[mw.pageFormsSubmission, 'begin'], [mw, 'pageFormsActivateVEFields']]) {
			const fn = obj[method];
			if (typeof fn !== 'function') { continue; }
			obj[method] = function (...args) {
				try {
					const result = fn.apply(this, args);
					if (result && typeof result.then === 'function') {
						return result.catch(error => {
							window.wdDraftDiagnostic[method] = String(error);
							throw error;
						});
					}
					window.wdDraftDiagnostic[method + 'Returned'] = result === false ? false : true;
					return result;
				} catch (error) {
					window.wdDraftDiagnostic[method] = String(error);
					throw error;
				}
			};
		}
		return window.wdDraftDiagnostic;
	}""", raw)


def run(browser, case):
	context = b.browser_context(browser)
	context.route('**/*', lambda route: route.continue_()
		if urlparse(route.request.url).hostname in ('127.0.0.1', None) else route.abort())
	page = context.new_page()
	page.set_default_timeout(12000)
	page.on('dialog', lambda dialog: dialog.accept())
	requests = []
	errors = []
	page.on('pageerror', lambda error: errors.append(str(error)[:800]))
	page.on('request', lambda req: requests.append(req.url) if 'pfautocomplete' in req.url else None)
	result = {'language': lang, 'case': case, 'skin': b.SKIN, 'backend': b.BACKEND, 'completed': False}
	try:
		token = b.login(context)
		target = 'WD compatibility ' + case
		before = seed(context, token, target, [b.F])
		emitter, new_js = {
			'legacy-unchanged': (True, False),
			'legacy-changed-refused': (True, False),
			'legacy-open-upgrade': (False, False),
			'canonical-open-rollback': (True, True),
			'decoder-new-js': (False, True),
			'canonical-draft': (True, True),
			'canonical-draft-existing': (True, True),
			'legacy-draft-same-version': (False, False),
			'legacy-draft-after-fix': (False, False),
			'legacy-draft-refused': (False, False),
		}[case]
		switch(emitter, new_js)
		result['stage'] = 'open'
		open_form(page, target, emitter, new_js, 1)
		result['initial'] = b.state(page)
		if emitter and not new_js:
			assert result['initial'][0]['marker'].startswith(PENDING)
		result['stage'] = 'edit'
		if case == 'legacy-unchanged':
			b.instance(page, 0).locator('textarea[name$="[' + b.LABEL + ']"]').fill('New compatibility label')
			assert not requests
			result.update(submit(page, context, target, before, [b.F]))
		else:
			result['choice'] = add_choice(page, emitter, new_js)
			if case == 'legacy-open-upgrade':
				switch(True, True)
			elif case == 'canonical-open-rollback':
				switch(False, False)
			elif case in ('canonical-draft', 'canonical-draft-existing', 'legacy-draft-same-version', 'legacy-draft-after-fix', 'legacy-draft-refused'):
				if case == 'canonical-draft-existing':
					b.instance(page, 1).locator('.removeButton').click()
					expect(b.fields(page)).to_have_count(1)
				result['stage'] = 'draft-save'
				key = draft_save(page)
				raw = page.evaluate('(key) => localStorage.getItem(key)', key)
				assert b.B in raw and 'New compatibility label' in raw
				assert ('"categoryValueProtocol":"v2"' in raw) == new_js
				if case == 'legacy-draft-refused':
					switch(True, True)
				elif case == 'legacy-draft-after-fix':
					switch(False, True)
				legacy_render = case in ('legacy-draft-same-version', 'legacy-draft-after-fix')
				open_form(page, target, not legacy_render, case != 'legacy-draft-same-version', 1)
				result['stage'] = 'draft-recover'
				expect(page.locator('.pf-draft-restore')).to_be_visible(timeout=15000)
				result['preflight'] = probe_recovery(page, raw)
				expected_preflight = {
					'legacy-draft-refused': 'Category draft value protocol changed; manual recovery required',
					'legacy-draft-same-version': 'Form field schema changed',
				}.get(case, 'pass')
				assert result['preflight']['preflight'] == expected_preflight, result['preflight']
				n = len(requests)
				page.locator('.pf-draft-restore').click()
				if case in ('legacy-draft-refused', 'legacy-draft-same-version'):
					expect(page.locator('.pf-draft-export')).to_be_visible(timeout=15000)
					assert [x['values'] for x in b.state(page)] == [[b.F]]
					assert page.evaluate('(key) => localStorage.getItem(key) !== null', key)
					assert b.read(context, target) == before
					result.update(recovery_refused=True, draft_retained=True, revision_unchanged=True)
				else:
					expected = [b.B] if case == 'canonical-draft-existing' else [b.B, b.F]
					expected_wire = [result['choice']['values'][0], *expected[1:]]
					expect(b.fields(page)).to_have_count(len(expected), timeout=15000)
					page.wait_for_function("""expected => [...document.querySelectorAll('#pfForm .multipleTemplateInstance select.pfTokens')].some(el => el.value === expected)""", arg=expected_wire[0])
					assert [x['values'] for x in b.state(page)] == [[v] for v in expected_wire], b.state(page)
					assert len(requests) == n, 'Draft recovery issued an autocomplete request'
					result['restored'] = b.state(page)
					result['restore_diagnostics'] = page.evaluate('window.wdDraftDiagnostic')
					result.update(submit(page, context, target, before, expected))
				result['completed'] = True
				return result
			result['stage'] = 'actual-post'
			result.update(submit(page, context, target, before, [b.B, b.F], reject=case == 'legacy-changed-refused'))
		result['completed'] = True
	except Exception as exc:
		result['error'] = str(exc)[:2500]
		try:
			result['restore_diagnostics'] = page.evaluate('window.wdDraftDiagnostic || null')
			result['body_excerpt'] = page.locator('body').inner_text(timeout=2000)[:2000]
			result['last_fields'] = b.state(page)
		except Exception:
			pass
	finally:
		result['page_errors'] = errors[:12]
		result['autocomplete_requests'] = len(requests)
		context.close()
		switch(True, True)
		print(json.dumps(result, ensure_ascii=False), flush=True)
	return result

cases = ['legacy-unchanged', 'legacy-changed-refused', 'legacy-open-upgrade',
	'canonical-open-rollback', 'decoder-new-js', 'canonical-draft', 'legacy-draft-refused',
	'canonical-draft-existing', 'legacy-draft-same-version', 'legacy-draft-after-fix']
records = []
try:
	with sync_playwright() as pw:
		executable = shutil.which('google-chrome') or shutil.which('chromium')
		assert executable
		browser = pw.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
		try:
			for case in cases:
				records.append(run(browser, case))
				(out / ('compat-' + lang + '.json')).write_text(json.dumps(records, ensure_ascii=False, indent='\t') + '\n')
		finally:
			browser.close()
finally:
	for path, content in candidate.items():
		(pf / path).write_bytes(content)
assert len(records) == len(cases) and all(record['completed'] for record in records), 'HTTP compatibility suite failed'
