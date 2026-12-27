# Coordinated Core deployment

The coordinator merges exact gitlinks into protected Farm main. It does not
install them on the production server. The updater, its lock and its private
FR/EN review and receipt remain the separate production authority. No moving
submodule references or CI bypasses.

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
   automatically when ready. Confirm the exact Farm target before using the
   reviewed updater (maintenance/updateWikidebates.py), not a direct git pull.
   A pending release must be resumed at its recorded target with its frozen
   runner; do not remove its journal or start a new rehearsal.

## Recovery

Disable automatic deployment by first removing the two newly added required
contexts (keep all original checks), then setting DEPLOYMENT_MODE to disabled
in both repositories. Close any outstanding coordinator-created draft PRs.
Manual source/Farm PRs still use normal branch protections; production remains
subject to the reviewed updater and its release journal.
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

The former `veforall` component is integrated into PageFormsWikidebates and is no longer coordinated as a gitlink. Remove its key from `DEPLOYMENT_COMPONENTS`, preserving other entries. The retired key is rejected like any other unregistered component; the live allowlist was verified without it before removing migration compatibility.

## API pressure and reconciliation

The coordinator logs request counts and immutable Git-object cache hits. It never
caches live refs, PRs, checks, statuses or rules. Strict up-to-date protection
allows skipping ordinary draft PRs and ordinary PRs whose listed base is stale;
updated PRs are reconsidered on the next baseline completion or scheduled pass.
Managed deployment candidates are always reconciled. Farm push runs already
trigger reconciliation directly, so their completed test workflows do not trigger
another API-intensive pass. Baseline completion triggers immediate workflow-based reconciliation for both
ordinary and managed PRs. The bilingual reviewed HTTP workflow additionally
wakes the coordinator for same-repository reserved coordination branches only;
other completions are observed on a later pass, including the periodic fallback.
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
retains its previous behavior. The obsolete independent ordinary admission path is removed; every ordinary admission requires the shared queue base and exact baseline evidence. No new GitHub permission is added: ordinary PRs use the normal protected
path, with automatic merge restricted to the existing MediaWiki patch
release and the verified Dependabot npm development-tooling scope below.

An ordinary PR must be open, non-draft, have the current base and pass the
existing exact merge-tree, registered gitlink and fresh exact baseline checks
before it takes a turn. Planning, reservation and admission still verify
independently. The ordinary merge window is ten minutes; coordinated
component integration retains its provisional 45-minute window.
After expiry an ordinary PR yields to other eligible work, including PRs
created after its last reservation. If nobody else is eligible, its gate can
remain available without renewing the marker. With multiple expired ready
ordinary PRs, renew the oldest turn only after withdrawing competing grants
so that they rotate. Previously admitted PRs can wait behind new eligible
deliveries under sustained arrivals; no unconditional latency guarantee.
A new ordinary head is a new validation input; no old CI result is transferred.
The marker is still a non-required pending status, not a merge authorization.
A pending ordinary gate identifies the occupying PR and links to it; observed
active expiration is UTC. A new turn's timestamp is authoritative only after
the marker write is verified; the coordinator logs the observed expiration.

Incident 2026-12-26 (UTC): Farm #1072 was authorized at 12:36:22, with
reservation markers 12:36:19, 13:42:41 and 14:39:12. No native auto-merge
request was observed on #1072. Run 51962408459 recorded owner farm:1072
alone (51 API requests, one write). Run 51963156445 held #1073 despite
successful baseline (46 requests, two writes); manual run 51965969730
still held #1073 (48 requests, zero writes). #1072 merged at 15:15:16;
#1073 passed fresh baseline at 15:15:57, was authorized at 15:16:33 and
merged at 15:16:36. The existing native opt-in auto-merge policy remains for exceptional changes:
do not silently authorize every Dependabot PR merely because its author is
a bot, especially since specialized workflows are not all mandatory.
Tests reproduce the previously idle renewal and later arrival, competing
expired ready turns, pending first-turn CI, and ambiguous withdrawal.
The ten-minute interval limits preferential scheduling, not GitHub Actions
dispatch latency or an atomic expiration of a GitHub status. At the next
successful reconciliation competing gates are withdrawn before a new grant.

### Automatic Dependabot development tooling (26 December)

In the same trusted active coordinator and same serialized ordinary slot,
automatically merge authenticated Dependabot npm updates in the Farm root,
Flow or PageForms. Require the exact signed bot commit (bot account ID
49699333; GitHub web-flow signer), a direct single parent equal to current
main, the verified exact merge tree, and small authenticated private
development manifests. Only existing dev dependency non-breaking version
increases and regular package-lock.json changes are allowed; no code, scripts,
production dependency, workflow, gitlink, symlink, rename, or other path
changes. A Git tree walk proves all siblings and modes unchanged. Baseline
still performs npm ci with scripts disabled; in Flow and PageForms every
currently triggered integration, PHP and JS/browser check is additionally
required with the existing exact workflow provenance. These check inventories
were observed on historical #1040/#1041/#1072; the exact manifests for all
three pass the scope policy. No automated approval for Composer, other
ecosystems, major direct changes, unfamiliar scopes, unsigned/multi-commit
or edited candidates. Such bot PRs do not reserve a slot until a human
explicitly enables native auto-merge after review. Explicit native requests
are not raced by a second merge request. All ordinary CI and gitlink
protections remain; a qualified update uses the existing normal protected
merge API with exact head and verifies the resulting merge tree and parents.
The existing workflow wakes on the four specialized npm CI completions
only for same-repository Dependabot npm branches, with the periodic fallback.
No new services, credentials, recurring comments, or automatic production
server update. CI is not a guarantee against malicious upstream dependencies;
the automatic scope deliberately concerns private development tooling only.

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

The coordinator subscribes to Farm baseline completion and to the bilingual
reviewed HTTP workflow completion only for same-repository branches with the
reserved `deploy-coordinated/` prefix, excluding main branch workflow runs.
This adds at most one wake-up per HTTP workflow attempt on a managed candidate,
not per language job or unrelated Farm PR. The event is only a wake-up; the
coordinator still verifies candidate ownership and all seven exact checks via
trusted API state. Core #499 / Farm #964 demonstrated a 151-second interval
between the final HTTP workflow completion (23:06:02 UTC) and the successful
farm-preflight status (23:08:33 UTC) on 16 December 2026. A latency reduction
must be measured after rollout, not inferred from this event subscription.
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

### Retired experimental batch preview

The experimental combined-candidate planner, draft storage, review and manual
preview were never enabled for delivery. They have been removed as part of
[#992](https://github.com/wikidebates/wikidebates-mediawiki-farm/issues/992).
The coordinator still admits one owner per pass. The immutable single-pin Git tree proof, exact CI provenance, reservations and
protected merge policy remain unchanged. The reserved branch prefix is still
excluded from ordinary admission.

The historical design and test evidence remain in Git history. Do not dispatch
the former batch preview option; manual dispatch is normal reconciliation.

The remaining multi-pin helper and the unused scheduler entry without a Farm
inventory have also been retired. Every managed component candidate proves
exactly one changed gitlink by rebuilding the verified Git tree along that path; the shared
scheduler always checks the complete Farm commit inventory for aliases.
No gate is repeated when the head and merge reference are identical.
The same commit-status alias check is applied to each source repository's
already-fetched PR inventory, including drafts and forks, before planning
any release. No additional read or mutation is needed. This prevents a new
success grant when two observed PRs refer to the same status object; it does
not replace branch protection or establish an atomic snapshot across GitHub APIs.
Managed and ordinary admission also use the same final PR identity
comparison (number, source repository/ref/commit, base ref/commit and merge
reference) rather than separate partial predicates.
