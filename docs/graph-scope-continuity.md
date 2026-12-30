# Graph scope continuity — exceptional recovery only

Refs #944, wikidebates-core#552, wikidebates-mcp#19.

## Ordinary releases need no scope rotation

Core's installed relationship-only binding and Farm's retained-relation
release plan preserve the approved reader contract when relation semantics
and integrity are unchanged. Do not rotate a scope, rewrite LocalSettings,
purge a cache, force a graph maintenance pass or rebuild an index for a
neutral release. The reader still requires strict equality to its actually
approved contract. A new review is necessary only for a real change of
authority, not for software, installation or cache parameters alone.

The exceptional local operator procedure below is the V2 recovery path,
not a new updater, journal, service or approval store. It is not invoked
by a normal deployment. The updater's immutable-configuration phase is
untouched. Integration at the common authorization boundary stays tracked
by MCP #19; it must reuse the same finite operation, not duplicate it.

## Exceptional recovery of a previously enabled scope

`maintenance/rebindGraphScope.py` is based on the V2 used successfully
on the production FR and EN wikis on 29 December 2026. Its stable native
preflight, exact file replacement, independent approval reader and durable
receipt format are retained. The checked-in version delegates lineage and
SAPI evidence to the already tested `graphScopeContinuity.py`,
`graphScopeEvidence.py` and `GraphScopeContractEvidence.php`; it takes the
installation path and reviewed identity/activation anchors explicitly
instead of publishing private host bindings. No new graph authority is
created by these arguments. The known activation pair and identity
reviews must come from the independently authenticated operator records,
not from values discovered on an unreviewed host.

The target language is explicit. Already current returns UNCHANGED,
explicitly disabled returns DISABLED; neither writes nor requests approval.
The other language's scope is observed but never changed. Both native
seals, exact reviewed descriptors and actual CLI/FPM parity must be
current for an exceptional recovery. Do not force them to become current.
The normal native maintenance remains independently renewable.

1. Independently review the exact installed Farm/Core pins, the script and
   historical activation pair, and both reviewed identity values. Copy the
   exact reviewed standalone Python script to a root-owned regular file
   under root-controlled non-writable ancestors. Never execute a
   webmaster-writable checkout as root. No code from the checkout is run
   by root; the root phase authenticates the local TLS endpoints and
   delegates the worker to webmaster under the existing exclusive Farm
   wrapper. The worker also holds updater and campaign locks.
2. Run with `--propose` and the explicit arguments below. A proposal
   creates no configuration/receipt write or OPcache invalidation. It
   checks the existing campaign, current reviewed native relation binding,
   exact installation, both seals, scope values, all historical receipts
   and Git ancestry. Unrecognized or incomplete evidence refuses.
3. Independently authorize only the exact proposed operation/payload from
   step 2, using the existing root-owned `approval.json` format
   (`version: 1`, integer `expires_at`, `approvals` map of exact
   operation digest to payload digest). Keep it short-lived, revocable and
   under root-controlled ancestors; this record contains digests only.
   Do not generate or approve a new record from the worker or historical
   approval. Re-run the exact same arguments replacing `--propose` with
   `--approval-file /absolute/root-controlled/approval.json`.
4. The worker rereads approval at each finite boundary. It preserves the
   original private bytes and a prepared receipt, validates PHP syntax,
   ownership/mode/link shape and same filesystem, then atomically replaces
   only the reviewed scope literal. It rechecks exact installed pins,
   both native seals, actual CLI/FPM scope equality and file bytes.
   Only the edited configuration can be invalidated in OPcache.
   COMPLETE means a durable committed receipt after all postchecks.
5. On RECONCILIATION_REQUIRED, an existing target receipt or any refusal,
   stop. Do not replay, delete or rewrite receipts, or restore a whole
   configuration over unrelated changes. Independently reconcile the
   exact on-disk bytes and current SAPI evidence under the existing locks.
   Disabled/malformed/unrecognized opt-in cannot be enabled by this tool.

Example argument shape (all placeholders are independently established,
not literal values):

```sh
/usr/bin/python3 -I -B /root/reviewed/rebindGraphScope.py \
	--language fr --confirm rebind-fr-scope \
	--farm-root /absolute/reviewed/farm \
	--farm-target FARM_SHA --core-target CORE_SHA \
	--activation-farm HISTORICAL_FARM_SHA --activation-core HISTORICAL_CORE_SHA \
	--identity-fr REVIEWED_FR_IDENTITY --identity-en REVIEWED_EN_IDENTITY \
	--propose
```

A root-owned exact approval remains necessary for a genuine authority
change. Do not weaken the host or general terminal sandbox to avoid it.

## Evidence and regression coverage

The previously validated production V2 performed both real rebinds
successfully (Core #552, comment 8202002801). Natural FR changes then
published four scopes with no guard refusal (comment 8204928598).
This does not establish a new release authorization.

The existing mandatory baseline retains real temporary Git/receipt tests,
the V2 finite step tests (including unchanged/disabled and revocation),
native PHP observation and disposable PHP 8.4 / MariaDB CLI/FPM fixture
with two rotations per wiki and root-owned fixture approval. The removed
pre/post-handoff driver and its separate recovery state machine are not
needed by the ordinary retained-contract path. The exact new branch still
requires its CI and independent release review before any installation.
