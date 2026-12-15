# Graph scope continuity: pure rotation planning

Refs #944, wikidebates/wikidebates-core#403, wikidebates/wikidebates-mcp#19.

`maintenance/graphScopeContinuity.py` extracts the byte and lineage
checks from the operator V2 procedure that already succeeded on two
successive production releases. This is a preparatory library only:
there is no command, privileged installation, configuration discovery,
network request, file mutation, review grant or runtime reader change.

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
