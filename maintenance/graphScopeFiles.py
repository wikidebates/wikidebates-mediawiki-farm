"""Finite file operations for an independently authorized graph scope step.

Only the existing trusted delivery adapter may call this module, as the
non-root campaign owner, under the exclusive Farm and campaign locks.
No CLI, discovery, independent authority, or automatic rollback.
The local journal reuses the frozen updater folder; the adapter still supplies
fresh authenticated observations and consent under the existing locks.
A lost or ambiguous claim must never be replayed.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
import json
import fcntl
import os
from pathlib import Path
import runpy
import secrets
import stat
import subprocess
import time

from GraphReleaseTransition import digest as review_digest
from graphScopeContinuity import (MAX_CONFIG, LANGUAGES, Refused, Rotation, digest,
	pair, plan_rotation, replacement, require, valid_hex)
from graphScopeEvidence import (MAX_JSON, MAX_STATE_ENTRIES, GitHistory, canonical, identity,
	unchanged, git, json_record, names, load_history, load_target_receipt,
	unique_object, invalid_constant)
from graphScopeHandoff import (CONFIGS, PreparedHandoff, CompletedHandoff, bound_recovery,
	load_prepared_handoff, load_completed_handoff, prepared_rotation_payload_digest, rotation_payload_digest,
	checked_pending, validate_manifest, endpoints, MAX_EVIDENCE)
from graphScopeObservation import (ScopeWitness, preserved_opt_in, guarded_probe_source,
	observe_fpm_https, capture_seals, recovery_observation, native_scope_callbacks,
	compare_sapis, OBSERVATION_FIELDS, derived_contract, revalidated_predecessor)
from graphScopeRecovery import PHASES, Observation, RecoveryDecision, checked_plan, checked_target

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


def guarded_fpm_observation(*, farm, folder, transport, lang, ip, expected_descriptor,
		identity_review, invalidate=False, staged_evidence=None):
	"""Temporarily use V2's fixed local HTTPS probe as the campaign owner.

	Only the authorized adapter calls under the existing locks. Invalidation
	is explicitly selected after the exact file step, not a request option.
	The guard expires even if the worker is interrupted before cleanup.
	"""
	require(os.geteuid() != 0 and type(invalidate) is bool and type(transport) is dict and
		type(transport.get("ips")) is list and ip in transport["ips"], "SCOPE_PROBE_ARGUMENTS")
	farm = canonical(farm)
	token = secrets.token_hex(32)
	name = "wd-scope-" + secrets.token_hex(24) + ".php"
	# Validate syntax before putting a temporary file in the webroot.
	source = guarded_probe_source(lang, transport["ips"], token, int(time.time()) + 90,
		invalidate=invalidate, staged_evidence=staged_evidence)
	try:
		lint = subprocess.run(["/usr/bin/php", "-n", "-l"], input=source, stdout=subprocess.DEVNULL,
			stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, timeout=5)
		require(lint.returncode == 0, "SCOPE_PROBE_SYNTAX")
		with owned_directory(farm, private=False) as root:
			handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW |
				os.O_CLOEXEC, 0o600, dir_fd=root)
			with os.fdopen(handle, "wb") as stream:
				original = os.fstat(stream.fileno())
				try:
					os.fchmod(stream.fileno(), 0o600)
					stream.write(source)
					stream.flush()
					os.fsync(stream.fileno())
					info = os.fstat(stream.fileno())
					require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
						info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600 and
						info.st_size == len(source), "SCOPE_PROBE_METADATA")
					unchanged(stream.fileno(), name, root, info)
					result = observe_fpm_https(folder=folder, transport=transport, lang=lang, ip=ip,
						probe_name=name, token=token, expected_descriptor=expected_descriptor,
						identity_review=identity_review)
					unchanged(stream.fileno(), name, root, info)
					return result
				finally:
					# Never unlink a different file after an ambiguous error.
					live = os.stat(name, dir_fd=root, follow_symlinks=False)
					require((live.st_dev, live.st_ino) == (original.st_dev, original.st_ino),
						"SCOPE_PROBE_CHANGED")
					os.unlink(name, dir_fd=root)
					os.fsync(root)
	except Refused:
		raise
	except (OSError, subprocess.SubprocessError):
		raise Refused("SCOPE_PROBE_UNAVAILABLE") from None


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
		expected_approval, lang, activation_pair, witness, next_derivation, now, recover_stale=False):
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
			next_review=dict(prepared.reviewed_reviews).get(lang), now=now, recover_stale=recover_stale)
		require(classification == ("recover" if recover_stale else "rotate"), "SCOPE_NOT_ROTATABLE")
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
				expected_before_sha256=expected[target], verify_successor=history, recover_stale=recover_stale)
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


# Local scope phase journal: append-only records INSIDE the exact frozen
# updater release folder. Never a replacement for independently authenticated
# owner consent, nor a second transport. A partial record is a refusal.
def local_phase_name(lang, phase):
	require(lang in LANGUAGES and phase in PHASES, "SCOPE_LOCAL_PHASE")
	return "scope-" + lang + "-" + phase + ".json"


@contextmanager
def local_release_folder(updates, farm, handoff):
	require(os.geteuid() != 0, "SCOPE_NONROOT_REQUIRED")
	updates, farm = canonical(updates), canonical(farm)
	require(not updates.is_relative_to(farm) and not farm.is_relative_to(updates),
		"SCOPE_PRIVATE_STAGE")
	require(type(handoff) in (PreparedHandoff, CompletedHandoff), "SCOPE_LOCAL_HANDOFF")
	name = pair(handoff.predecessor)[0] + "-" + pair(handoff.successor)[0]
	with owned_directory(updates, private=True) as root, owned_directory(name, root, private=True) as folder:
		manifest = validate_manifest(json_record(folder, "release.json"), handoff.approval)
		require(endpoints(manifest, "from") == handoff.predecessor and
			endpoints(manifest, "to") == handoff.successor and
			dict(handoff.previous_reviews) == manifest["old"] and
			dict(handoff.reviewed_reviews) == manifest["next"] and
			dict(handoff.configuration) == json_record(folder, "evidence.json", MAX_EVIDENCE).get("configuration"),
			"SCOPE_LOCAL_HANDOFF")
		if type(handoff) is PreparedHandoff:
			checked_pending(root, folder, name, handoff.approval)
		else:
			require("pending.json" not in names(root, MAX_STATE_ENTRIES), "HANDOFF_PENDING")
		yield folder


def local_approval_record(handoff, plan, witness, operation, payload):
	require(valid_hex(operation) and valid_hex(payload), "SCOPE_LOCAL_APPROVAL")
	checked_plan(plan)
	return {
		"version": 1, "phase": "approved", "handoff": handoff.approval,
		"operation": operation, "payload": payload, "witness": asdict(witness),
		"plan": {key: value for key, value in asdict(plan).items() if key != "candidate"},
	}


def root_scope_authorized(path, operation, payload, *, clock=time.time):
	"""Read the independent V2 owner's exact, expiring approval.

	A root-owned operator may publish/revoke one local record while holding
	the existing delivery locks. No writable webmaster directory, request
	token, journal record or historical receipt grants this authority.
	The record contains only digests, and is re-read at every finite step.
	"""
	if os.geteuid() == 0 or not valid_hex(operation) or not valid_hex(payload):
		return False
	try:
		path = canonical(path)
		require(path.name == "approval.json", "SCOPE_OWNER_APPROVAL")
		# Refuse aliases and every writable ancestor, not just the leaf.
		for parent in path.parents:
			info = parent.lstat()
			require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and
				not stat.S_IMODE(info.st_mode) & 0o022, "SCOPE_OWNER_APPROVAL")
		root = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
		try:
			directory_info = os.fstat(root)
			require(identity(directory_info)[:5] == identity(path.parent.lstat())[:5] and
				directory_info.st_uid == 0 and not stat.S_IMODE(directory_info.st_mode) & 0o022,
				"SCOPE_OWNER_APPROVAL")
			fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
				dir_fd=root)
			with os.fdopen(fd, "rb") as stream:
				info = os.fstat(stream.fileno())
				require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1 and
					stat.S_IMODE(info.st_mode) in (0o444, 0o644) and 0 < info.st_size <= MAX_JSON,
					"SCOPE_OWNER_APPROVAL")
				raw = stream.read(MAX_JSON + 1)
				require(len(raw) == info.st_size, "SCOPE_OWNER_APPROVAL")
				row = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
				now = int(clock())
				require(type(row) is dict and set(row) == {"version", "expires_at", "approvals"} and
					type(row["version"]) is int and row["version"] == 1 and
					type(row["expires_at"]) is int and now < row["expires_at"] and
					type(row["approvals"]) is dict and 1 <= len(row["approvals"]) <= len(LANGUAGES) and
					all(valid_hex(k) and valid_hex(v) for k, v in row["approvals"].items()),
					"SCOPE_OWNER_APPROVAL")
				unchanged(stream.fileno(), path.name, root, info)
				require(identity(os.fstat(root))[:5] == identity(path.parent.lstat())[:5],
					"SCOPE_OWNER_APPROVAL")
				return row["approvals"].get(operation) == payload
		finally:
			os.close(root)
	except (Refused, OSError, ValueError, TypeError, RecursionError):
		return False


def authorize_local(authorize, operation, payload):
	require(callable(authorize) and authorize(operation, payload) is True,
		"SCOPE_LOCAL_AUTHORIZATION")


def record_local_scope_approval(*, updates, farm, state, prepared, plan, witness,
		next_derivation, operation, approved_payload, authorize, clock=time.time, current_witness=None, reuse_approved=False):
	"""Persist consent already authenticated by the owner adapter, before handoff.

	Caller owns the existing Farm, updater and campaign locks throughout.
	No permission follows from a recorded digest or file ownership.
	"""
	require(type(prepared) is PreparedHandoff, "SCOPE_LOCAL_HANDOFF")
	def checked_payload():
		now = int(clock())
		if current_witness is not None:
			# The original exact proposal is the approval subject. Recheck
			# a newly observed clean predecessor, never substitute its digest.
			revalidated_predecessor(witness, current_witness, now)
			prepared_rotation_payload_digest(prepared, plan, current_witness, next_derivation, now=now)
			return prepared_rotation_payload_digest(prepared, plan, witness, next_derivation,
				now=witness.observed_at)
		return prepared_rotation_payload_digest(prepared, plan, witness, next_derivation, now=now)
	expected = checked_payload()
	require(expected == approved_payload, "SCOPE_LOCAL_APPROVAL")
	row = local_approval_record(prepared, plan, witness, operation, expected)
	require(load_target_receipt(state, plan.language, plan.successor) is None,
		"SCOPE_LOCAL_RECEIPT_EXISTS")
	with local_release_folder(updates, farm, prepared) as folder:
		markers = [name for name in names(folder, MAX_STATE_ENTRIES)
			if name.startswith("scope-" + plan.language + "-")]
		authorize_local(authorize, operation, expected)
		require(checked_payload() == expected, "SCOPE_LOCAL_APPROVAL")
		if markers:
			require(reuse_approved is True, "SCOPE_LOCAL_ALREADY_RECORDED")
			prior, phase = read_local_records(folder, plan.language)
			require(phase == "approved" and json_bytes(prior) == json_bytes(row),
				"SCOPE_LOCAL_ALREADY_RECORDED")
		else:
			create_file(folder, local_phase_name(plan.language, "approved"), json_bytes(row))
		authorize_local(authorize, operation, expected)


def local_marker(approved, phase):
	return {"version": 1, "phase": phase, "approval_sha256": digest(json_bytes(approved))}


def read_local_records(folder, lang):
	# A gap, unknown phase name or partial record is never an invitation
	# to recreate the missing marker. Re-fsync before returning a phase
	# after a previous process may have lost its fsync response.
	valid = tuple(local_phase_name(lang, phase) for phase in PHASES)
	inventory = names(folder, MAX_STATE_ENTRIES)
	found = tuple(name for name in valid if name in inventory)
	require(found and found == valid[:len(found)] and
		{n for n in inventory if n.startswith("scope-" + lang + "-")} == set(found),
		"SCOPE_LOCAL_HISTORY")
	approved = json_record(folder, found[0])
	records = [approved] + [local_marker(approved, phase) for phase in PHASES[1:len(found)]]
	for name, row in zip(found, records):
		require(json_bytes(json_record(folder, name)) == json_bytes(row), "SCOPE_LOCAL_HISTORY")
		sync_file(folder, name, MAX_JSON, private=True)
	os.fsync(folder)
	require(names(folder, MAX_STATE_ENTRIES) == inventory and
		all(json_bytes(json_record(folder, name)) == json_bytes(row) for name, row in zip(found, records)),
		"SCOPE_LOCAL_HISTORY")
	return approved, PHASES[len(found) - 1]


def recover_local_scope_plan(*, updates, farm, state, completed, lang, operation,
		approved_payload, authorize):
	"""Reconstruct the original immutable plan from the approved witness
	and exact original bytes, including after process/rename interruption.
	No search for a convenient receipt, no reliance on a current opt-in.
	"""
	require(type(completed) is CompletedHandoff and lang in LANGUAGES and
		valid_hex(operation) and valid_hex(approved_payload), "SCOPE_LOCAL_APPROVAL")
	with local_release_folder(updates, farm, completed) as folder:
		row, phase = read_local_records(folder, lang)
		require(row.get("operation") == operation and row.get("payload") == approved_payload and
			row.get("handoff") == completed.approval, "SCOPE_LOCAL_APPROVAL")
		authorize_local(authorize, operation, approved_payload)
		try:
			require(type(row["witness"]) is dict and type(row["plan"]) is dict, "SCOPE_LOCAL_PLAN")
			witness = ScopeWitness(**row["witness"])
			data = row["plan"].copy()
			require(set(data) == {f.name for f in fields(Rotation)} - {"candidate"} and
				data["language"] == lang and tuple(data["predecessor"]) == completed.predecessor and
				tuple(data["successor"]) == completed.successor, "SCOPE_LOCAL_PLAN")
			data["predecessor"], data["successor"] = completed.predecessor, completed.successor
			receipt = load_target_receipt(state, lang, completed.successor)
			if receipt is None:
				with owned_directory(canonical(farm), private=False) as root:
					original = snapshot(root, "LocalSettings_" + lang + ".php").data
			else:
				original = receipt.original
			candidate = replacement(original, data["previous_contract"], data["reviewed_contract"])
			plan = Rotation(**data, candidate=candidate)
			# JSON decodes tuples as lists; canonical bytes avoid a type-only
			# mismatch while still comparing the entire private record.
			require(json_bytes(row) == json_bytes(local_approval_record(completed, plan, witness,
				operation, approved_payload)) and rotation_payload_digest(completed, plan, witness) ==
				approved_payload, "SCOPE_LOCAL_PLAN")
		except Refused:
			raise
		except (KeyError, TypeError, ValueError):
			raise Refused("SCOPE_LOCAL_PLAN") from None
		return plan, witness, phase


def apply_local_scope_step(*, updates, farm, state, completed, lang, operation,
		approved_payload, authorize, observe):
	"""Use the real durable local journal with the existing finite writer.

	observe(plan, witness, phase) supplies a freshly authenticated Binding
	(including actual current handoff, peer, CLI/FPM/seals and authorization).
	The caller serializes consent/revocation with all existing delivery locks.
	This function never invalidates OPcache, approves consent or starts a handoff.
	"""
	def recovered():
		return recover_local_scope_plan(updates=updates, farm=farm, state=state,
			completed=completed, lang=lang, operation=operation,
			approved_payload=approved_payload, authorize=authorize)

	def current():
		plan, witness, phase = recovered()
		binding = observe(plan, witness, phase)
		require(isinstance(binding, Binding) and binding.handoff == completed and
			binding.plan == plan and binding.phase == phase and
			binding.observation.predecessor_witness == witness and
			binding.observation.operation_digest == operation ==
				binding.observation.journal_operation_digest and
			binding.approved_payload_sha256 == approved_payload ==
				binding.journal_payload_sha256 and binding.observation.authorized is True,
			"SCOPE_LOCAL_BINDING")
		# A recorded FR rotation cannot be skipped by an EN caller. If
		# no FR rotation was approved, the caller still verifies unchanged
		# or disabled FR, as required by the existing delivery contract.
		if lang == "en":
			with local_release_folder(updates, farm, completed) as folder:
				if any(n.startswith("scope-fr-") for n in names(folder, MAX_STATE_ENTRIES)):
					row, fr_phase = read_local_records(folder, "fr")
					peer = binding.completed_fr
					require(fr_phase == "committed" and isinstance(peer, Binding) and
						peer.phase == fr_phase and peer.handoff == completed and
						peer.plan.language == "fr" and peer.observation.authorized is True and
						peer.observation.operation_digest == peer.observation.journal_operation_digest ==
							row.get("operation") and peer.approved_payload_sha256 ==
							peer.journal_payload_sha256 == row.get("payload"), "SCOPE_LOCAL_PEER_PENDING")
					require(json_bytes(row) == json_bytes(local_approval_record(completed,
						peer.plan, peer.observation.predecessor_witness, row["operation"], row["payload"])),
						"SCOPE_LOCAL_PEER_BINDING")
					authorize_local(authorize, row["operation"], row["payload"])
		return binding

	def advance(binding, phase):
		fresh = current()
		require(same_operation(binding, fresh) and binding.phase == fresh.phase and
			PHASES.index(phase) == PHASES.index(fresh.phase) + 1, "SCOPE_LOCAL_CLAIM")
		with owned_directory(canonical(farm), private=False) as root:
			decision, _, _ = inspect(fresh, farm, state, root)
		action = {"prepared": "acknowledge-prepared", "attempted": "begin-replacement",
			"committed": "acknowledge-committed"}[phase]
		require(decision == RecoveryDecision("ready", action), "SCOPE_LOCAL_CLAIM")
		with local_release_folder(updates, farm, completed) as folder:
			row, actual = read_local_records(folder, lang)
			require(actual == fresh.phase and json_bytes(row) == json_bytes(local_approval_record(
				completed, fresh.plan, fresh.observation.predecessor_witness, operation, approved_payload)),
				"SCOPE_LOCAL_CLAIM")
			authorize_local(authorize, operation, approved_payload)
			create_file(folder, local_phase_name(lang, phase), json_bytes(local_marker(row, phase)))
		return current()

	try:
		binding = current()
		result = apply_file_step(farm=farm, state=state, observe=current,
			claim_attempt=lambda b: advance(b, "attempted"))
		if result.action in ("acknowledge-prepared", "acknowledge-committed"):
			# apply_file_step has just rechecked and fsynced the actual receipt.
			# Repeat fresh evidence under the same locks before acknowledgement.
			fresh = current()
			with owned_directory(canonical(farm), private=False) as root:
				decision, _, _ = inspect(fresh, farm, state, root)
			require(same_operation(binding, fresh) and binding.phase == fresh.phase and
				decision == result, "SCOPE_LOCAL_ACKNOWLEDGEMENT")
			phase = "prepared" if result.action == "acknowledge-prepared" else "committed"
			advance(fresh, phase)
			return RecoveryDecision("journal-" + phase)
		return result
	except Refused:
		raise
	except (OSError, RuntimeError):
		raise Refused("SCOPE_LOCAL_OPERATION_UNCERTAIN") from None


def apply_observed_scope_step(*, updates, farm, state, active, predecessor, successor,
		expected_approval, lang, operation, approved_payload, authorize,
		cli, fpm, native_status, identities, clock=time.time):
	"""Connect the existing delivery adapter to the finite writer.

	The authenticated owner/coordinator supplies exact pins and consent,
	holds all three existing locks and owns the fixed runtime callbacks.
	No permission, lock, service, probe invalidation or handoff starts here.
	"""
	def accepted():
		return load_completed_handoff(updates=updates, farm=farm, state=state,
			active=active, predecessor=predecessor, successor=successor,
			expected_approval=expected_approval)

	completed = accepted()
	reviews = dict(completed.reviewed_reviews)

	def observe(plan, historical, phase):
		require(accepted() == completed, "SCOPE_LOCAL_HANDOFF")
		seals = capture_seals(cli=cli, fpm=fpm, native_status=native_status,
			expected_reviews=reviews, identities=identities, clock=clock)
		require(accepted() == completed, "SCOPE_LOCAL_HANDOFF")
		with owned_directory(canonical(farm), private=False) as root:
			actual = configuration_set(root)

		def binding(p, witness, current_phase, op, payload, peer=None):
			authorize_local(authorize, op, payload)
			live = recovery_observation(plan=p, installed=completed.successor,
				operation_digest=op, journal_operation_digest=op,
				authorized=True, review_matches=True, witness=seals[p.language].witness,
				expected_reviews=reviews, predecessor_witness=witness, seals=seals,
				live_configuration=actual[config_name(p)].data, now=int(clock()))
			return Binding(completed, p, current_phase, live, payload, payload, peer)

		peer = None
		if plan.language == "en":
			with local_release_folder(updates, farm, completed) as folder:
				fr_recorded = any(n.startswith("scope-fr-") for n in names(folder, MAX_STATE_ENTRIES))
				if fr_recorded:
					row, _ = read_local_records(folder, "fr")
			if fr_recorded:
				p, w, ph = recover_local_scope_plan(updates=updates, farm=farm, state=state,
					completed=completed, lang="fr", operation=row["operation"],
					approved_payload=row["payload"], authorize=authorize)
				require(ph == "committed", "SCOPE_LOCAL_PEER_PENDING")
				peer = binding(p, w, ph, row["operation"], row["payload"])
			else:
				# Missing receipt is not evidence that FR needs no rotation.
				fr = seals["fr"].witness
				require(digest(actual["LocalSettings_fr.php"].data) ==
					dict(completed.configuration)["LocalSettings_fr.php"] and
					(fr.scope_value is False or (fr.scope_enabled is True and
					 dict(completed.previous_reviews)["fr"] == reviews["fr"])),
					"SCOPE_LOCAL_PEER_PENDING")
		return binding(plan, historical, phase, operation, approved_payload, peer)

	return apply_local_scope_step(updates=updates, farm=farm, state=state,
		completed=completed, lang=lang, operation=operation,
		approved_payload=approved_payload, authorize=authorize, observe=observe)


@contextmanager
def local_delivery_lock(path, name):
	# The original launcher/updater open these files with ordinary append.
	# Legacy 0644 is safe only inside the existing owner-only directory.
	with owned_directory(canonical(path), private=True) as root:
		fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK |
			os.O_CLOEXEC, 0o600, dir_fd=root)
		try:
			info = os.fstat(fd)
			require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
				info.st_nlink == 1 and stat.S_IMODE(info.st_mode) in (0o600, 0o644),
				"SCOPE_DELIVERY_LOCK")
			fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
			unchanged(fd, name, root, info)
			yield fd
			unchanged(fd, name, root, info)
		finally:
			os.close(fd)


@contextmanager
def scope_delivery_locks(farm, updates, state, *, source=None):
	"""Borrow the existing exclusive Farm lock, then updater and campaign."""
	require(os.geteuid() != 0 and Path(__file__).resolve().parent.parent == canonical(farm if source is None else source) and
		os.environ.get("WD_FARM_DEPLOY_LOCK_MODE") == "exclusive", "SCOPE_DELIVERY_LOCK")
	helper = runpy.run_path(str(farm / "maintenance/withFarmDeploymentLock.py"))
	try:
		fd = helper["validate_inherited_lock"](helper["LOCK_DIR"],
			os.environ.get("WD_FARM_DEPLOY_LOCK_FD"), "exclusive")
		# Same private lock inodes and same order as the existing updater.
		with local_delivery_lock(updates, "updater.lock") as updater_fd, \
				local_delivery_lock(state, "launcher.lock") as campaign_fd:
			yield (fd, updater_fd, campaign_fd)
	except Refused:
		raise
	except (OSError, ValueError, RuntimeError, KeyError):
		raise Refused("SCOPE_DELIVERY_LOCK") from None


def refresh_attempted_scope(*, farm, state, updates, completed, lang, operation,
		approved_payload, authorize, cli, fpm, invalidate):
	"""Only refresh OPcache after an exact durable attempted replacement.

	A lost response never permits another config write. A stale FPM literal
	may be refreshed only when the installed candidate, receipt and current
	CLI agree, and all other native binding fields agree with FPM.
	"""
	plan, witness, phase = recover_local_scope_plan(updates=updates, farm=farm,
		state=state, completed=completed, lang=lang, operation=operation,
		approved_payload=approved_payload, authorize=authorize)
	if phase != "attempted":
		return
	with owned_directory(farm, private=False) as root:
		actual = configuration_set(root)
		target = config_name(plan)
		if actual[target].data != plan.candidate:
			return  # the writer will classify uncertain or diverged bytes
		receipt = load_target_receipt(state, lang, completed.successor)
		require(checked_target(plan, receipt, checked_plan(plan)) in ("prepared", "committed") and
			stat.S_IMODE(actual[target].info.st_mode) == receipt.prepared["mode"] and
			actual[target].info.st_gid == receipt.prepared["gid"], "SCOPE_LOCAL_READBACK")
		expected = dict(completed.configuration)
		if lang == "en":
			with local_release_folder(updates, farm, completed) as folder:
				fr_recorded = any(n.startswith("scope-fr-") for n in names(folder, MAX_STATE_ENTRIES))
				if fr_recorded:
					row, _ = read_local_records(folder, "fr")
			if fr_recorded:
				peer, _, ph = recover_local_scope_plan(updates=updates, farm=farm, state=state,
					completed=completed, lang="fr", operation=row["operation"],
					approved_payload=row["payload"], authorize=authorize)
				require(ph == "committed" and checked_target(peer,
					load_target_receipt(state, "fr", completed.successor), checked_plan(peer)) == "committed",
					"SCOPE_LOCAL_PEER_PENDING")
				expected[config_name(peer)] = peer.after_sha256
		require(all(digest(s.data) == expected[name] for name, s in actual.items() if name != target),
			"SCOPE_OTHER_CONFIG_CHANGED")
		a, b = cli(lang), fpm(lang)
		# Both callbacks already validated descriptor, SAPI, freshness and
		# identity. Never invalidate to repair a different runtime or binding.
		require(a["contract"] == plan.reviewed_contract and a["scope_value"] == plan.reviewed_contract and
			a["scope_enabled"] is True and (a["identity_review"], a["physical_sha256"], a["instance_sha256"]) ==
			(witness.identity_review, witness.physical_sha256, witness.instance_sha256), "SCOPE_LOCAL_READBACK")
		if b["scope_value"] == a["scope_value"]:
			return
		require(b["scope_value"] == plan.previous_contract and b["scope_enabled"] is False and
			all(a[key] == b[key] for key in OBSERVATION_FIELDS -
				{"sapi", "observed_at", "scope_value", "scope_enabled", "publication_rows"}),
			"SCOPE_SAPI_DIVERGED")
		authorize_local(authorize, operation, approved_payload)
		verify_same_set(root, actual)
		after = invalidate(lang)
		current = compare_sapis(cli(lang), after, lang=lang,
			expected_descriptor=dict(completed.reviewed_reviews)[lang],
			identity_review=witness.identity_review, now=int(time.time()))
		require(current.scope_enabled is True and current.scope_value == plan.reviewed_contract and
			(current.identity_review, current.physical_sha256, current.instance_sha256) ==
			(witness.identity_review, witness.physical_sha256, witness.instance_sha256),
			"SCOPE_LOCAL_READBACK")
		verify_same_set(root, actual)


SCOPE_HELPER = "maintenance/GraphScopeContractEvidence.php"
CORE_DERIVATION = tuple("src/ArgumentGraph/" + name + ".php" for name in
	("GraphStore", "GraphChangeJournal", "GraphReadReview"))
STAGED_DERIVE = r"""
if (PHP_MAJOR_VERSION !== 8 || PHP_MINOR_VERSION !== 4) exit(4);
foreach (['GraphStore','GraphChangeJournal','GraphReadReview'] as $name) {
	require 'extensions/Wikidebates/src/ArgumentGraph/' . $name . '.php';
}
require 'maintenance/GraphScopeContractEvidence.php';
$input = json_decode(stream_get_contents(STDIN), true, 16, JSON_THROW_ON_ERROR);
echo json_encode(GraphScopeContractEvidence::derive($input['review'], $input['language']),
	JSON_THROW_ON_ERROR);
"""


def checked_staged_scope(farm, updates, prepared):
	"""Verify only the fixed staged PHP sources used by native derivation.

	The existing updater has already staged/reviewed the complete tree.
	Do not boot the candidate MW or reimplement PHP contract serialization.
	"""
	require(type(prepared) is PreparedHandoff, "SCOPE_LOCAL_HANDOFF")
	history = GitHistory(farm)
	history.verify_pair(prepared.successor)
	stage = canonical(updates / (prepared.predecessor[0] + "-" + prepared.successor[0]) / "candidate")
	with owned_directory(stage, private=True):
		for root, sha, prefix, paths in (
				(history.farm, prepared.successor[0], "", (SCOPE_HELPER,)),
				(history.core, prepared.successor[1], "extensions/Wikidebates/", CORE_DERIVATION)):
			for path in paths:
				file = canonical(stage / (prefix + path))
				info = file.lstat()
				require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
					info.st_nlink == 1 and not stat.S_IMODE(info.st_mode) & 0o022,
					"SCOPE_STAGED_SOURCE")
				entry = git(root, "ls-tree", "-z", sha, "--", path).stdout
				blob = git(root, "hash-object", "--no-filters", "--", str(file)).stdout.strip()
				require(entry == b"100644 blob " + blob + b"\t" + path.encode("ascii") + b"\0" and
					identity(info) == identity(file.lstat()), "SCOPE_STAGED_SOURCE")
	return stage


def derive_staged_scope(farm, updates, prepared, lang):
	require(lang in LANGUAGES, "INVALID_SCOPE")
	stage = checked_staged_scope(farm, updates, prepared)
	with local_release_folder(updates, farm, prepared) as folder:
		review = json_record(folder, lang + "-review.json", 16384)
		expected = dict(prepared.reviewed_reviews)[lang]
		require(review_digest(review) == expected, "SCOPE_DERIVATION")
		try:
			result = subprocess.run(["/usr/bin/php", "-n", "-r", STAGED_DERIVE],
				cwd=stage, input=json_bytes({"language": lang, "review": review}),
				env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, stdout=subprocess.PIPE,
				stderr=subprocess.DEVNULL, timeout=10)
			require(result.returncode == 0 and len(result.stdout) <= 8192, "SCOPE_DERIVATION")
			row = json.loads(result.stdout, object_pairs_hook=unique_object, parse_constant=invalid_constant)
			derived_contract(row, lang, expected)
		except (OSError, ValueError, subprocess.SubprocessError):
			raise Refused("SCOPE_DERIVATION") from None
		require(checked_staged_scope(farm, updates, prepared) == stage, "SCOPE_STAGED_SOURCE")
	return row


def prepare_locked_scope_step(*, updates, farm, state, active, predecessor, successor,
		expected_approval, lang, activation_pair, operation, authorize,
		transport_folder, transport, selected_ips, identities, recover_stale=False, proposal=None,
		reuse_approved=False):
	"""Existing owner adapter entry before immutable updater handoff.

	Only the independently authenticated owner supplies the exact operation,
	transport and consent callback. A stale literal requires explicit recovery.
	The first installation can execute the independently reviewed staged
	adapter as the non-root owner, not the unverified live predecessor.
	"""
	farm, updates, state, active = map(canonical, (farm, updates, state, active))
	pair(predecessor)
	pair(successor)
	stage = canonical(updates / (predecessor[0] + "-" + successor[0]) / "candidate")
	source = Path(__file__).resolve().parent.parent
	require(source in (farm, stage), "SCOPE_DELIVERY_LOCK")
	with scope_delivery_locks(farm, updates, state, source=source) as fds:
		args = dict(updates=updates, farm=farm, state=state, active=active,
			predecessor=predecessor, successor=successor, expected_approval=expected_approval)
		prepared = load_prepared_handoff(**args)
		require(checked_staged_scope(farm, updates, prepared) == stage, "SCOPE_STAGED_SOURCE")
		history = GitHistory(farm)
		require(all(git(root, "status", "--porcelain", "--untracked-files=no").stdout == b""
			for root in (history.farm, history.core)), "SCOPE_TRACKED_CHECKOUT_CHANGED")
		with owned_directory(state, private=True) as campaign_dir:
			campaign = json_record(campaign_dir, "campaign.json")
		reviews = dict(prepared.previous_reviews)
		helper = stage / SCOPE_HELPER
		cli, native_status = native_scope_callbacks(farm=farm, state=state, active=active,
			campaign=campaign, expected_reviews=reviews, identities=identities, fds=fds,
			staged_evidence=helper)
		def web(l):
			return guarded_fpm_observation(farm=farm, folder=transport_folder,
				transport=transport, lang=l, ip=selected_ips[l], expected_descriptor=reviews[l],
				identity_review=identities[l], staged_evidence=helper)
		derivation = derive_staged_scope(farm, updates, prepared, lang)
		seals = capture_seals(cli=cli, fpm=web, native_status=native_status,
			expected_reviews=reviews, identities=identities, clock=time.time)
		require(all(seals[l].current is True for l in LANGUAGES), "SCOPE_NATIVE_STATUS")
		witness = seals[lang].witness
		now = int(time.time())
		classification, _ = preserved_opt_in(witness, derivation, lang=lang,
			previous_review=reviews[lang], next_review=dict(prepared.reviewed_reviews)[lang],
			now=now, recover_stale=recover_stale)
		require(load_prepared_handoff(**args) == prepared and
			checked_staged_scope(farm, updates, prepared) == stage, "SCOPE_LOCAL_HANDOFF")
		with owned_directory(farm, private=False) as root:
			actual = configuration_set(root)
			require(all(digest(s.data) == dict(prepared.configuration)[name]
				for name, s in actual.items()), "SCOPE_CONFIG_CHANGED")
		if classification in ("disabled", "unchanged"):
			require(proposal is None, "SCOPE_PREDECESSOR_CHANGED")
			return classification
		plan, payload = prepare_rotation(**args, lang=lang, activation_pair=activation_pair,
			witness=witness, next_derivation=derivation, now=now, recover_stale=recover_stale)
		# Proposal is a private value for the existing independent owner
		# review, not a local journal marker or permission. No write when
		# asking for a proposal.
		if authorize is None:
			require(proposal is None, "SCOPE_LOCAL_APPROVAL")
			return local_approval_record(prepared, plan, witness, operation, payload)
		historical = witness
		if proposal is not None:
			try:
				historical = ScopeWitness(**proposal["witness"])
				revalidated_predecessor(historical, witness, int(time.time()))
				payload = prepared_rotation_payload_digest(prepared, plan, historical, derivation,
					now=historical.observed_at)
				require(json_bytes(proposal) == json_bytes(local_approval_record(
					prepared, plan, historical, operation, payload)), "SCOPE_LOCAL_APPROVAL")
			except (KeyError, TypeError):
				raise Refused("SCOPE_LOCAL_APPROVAL") from None
		# No ordinary --yes or old receipt grants this independent consent.
		record_local_scope_approval(updates=updates, farm=farm, state=state, prepared=prepared,
			plan=plan, witness=historical, next_derivation=derivation, operation=operation,
			approved_payload=payload, authorize=authorize, current_witness=witness, clock=time.time,
			reuse_approved=reuse_approved)
		return "approved"

def apply_locked_scope_step(*, updates, farm, state, active, predecessor, successor,
		expected_approval, lang, operation, approved_payload, authorize,
		transport_folder, transport, selected_ips, identities):
	"""Existing non-root coordinator entry: one finite step, no new CLI.

	The independent signed operation supplies consent and reviewed transport,
	and invokes through withFarmDeploymentLock. Roots/pins are trusted
	coordinator inputs, never external RPC arguments.
	"""
	farm, updates, state, active = map(canonical, (farm, updates, state, active))
	with scope_delivery_locks(farm, updates, state) as fds:
		args = dict(updates=updates, farm=farm, state=state, active=active,
			predecessor=predecessor, successor=successor, expected_approval=expected_approval)
		completed = load_completed_handoff(**args)
		authorize_local(authorize, operation, approved_payload)
		history = GitHistory(farm)
		require(all(git(root, "status", "--porcelain", "--untracked-files=no").stdout == b""
			for root in (history.farm, history.core)), "SCOPE_TRACKED_CHECKOUT_CHANGED")
		with owned_directory(state, private=True) as campaign_dir:
			campaign = json_record(campaign_dir, "campaign.json")
		reviews = dict(completed.reviewed_reviews)
		cli, native_status = native_scope_callbacks(farm=farm, state=state, active=active,
			campaign=campaign, expected_reviews=reviews, identities=identities, fds=fds)
		def web(l, invalidate=False):
			return guarded_fpm_observation(farm=farm, folder=transport_folder,
				transport=transport, lang=l, ip=selected_ips[l], expected_descriptor=reviews[l],
				identity_review=identities[l], invalidate=invalidate)
		def refresh():
			require(load_completed_handoff(**args) == completed, "SCOPE_LOCAL_HANDOFF")
			refresh_attempted_scope(farm=farm, state=state, updates=updates, completed=completed,
				lang=lang, operation=operation, approved_payload=approved_payload,
				authorize=authorize, cli=cli, fpm=web, invalidate=lambda l: web(l, True))
		refresh()
		result = apply_observed_scope_step(**args, lang=lang, operation=operation,
			approved_payload=approved_payload, authorize=authorize, cli=cli, fpm=web,
			native_status=native_status, identities=identities)
		if result.state == "replacement-written":
			refresh()
		return result
