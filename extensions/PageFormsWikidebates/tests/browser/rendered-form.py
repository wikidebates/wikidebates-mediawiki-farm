#!/usr/bin/env python3
"""Exercise the actual form and ResourceLoader CSS on a loopback CI wiki."""
import json
import os
from pathlib import Path
from urllib.parse import urlencode, urlparse
from playwright.sync_api import sync_playwright

origin = os.environ['PF_TEST_ORIGIN'].rstrip('/')
assert urlparse(origin).hostname in ('127.0.0.1', 'localhost'), 'Disposable loopback wiki required'
artifacts = Path(os.environ['PF_ARTIFACT_DIR'])
artifacts.mkdir(parents=True, exist_ok=True)
skin = os.environ.get('PF_TEST_SKIN', 'vector-2022')
assert skin in ('vector-2022', 'minerva'), 'Unsupported test skin'


def measure(page, expected_count, mobile):
	return page.locator('#pfForm').evaluate("""(form, options) => {
		const instances = Array.from(form.querySelectorAll('.multipleTemplateList > .multipleTemplateInstance'));
		const rect = node => node.getBoundingClientRect().toJSON();
		return instances.map(instance => {
			const toolbar = instance.querySelector(':scope > .pf-instance-actions');
			const grid = instance.querySelector(':scope > .multipleTemplateInstanceTable');
			const main = grid.querySelector(':scope > .instanceMain');
			const controls = Array.from(toolbar.querySelectorAll(':scope > .pf-instance-control'))
				.filter(node => node.getClientRects().length);
			return {
				toolbar: rect(toolbar), grid: rect(grid), main: rect(main),
				display: getComputedStyle(toolbar).display,
				fieldGrid: getComputedStyle(grid).display,
				controls: controls.map(node => ({
					...rect(node), name: node.className,
					disabled: node.disabled || false,
					color: getComputedStyle(node).color,
					fontSize: getComputedStyle(node).fontSize
				}))
			};
		});
	}""", {'count': expected_count, 'mobile': mobile})


def check_layout(page, count, mobile):
	data = measure(page, count, mobile)
	assert len(data) == count, data
	size = 44 if mobile else 32
	for index, item in enumerate(data):
		t, g, f = item['toolbar'], item['grid'], item['main']
		buttons = item['controls']
		assert item['display'] == 'flex' and item['fieldGrid'] == 'grid', item
		assert len(buttons) == (4 if count > 1 else 2), item
		assert t['y'] + t['height'] <= g['y'] + 1, ('toolbar overlaps field grid', item)
		assert abs(t['right'] - g['right']) <= 1, ('toolbar not right aligned', item)
		assert f['width'] >= g['width'] - (1 if mobile else 25), ('fields narrowed', item)
		assert abs(f['y'] - g['y']) <= 1, ('field row', item)
		assert abs(t['width'] - (len(buttons) * size + (len(buttons) - 1) * 2)) <= 1, ('toolbar not compact', item)
		expected = ['pf-instance-up', 'pf-instance-down', 'addAboveButton', 'removeButton'] if count > 1 else ['addAboveButton', 'removeButton']
		buttons.sort(key=lambda button: button['x'])
		for i, (name, button) in enumerate(zip(expected, buttons)):
			assert name in button['name'].split(), ('wrong order', item)
			assert abs(button['width'] - size) <= 1 and abs(button['height'] - size) <= 1, ('wrong control size', item)
			assert abs(button['y'] - buttons[0]['y']) <= 1, ('controls on different rows', item)
			if i:
				assert abs(button['x'] - buttons[i - 1]['right'] - 2) <= 1, ('control gap', item)
		if count > 1:
			assert buttons[0]['disabled'] == (index == 0), item
			assert buttons[1]['disabled'] == (index == count - 1), item
	return data


def check_painted_icons(page):
	# A DOM icon can exist but be invisible. Compare actual raster output.
	for control in page.locator('#pfForm .pf-instance-actions > .pf-instance-control:visible').all():
		painted = control.screenshot(animations='disabled')
		svg = control.locator('svg')
		if svg.count():
			old = svg.evaluate("(node) => { const old = node.style.visibility; node.style.visibility = 'hidden'; return old; }")
			try:
				blank = control.screenshot(animations='disabled')
			finally:
				svg.evaluate('(node, old) => { node.style.visibility = old; }', old)
		else:
			old = control.inner_text()
			assert old in ('\u2191', '\u2193')
			try:
				control.evaluate("(node) => { node.textContent = ''; }")
				blank = control.screenshot(animations='disabled')
			finally:
				control.evaluate('(node, old) => { node.textContent = old; }', old)
		assert painted != blank, ('invisible icon', control.get_attribute('class'))


def run_case(browser, mobile):
	context = browser.new_context(viewport={'width': 390 if mobile else 1280, 'height': 850}, has_touch=mobile)
	# Block incidental non-loopback requests (e.g. skin links or images).
	context.route('**/*', lambda route: route.continue_()
		if urlparse(route.request.url).hostname in ('127.0.0.1', 'localhost', None)
		else route.abort())
	page = context.new_page()
	label = 'mobile' if mobile else 'desktop'
	errors = []
	page.on('pageerror', lambda error: errors.append(str(error)))
	url = origin + '/index.php?' + urlencode({
		'title': 'Special:FormEdit', 'form': 'PFLayout', 'target': 'PFLayoutTarget',
		'useskin': skin, 'uselang': 'fr'
	})
	try:
		# Check the actual served CSS, after LESS processing and RL minification.
		styles = context.request.get(origin + '/load.php?' + urlencode({
			'modules': 'ext.pageforms.main.styles', 'only': 'styles', 'skin': skin, 'lang': 'fr'
		}))
		assert styles.ok, (styles.status, styles.text()[:300])
		assert 'text/css' in styles.headers.get('content-type', ''), styles.headers
		css = styles.text()
		(artifacts / (label + '-resource-loader.css')).write_text(css, encoding='utf-8')
		assert '.pf-formlayout' in css and '.pf-instance-control' in css, 'Incomplete ResourceLoader stylesheet'
		response = page.goto(url, wait_until='load')
		assert response and response.ok, 'Form HTTP error'
		page.wait_for_function("window.mw && mw.loader.getState('ext.pageforms.main') === 'ready'")
		page.wait_for_function("document.querySelectorAll('#pfForm .multipleTemplateInstance > .pf-instance-actions').length === 3")
		assert page.evaluate("mw.config.get('skin')") == skin
		assert page.locator('body').evaluate("(body, skin) => body.classList.contains('skin-' + skin)", skin)
		page.evaluate("async () => { await document.fonts.ready; await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))); }")
		initial = check_layout(page, 3, mobile)
		(artifacts / (label + '-geometry.json')).write_text(json.dumps(initial, indent='\t'), encoding='utf-8')
		page.locator('#pfForm .multipleTemplateInstance').first.screenshot(path=str(artifacts / (label + '-instance.png')), animations='disabled')
		page.screenshot(path=str(artifacts / (label + '-form.png')), full_page=True, animations='disabled')
		check_painted_icons(page)

		instances = page.locator('#pfForm .multipleTemplateList > .multipleTemplateInstance')
		# Wikidebates renders its single-line text input as an autogrowing textarea.
		names = lambda: instances.locator('[name$="[Name]"]').evaluate_all('(nodes) => nodes.map(node => node.value)')
		assert names() == ['First', 'Second', 'Third'], names()
		instances.nth(1).locator(':scope > .pf-instance-actions > .pf-instance-up').click()
		assert names() == ['Second', 'First', 'Third'], names()
		instances.nth(1).locator(':scope > .pf-instance-actions > .addAboveButton').click()
		assert instances.count() == 4, 'Adding above failed in actual form'
		page.evaluate("async () => { await Promise.all(document.getAnimations().map(animation => animation.finished.catch(() => {}))); }")
		check_layout(page, 4, mobile)
		instances.nth(1).locator(':scope > .pf-instance-actions > .removeButton').click()
		assert instances.count() == 3, 'Remove failed'
		page.locator('#pfForm .pf-instance-undo button').click()
		assert instances.count() == 4, 'Undo failed'
		assert not errors, errors
		print(json.dumps({'skin': skin, 'mobile': mobile, 'instances': 3, 'layout': 'pass', 'icons_painted': 'pass', 'add_move_remove_undo': 'pass'}))
	except Exception:
		page.screenshot(path=str(artifacts / (label + '-failure.png')), full_page=True, animations='disabled', timeout=10000)
		(artifacts / (label + '-failure.html')).write_text(page.content(), encoding='utf-8')
		raise
	finally:
		context.close()


with sync_playwright() as playwright:
	engine = os.environ.get('PF_BROWSER', 'chromium')
	if engine == 'firefox':
		browser = playwright.firefox.launch(headless=True)
	elif engine == 'webkit':
		browser = playwright.webkit.launch(headless=True)
	else:
		browser = playwright.chromium.launch(headless=True, executable_path=os.environ.get('CHROMIUM') or None, args=['--no-sandbox'])
	try:
		for mobile in (False, True):
			run_case(browser, mobile)
	finally:
		browser.close()
