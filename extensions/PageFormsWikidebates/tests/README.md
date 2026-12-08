# Regression checks

## Required visual verification of multiple-instance forms

The `rendered_form` CI jobs install a disposable MediaWiki 1.43 / PHP 8.4 wiki,
check out the **pinned public Vector, VisualEditor and VEForAll forks**, create
an actual template, form and target page, and load Special:FormEdit over HTTP.
They verify the ResourceLoader-compiled CSS and browser geometry (not a
hand-translated approximation of LESS), icon painting, right alignment,
field width and add/move/remove/undo in Chromium and Firefox, both at desktop
and narrow touch viewports. Screenshots, measured geometry and served CSS are
saved as CI artifacts. The older synthetic smoke test remains complementary.

The toolbar CSS lives in `ext.pageforms.main` alongside the JS which creates
it. All four icons are text glyphs, not inline SVG. A real browser regression
removes the toolbar rules after initialization and checks that even the unstyled
actions cannot expand to two full-width SVG viewports. It also checks dark mode.
The static stylesheet retains only a bounded SVG rule for old cached JS.

The compact action group straddles the instance's top border with an in-flow
negative margin, not absolute positioning. It reserves enough inter-instance
space, retains 44px touch targets, uses 28px desktop targets, and can wrap
without hiding fields. Browser assertions measure the protrusion, the first
field's offset, separation between adjacent instances, and actual hit testing.
The first field row starts 8px below the instance border on desktop and 12px
on mobile, including the toolbar. This is measured against the previous
20px/28px inset on the same PHP-generated form. The toolbar sits higher in
the inter-instance gap rather than hiding or narrowing fields. This is a
visual inset improvement, not a 12px/16px reduction in total list height.
The bottom inset matches the top; expanded converted layouts ending in a textarea
or checkbox group receive a 0.375rem compensation for the controls' internal
whitespace. The drag handle remains symmetric and the checkbox hit areas stay
unchanged. The rendered fixture includes a real last-row checkbox group.
Screenshots cover the list and whole form so the floating row is not cropped.

The same test accepts `PF_TEST_SKIN=minerva` inside the private MinervaNeue
repository's isolated runner, with the exact gitlink mounted locally. The
private source must never be copied into public CI artifacts or this repository.

A passing Vector run does not certify the private MinervaNeue fork, real wiki
CSS (MediaWiki:Common.css, skin CSS, user CSS), actual VisualEditor conversion,
or the production reverse proxy. Do not describe the narrow Vector viewport
as a Minerva test. Before recommending a deployment of a visual change, review
the screenshots and verify the actual wiki/skin cascade on a staging form; if
that is inaccessible, explicitly report the missing verification rather than
claim production readiness. No disposable-wiki script should run in a
production checkout.


## MediaWiki 1.43 ResourceLoader edit-state dependency

The form bootstrapping code (`PageForms.js`) and unsaved-changes warning
(`PF_editWarning.js`) require `mw.pageFormsEditState.bind()`. If that object
is missing, `PageForms.js` can throw before finishing widget setup, including
VisualEditor-related initialization. `PF_editState.js` is now declared as its
own `ext.pageforms.editstate` module. `ext.pageforms.main` explicitly depends
on it and `ext.pageforms.editwarning` depends on main; no duplicate inclusion
of the edit-state script remains in main.

The integration regression checks the actual MediaWiki 1.43
ResourceLoader dependency graph and manifest paths, with and without SMW.
The browser smoke suite still checks form behavior in Chromium and Firefox.
These tests cannot prove what a production browser or reverse proxy has cached.

After deployment, verify on the affected form:

- `mw.loader.getState( 'ext.pageforms.editstate' )` is `ready`.
- `typeof mw.pageFormsEditState` is `object`.
- `mw.loader.getState( 'ext.pageforms.main' )` is `ready`.
- VisualEditor initializes when a visible visual-editor textarea is focused.

If these assertions fail, inspect the actual `load.php` responses and any
custom `$wgResourceModules` overrides or fixed `$wgExtensionInfoMTime` setting
before modifying or clearing shared production caches. A hard reload alone
does not repair a stale server-side extension registry.

Run these commands from the MediaWiki checkout root with its development
dependencies installed and PageFormsWikidebates loaded in a development wiki.

```sh
node_modules/.bin/jest --config extensions/PageFormsWikidebates/tests/jest/jest.config.js --runInBand
vendor/bin/phpunit --filter 'PF(Values|Mapping)UtilsRegressionTest' extensions/PageFormsWikidebates/tests/phpunit
vendor/bin/phpunit extensions/PageFormsWikidebates/tests/phpunit
```

## VEForAll, deeper drafts, measurements and SMW checks (November 2026)

This pass adds a coordinated VEForAll change in the separate repository:
https://github.com/wikidebates/wikidebates-veforall/pull/1
The relevant CI suites cover 160 PageForms JavaScript regressions, automated
Chromium/Firefox smoke tests and a disposable wiki with and without active SMW.
None of these claims includes a test against the deployed Wikidébats forms.
The parent farm pull request pins the matching submodule revision. To enable the
new behavior in production, update both the farm's files and the VEForAll
submodule. `$wgVEForAllLazyPageForms = false;` restores eager initialization
in Page Forms; all other VEForAll contexts remain eager by default.
Offscreen uninitialized textareas are already native wikitext. Saving waits
only for editors whose startup has begun. A failed startup keeps the textarea
editable and a subsequent focus can retry it.

New draft support includes nested repeating instances with schema preflight
and a global cap of 500 captured/restored instances. Ratings are restored both
to their hidden input and to the visual rating widget, including when it lazily
initializes. Trees and other rich hidden controls remain export-only: writing
a hidden value without updating the visible tree is not safe. Other privacy,
revision and export limitations below are unchanged.

The browser CI now runs in Chromium and Firefox. A separate disposable
MediaWiki 1.43 PHP job activates SMW, alongside the existing no-SMW suite.
The browser runs still simulate MediaWiki, and none tests the contributor's
real keyboard layout or deployed server.

For reproducible **read-only** autocomplete and optional mapping measurements,
run this on a test wiki or production at a quiet period:

```sh
PF_BENCH_WIKI=fr PF_BENCH_CATEGORY='Débats' PF_BENCH_QUERY='Dieu' \
	sh extensions/PageFormsWikidebates/tests/benchmarks/autocomplete.sh

# Optional: also measure mapping with a known property and real titles:
PF_BENCH_WIKI=fr PF_BENCH_CATEGORY='Débats' PF_BENCH_QUERY='Dieu' \
	PF_BENCH_PROPERTY='Exemple propriété' PF_BENCH_VALUES='Titre A,Titre B,Titre A' \
	sh extensions/PageFormsWikidebates/tests/benchmarks/autocomplete.sh
```

Compare runs with identical wiki, category, query, cache state and number of
iterations. The first run may warm DB or application caches; the script prints
first/median/maximum timings and a result count, never edits a page.
For browser timings, paste the source of
`tests/benchmarks/form-performance.js` into DevTools on a form. It shows
navigation and ResourceLoader transfer metrics and VE startup marks where
available. It does not send performance data to a server.

## Progressive editing and local recovery

Run the Jest command above. The added suites exercise actual lazy/dependency,
error-navigation, instance-undo, edit-state and draft modules. Network responses,
revision checks and editor targets are controlled; they do not contact production.
Existing Select2 composition tests are retained. Additional token/combobox tests
keep real Select2 instances and focused composing inputs alive across refreshes.

A real Chromium smoke test can be run with Python Playwright 1.57.0 and a local
Chromium binary (override `CHROMIUM` as needed):

```sh
python extensions/PageFormsWikidebates/tests/browser/editing-smoke.py
```

It injects the tracked JavaScript into an empty local browser document, without
an HTTP server. MediaWiki services are simulated. It tests visibility-based
initialization, offscreen values, real focus, error correction, undo, synthetic
composition events and native submission. It reproduced the ignored native
submission before the new-task replay fix. This is not an operating-system
keyboard/IME test or a live MediaWiki browser test.

The `pageforms-integration-checks.yml` workflow bootstraps a disposable MediaWiki
1.43 / PHP 8.4 SQLite wiki and runs the new category/ranking/tree tests plus the
existing focused mapping/category regression tests. It does not change a deployed
wiki, its database, configuration, Composer lockfile or submodules.

### Configuration and intentionally bounded behavior

`$wgPageFormsCategoryTraversalLimit` defaults to 2000 discovered categories.
Discovery and page matches are separate; SQL category lists are batched in groups
of 50. Results are ranked among bounded candidates, not an exhaustive search of
all matching pages. `$wgPageFormsAutocompleteWordFallback` (default true) adds a
category-local contains-words fallback when fewer than ten prefix matches are
available, for queries of 3 to 128 characters (at most six terms). There is no
new persistent cache. Existing autocomplete caches keep their configured TTL.

`$wgPageFormsEnableLocalDrafts` (default true) offers the local-draft control; it
NEVER enables storage until the contributor opts in. Local data expires after
seven days (cleaned when a form is opened), with a 1 MiB record limit. Drafts are
plain browser-profile data, not encrypted private storage. Other users of the same
browser profile can read them; browser quota/privacy settings can prevent writes
or erase them. Do not enable on shared devices. No API token, password, upload,
or arbitrary hidden field is stored. Tree choices are restored only when all saved labels are unique in the current
server-provided tree; ambiguous, missing or restructured selections remain
export-only. Already-active jsTree instances and not-yet-initialized lazy trees
both receive the restored selections. Ratings and nested repeating-template
structures also support validated restoration up to a global instance budget. Regular
text/select/checkbox/radio fields, tokens, comboboxes, first-level repeating
instances and VisualEditor wikitext are supported. File uploads themselves are
never recoverable from a text draft. Schema/enum/count checks run before mutation;
a separate local pre-restore backup protects against third-party initializer
errors. Restoring never publishes a revision.

The most recent matching draft is offered without replacing any current input.
Other tabs have separate record keys. Current page/form revisions are checked
before confirmation; reload is required if the open form became stale. An older
draft requires a separate explicit conflict confirmation. Review the restored
content before saving. This does not replace MediaWiki's edit-conflict checks.

VisualEditor and FullCalendar initialization is unchanged; only tokens,
comboboxes, auto-growing textareas, ratings and trees receive per-widget lazy
initialization. No sticky toolbar is included. Measure real forms and database
queries before attributing a performance gain; no production timing claim is made.

Before deployment, exercise the real French/English forms: save/preview/diff,
mandatory/unique/dependent fields, collapsed errors, two save-and-continue actions,
undo and reorder, source/visual mode, generated page names, draft restore after a
page revision changed, storage denial, and keyboard input on your actual devices.

## Safe labels and asynchronous submission (November 2026)

The current JavaScript suite contains 92 tests across five suites. It runs the
actual PageForms main/submission/preview code, MediaWiki's bundled jQuery and the
bundled Select2 in Jest/jsdom. The original 26 autocomplete/composition/focus
regressions remain included. API requests and VisualEditor targets are controlled
in these tests; no production API is called.

Coverage includes plain-text local/remote/new-tag labels and safe highlighting;
SMW/Cargo uniqueness response validation, cancellation, stale answers, parallel
fields, retries and timeout recovery; normal save/preview/diff submitter
preservation; jQuery synthetic submits, native fallback, third-party submit
vetoes, back-forward restoration and a shared double-submit lock; and two AJAX
saves using a generated target, malformed/HTML/core API errors, summary encoding,
changes during saving, editor conversion failures and edits during conversion.

`validateAll()` and `$.fn.validateUniqueField()` now return `Promise<boolean>`.
All built-in callers have been adapted, including AJAX preview. Site scripts
must await the result: `if (validateAll())` is no longer valid. Registered input
validators may return either a boolean or a promise of a boolean; existing
validation hooks remain synchronous. `pf.formValidationAfter` fires after the
checks settle on the normal validation path. `pf.formSubmit` is fired only when
the validated native submission has not been cancelled by another listener.
`mw.pageFormsActivateVEFields()` returns a promise and retains its optional
callback argument. Submission preparation has a 30-second upper bound;
uniqueness requests have a 15-second timeout. A changed form is not submitted
using an answer for its old values: the user is asked to submit again.

Combobox labels, including display titles, are now plain text. Embedded HTML is
not rendered; the extension's own match highlighting is retained. No bundled
Select2 library or token-composition code was replaced.

These checks do NOT constitute a live MediaWiki/SMW/Cargo or browser acceptance
test. Before production deployment, use a test wiki with the site's real forms:
check a new generated page followed by a second save, save/preview/diff, expired
tokens, offline/timeouts, mandatory and unique fields, conditional/multiple
instances, and VisualEditor in both source and visual modes. Verify that contents
persist after reopening the page. Retest dead-key accents on the actual browsers
and keyboards as described below. Uniqueness remains advisory: this change does
not add a database uniqueness constraint or eliminate SMW indexing delays and
concurrent-editor races. No PHP or database schema was changed in this pass.

## Earlier autocomplete and composition checks

The JavaScript tests use MediaWiki's jQuery, its Jest/jsdom development dependencies,
and the Select2 version bundled with this extension. They exercise request races,
cancellation, cache reuse, destruction, local option preservation and dependent
field refresh. HTTP is controlled in these tests; no external service is needed.

The token tests exercise the real token input class and bundled Select2 with
synthetic native keyboard/input events: dead keys, in-progress composition,
composition completion, IME key code 229, token separators and keyboard selection.
These tests cannot emulate an operating system's keyboard layout. After deployment,
also type `^` then `e` and `¨` then `o` in a token field, both initially and after
selecting another token. Expect `ê` and `ö`, including after saving and reopening
the form. Also check normal Enter/Tab selection and token deletion. Test the
browsers and keyboard layouts used on the wiki.

After the composition and focus fixes, all 26 JavaScript checks pass: 12 combobox
checks and 14 token checks. Before the fixes, the new checks reproduced premature
searches, token changes during composition and refocusing after partial/full text
deletion. Focus regressions use native event listeners: jQuery listeners attached
to the input are themselves removed by the old selection redraw and cannot detect
the subsequent focus event reliably.

A local Chromium check also reproduced an asynchronous native focus event after
deleting text before the focus fix, and no such event afterwards; token selection
and Backspace editing still worked. Firefox with the user's actual keyboard layout
has not been exercised here. In that browser, also check deleting part or all of
the typed text, then immediately entering a dead-key accent; repeat after using
Backspace in an empty field to bring the last token back for editing.

The PHP tests use MediaWiki's integration runner and test database. They cover
invalid/missing mapping templates, empty values, category cycles and duplicate
membership, numeric titles, and titles ending in `@`.

Use `MW_CONFIG_FILE` to select a dedicated development test configuration when
other installed extensions interfere. The existing suite assumes English in
several assertions. The site's normal language need not be changed.

## Validation on MediaWiki 1.43 / PHP 8.2

- New regression checks: 12 JavaScript tests and 8 PHPUnit runner checks passed
  (including the integration runner's database setup/teardown checks).
- A French development wiki with Wikidebates and PageFormsWikidebates enabled was
  exercised over HTTP: render a form, autocomplete a category title ending in `@`,
  save through `pfautoedit`, inspect the stored wikitext, and reopen the form with
  accented characters and the selected value preserved.
- Existing English PHPUnit suite before changes: 183 checks, 392 assertions,
  1 error, 11 failures and 22 skipped. After changes: 191 checks, 404 assertions,
  the same error, failures and skipped checks. No new failures were observed.
- The existing failures concern old markup expectations and category-default-form
  expectations. The error comes from a mapping-property test attempting to use
  installed but unconfigured Semantic MediaWiki (`smwgDefaultStore` is unset).

These checks do not cover the full production forms, browser rendering on actual
devices, or integrations with an active Semantic MediaWiki/Cargo installation.
The synchronous uniqueness requests were not changed by that earlier maintenance
pass; they are replaced in the November 2026 changes documented above. Bundled
third-party library versions remain unchanged.

## Local draft recovery

Ordinary edit tracking no longer creates a footer message. Recovery styles
travel with the main JavaScript module. The compact banner exposes two
ordinary actions, and only shows the JSON download on failed restoration.
An offered recovery record does not freeze writes to this tab's separate
local copy. Divergent copies and pre-restore unsaved entries are retained.
Exact matches with the displayed fields are silent; only confirmed ordinary
published-page baselines can retire byte-equivalent records automatically.
The receipt of a successful native publication remains authoritative.

The authenticated disposable HTTP browser test also checks the recovery banner
in light and dark skins, its mobile targets, separate new edits during a
recovery offer, and the actual native form POST and publication receipt.

The reversible removal placeholder is styled in the instance script's module.
It stays at the removed block's location until undone or acknowledged by a
save. The live status is separate from the undo button. Real rendered browser
tests cover light/dark contrast, compact height, touch targets, separation
from neighboring floating toolbars, focus, and restoration of field values.


## Native help (replacement for SMW #info)

Use {{#pfinfo:Help with [[a link]]|note}} (also #wkinfo) in either wiki language.
The function accepts historical message, icon (info, note, warning, error),
max-width (positive numeric pixel width or px/em/rem/%) and theme
(square-border, square-border-light) parameters. After SMW is unloaded, the
old #info and French #infos aliases use the same PageForms-owned function.
If SMW is present, its old handler is untouched, and #pfinfo works alongside it.

The message is parsed/sanitized by the normal MediaWiki parser. The final
HTML presentation pass is restricted to pending native help markers. It
creates a native button and popover with a unique ID per occurrence,
including repeated instances and old sanitized parser output; no new
semantic query, cache policy, parser invocation or save hook. Unsupported
or malformed markup retains readable help. No tooltip JavaScript module is
needed. PageForms' existing instance-clone path only reassigns the IDs and
target attributes of new help pairs before insertion.

The help panel also exposes the existing Wikidebates reader data-wk-popover
contract, without depending on Core. The reader can call PFNativeInfo::enhance
on its cached fragments; this is a separate Core integration. Native
click/touch, keyboard, Escape and outside dismissal replace scripted hover.
The popup is the native centered popover rather than a pixel-identical
Tippy/SMW hover tooltip. Verify real FR/EN form/template source and old
cached HTML before unloading SMW or deleting the old Core SMW loader.
No live wiki edits or purge are part of this change.

PHP integration checks run the real parser with and without SMW. The
rendered-form browser lab exercises actual FormEdit output, repeated help
panels, real clone/add operations, pointer/touch and keyboard in Chromium
and Firefox. The private Minerva lab can run the same fixture.

The public technical source inventory (tests/ci/publicNativeHelpAudit.py)
reports literal #info/#infos/#pfinfo/#wkinfo calls and legacy/native help
markers by public Form and Template title and revision, in both languages.
It does not print source or help text. The namespace walk is capped at eight
50-page batches per namespace and language, with a byte cap and maxlag.
An incomplete inventory fails explicitly. This is a lexical audit, not a
proof of runtime behavior: dynamic expansion, content outside these
namespaces, and historical ParserOutput/full HTML caches are not covered.
Do not use the report to edit or purge production automatically.

The audit also makes one public siteinfo request per wiki and reports only
SMW presence/absence/unknown and PageForms identity, never the full registry.
Incomplete or unexpected extension metadata cannot establish absence.
The ordinary PR job is observational: a successful lexical inventory does
not imply SMW is unloaded. For a release check, run the workflow with
require_smw_disabled enabled (or pass --require-smw-disabled to the script).
Both registries must report absence; this still does not establish that
historical caches or all runtime paths are migrated. All requests are GET.
