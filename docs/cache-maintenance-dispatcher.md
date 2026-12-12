# Versioned cache maintenance dispatcher

The Farm owns the stable cron entry point; Core owns the cache preparation
policy, including the FR/EN historical admission gate and journal semantics.
The MCP is not a shell or cron installer.

## Contract

`maintenance/runCacheMaintenance.py queue|history fr|en` is an explicit
operator entry point for the webmaster account. It is not automatically
installed as a cron job by this repository.

- `queue`: one existing Core `prepareDailyCaches --queue-only` execution,
  with the observed 50-page / 840-second / load-6 / 1500-ms mobile /
  1000-ms page envelope, both mobile variants, and a shared Farm deployment
  lock. No historical cursor advance. Only aggregate logs are emitted.
- `history`: delegate directly to the **installed Core**
  `maintenance/scanCacheWindow.sh`. Core owns both-wiki status validation,
  its own history-window lock, batching and termination. Shared deployment
  locking is required per maintenance subprocess, not around the whole
  window. No copy of the status predicate in Farm.
- No arbitrary command, wiki, path, or extra CLI options. No change to
  cache lifetimes, profile, graph guards, cron schedules or regime opt-ins.
  Existing explicit Core environment configuration remains with Core.

## Migration gate (issue wikidebates/wikidebates-core#420)

This branch is a candidate for versioning, not a proof of equivalence to
the untracked production dispatcher. Before migration, an authorized
server administrator must compare the existing four cron entries and
private dispatcher with these contracts (including outer flock, queue
command/options, historical duration, environment, logging and account
ownership). The passive inventory only established part of that contract.
Do not publish private paths, source, environment contents or credentials.
If any difference affects behavior, reconcile it and re-test the candidate.

1. Obtain green ordinary Farm CI and the normal coordinated deployment
   gate; deliver this versioned entry point against the current compatible
   Core before switching any cron. No automatic cron installation in the
   updater or CI.
2. In an authorized isolated fixture, verify the existing cron's intended
   queue and historical invocations in FR/EN, using the exact installed
   scripts, including lock contention and invalid status handling.
   Core's collected-trial gate is validated separately by #417; do not
   start production trials on the old Core.
3. In an authorized maintenance window, preserve a private backup of the
   current crontab and wrapper, quiesce in-flight old cache invocations,
   and verify all relevant lock identities. Replace only the four command
   references with the stable tracked entry point using the same account,
   schedule, log destination, environment and approved outer locking.
   Do not add a second set of crons. Verify the resulting crontab, and retain
   the old wrapper for rollback. The exact migration is intentionally
   not automated here because the existing dispatcher has not been
   inspected sufficiently and access to change it is not authorized by
   the current connector.
4. Observe successful ordinary FR and EN queue/history cron invocations and
   the cursor/queue/graph/lock checks. Confirm the old status selector is
   no longer involved. If the migration fails, restore the previous
   command references while the invocations are quiescent.
5. Record the evidence in #420. Only after migration and acceptance proceed
   with the held #417/#694 coordinated release. Reconcile any stale Farm
   candidate against the new main; never force a previously tested gitlink.
   Then reconcile and revalidate #418. Keep automatic massive preparation
   off until its separate coverage and performance gates pass.

Run the offline contract tests with
`python3 -B tests/ci/testRunCacheMaintenance.py`. They exercise only mocked
children and temporary source trees; they neither access production nor
prove the real server cron/lock equivalence.

The reviewed public FR/EN HTTP workflow also runs `testCacheDispatcherIntegration.py`
against the exact Farm Core gitlink. The dispatcher launches the real shell
window and shared-lock implementation in a private temporary tree; only the
MediaWiki CLI reports are simulated. It checks both queue modes independently
of history, both-wiki terminal and nonterminal states, malformed reports,
exclusive deployment contention and same-wiki window contention. It cannot
attest the untracked production wrapper or real cron invocation equivalence.

## Required release evidence

The installed data-only production deployment mailbox independently requires
successful `farm-baseline`, `pinned-dependencies-audit` and
`farm-cross-extension-checks` workflow runs on the exact PR head and the
merged main commit, plus the trusted coordinator's `deployment-ready` gate
and successful main-push coordinator run. All three are needed even when
no gitlink changes. The dispatcher, lock helper, associated tests and this
migration document therefore trigger the two path-filtered required workflows
on PR and main push. The cross-extension workflow additionally runs the
same isolated dispatcher integration test with the exact installed Core pin.
No mailbox permission, gate, required workflow identity, production command
or cron setting is changed. The actual component CI and migration review
remain independent obligations; absence of a required run is not success.

## Preserving approved contracts for runtime-neutral dispatcher releases

Farm #710 adds a narrowly scoped candidate policy. Only the exact dispatcher
CI/test paths, its documentation and the already reviewed dispatcher addition
(ordinary 100644 file and pinned Git blob) can use the additional scope. A
future modification of the executable dispatcher, a deletion, an unknown
path/mode, or any component or PHP change is outside that scope. Existing
deployment and CI permissions remain unchanged.

The updater stages this scope using the ordinary exact tree and Composer
checks. Both repeated FR/EN observations of the live and staged runtime must
match each other and the exact approved runtime digest, not only the v2
maintenance compatibility digest. Missing or different evidence uses the
ordinary reviewed release path; it does not authorize stale cache proofs.
The staged evidence is bound to the exact release endpoints, active review
descriptors and private configuration hashes in the private update journal.
The static application requires the recorded frozen runner and evidence;
it independently checks the exact runtime and configuration before and
after checkout under the existing exclusive lock, including on resume.
Unexpected drift after checkout still revokes the reviewed checkpoints.
An invalid or changed record is not silently discarded or reapproved.
No cache validator, contract calculation, profile, expiry or cron option
is changed.
