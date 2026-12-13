# Paired original-revision observation cost experiment (#398)

TEST ONLY. The comparison pins the installed Farm fcb3bc12 and the validated
previous optimized Farm da6de295 and the exact new workflow commit. It uses
three disposable SQLite installations on
one runner, identical composer locks and PHP, same synthetic French/English
fixtures and identical query-attempt counters in the local test checkouts.
Two paired runs, ABC then CBA, five warm samples per phase. Report wall time,
process CPU, SQL driver-call attempts through Database::attemptQuery, peak
PHP allocation delta, original ParserOutput JSON size and unreviewed reasons.
Require byte-identical tested returned content across all three variants. No
production requests, file-cache publications, graph certification or purge.

The timed paths do not introduce a new outer observation scope for the
experiment only; this measures the always-on diagnostic implementation
as written. Candidate-only diagnostics are outside the timed regions.
The storage is in-memory/SQLite in a lab, not production Redis/APCu/MariaDB,
real Wikidebates extension/skin or representative page inventory. Query
counts exclude driver calls bypassing Database::attemptQuery. Peak deltas
are not whole-worker RSS; serialized JSON bytes are not backend compressed
blob size. Results are descriptive, not a production release threshold.

Between both observed variants the comparator now also requires matching
source namespace/title identities, count, unresolved/overflow and reasons.
The native unit tests independently check actual revision identities.
