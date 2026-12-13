# Grouped mobile maintenance experiment (#398)

TEST ONLY on the separate installed-baseline branch. Only functional
change is the private CLI script prewarm.php. Explicit opt-in
--device-pair, targeted live --skip-valid, Android then iPhone,
no retries, filters, resume or manual pacing. Do not integrate the
coordinator or deploy this option yet.

Both variants execute the original native targeted body; the existing
single-device CLI remains the default. Check fresh autocommit PRIMARY,
no pending writes, flush replica snapshots, clear Title and user-right
caches, hold the same graph window and public subject fingerprint before
and after each variant. Reject unsupported review, dynamic cached
UserIsEveryoneAllowed hook and BlockDisablesLogin. Keep native
admission, response interpreter and conditional pacing. No new web
path or authorizations. These checks are an experimental conservative
boundary, not a complete audit of process-local extension caches.
Need independent race/permission, hidden historical source, transaction
and actual private-skin validation before any production integration.

Exact installed Core/Vector, MariaDB and public Minerva fixture. Test
real cold two-device creation with pacing, warm local hits across six
alternating separate/grouped pairs on same original files, mixed local
Android hit/iPhone miss without pacing, preserved hashes/inodes/mtimes.
Measure actual subprocess wall and CLI bootstrap/CPU/peak, count real
CLI requests and delay. The cold grouped case is descriptive, not an
A/B cold comparison. No changes to visitor rendering or cache format.
The prior provenance experiment stays frozen.
