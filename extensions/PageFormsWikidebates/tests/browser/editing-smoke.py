#!/usr/bin/env python3
"""Chromium/Firefox smoke checks using actual bundled JS, simulated MediaWiki services.

Run from any directory with Python Playwright and Chromium installed:
    PF_BROWSER=firefox python extensions/PageFormsWikidebates/tests/browser/editing-smoke.py
No wiki API or production server is contacted.
"""
from pathlib import Path
from playwright.sync_api import sync_playwright
import json
import os
import re

root = Path(__file__).resolve().parents[4]
libs = root / 'extensions/PageFormsWikidebates/libs'
skins = libs.parent / 'skins'


def load_form_styles(page):
	# PageForms.less is CSS with one skin-variable import. Resolve those
	# color tokens explicitly so the test exercises the actual layout rules.
	# This is not a substitute for checking deployed ResourceLoader/skin CSS.
	css = (skins / 'PageForms.less').read_text(encoding='utf-8')
	css = css.replace('@import "mediawiki.skin.variables.less";', '')
	colors = {
		'border-color-base': '#a2a9b1',
		'background-color-neutral-subtle': '#f8f9fa',
		'color-emphasized': '#101418',
		'background-color-interactive-subtle': '#eaecf0',
		'color-subtle': '#54595d',
		'background-color-base': '#fff',
		'background-color-neutral': '#eaecf0',
		'border-color-subtle': '#c8ccd1',
	}
	css = re.sub(r'@([a-z][a-z-]+)', lambda match: colors.get(match[1], match[0]), css)
	assert not set(re.findall(r'@([a-z][a-z-]+)', css)) - {'media', 'keyframes'}, 'Unresolved LESS token'
	page.add_style_tag(content=css)
	page.add_style_tag(path=str(skins / 'PF_wizard.css'))
	page.add_style_tag(path=str(skins / 'PF_editing.css'))
	page.add_style_tag(path=str(skins / 'PF_instances.css'))
	page.add_style_tag(path=str(skins / 'PF_drafts.css'))


def check_instance_geometry(page, mobile):
	# Real PHP-equivalent markup, including legacy absolute wrappers and an
	# independently collapsible nested list, not just an isolated toolbar.
	page.set_content("""<!doctype html><html><body><form id="pfForm">
		<div class="multipleTemplateWrapper"><div class="multipleTemplateList">
			<div class="multipleTemplateInstance" id="outer"><div class="multipleTemplateInstanceTable">
				<div class="instanceRearranger"></div>
				<div class="instanceMain"><p></p><div class="pf-formlayout"><textarea style="width:100%;box-sizing:border-box">First</textarea></div>
					<div class="multipleTemplateWrapper"><div class="multipleTemplateList">
						<div class="multipleTemplateInstance" id="inner"><div class="multipleTemplateInstanceTable">
							<div class="instanceRearranger"></div><div class="instanceMain"><p></p><textarea style="width:100%;box-sizing:border-box">Nested</textarea><p></p></div>
							<div class="instanceAddAbove"><a class="addAboveButton"></a></div><div class="instanceRemove"><a class="removeButton"></a></div>
						</div></div>
					</div></div>
				<p></p></div><div class="instanceAddAbove"><a class="addAboveButton"></a></div><div class="instanceRemove"><a class="removeButton"></a></div>
			</div></div>
			<div class="multipleTemplateInstance minimized" id="collapsed"><div class="multipleTemplateInstanceTable">
				<div class="instanceRearranger"></div><div class="fieldValuesDisplay">Collapsed summary</div>
				<div class="instanceMain pf-hidden"><textarea>Second</textarea></div>
				<div class="instanceAddAbove"><a class="addAboveButton"></a></div><div class="instanceRemove"><a class="removeButton"></a></div>
			</div></div>
		</div></div>
	</form></body></html>""")
	page.add_style_tag(content=':root{--color-base:#202122;--background-color-interactive:#f8f9fa;} body{margin:8px;}')
	load_form_styles(page)
	page.add_script_tag(path=str(root / 'resources/lib/jquery/jquery.js'))
	page.evaluate("""() => {
		window.mw = window.mediaWiki = {
			msg: key => key, hook: () => ({add(){},fire(){}})
		};
	}""")
	page.add_script_tag(path=str(libs / 'PF_instances.js'))
	page.evaluate("mw.pageFormsInstances.update(jQuery('#pfForm'))")
	# Model site/skin styles that suppress SVG, reset native buttons, or
	# independently position legacy action wrappers. The compact toolbar
	# must be independent of those selectors and keep all actions together.
	page.add_style_tag(content="""
		#pfForm button svg { display: none !important; }
		#pfForm button { font-size: 0; float: left; margin-right: auto; }
		#pfForm .instanceAddAbove, #pfForm .instanceRemove {
			position: absolute !important; top: -11px; right: 4px;
		}
		#pfForm .instanceAddAbove { right: 38px; }
	""")
	# Styles are loaded into an already rendered document in this harness.
	# Wait for CSS transitions before sampling geometry, just as a user sees
	# the settled form. All related rectangles are then read atomically.
	page.evaluate("async () => { await document.fonts.ready; await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))); await Promise.all(document.getAnimations().map(animation => animation.finished.catch(() => {}))); }")
	for instance_id in ['outer', 'inner', 'collapsed']:
		instance = page.locator('#' + instance_id)
		toolbar = instance.locator(':scope > .pf-instance-actions')
		table = instance.locator(':scope > .multipleTemplateInstanceTable')
		field = table.locator(':scope > .fieldValuesDisplay' if instance_id == 'collapsed' else ':scope > .instanceMain')
		handle = table.locator(':scope > .instanceRearranger')
		assert toolbar.count() == 1
		assert table.locator(':scope > .pf-instance-actions').count() == 0
		assert table.locator(':scope > .instanceAddAbove, :scope > .instanceRemove').count() == 0
		geometry = instance.evaluate("""el => {
			const toolbar = el.querySelector(':scope > .pf-instance-actions');
			const grid = el.querySelector(':scope > .multipleTemplateInstanceTable');
			const field = grid.querySelector(':scope > .fieldValuesDisplay') || grid.querySelector(':scope > .instanceMain');
			const handle = grid.querySelector(':scope > .instanceRearranger');
			const rect = node => node.getBoundingClientRect().toJSON();
			return {instance: rect(el), toolbar: rect(toolbar), grid: rect(grid), field: rect(field), handle: rect(handle),
				buttons: Array.from(toolbar.querySelectorAll(':scope > .pf-instance-control'))
					.filter(button => button.getClientRects().length)
					.map(button => ({ ...rect(button), name: button.className }))};
		}""")
		t, g, f = geometry['toolbar'], geometry['grid'], geometry['field']
		box = geometry['instance']
		lift = 38 if mobile else 26
		size = 44 if mobile else 28
		assert t['width'] > 0 and g['width'] > 0 and f['width'] > 0, (instance_id, geometry)
		assert abs(t['top'] - box['top'] + lift) <= 1, ('toolbar not floating at top edge', instance_id, geometry)
		assert t['bottom'] > box['top'], ('toolbar not straddling border', instance_id, geometry)
		assert abs(t['height'] - size - 4) <= 1, ('toolbar height', instance_id, geometry)
		assert abs(g['top'] - box['top'] - (12 if mobile else 8)) <= 1, ('unexpected field inset', instance_id, geometry)
		assert abs(g['top'] - t['bottom'] - 2) <= 1, ('unnecessary gap after controls', instance_id, geometry)
		# These custom/nested/summary fixtures do not end in a converted
		# textarea or checkbox row; they keep the symmetric box padding.
		assert abs((box['bottom'] - g['bottom']) - (12 if mobile else 8)) <= 1, ('unbalanced ordinary instance padding', instance_id, geometry)
		assert t['y'] + t['height'] <= g['y'] + 1, ('toolbar overlaps grid', instance_id, t, g)
		assert f['width'] >= g['width'] - (1 if mobile else 22), ('field width lost', instance_id, f, g)
		assert abs(f['y'] - g['y']) <= 1, ('field placed in wrong grid row', instance_id, mobile, f, g, table.evaluate("(el) => ({display:getComputedStyle(el).display, rows:getComputedStyle(el).gridTemplateRows, columns:getComputedStyle(el).gridTemplateColumns, html:el.outerHTML.slice(0,600)})"))
		assert f['x'] + f['width'] <= g['x'] + g['width'] + 1, ('field overflows grid', instance_id)
		if mobile:
			assert not handle.is_visible(), 'Drag handle visible on mobile'
		else:
			h = geometry['handle']
			assert h and h['width'] == 8 and abs(h['height'] - f['height']) <= 1, ('handle distorts grid', instance_id, h, f)
		assert toolbar.locator(':scope > .instanceAddAbove, :scope > .instanceRemove').count() == 0
		buttons = toolbar.locator(':scope > .pf-instance-control:visible').all()
		assert len(buttons) == (2 if instance_id == 'inner' else 4)
		# Read all positions in a single rendering snapshot (the selector's
		# order is not a layout invariant). The toolbar must not overlap.
		rects = geometry['buttons']
		for button in buttons:
			name = button.get_attribute('class') or ''
			expected_icons = {
				'pf-instance-up': ('\u2191', 'pf-instance-up'),
				'pf-instance-down': ('\u2193', 'pf-instance-down'),
				'addAboveButton': ('+', 'pf_formedit_addanotherabove'),
				'removeButton': ('\u00d7', 'pf_formedit_remove')
			}
			glyph, label = next(value for key, value in expected_icons.items() if key in name.split())
			assert button.inner_text() == glyph
			assert button.locator('svg').count() == 0
			assert button.evaluate("(el) => getComputedStyle(el).fontSize") == '18px'
			assert button.get_attribute('aria-label') == label
			# Check actual raster paint, not merely the DOM node.
			painted = button.screenshot(animations='disabled')
			try:
				button.evaluate("(el) => { el.textContent = ''; }")
				blank = button.screenshot(animations='disabled')
				assert painted != blank, ('invisible action icon', instance_id, name)
			finally:
				button.evaluate("(el, glyph) => { el.textContent = glyph; }", glyph)
		assert len(rects) == len(buttons)
		rects.sort(key=lambda rect: rect['x'])
		assert abs(t['x'] + t['width'] - (g['x'] + g['width'])) <= 1, ('toolbar not right-aligned', instance_id, mobile, t, g)
		assert abs(t['width'] - sum(rect['width'] for rect in rects) - 2 * (len(rects) - 1) - 4) <= 1, ('toolbar not compact', instance_id, mobile, t, rects)
		expected_order = ['addAboveButton', 'removeButton'] if instance_id == 'inner' else ['pf-instance-up', 'pf-instance-down', 'addAboveButton', 'removeButton']
		assert all(expected in rect['name'].split() for expected, rect in zip(expected_order, rects)), ('action order', instance_id, rects)
		previous = None
		for rect in rects:
			assert rect['width'] == size and rect['height'] == size, (instance_id, mobile, rects)
			assert rect['x'] >= t['x'] - 1 and rect['x'] + rect['width'] <= t['x'] + t['width'] + 1, (instance_id, mobile, rects, t)
			if previous:
				assert abs(rect['x'] - previous['x'] - previous['width'] - 2) <= 1 and abs(rect['y'] - previous['y']) <= 1, ('actions not adjacent', instance_id, mobile, rects, t)
			previous = rect
	assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), 'Horizontal overflow'
	# The toolbar of the next instance must not encroach on the previous one.
	assert page.evaluate("""() => {
		const outer = document.querySelector('#outer').getBoundingClientRect();
		const next = document.querySelector('#collapsed > .pf-instance-actions').getBoundingClientRect();
		return next.top >= outer.bottom + 5;
	}"""), 'Adjacent instance toolbar overlaps preceding instance'
	# At exceptionally narrow widths the group wraps in flow instead of
	# covering the fields. Exercise a nested instance, where this can happen
	# even on an otherwise wide viewport.
	page.locator('#inner').evaluate("(el) => { el.style.width = '68px'; }")
	wrapped = page.locator('#inner').evaluate("""el => {
		const toolbar = el.querySelector(':scope > .pf-instance-actions').getBoundingClientRect();
		const grid = el.querySelector(':scope > .multipleTemplateInstanceTable').getBoundingClientRect();
		return {toolbar: toolbar.toJSON(), grid: grid.toJSON()};
	}""")
	assert wrapped['toolbar']['bottom'] <= wrapped['grid']['top'] + 1, ('wrapped actions overlap fields', wrapped)
	page.locator('#inner').evaluate("(el) => { el.style.removeProperty('width'); }")
	# Empty paragraphs from parsed forms must not create vertical gaps.
	assert page.evaluate("""() => {
		const main = document.querySelector('#outer > .multipleTemplateInstanceTable > .instanceMain');
		const nested = document.querySelector('#inner > .multipleTemplateInstanceTable > .instanceMain');
		return [main, nested].every(el => {
			const paragraphs = [...el.querySelectorAll(':scope > p')];
			return paragraphs.length === 2 && paragraphs.every(p => getComputedStyle(p).display === 'none') &&
				Math.abs(el.children[1].getBoundingClientRect().top - el.getBoundingClientRect().top) <= 1;
		});
	}"""), 'Empty paragraphs reserve space'
	# Reordering retains all existing layout nodes and their content.
	page.locator('#collapsed > .pf-instance-actions > .pf-instance-up').click()
	assert page.locator('.multipleTemplateList > .multipleTemplateInstance').first.get_attribute('id') == 'collapsed'
	assert page.locator('#inner textarea').input_value() == 'Nested'
	assert page.locator('#outer > .pf-instance-actions').count() == 1


errors = []
with sync_playwright() as p:
	engine = os.environ.get('PF_BROWSER', 'chromium').lower()
	if engine == 'firefox':
		browser = p.firefox.launch(headless=True)
	elif engine == 'chromium':
		browser = p.chromium.launch(executable_path=os.environ.get('CHROMIUM', '/usr/bin/chromium'), headless=True, args=['--no-sandbox'])
	else:
		raise ValueError('Unsupported PF_BROWSER: ' + engine)
	page = browser.new_page(viewport={'width': 1000, 'height': 700})
	page.on('pageerror', lambda error: errors.append(str(error)))
	page.set_content('<!doctype html><html><head></head><body></body></html>')
	page.add_script_tag(path=str(root / 'resources/lib/jquery/jquery.js'))
	page.evaluate("""() => {
		window.pageforms = window.pf = {};
		const hooks = {};
		const config = {
			wgAction: 'formedit', wgPageName: 'Test', wgPageFormsDependentFields: [],
			wgPageFormsAutocompleteValues: {}, wgPageFormsShowOnSelect: {},
			wgPageFormsHeightForMinimizingInstances: -1,
			'ext.pf.initFunctionData': {}, 'ext.pf.validationFunctionData': {}
		};
		window.mw = window.mediaWiki = {
			config: { get: (key) => config[key] },
			msg: (key, ...args) => [key, ...args].join(':'),
			message: (key) => ({text:()=>key, escaped:()=>key}),
			util: { wikiScript:()=>'/api.php', getParamValue:()=>null },
			loader: { using:()=>Promise.resolve() },
			user: { options: { get:()=>false } },
			hook: (key) => hooks[key] || (hooks[key] = {
				handlers: [], add(fn){this.handlers.push(fn);}, fire(...args){this.handlers.forEach(fn=>fn(...args));}
			})
		};
		window.require = () => ({create:()=>({destroy(){}})});
	} """)
	page.add_style_tag(path=str(libs / 'foreign/select2/select2.css'))
	page.add_style_tag(content='.pf-hidden,.multipleTemplateStarter{display:none;} .inputSpan{display:block;margin:8px;}')
	load_form_styles(page)
	for name in ['foreign/select2/select2', 'ext.pf.select2.base', 'ext.pf.select2.tokens', 'PF_ComboBoxInput', 'PF_lazyWidgets', 'PF_dependentFields', 'PF_formErrors', 'PF_instances', 'PF_editState', 'PF_drafts', 'PF_formSubmission', 'PageForms']:
		page.add_script_tag(path=str(libs / (name + '.js')))
	page.wait_for_timeout(30)
	page.evaluate("""() => {
		document.body.innerHTML = `<form id="pfForm">
		<label for="near">Near</label><select id="near" class="pfComboBox" name="Form[Near]"><option value="a">Alpha</option></select>
		<div class="multipleTemplateWrapper"><div class="multipleTemplateList">
		<div class="multipleTemplateInstance"><div class="multipleTemplateInstanceTable">
		<div class="instanceRearranger"></div><div class="instanceMain"><span class="inputSpan mandatoryFieldSpan"><label for="body">Citation</label><textarea id="body" name="Quote[0a][Text]" class="mandatoryField"></textarea></span></div><a class="removeButton"></a></div></div>
		</div></div>
		<span class="inputSpan"><select id="tokens" class="pfTokens" name="Form[Tokens][]" multiple autocompletesettings="Local,list,;"><option value="one" selected>One</option></select></span>
		<div style="height:2500px"></div>
		<select id="far" class="pfComboBox" name="Form[Far]"><option value="b">Beta</option></select>
		<div class="editButtons"><button type="submit" name="wpSave" value="Save">Save</button></div></form>`;
		const form = $('#pfForm');
		form.initializeJSElements(false);
		form.find('.multipleTemplateInstance').initializeJSElements(true);
		mw.pageFormsInstances.update(form);
		mw.pageFormsEditState.bind(form);
		mw.pageFormsErrors.bind(form);
		mw.pageFormsSubmission.bind(form);
		window.sent = 0;
		document.querySelector('form').addEventListener('submit',event=>{event.preventDefault();window.sent++;});
	} """)
	page.wait_for_function("!!jQuery('#near').data('select2')")
	assert page.evaluate("!jQuery('#far').data('select2')"), 'Offscreen combobox initialized too early'
	assert page.evaluate("jQuery('#far').val() === 'b'"), 'Lazy field value lost'
	assert page.locator('.pf-instance-actions .removeButton').count() == 1
	assert not page.locator('.pf-instance-up').is_visible(), 'Single-block arrows should be hidden'
	assert page.locator('.pf-instance-actions .removeButton').evaluate("(el) => el.getBoundingClientRect().width") == 28
	assert page.locator('.multipleTemplateInstance > .pf-instance-actions').count() == 1
	assert page.locator('.multipleTemplateInstanceTable > .pf-instance-actions').count() == 0
	assert page.locator('.pf-edit-state').count() == 0, 'Redundant footer message must not be generated'
	page.locator('#far').scroll_into_view_if_needed()
	page.wait_for_function("!!jQuery('#far').data('select2')")
	page.locator('button[name=wpSave]').click()
	page.wait_for_function("document.activeElement.id === 'body'")
	assert page.evaluate('window.sent === 0'), 'Invalid form submitted'
	page.locator('#body').fill('Citation body')
	page.locator('#body').press('Enter')
	assert page.locator('#body').input_value() == 'Citation body\n', 'Multiline field lost its newline'
	assert page.evaluate('window.sent === 0'), 'Multiline Enter submitted the form'
	page.locator('#body').fill('Citation body')
	page.wait_for_function("document.querySelectorAll('.errorMessage').length === 0")
	page.evaluate("mw.pageFormsInstances.remove(jQuery('.multipleTemplateInstance'))")
	page.locator('.pf-instance-undo button').click()
	assert page.locator('#body').input_value() == 'Citation body'
	page.evaluate("jQuery('#tokens').data('select2').selection.$search[0].focus()")
	page.evaluate("""() => {
		const widget = $('#tokens').data('select2');
		const input = widget.selection.$search[0];
		input.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));
		input.value = '\u00ea';
		input.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true}));
		input.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true,data:'\u00ea'}));
	} """)
	assert page.evaluate("jQuery('#tokens').data('select2').selection.$search.val() === '\u00ea'")
	assert page.evaluate("document.activeElement === jQuery('#tokens').data('select2').selection.$search[0]")
	page.evaluate("jQuery('#tokens').select2('close')")
	# Insert the rendered short-field contract without loading autogrow.
	# Form-level delegation must work immediately, also for dynamic rows.
	page.evaluate("""() => {
		const field = document.createElement('textarea');
		field.id = 'displayed-title';
		field.name = 'Objection[1a][displayed-title]';
		field.className = 'autoGrow pf-singleline-text';
		field.rows = 1;
		document.querySelector('.editButtons').before(field);
		const preview = document.createElement('button');
		preview.type = 'submit';
		preview.name = 'wpPreview';
		document.querySelector('.editButtons').prepend(preview);
		document.querySelector('form').addEventListener('submit', event => {
			window.lastSubmitter = event.submitter.name;
		});
	} """)
	page.locator('#displayed-title').fill('Edited title')
	page.locator('#displayed-title').press('Enter')
	page.wait_for_function('window.sent === 1', timeout=3000)
	assert page.locator('#displayed-title').input_value() == 'Edited title', 'Enter inserted a title newline'
	assert page.evaluate("window.lastSubmitter === 'wpSave'"), 'Enter did not invoke Save'
	# Test the combined form styles at desktop and mobile widths.
	for mobile in [False, True]:
		layout = browser.new_page(viewport={'width': 360 if mobile else 1000, 'height': 700}, has_touch=mobile)
		layout.on('pageerror', lambda error: errors.append(str(error)))
		check_instance_geometry(layout, mobile)
		layout.close()
	assert not errors, '\n'.join(errors)
	print(json.dumps({'browser':browser.version, 'checks': ['visible-only initialization', 'offscreen value retained', 'scroll initialization', 'invalid submit prevented', 'error focus', 'progressive repair', 'undo restores values', 'composition and focus', 'single valid submission from short field without autogrow', 'multiline Enter retained', 'full stylesheet desktop/mobile geometry', 'nested and collapsed instances', 'no toolbar/field overlap', 'movement glyphs visibly painted even with SVG suppressed', 'all actions adjacent and aligned at right edge'], 'page_errors':errors}, indent='\t'))
	browser.close()
