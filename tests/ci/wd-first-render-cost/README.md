# First-render non-regression gate (#398)

User condition, 13 December: do not continue a provenance change that
slows the first uncached page load. Freeze the experimental functional
code at 5d599a951dc07df20e9169ff8d2ea5ab99d7167f. Compare with installed fcb3bc127e2d4f326ddd4ff36881f399ff2231a7.
Both exact Farm commits, identical Composer lock, Core/Vector/MobileFrontend
gitlinks, public upstream Minerva dependency for bootstrap only, PHP8.4,
network-disabled disposable MariaDB11.8. No private-fork conclusions.

Reuse the successful guarded Core graph HTTP fixture and its saved source
pages. No full-file cache in either variant. Four independent fresh
fixture pairs AB/BA/AB/BA on the same runner per language. Real first
HTTP view of B with cold shared HTTP caches, then confirmed ParserCache
hit; real first view of another saved argument A with shared caches
already exercised, then confirmed hit. Native graph parser proof and
current target revision required, required content and no fallback,
first target miss and subsequent target hit explicitly checked.
The shared-cache state is exercised by B, not a proof every common
cache is warm. Existing bootstrap warms some lower-level OS/DB caches;
site-cold means fresh HTTP cache directory and namespace, not cold disk.

Identical minimal test instrumentation counts actual ParserCache hits
and SQL driver attempts, router CPU/peak and wall up to its shutdown
callback; client HTTP wall is independent. No extra experimental collector
on the installed version, no large hot-path trace. Four samples per
phase/variant, raw paired ratios and medians. A single slower wall or CPU
sample in either first-render phase yields HOLD (regression or noise);
even all favorable samples do not certify production. No speed tolerance,
no deployment authorization. CI success means the comparison is valid,
not that the experimental version meets the performance condition.
The benchmark does not include full-file publication overhead or
representative production traffic. Do not retain the experiment for
delivery if first-render degradation is demonstrated. No production changes.
