# Scope and attribution

Diagnostic-only experiment. The eight forms and related model definitions were
read from publicly readable Wikidebates pages, with public revision IDs and
byte hashes preserved in `fr-public-sources.jsonl` and `en-public-sources.jsonl`.
Their respective source revisions are available at
`https://fr.wikidebates.org/w/index.php?oldid=<revision>` and
`https://en.wikidebates.org/w/index.php?oldid=<revision>`.
These excerpts are used solely as regression fixtures; retain original wiki
attribution and license. No production settings, logs, database dump, PHP
extension copy or unpublished source is included. The 170 file hashes are
rechecked against the public Farm checkout before any test.

The runtime is upstream MediaWiki 1.43.12, PHP 8.4, pinned public Vector and
PageForms, without SMW. It is not the complete production Farm or Minerva.
No network connection to the production wiki is made by this experiment.
The candidate is loaded as renamed in-memory PHP classes; the unmodified
extension is retained. Browser/ResourceLoader/real FormEdit POST remain out
of scope for this increment. No merge or deployment is intended.
