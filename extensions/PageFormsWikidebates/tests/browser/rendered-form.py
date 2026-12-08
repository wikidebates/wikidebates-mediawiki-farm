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
			const row = main.querySelector('.pf-formlayout__row');
			const checkbox = main.querySelector('.checkboxesSpan input[type="checkbox"]');
			const lastRow = main.querySelector('.pf-formlayout > .pf-formlayout__row:last-child');
			const lastControls = [...lastRow.querySelectorAll('textarea,input[type="checkbox"]')].filter(el => el.getClientRects().length);
			const lastLabels = [...lastRow.querySelectorAll('label.checkboxLabel')].filter(el => el.getClientRects().length);
			const dragHandle = grid.querySelector('.instanceRearranger');
			const controls = Array.from(toolbar.querySelectorAll(':scope > .pf-instance-control'))
				.filter(node => node.getClientRects().length);
			return {
				instance: rect(instance), toolbar: rect(toolbar), grid: rect(grid), main: rect(main),
				firstRow: row ? rect(row) : null,
				lastRow: rect(lastRow),
				lastControlBottom: Math.max(...lastControls.map(node => rect(node).bottom)),
				lastLabels: lastLabels.map(rect),
				checkbox: checkbox ? rect(checkbox) : null,
				dragHandle: rect(dragHandle),
				endCompensation: getComputedStyle(instance).getPropertyValue('--pf-instance-end-compensation').trim(),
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
	size = 44 if mobile else 28
	lift = 38 if mobile else 26
	for index, item in enumerate(data):
		t, g, f = item['toolbar'], item['grid'], item['main']
		buttons = item['controls']
		box = item['instance']
		assert abs(t['top'] - box['top'] + lift) <= 1, ('toolbar not straddling top edge', item)
		assert t['bottom'] > box['top'], ('toolbar completely outside instance', item)
		assert abs(t['height'] - size - 4) <= 1, ('toolbar height', item)
		assert abs(g['top'] - box['top'] - (12 if mobile else 8)) <= 1, ('unexpected field inset', item)
		assert abs(g['top'] - t['bottom'] - 2) <= 1, ('unnecessary gap after controls', item)
		assert abs(box['bottom'] - g['bottom'] - (6 if mobile else 2)) <= 1, ('unexpected compensated bottom inset', item)
		if not mobile:
			h = item['dragHandle']
			assert abs((h['top'] - box['top']) - (box['bottom'] - h['bottom'])) <= 1, ('asymmetric drag handle', item)
		assert item['firstRow'] is not None, ('missing real form row', item)
		assert abs(item['firstRow']['top'] - g['top']) <= 1, ('gap before first real field row', item)
		if index:
			assert t['top'] >= data[index - 1]['instance']['bottom'] + 5, ('toolbar overlaps previous instance', item)
		assert item['display'] == 'flex' and item['fieldGrid'] == 'grid', item
		assert len(buttons) == (4 if count > 1 else 2), item
		assert t['y'] + t['height'] <= g['y'] + 1, ('toolbar overlaps field grid', item)
		assert abs(t['right'] - g['right']) <= 1, ('toolbar not right aligned', item)
		assert f['width'] >= g['width'] - (1 if mobile else 25), ('fields narrowed', item)
		assert abs(f['y'] - g['y']) <= 1, ('field row', item)
		assert abs(t['width'] - (len(buttons) * size + (len(buttons) - 1) * 2 + 4)) <= 1, ('toolbar not compact', item)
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


def compare_previous_spacing(page, count, mobile, label):
	# Compare the actual rendered form against the previous toolbar offsets,
	# not against an isolated mockup. No production data is involved.
	before_style = page.add_style_tag(content="""
		.multipleTemplateInstance.pf-instance-has-actions {
			--pf-instance-action-lift: 16px;
		}
		#pfForm .multipleTemplateInstance.pf-instance-has-actions > .pf-instance-actions {
			margin-block-end: 4px;
		}
		@media (max-width: 720px), (pointer: coarse) {
			.multipleTemplateInstance.pf-instance-has-actions {
				--pf-instance-action-lift: 24px;
			}
		}
	""")
	try:
		before = measure(page, count, mobile)
		page.screenshot(path=str(artifacts / (label + '-previous-spacing.png')), full_page=True, animations='disabled')
	finally:
		before_style.evaluate('(el) => el.remove()')
	after = check_layout(page, count, mobile)
	result = []
	for old, new in zip(before, after):
		old_inset = old['firstRow']['top'] - old['instance']['top']
		new_inset = new['firstRow']['top'] - new['instance']['top']
		assert abs(old_inset - new_inset - (16 if mobile else 12)) <= 1, (old, new)
		assert abs(old['instance']['height'] - new['instance']['height'] - (16 if mobile else 12)) <= 1, (old, new)
		result.append({'before_inset': old_inset, 'after_inset': new_inset,
			'before_box_height': old['instance']['height'], 'after_box_height': new['instance']['height']})
	(artifacts / (label + '-spacing-comparison.json')).write_text(json.dumps(result, indent='\t'), encoding='utf-8')
	return result


def check_bottom_spacing(page, count, mobile, label):
	# A final checkbox group is deliberately part of the actual PHP-rendered
	# fixture. Compare the old bottom padding with the new compensated inset,
	# and verify that the checkbox labels retain their full clickable area.
	after = measure(page, count, mobile)
	style = page.add_style_tag(content="""
		#pfForm .multipleTemplateInstance.pf-instance-has-actions {
			--pf-instance-end-compensation: 0px;
			padding-block-end: var( --pf-instance-padding-top );
		}
	""")
	try:
		before = measure(page, count, mobile)
	finally:
		style.evaluate('(el) => el.remove()')
	result = []
	for old, new in zip(before, after):
		assert new['checkbox'] is not None, ('missing real checkbox fixture', new)
		assert new['lastLabels'], ('missing checkbox label geometry', new)
		top = new['grid']['top'] - new['instance']['top']
		old_bottom = old['instance']['bottom'] - old['lastControlBottom']
		new_bottom = new['instance']['bottom'] - new['lastControlBottom']
		assert abs(top - (old['grid']['top'] - old['instance']['top'])) <= 1, (old, new)
		assert abs(old_bottom - new_bottom - 7) <= 1, ('bottom whitespace not reduced', old, new)
		assert abs(new['toolbar']['height'] - old['toolbar']['height']) <= 1, (old, new)
		assert len(new['lastLabels']) == len(old['lastLabels']), (old, new)
		for a, b in zip(new['lastLabels'], old['lastLabels']):
			assert abs(a['height'] - b['height']) <= 1 and abs(a['width'] - b['width']) <= 1, ('checkbox hit area changed', a, b)
		result.append({'topInset': top, 'bottomBefore': old_bottom, 'bottomAfter': new_bottom})
	# The textarea-only case must also receive the compensation, but a custom
	# last row and a minimized instance must not inherit it.
	assert page.evaluate("""() => {
		const el = document.querySelector('#pfForm .multipleTemplateInstance');
		const layout = el.querySelector('.pf-formlayout');
		const row = layout.lastElementChild;
		const read = () => parseFloat(getComputedStyle(el).paddingBlockEnd);
		const compensated = read();
		row.remove();
		const textareaOnly = read();
		const extra = document.createElement('div');
		extra.className = 'pf-formlayout__row';
		extra.textContent = 'Other field';
		layout.append(extra);
		const ordinary = read();
		extra.remove();
		layout.append(row);
		el.classList.add('minimized');
		const collapsed = read();
		el.classList.remove('minimized');
		return Math.abs(textareaOnly - compensated) < 1 &&
			Math.abs(ordinary - compensated - 6) < 1 &&
			Math.abs(collapsed - ordinary) < 1;
	}"""), 'bottom compensation is not scoped to the final field'
	(artifacts / (label + '-bottom-spacing.json')).write_text(json.dumps(result, indent='\t'), encoding='utf-8')
	return result


def check_empty_paragraphs(page):
	# MediaWiki can generate <p></p> around the converted formtable.
	# Check the actual first field offset, not just the toolbar/grid geometry.
	result = page.evaluate("""() => {
		const instances = Array.from(document.querySelectorAll('#pfForm .multipleTemplateList > .multipleTemplateInstance'));
		return instances.map(instance => {
			const main = instance.querySelector(':scope > .multipleTemplateInstanceTable > .instanceMain');
			const layout = main.querySelector(':scope > .pf-formlayout');
			const empty = Array.from(main.querySelectorAll(':scope > p:empty:first-child, :scope > p:empty:last-child'));
			const offset = layout.getBoundingClientRect().top - main.getBoundingClientRect().top;
			const hiddenActual = empty.every(p => p.getClientRects().length === 0);
			// Also exercise both boundaries when a parser version omits one.
			const leading = document.createElement('p');
			const trailing = document.createElement('p');
			main.prepend(leading);
			main.append(trailing);
			try {
				const hidden = [leading, trailing].every(p => getComputedStyle(p).display === 'none');
				leading.textContent = 'Form instructions';
				trailing.textContent = 'Form notes';
				const preservesText = [leading, trailing].every(p => getComputedStyle(p).display !== 'none' && p.getBoundingClientRect().height > 0);
				return {offset, actualEmptyParagraphs: empty.length,
					hiddenActual,
					hidden, preservesText};
			} finally {
				leading.remove();
				trailing.remove();
			}
		});
	}""")
	assert len(result) == 3, result
	for item in result:
		assert abs(item['offset']) <= 1, ('empty paragraph offsets first field', result)
		assert item['hiddenActual'] and item['hidden'] and item['preservesText'], ('empty paragraph rule is not narrowly scoped', result)
	return result


def check_painted_icons(page):
	# A DOM icon can exist but be invisible. Compare actual raster output.
	for control in page.locator('#pfForm .pf-instance-actions > .pf-instance-control:visible').all():
		control.scroll_into_view_if_needed()
		assert control.evaluate("""el => {
			const rect = el.getBoundingClientRect();
			const hit = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
			return hit === el || el.contains(hit);
		}"""), ('control obscured', control.get_attribute('class'))
		painted = control.screenshot(animations='disabled')
		assert control.locator('svg').count() == 0
		old = control.inner_text()
		assert old in ('\u2191', '\u2193', '+', '\u00d7')
		assert control.get_attribute('aria-label')
		try:
			control.evaluate("(node) => { node.textContent = ''; }")
			blank = control.screenshot(animations='disabled')
		finally:
			control.evaluate('(node, old) => { node.textContent = old; }', old)
		assert painted != blank, ('invisible icon', control.get_attribute('class'))


def check_missing_toolbar_styles(page):
	# Reproduce the reported failure: JavaScript ran but its toolbar CSS did
	# not apply. Delete only matching rules (including nested media rules)
	# from the actual ResourceLoader stylesheets, then restore them.
	result = page.evaluate("""() => {
		const removed = [];
		function removeRules(sheet) {
			for (let i = sheet.cssRules.length - 1; i >= 0; i--) {
				const rule = sheet.cssRules[i];
				if (rule.selectorText && rule.selectorText.includes('.pf-instance-actions')) {
					removed.push([sheet, i, rule.cssText]);
					sheet.deleteRule(i);
				} else if (rule.cssRules) {
					removeRules(rule);
				}
			}
		}
		for (const sheet of document.styleSheets) {
			try { removeRules(sheet); } catch (e) {
				if (e.name !== 'SecurityError') throw e;
			}
		}
		try {
			const bars = Array.from(document.querySelectorAll('#pfForm .multipleTemplateInstance > .pf-instance-actions'));
			return {
				removed: removed.length,
				bars: bars.map(bar => ({
					height: bar.getBoundingClientRect().height,
					display: getComputedStyle(bar).display,
					svgs: bar.querySelectorAll('svg').length,
					text: bar.textContent
				}))
			};
		} finally {
			for (const [sheet, index, css] of removed.reverse()) {
				sheet.insertRule(css, index);
			}
		}
	}""")
	assert result['removed'] > 0, ('failure injection did not remove toolbar styles', result)
	assert len(result['bars']) == 3, result
	for bar in result['bars']:
		assert bar['display'] != 'flex', ('toolbar CSS still active', result)
		assert bar['svgs'] == 0 and bar['height'] <= 100, ('oversized unstyled toolbar', result)
		assert all(glyph in bar['text'] for glyph in ('\u2191', '\u2193', '+', '\u00d7')), result
	return result


def check_undo_notice(page, mobile, label):
	instances = page.locator('#pfForm .multipleTemplateList > .multipleTemplateInstance')
	before = instances.locator('[name$="[Name]"]').evaluate_all('(nodes) => nodes.map(node => node.value)')
	instances.nth(1).locator(':scope > .pf-instance-actions > .removeButton').click()
	assert instances.count() == len(before) - 1
	notice = page.locator('#pfForm .pf-instance-undo')
	button = notice.locator('button')
	assert notice.locator('[role="status"]').inner_text() == 'Bloc retiré.'
	assert button.inner_text() == 'Annuler'
	assert notice.locator('[role="status"] button').count() == 0
	assert button.evaluate('(el) => document.activeElement === el')
	geometry = notice.evaluate("""el => {
		const rect = node => node.getBoundingClientRect().toJSON();
		const button = el.querySelector('button');
		const message = el.querySelector('[role="status"]');
		const style = getComputedStyle(el);
		const buttonStyle = getComputedStyle(button);
		const luminance = color => color.match(/[\\d.]+/g).slice(0, 3).map(Number)
			.map(n => n / 255).map(n => n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4)
			.reduce((sum, n, i) => sum + n * [0.2126, 0.7152, 0.0722][i], 0);
		const contrast = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
		return {notice: rect(el), button: rect(button), message: rect(message),
			display: style.display, border: style.borderTopStyle,
			contrast: contrast(luminance(buttonStyle.color), luminance(style.backgroundColor)),
			previous: rect(el.previousElementSibling),
			nextToolbar: rect(el.nextElementSibling.querySelector('.pf-instance-actions'))};
	}""")
	n, b, m = geometry['notice'], geometry['button'], geometry['message']
	assert geometry['display'] == 'flex' and geometry['border'] == 'solid', geometry
	assert geometry['contrast'] >= 4.5, geometry
	assert b['height'] >= (44 if mobile else 32), geometry
	assert n['height'] <= (60 if mobile else 48), geometry
	assert b['left'] >= m['right'] - 1 or b['top'] >= m['bottom'] - 1, geometry
	assert b['right'] <= n['right'] and b['bottom'] <= n['bottom'], geometry
	assert n['top'] >= geometry['previous']['bottom'] - 1, geometry
	assert n['bottom'] <= geometry['nextToolbar']['top'] + 1, geometry
	notice.screenshot(path=str(artifacts / (label + '-undo.png')), animations='disabled')
	page.locator('#pfForm .multipleTemplateList').first.screenshot(
		path=str(artifacts / (label + '-undo-list.png')), animations='disabled')
	button.click()
	assert notice.count() == 0
	assert instances.locator('[name$="[Name]"]').evaluate_all('(nodes) => nodes.map(node => node.value)') == before
	return geometry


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
		assert '.pf-formlayout' in css, 'Incomplete initial ResourceLoader stylesheet'
		assert '.pf-instance-control' not in css, 'Toolbar rules must travel with the main JavaScript module'
		main = context.request.get(origin + '/load.php?' + urlencode({
			'modules': 'ext.pageforms.main', 'only': 'styles', 'skin': skin, 'lang': 'fr'
		}))
		assert main.ok and '.pf-instance-control' in main.text(), 'Toolbar CSS missing from main module'
		assert '.pf-instance-undo-message' in main.text(), 'Undo CSS missing from main module'
		assert '.pf-instance-undo-message' not in css, 'Undo CSS must travel with the instance script'
		(artifacts / (label + '-resource-loader-main.css')).write_text(main.text(), encoding='utf-8')
		response = page.goto(url, wait_until='load')
		assert response and response.ok, 'Form HTTP error'
		page.wait_for_function("window.mw && mw.loader.getState('ext.pageforms.main') === 'ready'")
		page.wait_for_function("document.querySelectorAll('#pfForm .multipleTemplateInstance > .pf-instance-actions').length === 3")
		assert page.evaluate("mw.config.get('skin')") == skin
		assert page.locator('body').evaluate("(body, skin) => body.classList.contains('skin-' + skin)", skin)
		page.evaluate("async () => { await document.fonts.ready; await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))); }")
		initial = check_layout(page, 3, mobile)
		spacing = compare_previous_spacing(page, 3, mobile, label)
		bottom_spacing = check_bottom_spacing(page, 3, mobile, label)
		paragraphs = check_empty_paragraphs(page)
		(artifacts / (label + '-empty-paragraphs.json')).write_text(json.dumps(paragraphs, indent='\t'), encoding='utf-8')
		(artifacts / (label + '-geometry.json')).write_text(json.dumps(initial, indent='\t'), encoding='utf-8')
		# Capture the list and form, not the instance alone: the floating
		# toolbar intentionally extends above the instance's border box.
		page.locator('#pfForm .multipleTemplateList').first.screenshot(path=str(artifacts / (label + '-instances.png')), animations='disabled')
		page.locator('#pfForm .pf-instance-actions').first.screenshot(path=str(artifacts / (label + '-toolbar.png')), animations='disabled')
		page.screenshot(path=str(artifacts / (label + '-form.png')), full_page=True, animations='disabled')
		check_painted_icons(page)
		# Exercise the exact stylesheet-loss regression in the real HTTP page.
		missing = check_missing_toolbar_styles(page)
		(artifacts / (label + '-missing-css.json')).write_text(json.dumps(missing, indent='\t'), encoding='utf-8')
		check_layout(page, 3, mobile)
		undo_light = check_undo_notice(page, mobile, label + '-light')
		check_layout(page, 3, mobile)
		# The supplied screenshot is in dark mode. Test the actual skin's
		# night palette, not hardcoded substitute colors.
		page.evaluate("""() => {
			const root = document.documentElement;
			root.classList.remove('skin-theme-clientpref-day', 'skin-theme-clientpref-os');
			root.classList.add('skin-theme-clientpref-night');
		}""")
		check_layout(page, 3, mobile)
		check_empty_paragraphs(page)
		check_painted_icons(page)
		page.locator('#pfForm .multipleTemplateList').first.screenshot(path=str(artifacts / (label + '-night-instances.png')), animations='disabled')
		page.screenshot(path=str(artifacts / (label + '-night-form.png')), full_page=True, animations='disabled')
		undo_dark = check_undo_notice(page, mobile, label + '-night')
		check_layout(page, 3, mobile)
		(artifacts / (label + '-undo-geometry.json')).write_text(
			json.dumps({'light': undo_light, 'dark': undo_dark}, indent='\t'), encoding='utf-8')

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
		print(json.dumps({'skin': skin, 'mobile': mobile, 'instances': 3, 'layout': 'pass', 'spacing': spacing, 'bottom_spacing': bottom_spacing, 'icons_painted': 'pass', 'missing_toolbar_css': missing, 'dark_mode': 'pass', 'add_move_remove_undo': 'pass'}))
	except Exception:
		page.screenshot(path=str(artifacts / (label + '-failure.png')), full_page=True, animations='disabled', timeout=10000)
		(artifacts / (label + '-failure.html')).write_text(page.content(), encoding='utf-8')
		raise
	finally:
		context.close()


def run_draft_case(browser, mobile):
	# Authenticate only to the disposable wiki; never access production accounts.
	context = browser.new_context(viewport={'width': 390 if mobile else 1280, 'height': 850}, has_touch=mobile)
	context.route('**/*', lambda route: route.continue_()
		if urlparse(route.request.url).hostname in ('127.0.0.1', 'localhost', None)
		else route.abort())
	label = 'mobile' if mobile else 'desktop'
	target = 'PFDraftTargetMobile' if mobile else 'PFDraftTargetDesktop'
	api = origin + '/api.php'
	page = context.new_page()
	errors = []
	page.on('pageerror', lambda error: errors.append(str(error)))
	url = origin + '/index.php?' + urlencode({
		'title': 'Special:FormEdit', 'form': 'PFLayout', 'target': target,
		'useskin': skin, 'uselang': 'fr'
	})
	def ready():
		page.goto(url, wait_until='load')
		page.wait_for_function("window.mw && mw.loader.getState('ext.pageforms.main') === 'ready' && !!jQuery('#pfForm').data('pfDraftController')")
		assert page.evaluate("mw.config.get('wgPageFormsDraftContext').user > 0")
		assert page.locator('.pf-edit-state').count() == 0
	try:
		token = context.request.get(api, params={'action': 'query', 'meta': 'tokens', 'type': 'login', 'format': 'json'}).json()['query']['tokens']['logintoken']
		login = context.request.post(api, form={'action': 'clientlogin', 'username': 'Admin',
			'password': 'Disposable-CI-Password-2026', 'logintoken': token,
			'loginreturnurl': origin + '/', 'format': 'json'}).json()
		assert login.get('clientlogin', {}).get('status') == 'PASS', login
		ready()
		assert not page.locator('.pf-drafts').is_visible()
		assert page.evaluate("mw.config.get('wgPageFormsDraftContext').publishedBaseline")
		# Seed one exact duplicate and one genuine divergent recovery copy.
		keys = page.evaluate("""() => {
			const $form = jQuery('#pfForm');
			const c = mw.config.get('wgPageFormsDraftContext');
			const identity = JSON.stringify([c.wiki, c.user]);
			const prefix = 'pageforms-draft-v1:' + encodeURIComponent(identity) + ':';
			const record = {version: 1, identity, context: JSON.stringify([c.form, c.target]),
				time: Date.now(), baseRevision: c.targetRevision, formRevision: c.formRevision,
				data: mw.pageFormsDrafts.capture($form)};
			localStorage.setItem(prefix + 'identical', JSON.stringify(record));
			record.data.groups[0].instances[0].fields.find(field => field.name.endsWith('[Text]')).value = 'Earlier draft';
			localStorage.setItem(prefix + 'earlier', JSON.stringify(record));
			return {identical: prefix + 'identical', earlier: prefix + 'earlier'};
		}""")
		ready()
		assert page.evaluate("(key) => localStorage.getItem(key) === null", keys['identical'])
		panel = page.locator('#pfForm .pf-drafts')
		assert panel.is_visible()
		assert panel.locator('.pf-draft-heading').inner_text() == 'Reprendre votre brouillon ?'
		assert panel.locator('button:visible').count() == 2
		assert not panel.locator('.pf-draft-export').is_visible()
		geometry = panel.evaluate("""el => {
			const buttons = [...el.querySelectorAll('button:not([hidden])')].map(b => b.getBoundingClientRect().toJSON());
			const r = el.getBoundingClientRect();
			return {buttons, panel: r.toJSON(), display: getComputedStyle(el).display};
		}""")
		assert geometry['display'] == 'grid', geometry
		for button in geometry['buttons']:
			assert button['height'] >= (44 if mobile else 32), geometry
			assert button['left'] >= geometry['panel']['left'] and button['right'] <= geometry['panel']['right'], geometry
		a, b = geometry['buttons']
		assert b['left'] >= a['right'] - 1 or b['top'] >= a['bottom'] - 1, geometry
		def assert_primary_contrast():
			ratio = panel.locator('.pf-draft-restore').evaluate("""button => {
				const style = getComputedStyle(button);
				function luminance(color) {
					const rgb = color.match(/[\\d.]+/g).slice(0, 3).map(Number);
					return rgb.map(n => n / 255).map(n => n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4)
						.reduce((sum, n, i) => sum + n * [0.2126, 0.7152, 0.0722][i], 0);
				}
				const a = luminance(style.color);
				const b = luminance(style.backgroundColor);
				return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
			}""")
			assert ratio >= 4.5, ('Recovery action text contrast', ratio)
		assert_primary_contrast()
		panel.screenshot(path=str(artifacts / (label + '-draft-light.png')), animations='disabled')
		page.evaluate("""() => {
			document.documentElement.classList.remove('skin-theme-clientpref-day', 'skin-theme-clientpref-os');
			document.documentElement.classList.add('skin-theme-clientpref-night');
		}""")
		assert_primary_contrast()
		panel.screenshot(path=str(artifacts / (label + '-draft-night.png')), animations='disabled')
		# New edits must be saved independently while the earlier offer stays.
		own_key = page.evaluate("""async () => {
			const $form = jQuery('#pfForm');
			const controller = $form.data('pfDraftController');
			$form.find('.multipleTemplateInstance [name$="[Text]"]').first().val('New publication').trigger('input');
			await controller.save();
			return controller.key;
		}""")
		assert page.evaluate("(key) => localStorage.getItem(key).includes('New publication')", own_key)
		assert page.evaluate("(key) => localStorage.getItem(key).includes('Earlier draft')", keys['earlier'])
		assert panel.is_visible()
		# A genuine successful ordinary POST must acknowledge the new record.
		with page.expect_navigation(wait_until='load', timeout=30000):
			page.locator('#pfForm [name="wpSave"]').click()
		content = context.request.get(api, params={'action': 'query', 'prop': 'revisions',
			'titles': target, 'rvprop': 'content', 'rvslots': 'main', 'formatversion': '2', 'format': 'json'}).json()
		assert 'New publication' in content['query']['pages'][0]['revisions'][0]['slots']['main']['content'], content
		receipt = page.evaluate("(key) => JSON.parse(localStorage.getItem(key) || '{}').receipt", own_key)
		assert receipt and len(receipt) == 32, 'No native submission receipt in local draft'
		assert 'pfDraftSaved' in page.evaluate('document.cookie'), 'Server did not acknowledge the native POST'
		ready()
		assert page.evaluate("(key) => localStorage.getItem(key) === null", own_key)
		assert panel.is_visible()
		assert page.evaluate("(key) => localStorage.getItem(key).includes('Earlier draft')", keys['earlier'])
		panel.locator('.pf-draft-discard').click()
		assert not panel.is_visible()
		assert page.evaluate("(key) => localStorage.getItem(key) === null", keys['earlier'])
		assert page.locator('.pf-edit-state').count() == 0
		assert not errors, errors
		print(json.dumps({'skin': skin, 'mobile': mobile, 'draft_ui': 'pass',
			'parallel_draft': 'pass', 'native_publication_receipt': 'pass', 'duplicate_suppressed': 'pass'}))
	except Exception:
		page.screenshot(path=str(artifacts / (label + '-draft-failure.png')), full_page=True, animations='disabled')
		raise
	finally:
		context.close()


def run_summary_case(browser, mobile):
	# A fresh disposable revision and a real generated FormEdit, not mock DOM.
	context = browser.new_context(viewport={'width': 390 if mobile else 1280, 'height': 850}, has_touch=mobile)
	context.route('**/*', lambda route: route.continue_()
		if urlparse(route.request.url).hostname in ('127.0.0.1', 'localhost', None)
		else route.abort())
	fr = mobile
	lang = 'fr' if fr else 'en'
	label = skin + '-summary-' + lang
	target = 'PFSummaryTargetMobile' if mobile else 'PFSummaryTargetDesktop'
	api = origin + '/api.php'
	page = context.new_page()
	errors = []
	page.on('pageerror', lambda error: errors.append(str(error)))
	url = origin + '/index.php?' + urlencode({
		'title': 'Special:FormEdit', 'form': 'PFNetSummary', 'target': target,
		'useskin': skin, 'uselang': lang
	})
	section = '/* Éléments */ ' if fr else '/* Items */ '
	def replacement(value):
		return section + ('Remplacement de « First » par « ' + value + ' »' if fr else 'Replaced “First” with “' + value + '”')
	try:
		token = context.request.get(api, params={'action': 'query', 'meta': 'tokens', 'type': 'login', 'format': 'json'}).json()['query']['tokens']['logintoken']
		login = context.request.post(api, form={'action': 'clientlogin', 'username': 'Admin',
			'password': 'Disposable-CI-Password-2026', 'logintoken': token,
			'loginreturnurl': origin + '/', 'format': 'json'}).json()
		assert login.get('clientlogin', {}).get('status') == 'PASS', login
		response = page.goto(url, wait_until='load')
		assert response and response.ok
		page.wait_for_function("window.mw && mw.loader.getState('ext.pageforms.main') === 'ready' && !!mw.pageFormsSummary.ticket(jQuery('#pfForm'))")
		page.wait_for_function("document.querySelectorAll('#pfForm .multipleTemplateInstance > .pf-instance-actions').length === 3")
		instances = page.locator('#pfForm .multipleTemplateList > .multipleTemplateInstance')
		summary = page.locator('#pfForm [name="wpSummary"]')
		def expect_summary(expected):
			page.wait_for_function("(expected) => document.querySelector('#pfForm [name=wpSummary]').value === expected", arg=expected)
		expect_summary('')
		# Two replacements and a return to the original must not accumulate.
		name = instances.first.locator('[name$="[Name]"]')
		name.fill('Intermediate')
		expect_summary(replacement('Intermediate'))
		name.fill('Final')
		expect_summary(replacement('Final'))
		name.fill('First')
		expect_summary('')
		# Keyboard/mouse reorder, then reverse; removal and undo.
		instances.nth(1).locator(':scope > .pf-instance-actions > .pf-instance-up').click()
		expect_summary(section + ('Réorganisation de la liste' if fr else 'Reordered the list'))
		instances.first.locator(':scope > .pf-instance-actions > .pf-instance-down').click()
		expect_summary('')
		instances.nth(1).locator(':scope > .pf-instance-actions > .removeButton').click()
		expect_summary(section + ('Suppression de « Second »' if fr else 'Removed “Second”'))
		page.locator('#pfForm .pf-instance-undo button').click()
		expect_summary('')
		# A true modification of the row body should not claim a replacement.
		body = instances.first.locator('[name$="[Text]"]')
		body.fill('Corrected text')
		expect_summary(section + ('Modification de « First »' if fr else 'Modified “First”'))
		body.fill('First text')
		expect_summary('')
		# Preserve a contributor's comment across automatic recalculation.
		name = instances.first.locator('[name$="[Name]"]')
		name.fill('Replacement')
		expect_summary(replacement('Replacement'))
		summary.fill(replacement('Replacement') + ' + Manual note')
		name.fill('Published replacement')
		expected = replacement('Published replacement') + ' + Manual note'
		expect_summary(expected)
		with page.expect_navigation(wait_until='load', timeout=30000):
			page.locator('#pfForm [name="wpSave"]').click()
		result = context.request.get(api, params={'action': 'query', 'prop': 'revisions',
			'titles': target, 'rvprop': 'comment|content', 'rvslots': 'main', 'formatversion': '2', 'format': 'json'}).json()
		revision = result['query']['pages'][0]['revisions'][0]
		assert revision['comment'] == expected, revision
		assert 'Published replacement' in revision['slots']['main']['content'], revision
		assert not errors, errors
		print(json.dumps({'skin': skin, 'language': lang, 'summary_publication': 'pass',
			'cancelled_edits': 'pass', 'reorder_undo': 'pass', 'remove_undo': 'pass', 'manual_preserved': 'pass'}))
	except Exception:
		page.screenshot(path=str(artifacts / (label + '-failure.png')), full_page=True, animations='disabled')
		(artifacts / (label + '-failure.html')).write_text(page.content(), encoding='utf-8')
		raise
	finally:
		context.close()



def run_native_info_case(browser, mobile):
	context = browser.new_context(viewport={'width': 390 if mobile else 1280, 'height': 850}, has_touch=mobile)
	context.route('**/*', lambda route: route.continue_()
		if urlparse(route.request.url).hostname in ('127.0.0.1', 'localhost', None)
		else route.abort())
	page = context.new_page()
	url = origin + '/index.php?' + urlencode({
		'title': 'Special:FormEdit', 'form': 'PFNativeInfo', 'target': 'PFLayoutTarget',
		'useskin': skin, 'uselang': 'fr'
	})
	try:
		response = page.goto(url, wait_until='load')
		assert response and response.ok
		page.wait_for_function("window.mw && mw.loader.getState('ext.pageforms.main') === 'ready'")
		instances = page.locator('#pfForm .multipleTemplateList > .multipleTemplateInstance')
		assert instances.count() == 3
		def check_pairs(count):
			pairs = instances.locator('button.pf-native-info-trigger').evaluate_all("""buttons => buttons.map(button => {
				const id = button.getAttribute('popovertarget');
				const panel = document.getElementById(id);
				return { id, matches: document.querySelectorAll('[id="' + id + '"]').length,
					local: panel?.parentElement === button.parentElement,
					type: button.type, label: button.getAttribute('aria-label') };
			})""")
			assert len(pairs) == count * 2, pairs
			assert len({p['id'] for p in pairs}) == len(pairs), pairs
			assert all(p['matches'] == 1 and p['local'] and p['type'] == 'button' and p['label'] for p in pairs), pairs
		check_pairs(3)
		trigger = instances.first.locator('button.pf-native-info-trigger').first
		panel = page.locator('[id="' + trigger.get_attribute('popovertarget') + '"]')
		supported = page.evaluate("CSS.supports('selector(:popover-open)')")
		if supported:
			if mobile:
				trigger.tap()
			else:
				trigger.focus()
				trigger.press('Enter')
			assert panel.evaluate("el => el.matches(':popover-open')")
			assert panel.locator('a').count() == 1 and 'the guide' in panel.inner_text()
			page.keyboard.press('Escape')
			assert not panel.evaluate("el => el.matches(':popover-open')")
		else:
			assert panel.is_visible(), 'Older browser must retain readable help'
		instances.nth(1).locator(':scope > .pf-instance-actions > .addAboveButton').click()
		assert instances.count() == 4
		check_pairs(4)
		clone_trigger = instances.nth(1).locator('button.pf-native-info-trigger').first
		clone_panel = page.locator('[id="' + clone_trigger.get_attribute('popovertarget') + '"]')
		if supported:
			clone_trigger.click()
			assert clone_panel.evaluate("el => el.matches(':popover-open')")
			assert not panel.evaluate("el => el.matches(':popover-open')")
			page.keyboard.press('Escape')
		assert 'smw-highlighter' not in page.locator('#pfForm').inner_html()
		assert page.evaluate("mw.loader.getState('ext.smw.tooltip')") is None
		print(json.dumps({'skin': skin, 'mobile': mobile, 'native_info': 'pass',
			'popover_supported': supported, 'initial_and_cloned_pairs': 'pass'}))
	finally:
		context.close()


def run_visual_editor_case(browser, mobile):
	# A real textarea, real ResourceLoader modules, Parsoid round-trip and save.
	context = browser.new_context(viewport={'width': 390 if mobile else 1280, 'height': 850}, has_touch=mobile)
	context.route('**/*', lambda route: route.continue_()
		if urlparse(route.request.url).hostname in ('127.0.0.1', 'localhost', None)
		else route.abort())
	page = context.new_page()
	label = 'visual-editor-' + ('mobile' if mobile else 'desktop')
	target = 'PFVisualTargetMobile' if mobile else 'PFVisualTargetDesktop'
	provider = os.environ.get('PF_VE_PROVIDER', 'internal')
	api = origin + '/api.php'
	errors = []
	page.on('pageerror', lambda error: errors.append(str(error)))
	console = []
	page.on('console', lambda message: console.append({
		'type': message.type, 'text': message.text
	}) if message.type in ('warning', 'error') else None)
	try:
		site = context.request.get(api, params={
			'action': 'query', 'meta': 'siteinfo', 'siprop': 'extensions', 'format': 'json'
		}).json()
		names = {extension['name'] for extension in site['query']['extensions']}
		assert 'VisualEditor' in names and 'PageForms Wikidebates' in names, names
		assert ('VEForAll' in names) == (provider == 'standalone'), names

		# Check the conversion endpoint independently of the editor runtime.
		conversion = context.request.post(api, form={
			'action': 'veforall-parsoid-utils', 'from': 'wikitext', 'to': 'html',
			'title': target, 'content': "''Migration fixture''", 'format': 'json'
		}).json()
		assert 'veforall-parsoid-utils' in conversion, conversion
		html = conversion['veforall-parsoid-utils']['content']
		assert 'Migration fixture' in html and '<i' in html, conversion
		conversion = context.request.post(api, form={
			'action': 'veforall-parsoid-utils', 'from': 'html', 'to': 'wikitext',
			'title': target, 'content': html, 'format': 'json'
		}).json()
		assert "''Migration fixture''" in conversion['veforall-parsoid-utils']['content'], conversion

		response = page.goto(origin + '/index.php?' + urlencode({
			'title': target, 'useskin': skin
		}), wait_until='load')
		assert response and response.ok
		page.wait_for_function("window.mw && typeof mw.loader.getState === 'function'")
		assert page.evaluate("mw.loader.getState('ext.veforall.main')") != 'ready'

		response = page.goto(origin + '/index.php?' + urlencode({
			'title': 'Special:FormEdit', 'form': 'PFVisualEditor', 'target': target,
			'useskin': skin, 'uselang': 'fr'
		}), wait_until='load')
		assert response and response.ok
		page.wait_for_function("window.mw && mw.loader.getState('ext.veforall.main') === 'ready'", timeout=60000)
		field = page.locator('#pfForm textarea.visualeditor')
		assert field.count() == 1
		page.wait_for_function("""() => {
			const field = jQuery('#pfForm textarea.visualeditor');
			const target = field.data('veForAllTarget');
			return target && !field.data('veForAllInitializing') &&
				target.getSurface() && target.getSurface().getHtml().includes('Initial editor text');
		}""", timeout=60000)
		# Click the actual paragraph, not the center of the outer editable
		# wrapper (which can land on an empty part of the row in Chromium).
		paragraph = page.locator('#pfForm .ve-ce-paragraphNode').first
		paragraph.click(position={'x': 4, 'y': 8})
		# Set the caret using VE's own selection API, without modifying content.
		# This makes the end-of-field position independent of native End-key
		# behavior in nested contenteditable roots across browser engines.
		page.evaluate("""() => {
			const target = jQuery('#pfForm textarea.visualeditor').data('veForAllTarget');
			const surface = target.getSurface();
			const model = surface.getModel();
			const documentModel = model.getDocument();
			const offset = documentModel.data.getNearestContentOffset(
				documentModel.getDocumentRange().end, -1
			);
			model.setSelection(new ve.dm.LinearSelection(new ve.Range(offset)));
			surface.getView().focus();
		}""")
		page.wait_for_function("""() => {
			const paragraph = document.querySelector('#pfForm .ve-ce-paragraphNode');
			const selection = window.getSelection();
			return paragraph && selection && selection.isCollapsed &&
				paragraph.contains(selection.anchorNode) &&
				document.activeElement.closest('#pfForm .ve-ce-documentNode');
		}""")
		# Send text through the browser's real editing input pipeline, not by
		# assigning innerHTML, a textarea value or the VE model directly.
		page.keyboard.insert_text(' migration verified')
		page.wait_for_function("""() => {
			const target = jQuery('#pfForm textarea.visualeditor').data('veForAllTarget');
			return target.getSurface().getHtml().includes('migration verified');
		}""")
		page.screenshot(path=str(artifacts / (label + '.png')), full_page=True, animations='disabled')
		with page.expect_navigation(wait_until='load', timeout=60000):
			page.locator('#pfForm [name="wpSave"]').click()
		result = context.request.get(api, params={
			'action': 'query', 'prop': 'revisions', 'titles': target,
			'rvprop': 'content', 'rvslots': 'main', 'formatversion': '2', 'format': 'json'
		}).json()
		content = result['query']['pages'][0]['revisions'][0]['slots']['main']['content']
		assert 'Initial editor text' in content and 'migration verified' in content, content
		assert not errors, errors
		print(json.dumps({'provider': provider, 'skin': skin, 'mobile': mobile,
			'visual_editor_registration_and_publication': 'pass'}))
	except Exception:
		page.screenshot(path=str(artifacts / (label + '-failure.png')), full_page=True, animations='disabled')
		(artifacts / (label + '-failure.html')).write_text(page.content(), encoding='utf-8')
		(artifacts / (label + '-errors.json')).write_text(json.dumps(errors), encoding='utf-8')
		diagnostics = {'console': console}
		if page.evaluate("!!window.mw && !!mw.loader"):
			diagnostics['modules'] = page.evaluate("""() => Object.fromEntries(
				mw.loader.getModuleNames().filter(name => /^ext\\.(veforall|visualEditor)\\./.test(name))
					.map(name => [name, mw.loader.getState(name)])
			)""")
			diagnostics['field'] = page.evaluate("""() => {
				const field = jQuery('#pfForm textarea.visualeditor');
				const target = field.data('veForAllTarget');
				const surface = target && target.getSurface();
				const selection = window.getSelection();
				return { count: field.length, initializing: !!field.data('veForAllInitializing'),
					target: !!target, apply: typeof jQuery.fn.applyVisualEditor,
					active: document.activeElement && document.activeElement.outerHTML.slice(0, 500),
					anchor: selection && selection.anchorNode && selection.anchorNode.nodeName,
					anchorOffset: selection && selection.anchorOffset,
					anchorText: selection && selection.anchorNode && selection.anchorNode.textContent.slice(0, 300),
					modelHtml: surface && surface.getHtml(),
					editableText: document.querySelector('#pfForm .ve-ce-documentNode')?.textContent,
					textarea: field.val() };
			}""")
		print(json.dumps(diagnostics), flush=True)
		(artifacts / (label + '-diagnostics.json')).write_text(json.dumps(diagnostics), encoding='utf-8')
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
			run_draft_case(browser, mobile)
			run_summary_case(browser, mobile)
			run_native_info_case(browser, mobile)
			run_visual_editor_case(browser, mobile)
	finally:
		browser.close()
