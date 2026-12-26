"""Crash-recoverable coordination of an independently approved graph release.

No descriptor is synthesized here. All SQL changes go through the deployed
Core launcher. The private deployment hold keeps cron from reopening a
failed transition. The caller must hold the exclusive Farm deployment lock.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat

LANGUAGES = ("fr", "en")
PROGRESS = "deployment-release-progress.json"
HOLD = "deployment-review-hold.json"
PHASES = ("prepared", "revoked", "selected", "accepted")
RECERTIFICATION_CONFIGS = ("LocalSettings.php", "LocalSettingsHooks.php") + tuple(
	"LocalSettings_" + lang + ".php" for lang in ("fr", "en", "de", "es", "it", "pt"))


def require(ok, message):
	if not ok:
		raise RuntimeError(message)


def digest(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
		.encode("ascii")).hexdigest()


def revocation_only_predecessor(manifest):
	# Deliberate, independently reviewed upgrade from an obsolete runtime.
	# Never infer this mode from a failed predecessor observation.
	return manifest["version"] in (2, 3)


def same_pair_recertification(manifest):
	return manifest["version"] == 3


def validate_manifest(value):
	fields = {"version", "from", "to", "old", "next"}
	require(isinstance(value, dict) and type(value.get("version")) is int and (
		(value["version"] == 1 and set(value) == fields) or
		(value["version"] == 2 and set(value) == fields | {"predecessor"} and
			value["predecessor"] == "revocation-only") or
		(value["version"] == 3 and set(value) == fields | {"predecessor", "nonce",
			"configuration", "runtime", "scope_policy"} and
			value["predecessor"] == "revocation-only" and
			value["scope_policy"] == "disabled-only")), "Invalid release approval manifest")
	for name in ("from", "to"):
		pair = value[name]
		require(isinstance(pair, dict) and set(pair) == {"farm", "core"} and
			all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{40}", v) for v in pair.values()),
			"Invalid reviewed Git pair")
	if same_pair_recertification(value):
		require(value["from"] == value["to"], "Recertification must retain the exact Git pair")
		# The existing digest-keyed journal includes this nonce and all exact
		# evidence. A new review of the same installed pair is a new operation.
		require(isinstance(value["nonce"], str) and re.fullmatch(r"[0-9a-f]{32}", value["nonce"]),
			"Recertification requires a distinct operation nonce")
		for name, keys in (("configuration", RECERTIFICATION_CONFIGS), ("runtime", LANGUAGES)):
			record = value[name]
			require(type(record) is dict and set(record) == set(keys) and
				all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in record.values()),
				"Invalid exact recertification evidence")
	else:
		require(value["from"] != value["to"], "Release endpoints must differ")
	for name in ("old", "next"):
		reviews = value[name]
		require(isinstance(reviews, dict) and set(reviews) == set(LANGUAGES) and
			all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in reviews.values()),
			"Invalid independently reviewed descriptor digests")
	require(all(value["old"][lang] != value["next"][lang] for lang in LANGUAGES),
		"Both reader reviews must independently approve the new release")
	return value


def private_read(path, load, limit=65536):
	"""Do not adopt a linked, oversized, or noncanonical private record."""
	info = path.lstat()
	require(path.is_absolute() and path.parent.resolve(strict=True) == path.parent and
		stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit,
		"Invalid private release record")
	parent = path.parent.stat()
	require(parent.st_uid == os.getuid() and stat.S_IMODE(parent.st_mode) == 0o700,
		"Private release directory required")
	return load(path)


def exists(path):
	return path.exists() or path.is_symlink()


def validate_progress(record, manifest):
	require(isinstance(record, dict) and set(record) == {"version", "approval", "hold_id", "phase"} and
		type(record["version"]) is int and record["version"] == 1 and record["approval"] == digest(manifest) and
		isinstance(record["hold_id"], str) and re.fullmatch(r"[0-9a-f]{32}", record["hold_id"]) and
		record["phase"] in PHASES, "Another or invalid release transition is pending")
	return record


def load_progress(state, manifest, load):
	path = state / PROGRESS
	return validate_progress(private_read(path, load), manifest) if exists(path) else None


def load_completed(state, manifest, load):
	path = state / "completed-deployment-releases" / (digest(manifest) + ".json")
	if not exists(path):
		return None
	receipt = private_read(path, load)
	require(isinstance(receipt, dict) and set(receipt) == {"version", "manifest", "progress"} and
		type(receipt["version"]) is int and receipt["version"] == 1 and receipt["manifest"] == manifest,
		"Invalid completed release receipt")
	record = validate_progress(receipt["progress"], manifest)
	require(record["phase"] == "accepted", "Invalid completed release phase")
	return record


def check_checkout(manifest, record, pair):
	"""Only permit an interrupted two-step checkout after recorded revocation."""
	if record is None or record["phase"] == "prepared":
		require(pair == manifest["from"], "Installed release does not match approved predecessor")
	elif record["phase"] == "revoked":
		mixed = {"farm": manifest["to"]["farm"], "core": manifest["from"]["core"]}
		require(pair in (manifest["from"], mixed, manifest["to"]), "Checkout is outside the approved transition")
	else:
		require(pair == manifest["to"], "Installed release does not match approved target")


def validate_active(manifest, active, record):
	digests = {lang: digest(active[lang]) for lang in LANGUAGES}
	for lang in LANGUAGES:
		allowed = (manifest["old"][lang], manifest["next"][lang])
		require(digests[lang] in allowed, "Unrelated active review: " + lang)
	if record is None or record["phase"] == "prepared":
		require(digests == manifest["old"], "Initial release requires both approved predecessor reviews")
	elif record["phase"] in ("selected", "accepted"):
		require(digests == manifest["next"], "Selected release requires both target reviews")


def validate_native_progress(manifest, record, active, intent, paths, targets):
	bootstrap = revocation_only_predecessor(manifest)
	if intent is not None:
		require(record is not None and not (bootstrap and record["phase"] == "prepared"),
			"Unrelated pending handoff")
		expected_intent(manifest, intent, paths, targets)
	elif record and record["phase"] == "revoked":
		# Bootstrap creates native intent only after installing the separately
		# approved target. Until then both predecessor reviews must be exact.
		require(bootstrap and {lang: digest(active[lang]) for lang in LANGUAGES} == manifest["old"],
			"Revoked deployment has no recorded native intent")


def expected_intent(manifest, intent, paths, targets):
	require(isinstance(intent, dict) and set(intent) in ({"version", "wikis"}, {"version", "wikis", "selection"})
		and type(intent["version"]) is int and intent["version"] == 1 and intent.get("selection", "forward") == "forward" and
		isinstance(intent["wikis"], dict) and set(intent["wikis"]) == set(LANGUAGES),
		"Another or invalid native graph handoff is pending")
	for lang in LANGUAGES:
		entry = intent["wikis"][lang]
		require(isinstance(entry, dict) and set(entry) == {"old", "new", "active_path"} and
			entry["active_path"] == str(paths[lang]) and digest(entry["old"]) == manifest["old"][lang] and
			entry["new"] == targets[lang] and digest(entry["new"]) == manifest["next"][lang],
			"Native handoff differs from independent approval: " + lang)


@contextlib.contextmanager
def campaign_lock(state):
	with (state / "launcher.lock").open("a", encoding="utf-8") as lock:
		fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
		yield


def sync_directory(path):
	fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
	try:
		os.fsync(fd)
	finally:
		os.close(fd)


def start_or_resume(state, manifest, record, load, save):
	"""Persist exact approval and hold before any stage or SQL mutation."""
	with campaign_lock(state):
		require(load_progress(state, manifest, load) == record, "Release progress changed")
		hold_path = state / HOLD
		if record is None:
			require(not exists(hold_path), "Unrelated deployment hold exists")
			if same_pair_recertification(manifest):
				require(load_completed(state, manifest, load) is None,
					"Recertification already accepted; do not replay")
			record = {"version": 1, "approval": digest(manifest), "hold_id": secrets.token_hex(16),
				"phase": "prepared"}
			save(state / PROGRESS, record)
		hold = {"version": 1, "id": record["hold_id"]}
		if exists(hold_path):
			require(private_read(hold_path, load, 1024) == hold, "Unrelated deployment hold exists")
		elif record["phase"] != "accepted":
			# A crash between saving the initial record and its hold is safe.
			# Later missing holds are not silently recreated.
			require(record["phase"] == "prepared", "Pending release hold is missing")
			save(hold_path, hold)
		return record


def advance(state, manifest, record, phase, load, save):
	require(PHASES.index(phase) == PHASES.index(record["phase"]) + 1, "Invalid release phase change")
	with campaign_lock(state):
		require(load_progress(state, manifest, load) == record, "Release progress changed")
		require(private_read(state / HOLD, load, 1024) == {"version": 1, "id": record["hold_id"]},
			"Deployment hold changed")
		next_record = record | {"phase": phase}
		save(state / PROGRESS, next_record)
		return next_record


def finish(state, manifest, record, load, save, private):
	"""Receipt first; removing a hold is the very last authority-related step."""
	require(record["phase"] == "accepted", "HTTP acceptance must precede release of the hold")
	with campaign_lock(state):
		require(load_progress(state, manifest, load) == record, "Release progress changed")
		folder = private(state / "completed-deployment-releases")
		path = folder / (record["approval"] + ".json")
		receipt = {"version": 1, "manifest": manifest, "progress": record}
		if exists(path):
			require(private_read(path, load) == receipt, "Completed release receipt differs")
		else:
			require(exists(state / HOLD), "Hold removed before durable receipt")
			require(private_read(state / HOLD, load, 1024) == {"version": 1, "id": record["hold_id"]},
				"Deployment hold changed")
			save(path, receipt)
		if exists(state / HOLD):
			require(private_read(state / HOLD, load, 1024) == {"version": 1, "id": record["hold_id"]},
				"Deployment hold changed")
			(state / HOLD).unlink()
			sync_directory(state)
		(state / PROGRESS).unlink()
		sync_directory(state)


def coordinate(state, manifest, record, load, save, private, operations):
	"""Native handoff state machine. All actions are explicit, idempotent and
	verified by the caller against the actual installed tree and descriptors.
	No rollback is guessed from a failed response.
	"""
	validate_manifest(manifest)
	recertification = same_pair_recertification(manifest)
	if recertification:
		# A reviewed local adapter must authenticate this exact manifest and
		# re-observe installed Git/config/runtime and disabled scopes. A
		# synthetic callback is allowed only in isolated coordinator tests.
		require(callable(operations.get("verify_recertification")),
			"Authenticated recertification adapter required")
		require(operations["verify_recertification"](manifest, record, "entry") is True,
			"Exact recertification evidence refused")
	record = start_or_resume(state, manifest, record, load, save)
	held = record["phase"] != "accepted" or exists(state / HOLD)
	try:
		if record["phase"] == "prepared":
			if recertification:
				require(operations["verify_recertification"](manifest, record, "held") is True,
					"Exact recertification evidence refused")
			operations["stage"](record["hold_id"])
			operations["revoke"]("revoke-predecessor")
			record = advance(state, manifest, record, "revoked", load, save)
		if record["phase"] == "revoked":
			if recertification:
				# No Git checkout or Composer change for same-pair recovery.
				require(operations["verify_recertification"](manifest, record, "select") is True,
					"Exact recertification evidence refused")
			else:
				operations["checkout"]()
			operations["select"](record["hold_id"])
			record = advance(state, manifest, record, "selected", load, save)
		if record["phase"] == "selected":
			operations["accept"](record["hold_id"])
			operations["verify_completed"]()
			record = advance(state, manifest, record, "accepted", load, save)
		else:
			# After a crash following acceptance but before releasing the
			# hold, the certificate may have expired. Reverify under the
			# same approval rather than opening cron on stale evidence.
			operations["verify_completed"]()
			if exists(state / HOLD):
				operations["accept"](record["hold_id"])
				operations["verify_completed"]()
		if recertification:
			# The adapter must independently verify fresh bilingual CLI/FPM
			# evidence and seals before the existing receipt/hold boundary.
			require(operations["verify_recertification"](manifest, record, "acceptance") is True,
				"Exact recertification evidence refused")
		finish(state, manifest, record, load, save, private)
	except BaseException:
		if held and exists(state / HOLD):
			# An interrupted Git checkout may prevent exact revocation.
			# Retain the durable hold and let the bounded seal expire if so.
			try:
				operations["revoke"]("fail-closed-revoke")
			except Exception:
				print("CHECKPOINT_REVOCATION=CHECK_PRIVATE_LOG", flush=True)
		raise
