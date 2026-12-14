# Coordinated Core deployment

The production checkout still pulls the protected Farm main branch and its exact
gitlinks. No server changes, moving submodule references, or CI bypasses.

## Protocol

- Pilot mode only considers same-repository Core PRs with the deployment-pilot
  label. Active mode considers all non-draft same-repository PRs targeting main.
- Farm creates a **draft** PR with a single gitlink change. Its reserved branch
  encodes the Core PR number, full candidate SHA, and full Farm base SHA.
- Core must be up to date; both synthetic merge trees must equal their tested
  heads. Farm checks the exact candidate with seven required jobs across six workflows:
  farm-baseline, integrated, pinned-core, gitlinks, seo-release, and both
  reviewed-graph-html-http language jobs (FR and EN). The reviewed HTTP workflow
  checks out the Core and Vector gitlinks in the tested Farm tree, not a
  separately maintained test SHA.
- The coordinator verifies check provenance, exact SHA, workflow path, event,
  branch, successful job and workflow, and a maximum age of seven days.
- farm-preflight succeeds on Core once Farm is green. deployment-ready remains
  pending until Core is actually merged. Core must use a regular merge commit
  preserving the candidate and its exact tree. Farm keeps the tested gitlink.
- Active mode marks Farm ready and merges with an expected-head SHA using GitHub's
  ordinary protected merge API. Pilot mode never marks ready or merges.
- Changes to either base invalidate the candidate. A new draft with a new
  immutable identity is created where possible; superseded drafts are closed.
  A concurrent Core merge can still cause revalidation after the first merge:
  GitHub does not provide an atomic transaction across two repositories.
- Ordinary Farm PRs receive the branch-wide deployment-ready gate in active
  mode if any changed Core pin is already reachable from Core main.
- Core notifies Farm when its always-on regression workflow is requested
  (before tests finish), and again when it completes. Main pushes and manual
  dispatch also notify Farm. GitHub's default public-repository policy blocks
  pull_request_target; no policy exception is needed. The periodic Farm
  reconciliation also handles closed PRs and pilot-label changes if no other
  event occurs.
- No candidate code, artifact or shell command is executed with either
  installation token. The coordinator loads its own code only from Farm main.
- Keep the required-check inventories in deploymentCoordinator.py in sync with
  new Farm workflows matching a managed gitlink. Both reviewed HTTP language
  jobs are required for Core and Vector. The public workflow uses pinned upstream
  Minerva; testing the exact private fork remains a separate release prerequisite,
  without exposing its source or providing private credentials to public CI.
- Fork PRs are not eligible for automatic coordination: bring reviewed changes
  onto a same-repository branch. Do not select multiple PRs sharing a head.
- A manually closed matching candidate is not recreated automatically. Inspect
  the reason and reopen it if appropriate. On failed/expired checks, rerun the
  failed Farm workflows rather than editing the candidate branch.
- The pinned dependency audit reports equivalent for a verified Core ancestor
  with the exact current main tree, and upstream triage classifies it as current.
  A changed tree or unproven ancestry is still reported as a difference.

## Installation (disabled by default)

1. Merge both bootstrap PRs before adding any required status contexts.
2. As organization owner, create a private GitHub App (webhook disabled),
   install it on **only** wikidebates-core and wikidebates-mediawiki-farm,
   and give it repository permissions: Contents read/write, Pull requests
   read/write, Commit statuses read/write, Checks read, Actions read, Metadata
   read. No administration, workflow write, secrets, or bypass privileges.
3. In both repositories create the environment deployment-coordinator. Restrict
   deployment branches to main only; do not allow tags or PR branches. Add the
   environment secret DEPLOYMENT_APP_PRIVATE_KEY (the downloaded PEM) and
   variable DEPLOYMENT_APP_CLIENT_ID (the App client ID). Do not use a
   repository-wide secret or paste the private key in chat.
4. In both repositories create the **repository** variable DEPLOYMENT_MODE=pilot.
   In Farm also create repository variable DEPLOYMENT_APP_ID (numeric App ID,
   not client ID). The workflows are disabled if DEPLOYMENT_MODE is absent.
5. Create the label deployment-pilot in Core; apply it to one intended Core PR.
   If necessary update that branch from main before applying it. Confirm the
   matching Farm draft is opened; wait for its required checks; inspect both gate
   statuses and compare the tree. Before merging Core, verify Farm is still a
   draft and deployment-ready pending. Merge Core with Create a merge commit.
   Confirm the Farm draft remains a draft but deployment-ready turns green.
   Do not mark the draft ready or merge it manually in pilot mode. Existing
   manual release PRs remain usable during this phase.
6. Only after a successful pilot, configure the existing protect-main rulesets
   (no bypass actors). Keep the existing required checks and rules:
   - Core: require farm-preflight from this specific GitHub App; require branches
     to be up to date; allow only merge commits.
   - Farm: require deployment-ready from the same GitHub App; require branches
     to be up to date.
   The new contexts may need a recent pilot result before GitHub offers them.
   Configure both rules, then switch DEPLOYMENT_MODE to active in both repos.
   Run the Farm coordinator manually on main to reconcile current PRs. Active
   mode checks the existing ruleset IDs and fails closed if missing or relaxed.
7. For future releases, use the normal Core PR merge button. Farm is merged
   automatically when ready; confirm Farm main contains the release before
   running git pull on the server.

## Recovery

Disable automatic deployment by first removing the two newly added required
contexts (keep all original checks), then setting DEPLOYMENT_MODE to disabled
in both repositories. Close any outstanding coordinator-created draft PRs.
The previous manual Core -> Farm -> git pull procedure remains available.
Do not rotate or delete the App until its mandatory checks have been removed.
The periodic reconciliation is a fallback; scheduled Actions can be delayed.
If a candidate is superseded by a later Core merge, only the current tested
tree is eligible for automatic deployment. If no eligible candidate remains,
prepare a normal manual Farm release rather than bypassing checks.

## Test command

    python3 -m unittest discover -s tests/ci -p 'testDeployment*.py' -v

Unit tests do not contact GitHub. A real App pilot is required to validate
workflow permissions, draft creation, check-status selection and merge behavior.

## Additional public components (opt-in)

The central registry explicitly identifies seven additional public gitlinks and their
applicable Farm workflows. Core remains active without any new variable. Set the
Farm repository variable `DEPLOYMENT_COMPONENTS` to a JSON object such as
`{"wikiseo":"pilot"}` only after installing the App on that repository and
merging its trusted notification workflow. The same main-only protected environment
and App are used in each source. A source notifier dispatches on the request and
completion of its always-on regression workflow; no candidate checkout or secret
is used in untrusted CI. The Farm creates a distinct immutable branch per component
and validates only that registered gitlink. The original five Core checks remain required alongside the two reviewed HTTP jobs. New public components also run PHP 8.4 syntax/manifest checks against the
exact pinned code, plus the existing relevant Farm workflows (including the entire
PageForms workflow when applicable).

Enable one pilot at a time: label a same-repo, up-to-date source PR
`deployment-pilot`, observe green farm-preflight, merge with a regular merge commit,
observe green deployment-ready while Farm remains draft. Only then add the App-bound
farm-preflight check, strict up-to-date requirement, PR-only merge rule (regular merge
commits only), and preserve all previous mandatory checks. Repositories lacking
prior source CI must require component-baseline. Change that slug to active only
after verification. The global Farm rule remains unchanged. Ordinary Farm PRs must
not introduce an unmerged pin of any enabled component. Never treat a reserved
candidate branch as an ordinary Farm PR. Cross-repository races can require retests.

Supported slugs: wikiseo, interlanguage, vector, replacetext, thanks,
contactpage, hitcounters. Private repositories MinervaNeue, CrawlerBurstProtection
and wikidebates-exercises are intentionally excluded: public Farm CI must never be
provided private source or credentials. Other upstream/external pins are not managed.

The former `veforall` component is integrated into PageFormsWikidebates and is no longer coordinated as a gitlink. Remove its key from `DEPLOYMENT_COMPONENTS`, preserving other entries. Valid legacy `pilot`/`active` values for this retired key are ignored with a warning during migration; invalid values still fail validation.

## API pressure and reconciliation

The coordinator logs request counts and immutable Git-object cache hits. It never
caches live refs, PRs, checks, statuses or rules. Strict up-to-date protection
allows skipping ordinary draft PRs and ordinary PRs whose listed base is stale;
updated PRs are reconsidered on the next baseline completion or scheduled pass.
Managed deployment candidates are always reconciled. Farm push runs already
trigger reconciliation directly, so their completed test workflows do not trigger
another API-intensive pass. Only the baseline completion triggers immediate workflow-based reconciliation
for both ordinary and managed PRs; other required test completions are observed
on a later reconciliation, including the periodic fallback.
A REST 403/429 aborts the whole run, with safe rate-limit headers in the log;
no per-PR retry storm or new success gate follows the error. A classified rate
limit holds the serialized slot for a bounded cooldown (up to 10 minutes), then
exits without retrying; longer reset windows may require a later manual run.


## Ordered coordinated deliveries (first-stage scheduling)

The active coordinator now plans one shared slot across all enabled active
components rather than recreating every candidate on each pass. The queue is
reconstructed from durable source and bot-owned Farm PR identities and their
creation timestamps. An existing exact-base candidate has a provisional
45-minute reservation. New work cannot preempt it during that period if it
remains eligible. After expiry, an already merged source competes with new work
by its existing waiting age; an open source yields to waiting work rather than
holding the slot indefinitely while awaiting its merge. Every expired candidate
must still pass the exact Farm checks before being reconsidered. Deferred open candidates retain their
waiting age across Farm main changes; only the admitted source is rebuilt.
Older deferred candidates are not closed merely because a different source
wins the slot. Competing known source gates and current-base Farm gates are
held pending before admission; a failed withdrawal aborts admission. A changed
source or Farm base is rejected before rebuilding. All existing exact source
merge, strict branch protection, check provenance, required Farm workflows,
freshness and final protected merge checks still apply.

Scope: this is a first-stage queue for active coordinated components, not a
general atomic lock across GitHub repositories. Ordinary Farm PR policy and
pilot behavior remain unchanged; ordinary/manual releases and previously
issued grants outside the observed inventory can still advance a base. The
45-minute bound is provisional. A prolonged failing/slow source yields, but
strict universal starvation freedom (including long-running tests and ordinary
releases) requires the next reviewed scheduler iteration. No compatible
multi-pin batch or cross-tree reuse of CI evidence is authorized by this change.
The current full candidate remains the integration input.

The coordinator reconstructs the exact Git tree for replacing a single gitlink
from non-recursive immutable tree objects, checking completeness, modes, names,
and object hashes. Candidate parent and entire tree must match; additional
gitlinks or files are rejected. Direct-parent ancestry can be checked without
REST compare. Existing immutable object caching is retained. Workflow-run
metadata is deduplicated within one check evaluation only, never cached across
live observations. All original check requirements and branch rules remain.
Object identity is not proof of CI success.

Transient GET failures (disconnect, incomplete response, selected HTTP
timeouts/5xx) receive at most two retries with bounded delays. Rate-limit and
permission handling is unchanged; long Retry-After is not ignored. A mutation
with an ambiguous response, including a syntactically valid but empty/non-object
JSON response, stops the whole pass, without replay or compensating status writes. The next invocation re-observes deterministic branches, PRs and
gates. The existing per-run metrics now include actual retries, writes, compare
requests and candidate creation/reuse; queue logs report admitted/deferred
counts. Existing event triggers and serialized workflow concurrency are kept
until observation can establish a safe coalescing policy.

Baseline observation (14 December 2026): for Core #456 and #457, Farm
#822/#823, #832/#833, #842/#843 were closed without merge, #851/#852 were
open at observation. The connector returned 48 associated workflow runs:
46 successes and two running. This is a count of the observed runs, not billed
minutes or measured post-change savings. Collect same-window coordinator
summaries, candidate generations, workflow conclusions/job durations and
source-to-Farm merge delay after a protected rollout. Do not copy previous CI
success across changed integration trees. A future validation manifest must
bind exact tree/dependency closure, workflow/toolchain/config identities,
result provenance and freshness before any selective reuse; default is full
validation when inputs or proof are unknown. Reuse the independently protected
local execution/provisioning infrastructure of MCP #19/#24 rather than building
a second privileged service.


Follow-up queue review (14 December 2026): the first ordering put every expired
candidate after every new entry, including already merged source releases ready
to finish autonomously. A steady flow of newer requests could therefore starve
that ready release. The corrected ordering preserves its waiting age without
extending the expired reservation or dropping the exact Farm check. Open-source
expiry still yields, so universal fairness across open approvals, ordinary
releases and manual changes is not established by this patch. Durable rotation
and a safe common admission policy remain follow-up work. A non-object or empty
mutation JSON result is now an ambiguous write rather than a usable success.
Three new helper test methods reproduced both issues before correction; all 20
helper methods passed afterward in the local disposable environment, including
the original Git fixtures. Full coordinator CI and protected rollout remain
required.


### Fair rotation after an expired reservation

Every expired exact candidate, including an open source PR, competes by its
last admitted turn. Its first turn is the Farm PR creation timestamp; subsequent
turns are recorded on that exact Farm head by the existing bot under the
non-required `coordinated-delivery-slot` context, always in state pending,
with a fixed description and the exact Farm PR URL. This is scheduling
metadata, never a successful check, CI proof or deployment authorization.
The coordinator refuses rulesets making this context required.

An expired candidate must first pass the existing exact Farm CI eligibility
check, and competing observed grants must be held before renewal. The live
source, candidate identity, Farm base, last marker and expiry are checked
again before writing. A marker write with an uncertain or invalid receipt
halts reconciliation; the next pass reads GitHub's durable history rather
than replaying it. Only then does the existing release reconciliation run,
including all original check and protected merge conditions. A renewed turn
has the same provisional 45-minute duration, and then moves to its waiting
position. Creation and renewal timestamps survive process restarts and base
drift; a changed source head never inherits a reservation. Fresh candidates
need no extra status history read; planning reads at most two older candidate
histories per source, with one additional live reread on renewal. Measure
this extra API cost against avoided candidate creation and CI campaigns.

The scheduling tests exercise rotation, provenance, age after drift, bounded
history lookups, and an ambiguous marker write. Targeted integration tests
exercise the new coordinator methods with simulated API operations; full
coordinator CI remains required. This improves fairness for active managed
components only. Ordinary Farm and pilot admissions, manual merges, compatible
batching, reusable validation evidence and measured production gains remain
open. No claim of universal starvation freedom or cross-tree CI reuse.


### One shared slot for ordinary Farm PRs and coordinated components

In active mode the same admission planner now includes ordinary Farm PRs
and the configured pilot peers, rather than running a separate ordinary and
pilot reconciliation after the coordinated slot. Standalone pilot mode
retains its previous behavior. No new automatic merge permission is added:
ordinary PRs remain manually merged through the normal protected path;
only the existing explicitly identified automatic MediaWiki patch-release
path may merge automatically, with its original full check inventory.

An ordinary PR must be open, non-draft, have the current base and pass the
existing exact merge-tree and registered gitlink checks to obtain its first
bounded turn. Its first turn may protect an ongoing CI campaign, but a
successful deployment-ready status requires fresh exact Farm baseline CI.
After expiry it cannot reserve another turn without that CI proof. The
existing 45-minute duration remains provisional. The scheduler records a
turn using the same bot-owned non-required pending scheduling marker on the
exact PR head, with the original PR creation time used before its first
turn. An updated ordinary head is a new validation input and must obtain its
own marker; a PR-level history across changed ordinary heads is not yet
implemented. No old CI result is transferred to a different tree.

The planner compares all observed Farm head and merge commit identities
before admission: commit statuses are not PR-scoped, so two open PRs sharing
a status commit cause a conservative stop for inspection rather than
releasing both. Competing observed current-base gates, including a draft
that could become ready, are held before admitting the selected slot.
Stale base snapshots are skipped under the strict branch protection, not
rebased automatically. Identity drift or an ambiguous write stops admission.
The ordinary baseline provenance also binds the workflow run to the actual
Farm repository and the exact head repository; a fork cannot supply a
different workflow or satisfy a managed component check. All original
protected merge and gitlink rules remain. This is serialized admission, not
an atomic distributed lock against an external concurrent PR creation or
merge; existing grants, manual races, and ambiguous live inventories still
require observation. The additional status reads and holds must be measured
rather than presumed cheaper.

Local development evidence: the exact previous scheduling source/tests
were restored by Git blob identity; the updated helper and both scheduling
suites passed 32 methods as non-root (24 previous, eight new). Nine targeted
methods of the changed Coordinator passed in an isolated harness with the
exact changed ordinary methods, Farm CI verifier and run dispatch body;
API, rules and unrelated dependencies are fixtures, not a full historical
checkout or an end-to-end admission. Tests include ordinary/managed
competition, expiry, draft/stale rejection, shared commit ambiguity,
uncertain marker/hold, fork provenance and pilot routing. The three
previous public checks for 8ddab024 passed, including 69 coordinator
methods in run 49336620110. That validation does not certify this new code
or the new Farm base. The PR must pass the complete public checks and
the real deployment-ready gate before merge.

Observation: after the previously validated candidate was marked ready,
Farm main advanced from 744d112c to c3d17163. At the latter observation
there were 63 open Farm PRs: 55 ordinary with old base (47 ready, eight
draft), one ordinary current, five managed current and two managed old;
no shared status commit was observed. The old coordinator run
49337833580 reported 173 API requests, 56 immutable cache hits, and
zero ordinary PRs considered (58 draft/stale). This is evidence of the
current problem, not an after-rollout performance measurement. The new
ordinary admission work and base synchronization are combined in one
candidate rather than launching a separate validation campaign.

Farm main then advanced again to 15970ca0. The two coordinator workflows
had independently received actions/checkout@v7.0.1 in the meantime.
Only that upstream workflow change is merged with the expanded test
inventory; the new checkout version is preserved. No production success
or previous CI result is inferred for the combined tree.


### Bounded wake-up coalescing

The coordinator subscribes only to Farm baseline completion, excluding main
branch workflow runs, rather than to every specialized workflow completion.
The existing PR-only event guard, source dispatches, main push, manual dispatch,
and ten-minute scheduled reconciliation remain. Specialized workflows and the
full exact check inventory are unchanged: a wake-up is not a validation result.
All pending work is rediscovered from trusted live API state on each pass.
The existing serialized job continues without cancellation of a running job.
A specialized check finishing after baseline may now wait for the next scheduled
or other legitimate wake-up. GitHub schedules can be delayed; this is not a
hard ten-minute delivery guarantee. Measure wake-up counts, API requests,
queue latency and missed-event recovery before further reducing triggers.
No previous successful check is transferred to a new tree.

### Combined candidate groundwork (development only)

The multi-pin tree proof accepts one to three explicit existing gitlink
replacements, rejecting duplicate paths, overlaps, invalid pins and
incomplete or substituted trees. Shared ancestors are read and rebuilt
together. The existing single-pin interface delegates to this proof.
This is not a batch admission or validation grant; no batch is activated.

The proposed initial batch policy is conservative: at most three distinct
active registered components, one exact source head per component,
no pilots or ordinary Farm PRs, and no new private-source access.
Do not require an already admitted candidate to be rebuilt merely to
fill a batch. Batch identity must bind exact Farm base, the ordered
canonical component/source PR/head/pin set and the entire combined tree.
Eligibility must check source ancestry and live policy separately for each
member. Require the union of all members' original checks with exact
combined candidate provenance; no skipped or individually successful
checks can substitute for combined integration. Validate the applicable
workflow paths before admission.

Source merges across repositories are not atomic. A partial batch merge
must not publish Farm: independently re-observe each source, require its
exact tested tree to be merged and reachable, and retain the original
final protected Farm merge checks. If one member becomes ineligible,
expires or changes, withdraw observed affected grants and recover through
the ordinary queue with a new exact candidate when necessary. Persist
identities and bounded turns; do not extend a turn merely to refill a
batch. The exact combined workflow tests and durable admission/recovery
implementation are still required before activation.

Local evidence: four new tree-proof test methods and three existing
tree-proof methods passed using real disposable Git repositories and a
locally reconstructed helper/fixture (not a complete Farm checkout).
The new source and test snippets were verified by Git blob identity
before integration. Full original coordinator CI remains required.


### Combined candidate selection and durable identity (not activated)

The pure deploymentBatching module extends the already-selected queue
winner only with contiguous eligible entries, stopping at an ordinary PR,
pilot, existing exact candidate, duplicate component/repository/gitlink
or a failed eligibility check. It never replaces an existing reservation
or expands a candidate whose validation has started. The caller must
verify eligibility from live trusted sources and retain the original
single-owner path if fewer than two members can be grouped. This initial
conservative policy can reduce the opportunity to batch; measure it.

A versioned canonical JSON manifest binds the exact Farm base, the
combined tree, each member's registered repository, source PR number,
head and gitlink, and the union of original required checks and their
workflow filenames. A duplicate check name with a different workflow
is rejected. An unchanged already-pinned component is excluded. A SHA-256
digest binds the manifest to a deterministic reserved branch name.
The restore helper accepts only the bounded canonical manifest matching
that branch and recomputes the identity and tree using the trusted
registry, active set and verified immutable Git tree objects.
A digest or a manifest is never proof of a successful workflow.
The caller must independently verify bot ownership, candidate parents,
live source heads, policy and CI; durable PR metadata storage and live
reconciliation after partial source merges remain unimplemented.
No new branch with the batch prefix is created by the coordinator here.

Local development evidence: 12 new tests passed using the exact new
module/test blobs, real temporary Git repositories and a reconstructed
subset of deploymentScheduling (tree helpers and QueueEntry), not a full
Farm checkout. Tests cover contiguous selection, barriers, non-preemption,
determinism, required check union/provenance conflicts, exact combined
tree, and rejection of altered or stale manifests. Full original
coordinator CI remains required. The coordinator's current reconciliation
path is unchanged.


### Combined draft creation and recovery (development only)

The draft-only BatchCandidateStore uses the existing coordinator API.
It stores the canonical manifest in the immutable candidate commit
message, verifies the exact single parent and complete combined tree,
and binds the branch, PR, bot and repository identities. A PR body
is not trusted metadata. The caller must independently own the slot
and provide a fresh source/policy verifier; the adapter cannot issue
that authorization. It rereads Farm main around the verifier and
before creating a ref or PR. This is not a distributed atomic lock.

A deterministic existing draft is reused without writes. An orphan ref
after interruption is checked before creating the missing draft, and
an ambiguous PR response is recovered by the next pass from fresh
read observations, not replayed within the same request. Duplicate,
foreign, closed or non-draft candidates, wrong parents/tree/manifest,
and stale base/policy are refused. No successful status or merge is
written. The adapter is not yet invoked by the coordinator. Before
activation, wire real policy/slot/source verification, inventory and
expiry handling, combined workflow provenance and all-members merge
recovery. Exercise real GitHub API behavior in a reviewed integration
test, including exact commit-message round trip and lost responses.

Local evidence: 20/20 methods passed (12 existing planning and eight
new candidate-store tests). Temporary Git repositories are real; the
API, authorization callback and reconstructed scheduling subset are
fixtures, not end-to-end live GitHub execution. Source and test blobs
match the locally executed files. Full CI is still required.


### Combined CI and partial merge review (development only)

BatchReviewer observes a combined candidate and all its source PRs
using existing coordinator verifiers. It requires the caller's fresh
Farm rules and slot/expiry check, strict active source rules, exact
source identities, preserved pin ancestry and the exact Farm synthetic
merge tree. It asks the existing Farm CI verifier for the union of
required checks on the combined PR, with the additional repository
provenance check. It rereads Farm and each source after CI verification
and checks the slot again; an observed change causes a failed review.

The result distinguishes awaiting_sources, partially_merged, and
all_sources_merged. Even the last phase is only a read observation,
not a grant, a distributed lock, or permission to publish. A missing
check, superseded source, closed unmerged PR, policy change or
unavailable read produces no observation. No status, gate, closure or
merge is written by this module. A future mutating caller must implement
fresh slot admission, competing grant withdrawal, bounded expiry and
durable recovery, and reverify before every mutation. On partial
failure it must withdraw affected grants before releasing the slot;
an ambiguous write must stop rather than be replayed.

Local evidence: 11/11 new review unit tests passed using the exact
source and test blobs and simulated coordinator/store/slot callbacks.
Full Farm checkout was unavailable locally (GitHub DNS resolution
failed). This is not a test of live CI provenance or distributed
reconciliation. Full original coordinator CI and integration remain
required. The production reconciliation path is unchanged.


### Read-only live batch preview

An explicit manual workflow_dispatch option batch_preview invokes the
same protected main coordinator and queue selection, but exits before
the first mutation (including holds, closures and reservation writes).
The workflow requests read-only contents, pull-request and status
permissions for preview, and the API independently refuses non-GET
requests or requests with a body. Normal scheduled, push and dispatch
reconciliations are unchanged. Preview requires active mode and refuses
an existing batch PR because durable batch recovery is not yet wired.
It prints the possible canonical manifest/digest only if contiguous
eligible new members exist, otherwise it reports no compatible batch.
This is a live planning observation, not CI proof or authority to
publish. Never dispatch preview merely to poll the queue; use a single
reviewed observation when two compatible entries are actually waiting.

The batch modules still cannot create or merge candidates in production.
The next integration must bind durable slot ownership, expiry and
competing grant withdrawal to candidate storage and the combined review,
including interrupted and partially merged batches. All required
original CI checks remain unchanged. The full public unit suite must
pass before protected merge; the manual preview itself still requires
a real post-merge check.


### Durable grant intent and recovery (development only)

Before granting any source success, the future batch reconciler must
record a bot-owned pending intent on the exact immutable Farm candidate
head. The manifest binds the source head; the marker additionally binds
the source synthetic merge commit. The journal reads all matching
historical markers and refuses conflicting identities. It cannot grant
a success. After an interrupted write, rediscover the actual history
rather than replaying the request.

Recovery enumerates both exact commits for each recorded source intent,
checks that the latest bot-owned success belongs to this batch PR,
and withdraws only those successes to pending. A grant belonging to a
different delivery halts recovery before the first withdrawal. An
uncertain withdrawal is recovered by fresh observation. The journal
requires an independently verified recovery owner, including after
expiry or a partial merge. It must not be used to release the slot on
its own: the caller must also prove complete historical candidate
identity, revoke the Farm gate and prevent competing admission.
Policy drift or ambiguous identity must stop admission, not silently
discard journal entries.

Nine unit tests passed locally on the exact new source/test files with
mock API and owner callbacks. No live status or candidate was written.
The next stage must integrate these helpers into durable slot
reconstruction and serial source admission, including stale bases,
closed candidates, shared source status targets and incomplete
withdrawals. Keep the read-only preview PR's validated tree intact.


### Historical batch recovery and bounded slot (development only)

HistoricalBatchStore reconstructs the original plan from a bot-owned
PR's immutable candidate commit and original base encoded in its
branch, not from the current main. It validates the exact PR identity,
registered repositories, canonical URL, branch and head. A closed
candidate may have a deleted branch; a replaced branch or missing
open branch is refused. Re-observation must preserve the identity and
creation time. The initial proposed batch turn is non-renewable and
expires 45 minutes after PR creation. This bounds the admission
window, not the duration of a blocked recovery.

An expired, stale or closed candidate is NOT evidence that its grants
are gone. The uniqueness helper keeps any unresolved batch in the
slot and rejects ambiguous inventories. Its caller must reconstruct a
complete unresolved inventory, including closed PRs with outstanding
journals, and independently revoke the exact source and Farm grants
before another admission. Missing historical policy or access must
halt recovery. This module has no write or merge authority; it is
not wired into live admission. Nine local tests passed with simulated
GitHub and store callbacks; the exact candidate tree proof was tested
separately in the previous stage. Full Farm CI is still required.


### Bounded durable slot and integrated retirement (development only)

The future batch mode uses a bot-owned pending status on the immutable
protected-main commit 5ae7fec3 (first read-only batch foundation) as
its durable slot anchor. A missing marker is not an idle slot.
Initialization requires independently reviewed empty historical
inventory. The preparing marker precedes candidate creation; the
attached marker binds PR number and immutable candidate head; the
publishing marker records the exact Farm synthetic merge before any
Farm success could be granted. A reservation lasts at most 45 minutes
from preparation, even if candidate creation was delayed. This
conservative bound supersedes the earlier PR-creation proposal.
The latest marker is read without enumerating all historical PRs.
All writes require independent verification and readback. This is
serialized coordination, not a distributed CAS lock.

The journal is deliberately bounded: before 950 transitions it
requires a reviewed rotation to a new anchor while verified idle.
No automatic rotation is implemented. A fresh anchor must never be
treated as idle without the old anchor and historical inventory proof.
The sequence leaves cleanup capacity beneath GitHub's per-context
status limit; it does not prevent failures if other actors exhaust
that capacity.

BatchRetirement recovers an interrupted preparation through the exact
deterministic branch and PR, even after closure. A still-current
preparation without a PR keeps its slot; an expired or stale
preparation may be released only after verifying no matching PR and
any orphan ref. No grant is allowed before attachment. A future live
scheduler must reject an untracked batch candidate (including a late
or manually created PR) and must not admit another release while a
slot is unresolved.

The retirement path retains the recorded historical Farm merge even
when GitHub's current merge ref changes, withdraws only matching
bot-owned Farm successes first, checks all source heads and withdraws
the historical source grant journal, closes if still open, re-observes
closure and all grant targets, and only then records idle. Unjournaled
or foreign-delivery success, policy drift, missing history or ambiguous
write stops admission. It never writes success or merges a PR.
The future caller must provide actual protection, policy, slot and
competing grant verification, wire retirement before any competing
admission, and ensure publication and source grants always record
their exact intents first. No live slot marker or grant was written.

Local evidence: 32/32 tests passed, including 14 new slot/retirement
methods and 18 existing grant/recovery methods, using the exact
modules and simulated GitHub API and ownership/policy callbacks.
The complete public CI and actual workflow integration remain required.
