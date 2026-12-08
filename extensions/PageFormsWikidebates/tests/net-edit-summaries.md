# Net edit summaries (experimental, opt-in)

PageForms can compare a configured initial form snapshot with the current
submitted source values instead of accumulating mouse, keyboard or widget
events. The generic modules do not know the names or structure of any
particular wiki's subjects, arguments or references.

## Enable in a disposable form

The PageForms main ResourceLoader module loads the implementation, but it does
not bind a summary controller unless a trusted site configuration supplies a
nonempty `wgPageFormsNetSummary.rules` array before the form is initialized.

Example in a site extension's output hook (not enabled by this PR):

```php
$out->addJsConfigVars( 'wgPageFormsNetSummary', [
	'section' => 'Overview',
	'rules' => [
		[
			'id' => 'title',
			'kind' => 'scalar',
			'selector' => 'input[name="Item[Title]"]',
			'label' => 'the title',
			'showValues' => true,
			'replace' => true,
		],
		[
			'id' => 'items',
			'kind' => 'instances',
			'selector' => '.multipleTemplateList[data-pf-template="Item"]',
			'label' => 'items',
			'section' => 'Items',
			'keySelector' => '.item-key',
			'labelSelector' => '.item-title',
			'showValues' => true,
			'replaceKey' => true,
			'replaceSingle' => true,
			'messages' => [
				'add' => 'example-summary-item-add',
				'remove' => 'example-summary-item-remove',
				'replace' => 'example-summary-item-replace',
				'modify' => 'example-summary-item-modify',
				'reorder' => 'example-summary-item-reorder',
				'addMany' => 'example-summary-item-add-many',
			],
		],
	],
] );
```

All example messages are placeholders for actual site-defined, localized
MediaWiki message keys. Custom keys must be available to ResourceLoader before
the form is initialized. Generic English and French messages are supplied by
PageForms. With no configuration, the existing summary remains unchanged.

## Rules

Each rule needs a unique string `id`, a `kind`, a CSS `selector`, and a localized
`label`. The selectors are configuration data, not executable callbacks.

- `scalar`: one source control or one radio group. An empty value is an
  addition/removal; a changed nonempty value is a modification (or
  replacement when `replace: true`).
- `collection`: a multi-select, a checkbox group, or declared list controls.
  `ordered: false` ignores changes in order; an explicitly supplied
  `delimiter` splits a delimited input.
- `instances`: the selector matches actual `.multipleTemplateList` elements.
  The renderer exposes the actual template name in `data-pf-template`, so
  rules need not depend on presentation classes. Each repeated template is
  compared by content, excluding the transient
  a/b instance index. Optional `keySelector` and `labelSelector` are scoped to
  the instance. Nested groups contribute content. Different lists remain
  separate. `ignoreFields` can exclude normalized field names.
- `replaceSingle: true` allows a single unmatched record on each side to be
  described as a replacement, in the same relative gap for ordered lists.
  Multiple unmatched records are never paired arbitrarily.
- `replaceKey: true` classifies a matched instance's change of a nonempty
  semantic key as a replacement.
- `showValues: true` explicitly allows quoting values or display labels.
  The default is to describe only the configured field/collection, never to
  quote arbitrary text, passwords, tokens or all properties of a record.
  `useOptionLabels: true` selects labels only for display, not comparison.
- `valueLimit` limits the length of a quoted value (default 100 UTF-16
  units, preserving Unicode surrogate pairs).
- `section` overrides the form-wide section. `separator` is a form-wide
  configuration setting (default ` + `).

For custom message keys, parameters are:

| Operation | Parameters |
| --- | --- |
| add | new label, group label |
| remove | old label, group label |
| modify | new label, old label, group label |
| replace | old label, new label, group label |
| reorder | group label |
| addMany / removeMany | localized list of labels, count, group label |

Plural grouping is opt-in. The summary respects the input's maximum length,
reserves the manual comment verbatim, omits complete automatic operations
when needed, and supplies a localized omission notice when space permits.

## Lifecycle

The initial baseline is captured with PageForms edit state before editing.
Live recalculation is driven by edit-state notifications. The last calculation
runs after VisualEditor/source synchronization and extension preparation,
before validation takes the request snapshot. Unsynchronized VisualEditor
content is not quoted or compared as if it were already submitted source.

A contributor may freely change the summary. When the contributor appends text
after the exact automatic part and configured separator, it becomes the manual
part and survives recalculation. Directly editing or clearing the automatic
part transfers ownership of the entire comment to the contributor for the
remainder of that edit. Existing site quick-comment buttons can call
`mw.pageFormsSummary.appendManual( $form, text )`.

Save-and-continue advances the baseline only on the confirmed request ticket
and a successful response with a positive revision ID; newer local edits and
manual comments remain unsaved. Its informational suffix is omitted when it
would exceed the available length.

Local drafts store optional ownership metadata alongside the existing values,
not the original comparison snapshot. Recovery recalculates the automatic
part against the currently displayed baseline and preserves the manual part.
Old or inconsistent ownership metadata falls back to preserving the entire
comment as manual. A form re-rendered after a submitted POST/preview/diff uses
manual-only mode until a fresh GET or a confirmed save-and-continue; it cannot
pretend that already-submitted fields are the persisted baseline. Invalid declarations or
missing translations must not block submission or silently retain a stale
generated comment.

## Remaining activation gates

This is a development candidate, not an activation on Wikidebates. Before
production use:

- Verify the actual PHP re-rendering/error and conflict paths; the conservative
  client fallback and draft ownership are covered in Jest. A complete automatic
  diff across a re-rendered POST is not yet available.
- Verify server-side normalization, blank instances, conditional fields,
  mapped values, and actual FR/EN FormEdit output. The browser comparison
  describes configured source controls, not an authoritative server-side
  wikitext diff.
- Migrate the existing site-specific event handlers to a data-only mapping of
  rules and messages. Never run both generators for the same form. The separate
  read-only public schema audit has inventoried 63 FR and 35 EN Form namespace
  pages, including legacy names/redirects. Use those declarations and the
  template name attribute rather than assuming old CSS zones cover everything.
  Distinguish derived automatic displayed titles from explicit stored labels
  before activating argument rules.
- Decide whether to expose the proposed native form-tag syntax (for example
  `summary=argument`) in addition to the current output-hook configuration.
- Cross-list moves need a separate explicit identity policy; current output
  is a removal in one list and an addition in the other.
- Run the full Jest, PHP 8.4 / MediaWiki 1.43, real form and browser tests.
  No merge or deployment until these gates are met.

The Jest suites are `PF_summaryDiff.test.js`, `PF_summaryFormat.test.js`,
`PF_summarySnapshots.test.js`, and `PF_editSummary.test.js`. They run under
the existing PageForms JavaScript workflow.

The disposable HTTP/browser fixture in `tests/ci/rendered-form.sh` and
`tests/browser/rendered-form.py` now tests actual FR/EN FormEdit output and
checks the exact published comment in the revision API. It does not edit
production pages.
