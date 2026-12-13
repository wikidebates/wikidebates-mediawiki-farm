# Native message map inventory study (#398)

TEST ONLY. Compare exact cb2b7e6a (before inventory) and 4d0d180c
(after inventory) in disposable native MediaWiki SQLite databases, on the
same PHP 8.4 runner, locked dependencies, AB/BA. Two language fixtures
(FR/EN), 32 then 128 real saved pages per fixture: 8 small software
overrides, 8 large, 8 redirects, remaining custom pages. Select 24
untouched software keys with observed original JSON in the content
language. No production data. Assert equal native map text, returned
values, source identities and overflow; only these absent keys may
lose the historical lookup gap. No inference of render completeness.

Measure actual native loadFromDB (warm dependencies), fresh process-map
and warm-map batches of 24 absent software keys, five samples each.
Count driver-call attempts using the previously calibrated counter,
and actual rows returned by both native main-map queries; report
serialized and gzip-level-6 payload bytes, inventory count and bytes,
wall/CPU and PHP allocation peak deltas. A fresh map batch resets the
map but not the cache service or its previously checked inventory;
it does not simulate full process startup. Compression is descriptive,
not a measurement of a production backend. Diagnostics are outside
timed comparisons. These fixtures deliberately include only native
content-language/nonadaptive messages. They are NOT representative
page coverage or a production performance benchmark.

Do not deploy the experiment or infer authorization from a diagnostic
set with no observed gap. No production requests or invalidation.
