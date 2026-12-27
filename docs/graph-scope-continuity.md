# Graph scope continuity: pure rotation planning

Refs #944, wikidebates/wikidebates-core#403, wikidebates/wikidebates-mcp#19.

`maintenance/graphScopeContinuity.py` extracts the byte and lineage
checks from the operator V2 procedure that already succeeded on two
successive production releases. This is a preparatory library only:
there is no command, privileged installation, configuration discovery,
network request, file mutation, review grant or runtime reader change.

## Delivery phases (owner decision, 24 December)

The first delivery must provide a local Farm adapter usable independently
of MCP, with the same independent authorization, durable exclusive claim,
locks, native CLI/FPM evidence and recovery guarantees described below.
Integration with the MCP connector remains mandatory in a later phase
tracked by MCP #19, but is not a prerequisite for the local delivery.
References below to the common MCP authority describe that later adapter;
the local adapter must enforce equivalent guarantees without trusting
its own generated evidence as approval. Recovery of an already stale
literal requires separately authenticated historical opt-in and explicit
approval; never infer opt-in from the literal alone.

## Trust boundary

The existing authorized delivery adapter, not this library, must:

- authenticate the exact activation anchor and complete bounded receipt
  inventory (including failed, restored and incomplete attempts);
- read the private original/prepared/committed bytes safely under the
  existing locks, verifying file identities, ownership and metadata;
- independently check both Git histories and the exact Farm/Core gitlink
  at every successor, including runtime-neutral successors;
- observe the current reader and scope on real CLI and local FPM,
  verify both independent seals, and obtain an explicit reviewed,
  non-expired and non-revoked authorization to preserve the existing opt-in;
- bind the predecessor configuration hash and successor review contract
  in that authorization. Never obtain a grant from the output of this
  library or from a newly observed digest.

The pure receipt shape matches the existing activation-v1 and rebind-v1
directories (also produced by the V2 helper). The initial receipt has no
contract field: its recorded after hash identifies the exact first
literal appended to its authenticated original bytes. Every subsequent
record must prove its own one-literal replacement and committed,
non-restored state. The caller supplies the historical activation pair,
not a hardcoded production identifier. The history must be a single
bounded chain ending in the observed active predecessor contract.
An unchanged Core pin is allowed only with a proved Farm successor.

`plan_rotation` refuses disabled, malformed, stale and unchanged scope
values. A caller reports disabled/unchanged without any write; it must
not use a refusal to install a new opt-in. The exact predecessor bytes
must still match the approved hash. A second textual occurrence of the
setting is conservatively refused, even in a comment; this does not
replace PHP token/syntax and SAPI verification. The result contains
private candidate bytes; do not expose them, the configuration,
receipts, contracts or paths via MCP. Only separately reviewed bounded
status fields belong in a public operation result.

## Integration still required

The existing updater's immutable-configuration phase remains untouched.
This library is not invoked by the updater or the live reader. A future
finite post-handoff adapter must recheck the same reviewed plan before
mutation, preserve safe file metadata, reuse the existing Farm and
campaign locks, and maintain prepared/committed/rollback receipts with
exact readback and independent CLI/FPM verification. Handle pending seal
recertification and interrupted FR/EN operations without replaying an
already committed write. Transport, consent, expiry, policy, privilege
separation and recovery use the shared #19 infrastructure. Keep
GraphScopedNavigationProof's strict equality and global reader fence.

The fixture tests check the legacy receipt formats, successive release
rotations, exact byte preservation and conservative refusals. The Git
successor callback in the fixtures is a model of the trusted interface,
not actual Git or production proof. Real Git/MediaWiki/MariaDB and
CLI/FPM interruption tests, authenticated inventory loading, independent
approval and the authorized adapter remain required for #944 acceptance.

## Local evidence reader

`maintenance/graphScopeEvidence.py` implements the read-only local
portion of the adapter: the caller supplies the authenticated campaign
root and the configured Farm checkout, with both existing locks held.
The reader uses descriptor-relative, no-follow opens; requires private
owner-only directories and singly linked owner-only regular files;
bounds bytes and directory enumeration; rejects duplicate JSON keys,
unexpected receipt fields, incomplete/restored attempts, unsupported
reserved names and metadata or identity changes during reads. It never
searches another campaign or silently omits a failed receipt. Language
inventories remain independently recoverable. Filesystem ownership and
internal hash consistency do not authenticate the approval or historical
anchor; these remain external prerequisites.

The Git evidence verifier checks exact repository roots and local commit
objects for both predecessor and successor pairs, exact Farm gitlinks
and actual ancestor relationships in both histories. It refuses shallow
and configured partial clones, uses fixed read-only Git builtins with
bounded time and no transport, and ignores inherited Git overrides,
replacement refs and grafts. The adapter still checks the exact installed
HEADs and tracked-tree cleanliness, current reviewed descriptors and
authorization. No repository discovery, fetch, checkout or mutation.

The mandatory baseline includes tests using real temporary Git
repositories (including forged ancestry, changed gitlinks and Core
rewind) and actual synthetic private receipt directories. These are
not MediaWiki/FPM or production tests. The new reader is not wired to
a live adapter, and does not change the existing updater.

## Recovery projection of the common delivery journal

`graphScopeRecovery.py` adds a pure decision table, not a second
journal. `load_target_receipt` reads only the exact successor's private
receipt, accepting original+prepared or the full committed shape. It
does not bypass `load_history`: a pending receipt is never credited as
a proved historical rotation. An authenticated plan from before the
handoff and its exact operation identity are prerequisites for recovery.

Under the existing locks, the common authorized adapter projects its
durable operation state into four phases:

| Phase | Expected receipt and config | Next guarded action |
| --- | --- | --- |
| approved | absent receipt, original bytes | prepare receipt |
| approved | prepared receipt, original bytes | acknowledge preparation |
| prepared | prepared receipt, original bytes | claim attempted durably, then replace once in the same live invocation |
| attempted | prepared receipt, exact candidate bytes | verify and commit receipt, without replacing config |
| attempted | committed receipt, exact candidate bytes | verify and acknowledge completion |
| committed | committed receipt, exact candidate bytes | no write; verify completion |

An attempted phase with original bytes is ambiguous: interruption may
have occurred before replacement, or after a replacement was restored.
Never retry the write automatically. Other impossible phase/receipt/
byte combinations, partial receipts, rollback remnants and unrelated
file changes also refuse. Expired/revoked approval does not grant
permission to finish or restore; report reconciliation required if an
attempt occurred or the candidate may be live. This library cannot
itself revoke an already installed literal or perform rollback.

Before any recommended action the adapter must recheck the same exact
operation and installed successor, the independent authorization, live
file identity/bytes, review, both current seals and actual CLI/FPM
reader and scope values. Both SAPIs must agree on the exact new reader
contract; the scope remains the old literal before replacement and the
new literal after it. Pending seals or SAPI disagreement do not permit
another file replacement. Actual narrow OPcache invalidation, renewed
SAPI observation and atomic writing of receipts must be integrated with
the trusted adapter, not inferred from these decisions.

The receipt and phase must be durably acknowledged through the common
journal. In particular, the write claim must be atomic, persisted and
exclusive, not derived from an in-memory recommendation or replayed
after restart. FR/EN use independent states; completed or independently
observed disabled/unchanged FR is skipped, unresolved FR blocks EN.
Do not infer disabled from absent receipt. The new tests exercise
interruption windows, exhaustive phase/receipt/byte combinations and
actual temporary receipt/configuration file readback. The journal
projection, authorization, seal and SAPI inputs are fixtures, not a
real host recovery or approval. No production entry point is added.

## Binding to the actual accepted Farm handoff

The read-only `graphScopeHandoff.py` bridge consumes the current
updater's existing frozen release.json, previous and next descriptor
files, evidence.json and completed-deployment-releases receipt. It
requires the expected manifest digest from the existing trusted
delivery plan, both exact local Git histories and installed HEADs,
absence of pending updater, native handoff or deployment hold, and
both current active descriptor digests. It reuses the release manifest
and progress validators from GraphReleaseTransition. The original
per-language configuration hash must be bound by all three review
evidence digests already present in the accepted reader descriptor.
A revocation-only predecessor is not enough to prove an active opt-in.
A runtime-neutral release needs no new literal. No native review or
completed receipt is created by this module.

The finite operation payload digest binds the accepted release manifest,
language, old and new exact reviewed descriptors and reader contracts,
before/after configuration hashes and prior lineage count. It is not
a consent token or a new operation envelope. The shared authority and
journal must both independently bind this payload; the recovery bridge
rejects a different plan even if the two outer operation IDs agree.
The pre-handoff adapter still needs to authenticate the exact old SAPI
observation, independently derive the next contract from the staged
reviewed runtime and construct/approve the payload before allowing
replacement. The bridge cannot derive an opt-in from a completed
release alone. Configuration changes after deployment are not accepted
as the original approved predecessor; the recovery logic handles only
the exact approved before/after bytes for each language.

All root paths, lock ownership, tracked-tree checks, native descriptor
validation, actual SAPI observations, trusted activation lineage and
authorization are supplied by the existing authorized adapter. The
read-only local loader must run as the private campaign owner, not root
executing a writable checkout. The fixture tests generate the real
completed-receipt format using the existing transition.finish() and
read actual temporary files and Git repositories; native MediaWiki
review observations and independent authority are still fixtures. The
live updater, reader and MCP journal are not modified or connected.

## Finite file operations (not an installed adapter)

`graphScopeFiles.py` implements actual owner-only file preparation,
one claimed atomic configuration replacement, and committed receipt
publication. It is not a command, transport, permission grant or
journal. It refuses root and uses only the fixed per-language config
and exact successor receipt names beneath independently authenticated
roots. The existing trusted adapter supplies the locks, a fresh
authenticated Binding and a claim_attempt callback which atomically
persists the exclusive prepared -> attempted transition in the common
journal. No Boolean acknowledgement or retry after restart is enough.

All eight updater configuration files are independently read using
no-follow file descriptors, bounded sizes, actual UID, regular file,
single link, safe mode, no extended metadata and stable inode/stat
and bytes. The target must not be tracked. Non-target hashes must
match the approved handoff; EN may also accept FR's exact candidate
only with a currently verified committed FR binding and receipt.
The caller still schedules the languages and independently verifies
disabled/unchanged scopes. This conservatively refuses extended
metadata or unsafe modes on any of the eight files.

The private receipt is created exclusively, with original bytes and
prepared record fsynced before any replacement claim. PHP 8.4 token
shape and syntax are checked via stdin, without executing the private
configuration. After the durable claim, the same binding, receipt,
full configuration identities and bytes are checked again. The
candidate is created exclusively inside the private receipt directory
outside the webroot, on the same filesystem; preserve exact owner,
group and mode, fsync, replace atomically and fsync both directories.
No config is restored or replaced again automatically on failure.
A partial receipt or staging remnant is a refusal, not replay consent.
The adapter must serialize authorization/revocation with this finite
action and keep the existing locks held throughout; the callback
contract is not itself an implemented shared authority.

The result replacement-written is deliberately not success: only
fresh real CLI/FPM agreement on the new reader and scope, both seals
and the exact candidate bytes permits creation of committed.json.
Narrow OPcache invalidation, the actual journal and durable claim
provider, pre-handoff proof acquisition, explicit safe rollback or
reconciliation after ambiguous failure, and the real host adapter
remain to be integrated. Tests exercise actual temporary file I/O,
rename, fsync and receipt readback; authorization, journal claims,
PHP checking and SAPI inputs are fixtures. The module is not invoked
by any production entry point.

Recovery also fsyncs the existing receipt files and their directories
before acknowledging preparation or completion. Before committing a
recovered replacement, fsync the exact live config and its directory
again, then re-observe the operation and runtime. A failure at either
durability boundary prevents the corresponding receipt/acknowledgement.
The journal adapter must not acknowledge an error or retry a claimed
replacement; the tests include a response lost after the real rename
and a failure to sync the live file/directory before receipt publication.

## Native contract and runtime evidence

`GraphScopeContractEvidence.php` is a private callable library, not a
public endpoint or installed maintenance command. Its CLI-only derivation
calls the actual staged, independently reviewed Core
GraphReadReview::readerContract(), including native PHP serialization.
It reports the canonical ASCII descriptor digest and resulting exact
contract without loading a new review into MediaWiki. The trusted caller
must verify the loaded candidate source and descriptor; this calculation
is not review or permission.

The observation method uses actual configured reader/scope functions,
a clean autocommit primary, the native restricted identity relation,
the complete five-table physical identity set, a hashed database
instance, epoch, pending journal and global fence (including an
independent primary recheck). It refuses direct/unreviewed identity
access, malformed scope values, an incompatible legacy pilot,
dirty/expired fences, extra/missing identities or unexpected
publication rows. It returns private scalar evidence only. No repair,
OPcache operation, configuration change or network handler is added.

`graphScopeObservation.py` checks exact descriptors and identity
reviews, SAPI labels, actual literal/enabled equality and matching
physical instance, table IDs and epoch. The conservative provisional
freshness window is 20 seconds; slower or changing observations refuse,
rather than treating a cached diagnostic as current. A fresh native
dependency status is bracketed by matching authenticated SAPI pairs:
the native status does not carry an independent epoch or timestamp.
The trusted adapter records its actual call completion time and
language; no assertion supplied by MCP can stand in for that command.
Both independent seals must be current. A predecessor which was
disabled stays disabled; a stale literal does not prove a prior opt-in.
The historic predecessor witness must be authenticated and bound by
the common approved plan before recovery.

The PHP tests execute the actual pinned Core contract/configuration
methods with synthetic MediaWiki service/database fixtures, and the
Python tests cover paired observations and seal brackets. The existing
mandatory baseline fetches only the exact public Core gitlink for these
PHP tests when the relevant PHP sources change; no new workflow or
full deployment campaign is required. Native SQL execution, a real FPM
worker, source attestation, authenticated transport, staged/installed
hook integration, binding the predecessor witness to the common
authorization, and narrow OPcache invalidation are still required.

## Focused real SAPI acceptance fixture

The existing baseline has a conditional scope-runtime step when the
native observation or its dedicated fixture changes. It checks out
the exact Core gitlink, uses MediaWiki's locked Composer dependencies,
and runs only the focused FR/EN fixture, rather than a second full
graph HTTP suite. `graph-scope-native-runtime.sh` starts MariaDB 11.8
without network access on the disposable CI-only Unix socket.
`testGraphScopeNativeRuntime.php` reuses Core's restricted-identity
fixture and real native graph/index/seal installation. A single
non-root PHP-FPM worker listens on a private 0600 Unix socket. The
probe is copied outside the webroot to a 0700 test directory; it
refuses all nonfixture execution. No public or production probe.

The fixture changes two reviewed reader descriptors and their scope
literals on an otherwise empty disposable wiki, audits the actual
native seal, checks stale-contract refusal, deliberately disables
OPcache timestamp validation to exercise real stale FPM bytecode,
then invalidates only the exact fixture file while retaining an
unrelated cached sentinel. It compares real CLI/FPM native observations
and checks that physical DB identity and graph epoch remain unchanged.
These simulated review transitions use the exact installed Core code
and do not install actual successor software or prove the independent
production authorization. The fixture's checkpoint, DDL and seal
operations are limited to the empty disposable database. Do not copy
this test probe into the live adapter or make it a production endpoint.
The common MCP authority, real journal/claims and approved transport
remain external prerequisites.

## Historical predecessor commitment (payload v2)

Before handoff, the existing independent authority must bind the exact
fresh authenticated enabled predecessor witness, not merely the reader
contract or operation ID. The v2 rotation payload commits to its canonical
language, old descriptor, contract/literal, enabled flag, epoch, identity
review, physical identity digest, instance digest and observation time.
The recovery projection carries that same private historical witness;
the handoff/file boundary recomputes the payload and requires equality
with both the authenticated approval and journal. Missing, disabled,
wrong-review or substituted witnesses refuse before any file action.
Historical evidence is not required to remain fresh after handoff; the
original capture/approval must establish freshness, and live SAPI/seal
observations remain independently fresh. No v1 payload compatibility is
provided: this draft has no installed consumers, and a legacy digest must
not authorize the stronger operation. This is a commitment, not an
attestation, grant, journal or capture mechanism. The common worker must
still authenticate the witness at capture, persist it privately alongside
the exact approved plan, and enforce consent and durable claims.

## Composed file and native SAPI fixture

The existing disposable SAPI fixture now uses a real one-assignment
LocalSettings_<language>.php inside its private dummy Farm, plus seven
unrelated dummy configurations and a local empty Git repository.
The real graphScopeFiles.apply_file_step prepares, claims and replaces
that exact file with its native PHP tokenizer/lint checks and durable
file/receipt operations; the actual native CLI/FPM pair is compared by
graphScopeObservation.compare_sapis before every step. After replacement
the test must observe real divergent OPcache state, refuse to commit the
receipt or issue a second replacement, invalidate only the exact fixture
file with the existing private FastCGI probe, then finish the attempted
phase, acknowledge and recheck completion without rewriting the file.
The original bytes, all peer configuration hashes, exact inode/metadata,
one claim and the final receipts are checked. The PHP driver still
verifies actual MariaDB planner seals, stable physical identity and
epoch across both rotations. FR and EN run as separate disposable wikis.
The handoff identity and consent/claim state remain synthetic, the peer
seal is a fixture and no combined two-wiki native seal bracket or shared
worker/journal is established. This composition is CI-only; it must not
become a production command or a source of approval. The existing
conditional baseline now also watches the finite Python modules and
this fixture so future changes are exercised together.

## Prepare the same scope payload before the existing updater handoff

The actual updater preparation persists the reviewed manifest, previous
and next descriptors, review evidence, private frozen runner and exact
pending pointer before checkout or revocation. The new read-only
load_prepared_handoff consumes that exact boundary while the installed
predecessor and both old active reviews still match; a hold, native
intent, progress marker, already accepted receipt or wrong pending
pointer refuses preparation. It checks the fixed frozen runner hashes
against the existing pointer, not a new executable or approval store.

The finite prepare_rotation helper reuses the actual configuration
snapshot and historical lineage checks, requires the authenticated
activation anchor, fresh predecessor opt-in and independently verified
staged derivation, and returns exact candidate bytes and the v2 payload
digest without creating a receipt or changing any file. The existing
adapter must supply the actual staged source verification, authentic
SAPI evidence and trusted clock under the existing locks; disabled or
unchanged scopes remain separate decisions. The common independent
authority binds that payload before handoff. Recovery accepts only
CompletedHandoff and computes the same digest from the accepted
manifest, active reviews and original predecessor witness, never from a
prepared object. Neither preparation nor the pointer grants execution.
The new tests exercise the real private updater record shapes and Git
boundary with synthetic approval, staged derivation and acceptance.
No production worker/transport integration is claimed.

## Production incident: local runtime drift (25 December)

`maintenance/inspectGraphRuntimeDrift.py` is a bounded, standalone,
read-only diagnostic over existing private maintenance preflights. It
compares the latest finalized ordinary attempt per language with an older
preflight bound to the **same active descriptor and runtime policy**. Run
only as the campaign owner, after independent review of the diagnostic:

```sh
python3 -B /path/to/reviewed/inspectGraphRuntimeDrift.py \
  --runs "$HOME/wd-graph-experiment-7e7eba0/state/maintenance-runs" \
  --reviews "$HOME/files/wikidebates-graph-reviews"
````

The report contains only status, age, binding flags and names of changed
exact-runtime components; it never emits hashes, settings, private paths
or raw events. It uses no PHP, SQL, write, lease renewal or deployment.
Where no matching historical preflight exists within the bounded scan,
changed components remain null. A matching component fingerprint is not
a proof of semantic equivalence, and a settings fingerprint difference
cannot identify an individual setting or exclude other drift. The V2
compatibility profile normalizes some exact-runtime components; do not
infer that all reported exact differences caused a compatibility mismatch.
A fresh native observation and, if settings changed, independent review
of exact previous/current effective settings and graph semantics are still
necessary. This diagnostic is not an approval or readiness proof.

The incident requires a distinct local same-pair global recertification
operation, not an exception to ordinary Git transition validation. Reuse
Core's existing native bootstrap and Farm hold/progress/receipt machinery;
require separate approval of exact target configuration and reviewed
runtime, independently verify FR/EN, release the hold only after durable
acceptance, and retain fail-closed readers and ordinary native renewal.
Scoped recovery is a separate operation: never derive historical opt-in
from stale bytes or global recertification. The current legacy receipt
name and Git-successor lineage cannot represent repeated same-pair
rotations; any new receipt version must preserve old receipts and use an
independently approved operation identity, exact descriptor succession,
configuration hashes and durable claim. This is a remaining design and
implementation task, not a new permission or a migration of live data.
The FR redundant-title ledger must be reconciled with native recovery
before resuming; never replay an already committed edit.

Follow Core #552: use current main and exact CI, distinguish
historical evidence, candidate evidence and production validation;
retain a single authority/journal rather than a second transport.
MCP #19 remains an obligatory later integration, not a blocker for the
local adapter. Keep this PR draft until a real adapter and its recovery
and authorization boundaries are validated; no deployment from this PR.

## Explicit same-pair global recertification boundary (manifest v3)

The existing GraphReleaseTransition hold, progress, receipt and bootstrap
sequence accepts a distinct V3 manifest only for identical Farm/Core endpoints.
The operation digest includes a fresh explicit nonce, both prior and next
review digests, the exact eight configuration file hashes, the exact target
runtime fingerprints for FR/EN, and a disabled-only scope policy. V1/V2 Git
transitions retain their different-endpoint rule. The coordinator skips checkout
for V3, retains the same hold/receipt on interruption, refuses a completed
operation replay, and requires a separately authenticated adapter callback before
the hold, after recording the hold, before selection and before releasing the hold. That callback must
check fresh SAPI/configuration/runtime evidence and approval; final acceptance
requires both seals and disabled scopes. No callback implementation or authority
is supplied by the coordinator. The existing deployCompatibleGraphRelease CLI
explicitly refuses V3; an ordinary git maj or --yes cannot invoke it.

This is the tested coordination boundary, not the finished local adapter.
A disabled scope is not a historical opt-in witness. V3 cannot authorize
scoped recovery, edit configuration, or reuse a previous operation receipt.
The actual local adapter must authenticate the manifest and verify the evidence
under the existing locks; no extra journal or transport is required.

## Local scope claim and resume in the frozen updater folder

The local adapter now has a finite durable journal implementation in
graphScopeFiles.py, inside the existing exact updater release directory,
not a new service, parallel authorization database or transport.
record_local_scope_approval consumes the prepared V1 updater handoff,
the actual pre-handoff witness and staged derivation, exact payload and
independently authenticated operation. It verifies the frozen pointer
and runner and checks witness freshness again after authorization.
The approved record retains the full witness and scalar plan (no
duplicate candidate configuration bytes). It cannot be overwritten.

The next three append-only, exclusively created private phase records
bind the digest of that approved record. Each phase is fsynced, including
the directory; restart rechecks the exact manifest, all records and
their durability, refusing gaps, changed metadata, incomplete records
or a changed witness/payload. recover_local_scope_plan reconstructs
the candidate from the unchanged live original or the existing exact
file receipt's original, using the authenticated historical witness
rather than the current scope literal.

apply_local_scope_step reuses apply_file_step and its existing
inspection, PHP validation, atomic file replacement and receipt logic.
A fresh binding and independent authorization are required for each
advance. The attempted phase is durably claimed before the single
rename; a lost claim response never permits another claim. Prepared
and committed phases are acknowledged only after actual durable
receipt readback and renewed observation. A lost rename response
resumes from attempted with the exact installed bytes and never
replaces a second time. No automatic rollback or OPcache operation.

The local adapter must still authenticate the operation and consent
(including expiry/revocation), serialize them under the existing
exclusive Farm, updater and campaign locks, and obtain actual fresh
CLI/FPM and both-seal observation for every binding. The functions
have no CLI, do not create an approval, and are not called from
production entry points until the complete adapter is validated.
The new tests use actual temporary Git handoff, journal files and
config rename, but fixture authentication/SAPI/seals and PHP checking.
They do not certify enabled same-pair recovery or a live deployment.

## Recovered historical V2 TLS transport

The operator supplied the exact historical V2 script (32,465 bytes, SHA256
`00251f61b9f2e6b7713bfd720bb77cfa2b4b46279474919fe31f37698e3bdeea`).
Its local Apache vhost/public-certificate selection, local IP inventory,
non-root worker handoff and token-protected transient probe are the existing
operator transport, not a new authorization. The private original is not
published here. Do not copy its host-specific bindings, historical literal
confirmation or automatic rollback into the current writer.

`observe_fpm_https` reuses V2's exact HTTPS hostname, address selection, CA
and public-key pin, fixed random probe name and token sent on stdin. It
also refuses curl configuration, redirects, non-200, duplicate JSON fields,
wrong SAPI, stale evidence and transport metadata outside its private staging
folder. Non-loopback addresses must still be local. The authorized worker
must supply the root-selected metadata and a fixed guarded probe emitting
`WD_SCOPE_PROBE` from the existing `GraphScopeContractEvidence::observe()`;
this function creates no probe and performs no OPcache operation. It is not
a production entry point or source of consent. The fixture uses a real local
TLS exchange with a disposable certificate and synthetic SAPI payload, tested
separately from the existing actual PHP-FPM fixture. Production integration
still requires authenticated owner consent/revocation, the existing three
locks, native seal brackets and the guarded probe lifecycle, with no automatic
restoration after an uncertain replacement. No new service or transport is
installed by this change.

The native FPM fixture also reuses the same disposable TLS listener for every
post-handoff file-step observation. The TLS listener relays the actual fixed
private FastCGI probe result, rather than a synthetic JSON body. Its port alone
is remapped in the test. The existing private socket still performs the exact
fixture-only OPcache invalidation. The PHP driver checks both the file-rotation
and HTTPS completion markers for both FR and EN rotations. This composes the
actual TLS and FPM evidence with file operations in CI, not an installed
Apache probe, production consent, or the real updater/journal lifecycle.

The V2 request guard and fixed native observation body are now reused in
`guarded_fpm_observation`. The finite helper creates a random owner-only PHP
file, syntax-checks it before publication, uses the existing local pinned HTTPS
route, and removes only its own inode, including on refusal. The guard expires
after 90 seconds; no request-controlled action or path is accepted. Optional
invalidation targets only the language's LocalSettings file and belongs to the
authorized post-write adapter. The isolated native FPM fixture exercises the
same guard (wrong token, host, method, TLS, IP and expired requests refuse),
real observation, and narrow invalidation with the sentinel retained. The test
bootstrap and local TLS proxy are disposable, not the live Apache entry point.
No installed worker or independent authorization is introduced by this change.

The independent V2 operator can supply one expiring root-owned approval record,
containing only the operation and payload digests. The non-root worker re-reads
it at each finite step, refuses aliases, writable ancestors, unsafe metadata,
expiry, wrong digests and revocation. This is not a second application journal;
it replaces the synthetic authorization callback in the disposable native test.
The real operator's choice, the production locks and the complete native binding
still require integration; the CI root fixture grants consent only to its own
synthetic operation. No permission is installed on a deployed host.

The common coordinator can call `apply_observed_scope_step` instead of
constructing a Binding itself: it re-reads the exact completed handoff before
and after both bracketed native seals, snapshots the existing configuration,
reuses the authenticated journal and finite writer, and constructs any FR peer
binding from its exact authorized committed record. Without a recorded FR
rotation it only accepts a literally disabled FR or an enabled FR with an
unchanged review descriptor and unchanged config bytes. A different descriptor
with an otherwise identical contract still requires explicit historical proof;
no inference from the missing receipt. Consent and the three locks remain
owned by the existing independent coordinator, not this function. The tests
use actual temporary Git/handoff files, real journal/rename/recovery and fixture
SAPI/status/consent. No entry point, deployment or new signer is added.

The non-root post-handoff entry is now `apply_locked_scope_step`. It borrows
the validated existing exclusive Farm descriptor, takes the updater and
campaign lock inodes in the established order, re-reads the completed handoff
and campaign, checks the installed tracked checkout, and uses the V2 fixed
MediaWiki eval observation and native dependency-observation status command
with the existing CLI configuration selectors. The FPM callback reuses the
pinned local guarded HTTPS operation. The caller still supplies independently
authorized exact pins, consent callback, reviewed physical identity and
root-selected transport; these are not user RPC fields. There is no new shell
command, new service, automatic grant or installer. The existing external
coordinator must call this finite library entry after native handoff.

A durable attempted replacement can refresh only its own LocalSettings PHP
OPcache entry: the exact candidate, receipt, unchanged other config, consent
and native CLI/FPM binding are checked first; stale old scope is the only
accepted divergence. Re-observe both SAPIs then let the existing reducer
check both seals before marking a receipt committed. If the response is lost,
resume only the invalidation necessary for the recorded candidate; never write
again. Unchanged FPM skips invalidation. Existing owner-private 0644 launcher
lock inodes remain accepted, unchanged. Local fixture uses actual Git/files,
actual lock inodes and mocked runtime calls; native lab uses the same refresh
function on the real PHP-FPM stale-literal case (synthetic handoff and peer).
The independent production caller, preparation/consent transport and actual
ordinary authorized successor remain separate acceptance requirements.


## Explicit recovery of an already stale scoped literal

The same finite plan, native observations, lineage, journal, receipt and file
writer now handle the recovery of an existing stale literal at a reviewed
successor handoff. Recovery is an explicit mode, has a distinct authorization
payload type, and requires a fresh actual CLI/FPM witness (well-formed nonfalse
literal, disabled because it differs from the current reader contract) plus
the complete historical activation/rebind lineage ending at that literal on
an earlier Git pair. A disabled path, inconsistent observation, same-pair
unexplained drift, disconnected lineage and contract reuse are refused. Only
the uniquely identified literal is replaced in the current independently
reviewed bytes: unrelated configuration changes are not undone. Ordinary
rotation still requires the live predecessor to be active.

The matching pre-handoff library entry is `prepare_locked_scope_step`. It
borrows the existing exclusive Farm descriptor and the existing updater and
campaign locks, loads the exact frozen reviewed handoff, derives the successor
contract using the native PHP method from the four fixed Git-verified staged
source files (without booting staged MediaWiki), and brackets both predecessor
seals with real CLI/FPM observations. First installation can use the reviewed
staged helper as the non-root owner; CLI OPcache is off, and the fresh guarded
FPM probe incorporates the reviewed helper source without invalidating any
configuration. Disabled or unchanged scope stays untouched. For rotation or
explicit recovery, the caller's independent authority must approve the exact
fresh payload before the existing local journal can record consent. Ordinary
updater approval, an old receipt or a stale literal cannot grant this consent.

The independent operator/coordinator still needs to call this entry between
preparation and the immutable updater handoff, then call
`apply_locked_scope_step` after completion. No deployment, root execution of
a writable checkout, new service, independent signer or automatic grant is
introduced. In particular this source does not install or commission the
external authority, and does not make the legacy ordinary --yes invocation
an authorized scope recovery.


The pre-handoff entry can be called without an authorization callback to
return the exact private proposal for the existing owner review. It does
not create a journal marker. After consent, pass that same proposal and the
independent authority callback; the worker recomputes the plan, re-derives
the candidate and obtains new clean CLI/FPM seal brackets. Only the clock
and a monotonically advancing edit epoch may differ; all review, scope,
configuration, identity and release bindings must still match. The approved
historical payload is retained exactly (not replaced by a newly generated
digest after consent). The fresh observation is independently validated,
so a human approval delay is not mistaken for fresh evidence. The owner
adapter can use its existing expiring root-owned approval reader without
a new signer or journal.


## Local owner delivery entry

The earlier experimental V3 same-pair coordinator and its tests are not
part of this local delivery. The ordinary updater explicitly requires its
existing coordinator to be unchanged; retaining that experimental diff
would prevent a normal reviewed handoff. The prior source remains in Git
history for the separate later authority work. The existing V2 operator
recovery remains distinct from a successor handoff. Do not silently convert
one to the other.

The local non-root `maintenance/graphScopeDelivery.py` is the concrete
caller of the existing finite preparation and post-handoff entries. It
runs only under the existing exclusive Farm wrapper, from the exact
reviewed staged candidate or installed successor, with the fixed module
blobs checked against the successor Git tree. The existing root-owned
operator supplies the local V2 TLS transport and independently reviewed
physical identities; its private host-specific wrapper is intentionally
not stored in this repository. No new service, executor, or approval store
is needed.

Order of operations:

1. Independently review the exact merged target, then run the ordinary
   updater's existing shared-lock preparation (`--prepare --yes --target`
   with the existing wrapper). This prepares the exact reviewed V1 frozen
   manifest but does not check out the target. A static/neutral release
   does not use this scope handoff.
2. Run the candidate driver with `propose` via the exclusive wrapper.
   Its private stdin contains a binding: the existing Farm, updates,
   campaign and active-reviews roots; exact predecessor and successor pairs;
   exact frozen manifest digest; V2 TLS transport folder and transport;
   language-to-local-address and language-to-reviewed-identity maps;
   the FR and EN operation IDs, activation pairs and explicit stale-recovery
   flags; and the path of the existing root-owned approval record.
   The returned private JSON contains the exact proposals, or the literal
   disabled/unchanged classifications. Preserve it exactly; no journal write.
3. After the owner independently approves the exact proposal digest(s)
   using the existing expiring root-owned approval record, call `deliver`
   with the same binding and proposals. Every rotation requires the exact
   authority before any handoff. The driver re-observes both languages,
   records only the authorized original proposal(s), and rechecks the
   existing journal and authority. Exact already-approved markers may be
   reused without rewriting, but a different, advanced or damaged marker
   refuses. Disabled/unchanged classifications must still match.
4. The driver invokes only the existing updater with the exact successor
   and the inherited exclusive Farm descriptor, then starts the installed
   successor driver with `finish` under that same descriptor. It verifies
   the actual completed receipt and exact journal, and advances the
   existing finite file reducer FR then EN. Each call must make monotonic
   progress; ambiguous/non-progress states refuse without retry or rollback.
   A completed receipt never grants scope consent.
5. If the updater fails or its result is uncertain, stop; use its existing
   authenticated exact-target reconciliation, not a fresh scope operation.
   Only after the native handoff is durably complete may the owner call
   `finish` with the same proposal(s) and independent live authority.
   No automatic replay of ambiguous claims.

The driver's stdin and output are owner-private. Neither the scope
proposal nor the root-selected transport belongs in public logs or Git.
The public source does not install the host-specific owner wrapper or
grant production consent. The normal updater and its frozen runner
protocol remain unchanged.
