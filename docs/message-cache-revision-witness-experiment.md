# TEST ONLY — original small interface-message revision witnesses (#398)

This disposable experiment implements the first producer-side increment. Do
not merge or deploy this branch. Core #433 is independent and remains disabled
until complete source review. No existing V3 pilot seal or file authority is
changed.

Small DB-backed messages obtain an identity from the same RevisionRecord
that supplied the string during the batched load and deferred refresh. The
identity and a string digest travel with the main cache payload. Experimental
local/cluster/hash keys are isolated from the previous format; the existing
invalidation check key and locks remain shared. The reserved metadata key
cannot be a page title and is excluded from key enumeration/adaptive
selection. Normal string lookup still returns the same type; the separate
observation method returns a source or null (unknown). There is no DB lookup
of page_latest during observation. The immediate text-only replace clears
the witness even for equal strings. Old payloads and mismatched bytes are
unknown, not positively classified.

Large DB-backed and on-demand messages now use a version-separated
payload in both native individual-message cache tiers. Both DB miss and
deferred refresh attach the exact source to the string; the process cache
retains it even after an ordinary, non-observing lookup. Legacy strings
are still readable but unknown. Tests exercise cold DB, server, WAN and
process paths, including old bytes after a later real edit.

The selected raw message can now carry its exact original wiki revision
through native language fallback and key aliases. Callable overrides,
software values, absent or unproved sources remain unknown. Native
Message objects retain the selected raw witness alongside their memoized
text, including after a later edit; a language or DB-mode change clears
it. Serialization does not add a witness to the existing wire format.
Custom Message/MessageCache classes keep their ordinary text API.
This observation describes the selected raw string only, not all control
decisions, transformations or formatted parameter values.

A bounded, nested request-local diagnostic scope now collects original
message identities (including previously memoized Message instances) and
native transclusions from the actual Parser::parse and transformMsg
outputs. It deduplicates by revision, retains unknown/conflict/overflow
flags, and propagates child observations even if a nested operation
throws. No collector reads SQL or changes cache state. The scope does not
run a render twice. It is not a completeness or replay assertion; no
completeness or replay assertion is introduced at this stage.
The tests use real saved interface pages and native transforms/parsing.

Original HTML parse observations are now stored under a versioned
ParserOutput extension-data key (no new native serialization format).
Partial parses and metadata merges combine bounded sets and propagate
unknown components. OutputPage restores the stored observations when it
uses a ParserOutput's text or metadata; absent/legacy values remain
unknown even when a template map is present. No reparse on restore.
Tests cover the independent transform path, JSON serialization after an
actual parse, a subsequent edit, native ParserCache save/get, merge and
collectMetadata, and depth limit. These remain diagnostics only.
Always-on capture in this experiment has not been performance-qualified.

Native sidebar WAN values and the request-local final Skin menu now
retain diagnostic observations. Site notices use the same native
text hash and TTL but an isolated envelope key; original raw selection
and parse observations travel with the HTML. A warm hit restores that
set even when the current raw text is identical after an edit.
Current selection is separately observed. Unreviewed sidebar/notice
hooks remain unresolved. Test the original sidebar WAN/request-local
paths and notice revisions after an edit and revert. No new cache
tier or SQL reads are introduced by restoring observations.

Diagnostic sets now carry a bounded vocabulary of observed reasons,
preserved across nested scopes, JSON/ParserOutput, composite hits and
memoized Message lookups (including earlier fallback attempts). No reason
clears an unresolved flag. A raw localisation string is identified as an
observed JSON selection only when the native recache in this same
LocalisationCache instance read the winning JSON key, with no registered
recache hooks. Subsequent PHP/alias merges do not override existing keys.
Legacy persistent localisation values and hook-involved generations stay
unproved; removing a hook does not upgrade historical values. No change
to the native localisation storage format, no extra read on observation.
This is deliberately a process-local experiment, not yet a persistent
software-origin contract. It does not establish absence of a wiki
override or full renderer provenance. Skin hooks are marked when a
handler is registered, not merely when an empty hook is invoked.
Tests cover same-byte recache with hook, old memoized Message, unloading,
bounded reason union, restore and malformed reasons.

Limitations: this increment does not prove hook-defined
values, complete fallback/control-flow dependencies, parser transformations, cached
ParserOutput, sidebar or SiteNotice provenance completeness. It does not collect every
source used by rendering, attest public visibility at replay, or authorize
class publication. Measure blob growth and regeneration/rollback behavior
before a release proposal. Later work must qualify composite provenance and use the existing batched FileTransclusionWitness
security predicate. Do not treat unknown or absent observations as proof.

The first paired cost campaign (49095686799) passed all returned-content
checks, with no additional SQL attempts. It showed substantial relative
costs on new Message objects and warm notices/sidebars. This optimization
keeps the original bounded observation contract: avoid restoring a just-
captured child scope a second time on cold Message acquisition, explicitly
mark custom cache lookups unknown, and use private canonical insertion for
already validated child or restored entries. Persisted inputs still pass
full validation, conflicts and overflow remain fail-closed. Compare all
three variants on one runner before choosing the optimized implementation.

The three-way campaign 49095929386 measured the first optimization:
parse -5%, sidebar WAN -8.7%, notice -9.3% versus dfc50727, without
additional SQL or changed returned content/diagnostic summary. New Message
objects remained expensive. The next increment keeps the exact native
Message raw string in process-local copy-on-write storage instead of
rehashing it; the whole historical lookup set is restored only if its raw
value is identical. A changed value is unknown. A normally restored set
already contains its selected source; only overflow requires separately
restoring that source. The persistent MessageCache digest is unchanged.
The native fallback uses its internal output reference directly. Recompare
against da6de295 on the same runner, including diagnostic identities.

The second optimization (96c9b615) passed 255 native tests, one skipped,
664 assertions and the paired benchmark with matching diagnostic identities.
New Message objects and notices were 6.5% and 7.5% faster than da6de295.

The next increment separates original negative lookup outcomes without
changing the native false/text API or adding SQL: RevisionStore reports
whether the existing lookup had no page ID, no latest ID or no revision
row. MessageCache retains the original diagnostic outcome with individual
negative values in a separately versioned key, including a distinction from
content load failure. Process negatives retain a registered preload hook
marker, even after the hook is removed. Main map misses, legacy strings,
malformed metadata, unreviewed hooks and custom lookups remain unproved.
No-page-id is only the observation of the original native lookup, not proof
of current primary-database absence. All negative reasons remain unresolved;
this is a prerequisite for qualification, not a grant of file authority.

The negative diagnostics campaign (47165c85, 49097522473) passed 257
native tests, one skipped, 698 assertions. The prior fixture's Go page
was actually present; the correction checks an absent software key.

Persisted localisation experiment: retain original JSON origin only for
the native preload (frequently used interface messages). Store a versioned
key-to-SHA256 map in the SAME native preload value as the source-prefixed
texts; validate when that value supplies the actual process message, never
against an independently loaded key or current software files. Native
individual strings and source language syntax are unchanged, no extra
backend reads, no full message dictionary or duplicate message bodies.
Old/no-hook-unproved and mismatched metadata remain unknown. The native
bulk loader used by rebuildLocalisationCache is explicitly reviewed for
this path (its overrides cache PHP file data and manage language eviction;
JSON reading/selection remain in the parent). Other subclasses stay
unknown. FR native and EN bulk real CDB round-trip tests cover preloaded
and non-preloaded messages, same bytes after hook generation, old process
values, legacy and mismatched bindings. No new replay authority, no change
of production cache settings; non-preloaded persistent origins still
unknown. A future benchmark must include preload bytes and cold reads.

CDB compatibility and cost campaign 49098000458 passed all four
installed/experimental reader-writer combinations, 7305 messages per
language with identical text/source-language digest. Of 12 distinct
software keys selected by the native workload, 8 were bound (11 of 16
selection events); 108 of 111 preload keys were bound. CDB size +0.78%
FR/+0.87% EN; recache +1.1%/+2.0%; cold preload +45/+47 us, no extra
CDB reads. Not real Wikidebates page coverage. The next increment
keeps the existing storage format and defers per-key verification to
actual origin requests. Retain the same original preload arrays using
PHP copy-on-write, exclude any previously present message, memoize
only the verification result, and on every use compare current raw
bytes and source prefix to the original. Legacy/malformed/hook values
still unknown. Recheck actual selected origins and compare cold text
loading AND a cold multi-message selection before choosing this version.

The lazy preload verification (8b612545) passed 259 native tests,
760 assertions and the CDB comparison 49098562785. Cold preload fell
from ~71 to ~39 us; selecting/checking ten messages from ~78 to ~50 us.
Identical content, diagnostic identities, origin map and CDB reads.

A native raw software selection now accounts for the exact returned
string in the collector, including an explicit unknown reason when its
origin is not proved. The public wiki-revision witness remains null for
software. Avoid adding a redundant generic unknown just because this
field is null, only on that actual accounted-for selection path. No
existing unresolved flag is cleared. Exact native cache classes only;
opaque hooks, missing keys, generated values, unknown software, failed
DB candidates and custom implementations remain unresolved. Test an
explicit no-DB lookup with an observed JSON origin, prior unresolved
parent, runtime hook, historical memoized value and DB fallback still
unproved. This is a raw-message result, not a render-completeness or
file-replay authorization; no publication code consumes it.

The raw software-accounting campaign cb2b7e6a passed 260 native tests,
782 assertions, one skipped. The next TEST ONLY increment addresses
historical absence in the common full, non-adaptive content-language
message map. Broaden the existing oversized-page scan to all titles in
its native language scope (including redirects), preserving the original
large-stub filtering in PHP and leaving the small revision query and
other-language/adaptive scans unchanged. Store at most 4096 observed
titles in a digest-bound nested reserved witness entry; overflow omits
the entire inventory. Validate once per exact inventory, not per key.
Only a canonical missing key, nonvolatile loaded native map, absent from
that original inventory, with no registered preload hook, is accounted
for in the actual native fallback chain. The original process negative
retains its reason; revalidate the inventory on a hit. Legacy, wrong
language, corrupt, partial, volatile, adaptive and actual present rows
remain unresolved; direct namespace false remains unknown. This is a
historical observation of the original scan, not a transactional proof
of current DB absence. The two native queries can observe different
points in time; never use this to authorize file replay. The broadened
scan adds rows but no new query; measure real generation time and blob
size before considering it for deployment. No file publication consumes
these diagnostics. No production changes.

The inventory study 49099663448 passed all FR/EN 32/128-page cases:
40/48 raw lookups without an observed gap vs 16/48, identical text,
source identities and SQL attempts. Redirects still unresolved. Native
map generation +2–24% depending on pair, warm absence ~+1.3 us per
lookup, ~500 extra gzip bytes at 128 titles. Retain the experimental
inventory provisionally, not a production decision.

Lifecycle hardening: add titles observed by either native page query;
refresh excludes all touched titles (including deletion) rather than
manufacture a new absence, retaining the original set plus conservative
exclusions. The producer cap is shared by scans and refresh, overflow
sticky. Bind a memoized negative to its exact historical inventory digest;
legacy or mixed negative cannot borrow a new inventory. Native stale
fallback and mismatched cluster hash paths keep their original text,
but drop inventory evidence in the loaded copy. Neither text invalidation
nor new SQL/cache reads. New tests exercise native local/cluster reloads,
real refresh/replacement, mixed digest, missing digest and mismatched
cluster hash, plus accumulator boundary. No render authority.

Integrated HTTP campaign 49101006451 passed FR and EN with actual
ParserCache, sidebar WAN and notice WAN simultaneously reused on the
second request, same four historical revisions, no full-file cache.
Warm selected software keys: EN 70/165 and FR 70/166 positively bound
by the original preload, 131/257 selection events in both languages.
The remaining persistent non-preloaded keys are a measured obstacle.

TEST ONLY: qualify actual native CDB subitem reads from the SAME pinned
reader generation as a complete native hook-free producer marker.
Cdb 3.0.0 PHP and DBA writers write a temporary file then rename; both
readers retain a read handle. LCStoreCDB assigns a process-local opaque
token when opening it and retires it before writing. LocalisationCache
records the token at the actual preload read. In that same CDB generation
only, a marker with a bounded complete list of non-JSON exclusions and
metadata digest permits diagnostic classification of an actually loaded
nonexcluded subitem. Save only its original source-prefixed bytes (cap
1024 per language) and require equality on origin requests. Native text
records unchanged, no additional CDB/SQL read, no full dictionary of
keys/digests loaded, no new cache tier. Separate-file generation switch,
legacy/malformed marker, other backend/subclass and hooks remain unknown;
original values already loaded retain historical origin. This assumes the
reviewed native immutable CDB producer/reader boundary, does NOT provide
per-record cryptographic integrity against in-place corruption or tampering,
and grants no file replay authority. Test old-reader compatibility and
real cost before a delivery; the HTTP fixture is not production coverage.
