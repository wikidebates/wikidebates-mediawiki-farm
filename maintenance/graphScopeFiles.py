"""Finite file operations for an independently authorized graph scope step.

Only the existing trusted delivery adapter may call this module, as the
non-root campaign owner, under the exclusive Farm and campaign locks.
No CLI, discovery, authority, journal implementation, or automatic rollback.
The adapter supplies fresh authenticated observations and a durable exclusive
replacement claim. A lost or ambiguous claim must never be replayed.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import os
import stat
import subprocess

from graphScopeContinuity import MAX_CONFIG, Refused, Rotation, digest, plan_rotation, require
from graphScopeEvidence import (MAX_JSON, GitHistory, canonical, identity, unchanged, git,
	load_history, load_target_receipt)
from graphScopeHandoff import (CONFIGS, CompletedHandoff, bound_recovery,
	load_prepared_handoff, prepared_rotation_payload_digest)
from graphScopeObservation import preserved_opt_in
from graphScopeRecovery import Observation, RecoveryDecision

MODES = (0o600, 0o640, 0o644)
PHP_CHECK = r"""
if (PHP_MAJOR_VERSION !== 8 || PHP_MINOR_VERSION !== 4) exit(4);
$tokens = token_get_all(stream_get_contents(STDIN), TOKEN_PARSE);
$opens = 0;
foreach ($tokens as $token) {
	if (!is_array($token)) continue;
	if ($token[0] === T_OPEN_TAG) $opens++;
	if (in_array($token[0], [T_CLOSE_TAG, T_INLINE_HTML, T_FUNCTION,
		T_FN, T_RETURN, T_EXIT, T_HALT_COMPILER], true)) exit(2);
}
exit($opens === 1 ? 0 : 3);
"""


@dataclass(frozen=True)
class Binding:
	handoff: CompletedHandoff
	plan: Rotation
	phase: str
	observation: Observation = field(repr=False)
	approved_payload_sha256: str = field(repr=False)
	journal_payload_sha256: str = field(repr=False)
	# If FR was rotated already, EN can accept precisely its independently
	# verified completed candidate, not an arbitrary changed config hash.
	completed_fr: "Binding | None" = field(default=None, repr=False)


@dataclass(frozen=True)
class Snapshot:
	info: os.stat_result = field(repr=False)
	data: bytes = field(repr=False)


@contextmanager
def owned_directory(name, parent=None, *, private):
	fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
		dir_fd=parent)
	try:
		before = os.fstat(fd)
		require(stat.S_ISDIR(before.st_mode) and before.st_uid == os.geteuid() and
			(stat.S_IMODE(before.st_mode) == 0o700 if private else
				not stat.S_IMODE(before.st_mode) & 0o022), "SCOPE_DIRECTORY")
		# A directory we mutate may change size, links and timestamps. Its
		# identity, ownership and permissions must not change.
		def verify():
			require(identity(os.fstat(fd))[:5] == identity(before)[:5] ==
				identity(os.stat(name, dir_fd=parent, follow_symlinks=False))[:5],
				"SCOPE_DIRECTORY_CHANGED")
		verify()
		yield fd
		verify()
	finally:
		os.close(fd)


def snapshot(fd, name):
	require(name in CONFIGS, "SCOPE_CONFIG_NAME")
	handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
		dir_fd=fd)
	with os.fdopen(handle, "rb") as stream:
		info = os.fstat(stream.fileno())
		require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
			stat.S_IMODE(info.st_mode) in MODES and info.st_nlink == 1 and
			0 < info.st_size <= MAX_CONFIG and not os.listxattr(stream.fileno()),
			"SCOPE_CONFIG_METADATA")
		unchanged(stream.fileno(), name, fd, info)
		data = stream.read(MAX_CONFIG + 1)
		require(len(data) == info.st_size and not os.listxattr(stream.fileno()),
			"SCOPE_CONFIG_CHANGED")
		unchanged(stream.fileno(), name, fd, info)
		return Snapshot(info, data)


def configuration_set(fd):
	return {name: snapshot(fd, name) for name in CONFIGS}


def same_snapshot(a, b):
	return identity(a.info) == identity(b.info) and a.data == b.data


def verify_same_set(fd, expected):
	actual = configuration_set(fd)
	require(all(same_snapshot(actual[name], expected[name]) for name in CONFIGS),
		"SCOPE_CONFIG_CHANGED")


def decide(binding, receipt, *, phase=None):
	return bound_recovery(binding.handoff, binding.plan,
		binding.phase if phase is None else phase, receipt, binding.observation,
		approved_payload_sha256=binding.approved_payload_sha256,
		journal_payload_sha256=binding.journal_payload_sha256)


def config_name(plan):
	require(plan.language in ("fr", "en"), "INVALID_SCOPE")
	return "LocalSettings_" + plan.language + ".php"


def receipt_name(plan):
	return "scope-rebind-v1-" + plan.successor[0] + "-" + plan.language


def inspect(binding, farm, state, root, *, phase=None):
	"""Check actual full configuration bytes, not just the edited file.

	The adapter must independently verify a disabled/unchanged FR and
	schedule EN only after FR is resolved. No peer change is accepted
	without the exact completed FR binding and current receipt/readback.
	"""
	require(isinstance(binding, Binding), "SCOPE_BINDING")
	plan = binding.plan
	target = config_name(plan)
	receipt = load_target_receipt(state, plan.language, plan.successor)
	decision = decide(binding, receipt, phase=phase)
	actual = configuration_set(root)
	require(actual[target].data == binding.observation.live_configuration,
		"SCOPE_OBSERVATION_CHANGED")
	expected = dict(binding.handoff.configuration)
	require(set(expected) == set(CONFIGS), "HANDOFF_CONFIGURATION")
	if binding.completed_fr is not None:
		peer = binding.completed_fr
		require(plan.language == "en" and isinstance(peer, Binding) and
			peer.plan.language == "fr" and peer.handoff == binding.handoff and
			peer.phase == "committed" and peer.completed_fr is None,
			"SCOPE_PEER_BINDING")
		peer_receipt = load_target_receipt(state, "fr", plan.successor)
		require(decide(peer, peer_receipt) == RecoveryDecision("complete") and
			actual[config_name(peer.plan)].data == peer.observation.live_configuration,
			"SCOPE_PEER_NOT_COMPLETE")
		expected[config_name(peer.plan)] = peer.plan.after_sha256
	require(all(digest(actual[name].data) == expected[name]
		for name in CONFIGS if name != target), "SCOPE_OTHER_CONFIG_CHANGED")
	require(git(farm, "ls-files", "-z", "--", target).stdout == b"",
		"SCOPE_CONFIG_TRACKED")
	if receipt is not None:
		info = actual[target].info
		p = receipt.prepared
		require(stat.S_IMODE(info.st_mode) == p["mode"] and info.st_gid == p["gid"],
			"SCOPE_CONFIG_METADATA_CHANGED")
		# Before replacement the original mtime must still match the
		# prepared receipt. After replacement the new inode has a new mtime.
		if actual[target].data == receipt.original:
			require(info.st_mtime_ns == p["mtime_ns"], "SCOPE_CONFIG_METADATA_CHANGED")
	return decision, receipt, actual


def prepare_rotation(*, farm, state, updates, active, predecessor, successor,
		expected_approval, lang, activation_pair, witness, next_derivation, now):
	"""Read-only preparation for the existing trusted delivery adapter.

	Caller owns the exclusive Farm, updater and campaign locks, verifies
	the actual staged runtime, captures the authentic fresh CLI/FPM
	predecessor and supplies the trusted activation anchor and clock.
	This returns a finite plan and payload, not a claim or permission.
	Disabled/unchanged scopes are classified separately by preserved_opt_in.
	"""
	require(os.geteuid() != 0, "SCOPE_NONROOT_REQUIRED")
	try:
		farm, state = canonical(farm), canonical(state)
		require(not state.is_relative_to(farm) and not farm.is_relative_to(state),
			"SCOPE_PRIVATE_STAGE")
		prepared = load_prepared_handoff(state=state, updates=updates, active=active, farm=farm,
			predecessor=predecessor, successor=successor, expected_approval=expected_approval)
		classification, contract = preserved_opt_in(witness, next_derivation, lang=lang,
			previous_review=dict(prepared.previous_reviews).get(lang),
			next_review=dict(prepared.reviewed_reviews).get(lang), now=now)
		require(classification == "rotate", "SCOPE_NOT_ROTATABLE")
		history = GitHistory(farm)
		history.verify_pair(activation_pair)
		activation, receipts = load_history(state, lang)
		with owned_directory(farm, private=False) as root:
			actual = configuration_set(root)
			expected = dict(prepared.configuration)
			require(all(digest(actual[name].data) == expected[name] for name in CONFIGS),
				"SCOPE_CONFIG_CHANGED")
			target = "LocalSettings_" + lang + ".php"
			require(git(farm, "ls-files", "-z", "--", target).stdout == b"", "SCOPE_CONFIG_TRACKED")
			plan = plan_rotation(lang=lang, activation=activation, activation_pair=activation_pair,
				receipts=receipts, predecessor=predecessor, next_release=successor,
				reader_contract=witness.contract, scope_value=witness.scope_value,
				next_contract=contract, configuration=actual[target].data,
				expected_before_sha256=expected[target], verify_successor=history)
			payload = prepared_rotation_payload_digest(prepared, plan, witness, next_derivation, now=now)
			verify_same_set(root, actual)
			return plan, payload
	except Refused:
		raise
	except (OSError, RuntimeError):
		raise Refused("SCOPE_PREPARATION_UNAVAILABLE") from None


def validate_php(data):
	try:
		# Debian PHP ships tokenizer as a shared extension. -n alone
		# disables it. Load just that system extension, with no user ini.
		for args in (["-n", "-d", "extension=tokenizer", "-r", PHP_CHECK], ["-n", "-l"]):
			result = subprocess.run(["/usr/bin/php", *args], input=data,
				stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
				env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, check=False)
			require(result.returncode == 0, "SCOPE_PHP_CHECK")
	except (OSError, subprocess.SubprocessError):
		raise Refused("SCOPE_PHP_CHECK") from None


def create_file(fd, name, data, *, mode=0o600, gid=None):
	# Exclusive creation is essential: never truncate a prior receipt,
	# candidate or interrupted attempt. Parent is private, outside webroot.
	handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW |
		os.O_CLOEXEC, 0o600, dir_fd=fd)
	with os.fdopen(handle, "wb") as stream:
		info = os.fstat(stream.fileno())
		if gid is not None and info.st_gid != gid:
			os.fchown(stream.fileno(), -1, gid)
		os.fchmod(stream.fileno(), mode)
		stream.write(data)
		stream.flush()
		os.fsync(stream.fileno())
		info = os.fstat(stream.fileno())
		require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
			info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == mode and
			(gid is None or info.st_gid == gid) and info.st_size == len(data) and
			not os.listxattr(stream.fileno()), "SCOPE_STAGE_METADATA")
		unchanged(stream.fileno(), name, fd, info)
	os.fsync(fd)
	return info


def sync_file(fd, name, maximum, *, private=False, expected=None):
	handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
		dir_fd=fd)
	with os.fdopen(handle, "rb") as stream:
		info = os.fstat(stream.fileno())
		require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
			info.st_nlink == 1 and 0 < info.st_size <= maximum and
			stat.S_IMODE(info.st_mode) in ((0o600,) if private else MODES) and
			not os.listxattr(stream.fileno()), "SCOPE_SYNC_METADATA")
		unchanged(stream.fileno(), name, fd, info)
		if expected is not None:
			require(identity(info) == identity(expected.info) and
				stream.read(maximum + 1) == expected.data, "SCOPE_CONFIG_CHANGED")
		os.fsync(stream.fileno())
		unchanged(stream.fileno(), name, fd, info)


def sync_existing(private, name, receipt):
	# A prior process may have stopped before its final directory fsync.
	# Establish durability again before the common journal acknowledges it.
	with owned_directory(name, private, private=True) as journal:
		sync_file(journal, "original.php", MAX_CONFIG, private=True)
		sync_file(journal, "prepared.json", MAX_JSON, private=True)
		if receipt.committed is not None:
			sync_file(journal, "committed.json", MAX_JSON, private=True)
		os.fsync(journal)
	os.fsync(private)


def sync_live(root, target, actual):
	sync_file(root, target, MAX_CONFIG, expected=actual[target])
	os.fsync(root)
	verify_same_set(root, actual)


def json_bytes(record):
	return (json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")


def prepare(journal, plan, before):
	info = before.info
	create_file(journal, "original.php", before.data)
	create_file(journal, "prepared.json", json_bytes({
		"language": plan.language, "farm": plan.successor[0], "core": plan.successor[1],
		"previous_contract": plan.previous_contract, "reviewed_contract": plan.reviewed_contract,
		"before_sha256": plan.before_sha256, "after_sha256": plan.after_sha256,
		"mtime_ns": info.st_mtime_ns, "atime_ns": info.st_atime_ns,
		"mode": stat.S_IMODE(info.st_mode), "gid": info.st_gid,
	}))


def same_operation(old, new):
	# The common authority must supply the fresh claimed operation, not
	# simply return a successful boolean. This is not a journal implementation.
	return (isinstance(new, Binding) and old.handoff == new.handoff and old.plan == new.plan and
		old.approved_payload_sha256 == new.approved_payload_sha256 and
		old.journal_payload_sha256 == new.journal_payload_sha256 and
		old.observation.predecessor_witness == new.observation.predecessor_witness and
		old.observation.operation_digest == new.observation.operation_digest and
		old.observation.journal_operation_digest == new.observation.journal_operation_digest)


def apply_file_step(*, farm, state, observe, claim_attempt):
	"""Perform at most one finite file action for the trusted adapter.

	observe() must authenticate the plan, freshly re-read the installed
	handoff/active reviews, both real SAPI/seal observations, all locks,
	and the independent consent and journal phase. claim_attempt(binding)
	must atomically persist the exclusive prepared -> attempted claim in
	the existing common journal and return the fresh authenticated binding.
	If this response is lost, a subsequent call in attempted phase MUST
	never replace the configuration. The caller acknowledges prepared or
	committed receipts in that same journal after independent readback.
	"""
	require(os.geteuid() != 0, "SCOPE_NONROOT_REQUIRED")
	try:
		farm, state = canonical(farm), canonical(state)
		require(not state.is_relative_to(farm) and not farm.is_relative_to(state),
			"SCOPE_PRIVATE_STAGE")
		with owned_directory(farm, private=False) as root, owned_directory(state, private=True) as private:
			require(os.fstat(root).st_dev == os.fstat(private).st_dev, "SCOPE_ATOMIC_FILESYSTEM")
			binding = observe()
			decision, receipt, actual = inspect(binding, farm, state, root)
			plan = binding.plan
			target = config_name(plan)
			name = receipt_name(plan)
			if decision.action == "prepare-receipt":
				validate_php(actual[target].data)
				validate_php(plan.candidate)
				fresh = observe()
				require(same_operation(binding, fresh) and fresh.phase == binding.phase,
					"SCOPE_OBSERVATION_CHANGED")
				ready, fresh_receipt, current = inspect(fresh, farm, state, root)
				require(ready == decision and fresh_receipt is None and
					all(same_snapshot(actual[k], current[k]) for k in CONFIGS),
					"SCOPE_OBSERVATION_CHANGED")
				verify_same_set(root, actual)
				os.mkdir(name, mode=0o700, dir_fd=private)
				os.fsync(private)
				with owned_directory(name, private, private=True) as journal:
					prepare(journal, plan, actual[target])
				return RecoveryDecision("receipt-prepared")
			if decision.action in ("acknowledge-prepared", "acknowledge-committed",
					"commit-receipt", "begin-replacement"):
				require(receipt is not None, "SCOPE_RECEIPT_MISSING")
				sync_existing(private, name, receipt)
				if decision.action in ("acknowledge-committed", "commit-receipt"):
					sync_live(root, target, actual)
				require(load_target_receipt(state, plan.language, plan.successor) == receipt,
					"SCOPE_RECEIPT_CHANGED")
				verify_same_set(root, actual)
			if decision.action == "commit-receipt":
				fresh = observe()
				require(same_operation(binding, fresh) and fresh.phase == binding.phase,
					"SCOPE_OBSERVATION_CHANGED")
				ready, fresh_receipt, current = inspect(fresh, farm, state, root)
				require(ready == decision and fresh_receipt == receipt and
					all(same_snapshot(actual[k], current[k]) for k in CONFIGS),
					"SCOPE_OBSERVATION_CHANGED")
				with owned_directory(name, private, private=True) as journal:
					create_file(journal, "committed.json", json_bytes({
						"language": plan.language, "scope_enabled": True,
						"cli_fpm": True, "both_seals_current": True,
					}))
				os.fsync(private)
				return RecoveryDecision("receipt-committed")
			if decision.action != "begin-replacement":
				return decision
			validate_php(actual[target].data)
			validate_php(plan.candidate)
			# Claim only after slow validation. Recheck all observations
			# after the durable claim. A restart cannot reach this block
			# from attempted phase, even when original bytes remain.
			claimed = claim_attempt(binding)
			require(same_operation(binding, claimed) and claimed.phase == "attempted",
				"SCOPE_CLAIM_MISMATCH")
			ready, claimed_receipt, current = inspect(claimed, farm, state, root, phase="prepared")
			require(ready == RecoveryDecision("ready", "begin-replacement") and
				claimed_receipt == receipt and all(same_snapshot(actual[k], current[k])
					for k in CONFIGS), "SCOPE_CLAIM_RECHECK")
			with owned_directory(name, private, private=True) as journal:
				info = actual[target].info
				staged = create_file(journal, "candidate.php", plan.candidate,
					mode=stat.S_IMODE(info.st_mode), gid=info.st_gid)
				verify_same_set(root, actual)
				require(identity(os.stat("candidate.php", dir_fd=journal, follow_symlinks=False)) ==
					identity(staged), "SCOPE_STAGE_CHANGED")
				# Same filesystem; one atomic rename. Failure or a crash
				# retains the receipt/remnant, never a retry permission.
				os.replace("candidate.php", target, src_dir_fd=journal, dst_dir_fd=root)
				os.fsync(root)
				os.fsync(journal)
				after = configuration_set(root)
				require(after[target].data == plan.candidate and
					identity(after[target].info)[:7] == identity(staged)[:7] and
					all(same_snapshot(actual[k], after[k]) for k in CONFIGS if k != target),
					"SCOPE_POST_WRITE_CHANGED")
			# Do not mark committed yet: actual narrow OPcache invalidation
			# and fresh CLI/FPM + both-seal observation must precede receipt.
			return RecoveryDecision("replacement-written")
	except Refused:
		raise
	except (OSError, RuntimeError):
		raise Refused("SCOPE_FILE_OPERATION_UNCERTAIN") from None
