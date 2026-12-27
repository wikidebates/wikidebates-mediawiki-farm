"""Non-root local driver for the existing reviewed updater and scope journal.

Run only via the owner's existing exclusive Farm wrapper, from the exact
reviewed candidate (propose/deliver) or installed successor (finish).
The owner supplies the reviewed binding and local V2 TLS transport on
private stdin; scope consent is read from the independent root-owned
approval.json. This is not a remote endpoint or a new approval store.
"""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

import graphScopeFiles as scope

SCRIPT = "maintenance/graphScopeDelivery.py"
MAX_INPUT = 65536
STEPS = ("receipt-prepared", "journal-prepared", "replacement-written",
	"receipt-committed", "journal-committed", "complete")


def binding(value):
	scope.require(type(value) is dict and set(value) == {"farm", "updates", "state",
		"active", "predecessor", "successor", "expected_approval", "transport_folder",
		"transport", "selected_ips", "identities", "operations", "approval_file"}, "SCOPE_DRIVER_INPUT")
	shared = {k: value[k] for k in ("farm", "updates", "state", "active", "predecessor",
		"successor", "expected_approval", "transport_folder", "transport", "selected_ips", "identities")}
	for k in ("farm", "updates", "state", "active", "transport_folder"):
		shared[k] = scope.canonical(Path(shared[k]))
	for k in ("predecessor", "successor"):
		shared[k] = scope.pair(tuple(shared[k]))
	scope.require(scope.valid_hex(shared["expected_approval"]), "SCOPE_DRIVER_INPUT")
	for k in ("selected_ips", "identities", "operations"):
		scope.require(type(value[k]) is dict and set(value[k]) == set(scope.LANGUAGES), "SCOPE_DRIVER_INPUT")
	ops = value["operations"]
	for row in ops.values():
		scope.require(type(row) is dict and set(row) == {"activation_pair", "operation", "recover_stale"} and
			scope.valid_hex(row["operation"]) and type(row["recover_stale"]) is bool, "SCOPE_DRIVER_INPUT")
		scope.pair(tuple(row["activation_pair"]))
	scope.require(ops["fr"]["operation"] != ops["en"]["operation"], "SCOPE_DRIVER_INPUT")
	return shared, ops


def source_and_fd(shared, mode):
	farm = shared["farm"]
	stage = shared["updates"] / (shared["predecessor"][0] + "-" + shared["successor"][0]) / "candidate"
	source = farm if mode == "finish" else scope.canonical(stage)
	scope.require(os.geteuid() != 0 and Path(__file__).resolve().parent.parent == source and
		os.environ.get("WD_FARM_DEPLOY_LOCK_MODE") == "exclusive", "SCOPE_DRIVER_LOCK")
	# The same exact Git tree supplies the driver and its fixed imported modules.
	for name in (SCRIPT, "maintenance/graphScopeFiles.py", "maintenance/graphScopeContinuity.py",
			"maintenance/graphScopeEvidence.py", "maintenance/graphScopeHandoff.py",
			"maintenance/graphScopeObservation.py", "maintenance/graphScopeRecovery.py",
			"maintenance/GraphReleaseTransition.py"):
		file = scope.canonical(source / name)
		blob = scope.git(farm, "hash-object", "--no-filters", "--", str(file)).stdout.strip()
		entry = scope.git(farm, "ls-tree", "-z", shared["successor"][0], "--", name).stdout
		scope.require(entry == b"100644 blob " + blob + b"\t" + name.encode("ascii") + b"\0",
			"SCOPE_DRIVER_SOURCE")
	helper = runpy.run_path(str(farm / "maintenance/withFarmDeploymentLock.py"))
	return source, helper["validate_inherited_lock"](helper["LOCK_DIR"],
		os.environ.get("WD_FARM_DEPLOY_LOCK_FD"), "exclusive")


def check_journal(shared, proposals, source, *, completed):
	args = {k: shared[k] for k in ("farm", "updates", "state", "active", "predecessor",
		"successor", "expected_approval")}
	with scope.scope_delivery_locks(shared["farm"], shared["updates"], shared["state"], source=source):
		handoff = (scope.load_completed_handoff if completed else scope.load_prepared_handoff)(**args)
		with scope.local_release_folder(shared["updates"], shared["farm"], handoff) as folder:
			inventory = scope.names(folder, scope.MAX_STATE_ENTRIES)
			for lang in scope.LANGUAGES:
				proposal = proposals[lang]
				markers = any(n.startswith("scope-" + lang + "-") for n in inventory)
				if type(proposal) is str:
					scope.require(proposal in ("disabled", "unchanged") and not markers, "SCOPE_DRIVER_JOURNAL")
				else:
					row, phase = scope.read_local_records(folder, lang)
					scope.require(scope.json_bytes(row) == scope.json_bytes(proposal) and
						(completed or phase == "approved"), "SCOPE_DRIVER_JOURNAL")


def dispatch(mode, value, proposals=None):
	shared, operations = binding(value)
	source, fd = source_and_fd(shared, mode)
	authorize = lambda operation, payload: scope.root_scope_authorized(
		Path(value["approval_file"]), operation, payload)
	if mode == "propose":
		scope.require(proposals is None, "SCOPE_DRIVER_INPUT")
		result = {}
		for lang in scope.LANGUAGES:
			op = operations[lang]
			result[lang] = scope.prepare_locked_scope_step(**shared, lang=lang,
				activation_pair=tuple(op["activation_pair"]), operation=op["operation"],
				recover_stale=op["recover_stale"], authorize=None)
		return result
	scope.require(type(proposals) is dict and set(proposals) == set(scope.LANGUAGES), "SCOPE_DRIVER_INPUT")
	# Validate the complete independently reviewed set before any handoff.
	for lang, proposal in proposals.items():
		if type(proposal) is str:
			scope.require(proposal in ("disabled", "unchanged"), "SCOPE_DRIVER_INPUT")
		else:
			scope.require(type(proposal) is dict and proposal.get("operation") == operations[lang]["operation"] and
				proposal.get("handoff") == shared["expected_approval"], "SCOPE_DRIVER_INPUT")
			scope.authorize_local(authorize, proposal["operation"], proposal.get("payload"))
	if mode == "deliver":
		for lang in scope.LANGUAGES:
			op, proposal = operations[lang], proposals[lang]
			is_rotation = type(proposal) is dict
			result = scope.prepare_locked_scope_step(**shared, lang=lang,
				activation_pair=tuple(op["activation_pair"]), operation=op["operation"],
				recover_stale=op["recover_stale"], authorize=authorize if is_rotation else None,
				proposal=proposal if is_rotation else None, reuse_approved=is_rotation)
			scope.require(result == ("approved" if is_rotation else proposal), "SCOPE_DRIVER_PREDECESSOR")
		check_journal(shared, proposals, source, completed=False)
		for proposal in proposals.values():
			if type(proposal) is dict:
				scope.authorize_local(authorize, proposal["operation"], proposal["payload"])
		# The existing frozen updater owns handoff, receipt and checkout.
		# It borrows the same exclusive Farm descriptor, no unlocked gap.
		farm = shared["farm"]
		result = subprocess.run([sys.executable, "-E", "-s", "-B", str(farm / "maintenance/updateWikidebates.py"),
			"--yes", "--target", shared["successor"][0]], pass_fds=(fd,), cwd=farm)
		scope.require(result.returncode == 0, "SCOPE_DRIVER_HANDOFF_INCOMPLETE")
		# The updater removes the candidate; continue using installed code.
		result = subprocess.run([sys.executable, "-E", "-s", "-B", str(farm / SCRIPT), "finish"],
			input=scope.json_bytes({"binding": value, "proposals": proposals}),
			pass_fds=(fd,), cwd=farm)
		scope.require(result.returncode == 0, "SCOPE_DRIVER_FINISH_REQUIRED")
		return "complete"
	scope.require(mode == "finish", "SCOPE_DRIVER_INPUT")
	check_journal(shared, proposals, source, completed=True)
	for lang in scope.LANGUAGES:
		proposal = proposals[lang]
		if type(proposal) is str:
			continue
		previous = -1
		for _ in STEPS:
			result = scope.apply_locked_scope_step(**shared, lang=lang,
				operation=proposal["operation"], approved_payload=proposal["payload"], authorize=authorize)
			scope.require(result.state in STEPS and STEPS.index(result.state) > previous,
				"SCOPE_DRIVER_RECONCILIATION_REQUIRED")
			previous = STEPS.index(result.state)
			if result.state == "complete":
				break
		else:
			raise scope.Refused("SCOPE_DRIVER_RECONCILIATION_REQUIRED")
	return "complete"


def main():
	os.umask(0o077)
	scope.require(len(sys.argv) == 2 and sys.argv[1] in ("propose", "deliver", "finish"), "SCOPE_DRIVER_INPUT")
	raw = sys.stdin.buffer.read(MAX_INPUT + 1)
	scope.require(0 < len(raw) <= MAX_INPUT, "SCOPE_DRIVER_INPUT")
	data = json.loads(raw, object_pairs_hook=scope.unique_object, parse_constant=scope.invalid_constant)
	scope.require(type(data) is dict and set(data) == ({"binding"} if sys.argv[1] == "propose" else
		{"binding", "proposals"}), "SCOPE_DRIVER_INPUT")
	result = dispatch(sys.argv[1], data["binding"], data.get("proposals"))
	print(scope.json_bytes(result).decode("ascii"), flush=True)
	return 0


if __name__ == "__main__":
	try:
		sys.exit(main())
	except (scope.Refused, OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError) as exc:
		print("WD_SCOPE_DRIVER_REFUSED=" + (str(exc) if isinstance(exc, scope.Refused) else type(exc).__name__),
			file=sys.stderr, flush=True)
		sys.exit(1)
