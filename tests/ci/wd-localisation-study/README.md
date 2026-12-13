# Localisation CDB compatibility and cost (#398)

TEST ONLY. Exact installed Farm fcb3bc12 and experiment 1ff2d5e4
produce real FR/EN CDB files through the native bulk maintenance producer.
Both native reader versions read both producer versions in separate PHP
processes. All localisation message keys, raw bytes and source-language
values must match by SHA-256 digest. The same reader must return identical
small native render results for either producer. This checks format
compatibility only, not a production mixed-worker deployment or rollback
of all other experimental caches.

Report actual CDB bytes, serialized preload/map bytes, preloaded/bound
key counts, five samples of recache and fresh object/file reader times,
CDB get calls and PHP allocation peak deltas. Cold means new PHP objects
and CDB reader, with a warm OS page cache, not cold disk or full PHP startup.
One runner, fixed execution order: timing differences are descriptive.

An identical small native workload selects messages, parses wikitext,
and builds a native sidebar. Count actual selected software strings by
language/key and origin using a temporary local test-only instrument at
MessageCache::observeLocalisationChoice, outside timing measurements.
No text recorded by the instrument. Check propagation into Message and
ParserOutput, including old-producer data with unknown origin. These are
synthetic native components, not actual Wikidebates pages/skins, and
selection events are not unique rendered messages or page coverage.
No production operations, no additional cache tier, no replay authority.
