#!/usr/bin/env python3
"""One-time, exact #597 recovery. Verify a path-only hook difference before
superseding an unselected approval. Never remove the hold, write SQL directly,
replace active reviews, change the checkout, or silently approve a runtime.
Run from a private extracted copy, not by checking out this branch.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

FROM = {"farm": "41c1c5070dec6dddcd72f5bb960208f776779ec6",
	"core": "9b865c13fb3f211728e1a185f526999a551fe34a"}
TO = {"farm": "59adbddd8d59955d599957b067b0a95e81d9d91e",
	"core": "928be9a504254b64b3a0ab904145655e6126b7d6"}
EXPECTED = {
	"fr": ("1e8b9f278a62f5db7b70cdd60ec897248779bf11596490a3bd73c41f179b6f84",
		"722c0fcb89c4f90ea562b6a1d30ae7ad35f0b92ea53af3a920d531c7242a0502",
		"c5eb8b7e92c15a6e64568680ed7f69424f215f4ed1cb74e03d2cfba31870fbcd"),
	"en": ("3caae5596d59e54ee604a49596bf45e8359e82bb77f2fe0cc146e68e13f03dd8",
		"fc035ad9927b1cda1e5d28adfd02984a53bef3b0b93e5ffbc50e4f5b4ac72d99",
		"c3ab41ba50f10ebd4d6017dd321a5f2e56f45cb5541a33d13f7fb7118ab201ca")
}
LANGUAGES = ("fr", "en")


def require(ok, message):
	if not ok:
		raise RuntimeError(message)


def hook_equivalence(installed, staged, original, expected):
	"""All ordinary runtime parts, exact installed digest, and exact
	official per-hook fingerprint must agree. Only defining/scope paths
	may map from a Git-verified private Core tree to the installed tree."""
	ir, ih = installed
	sr, sh = staged
	for row in (ir, sr):
		require(row["hook_fingerprint_profile"] == "wikidebates-graph-hook-descriptions-v2"
			and row["unavailable_hook_descriptions"] == 0, "Incomplete hook profile")
		parts = row["runtime_parts"]
		require(set(parts) == set(original["runtime_parts"]) and
			all(parts[k] == v for k, v in original["runtime_parts"].items()
				if k != "hook_descriptions_sha256"), "Non-hook runtime difference")
	require((ir["runtime_sha256"], ir["maintenance_compatibility_sha256"],
		ir["runtime_parts"]["hook_descriptions_sha256"]) == expected,
		"Installed runtime differs from independently reviewed diagnostic")
	require(ih["raw"] == ih["mapped"] == ir["runtime_parts"]["hook_descriptions_sha256"]
		and ih["paths_mapped"] == 0 and sh["raw"] == sr["runtime_parts"]["hook_descriptions_sha256"],
		"Probe did not reproduce official hook fingerprint")
	names = sorted(set(ih["hooks"]) | set(sh["hooks"]))
	changed = [name for name in names if ih["hooks"].get(name, [None])[0] !=
		sh["hooks"].get(name, [None])[0]]
	unexplained = [name for name in names if
		ih["hooks"].get(name, [None])[0] != sh["hooks"].get(name, [None, None])[1]]
	print(json.dumps({"changed_hooks": changed, "unexplained_hooks": unexplained,
		"mapped_paths": sh["paths_mapped"]}), flush=True)
	require(changed and not unexplained and sh["paths_mapped"] > 0 and
		sh["mapped"] == ih["raw"], "Hook relocation not proven; retain current hold")
	return changed


def amend_record(transition, old, new, progress):
	transition["validate_progress"](progress, old)
	require(old["version"] == new["version"] == 2 and
		all(old[k] == new[k] for k in ("from", "to", "old", "predecessor")) and
		progress["phase"] == "revoked", "Only an unselected revoked v2 transition may be amended")
	transition["validate_manifest"](new)
	require(old["next"] != new["next"], "No changed approval")
	return progress | {"approval": transition["digest"](new)}


def main():
	os.umask(0o077)
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--apply", action="store_true", help="Ask for explicit approval after proof and resume")
	args = parser.parse_args()
	mw = Path("/home/users/webmaster/www/farm.wikidebates.org/w").resolve(strict=True)
	core = mw / "extensions/Wikidebates"
	state = Path.home() / "wd-graph-experiment-7e7eba0/state"
	active = Path.home() / "files/wikidebates-graph-reviews"
	old_plan = Path.home() / "files/wikidebates-graph-release-59adbddd"
	new_plan = old_plan.parent / (old_plan.name + "-installed-hooks")
	wrapper = mw / "maintenance/withFarmDeploymentLock.py"
	if "WD_FARM_DEPLOY_LOCK_FD" not in os.environ:
		os.execv(sys.executable, [sys.executable, str(wrapper), "--wait", "60", "--",
			sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
	helper = runpy.run_path(str(wrapper))
	require(os.environ.get("WD_FARM_DEPLOY_LOCK_MODE") == "exclusive", "Exclusive lock required")
	fd = helper["validate_inherited_lock"](helper["LOCK_DIR"], os.environ["WD_FARM_DEPLOY_LOCK_FD"], "exclusive")
	launcher = runpy.run_path(str(core / "maintenance/runArgumentGraphCampaign.py"))
	private, load, save = launcher["private_dir"], launcher["load"], launcher["save"]
	T = runpy.run_path(str(mw / "maintenance/GraphReleaseTransition.py"))
	I = runpy.run_path(str(mw / "maintenance/inspectGraphRelease.py"))
	D = I["D"]
	digest = T["digest"]
	for path in (state, active, old_plan):
		private(path)
	def git(root, *arguments):
		return subprocess.check_output(["git", "-C", str(root), *arguments], pass_fds=(fd,))
	require({"farm": git(mw, "rev-parse", "HEAD").decode().strip(),
		"core": git(core, "rev-parse", "HEAD").decode().strip()} == TO, "Unexpected installed pair")
	subprocess.run(["bash", str(mw / "maintenance/inspectFarmDeployment.sh")], cwd=mw, check=True, pass_fds=(fd,))
	manifest = T["validate_manifest"](T["private_read"](old_plan / "release.json", load))
	require(manifest["version"] == 2 and manifest["from"] == FROM and manifest["to"] == TO,
		"Unexpected original approval")
	progress = T["load_progress"](state, manifest, load)
	require(progress is not None and progress["phase"] == "revoked", "Original transition not at revoked phase")
	hold = T["private_read"](state / T["HOLD"], load, 1024)
	require(hold == {"version": 1, "id": progress["hold_id"]}, "Hold differs")
	require(launcher["pending_handoff"](state) is None, "A native handoff already exists")
	require(not T["exists"](new_plan), "A replacement plan already exists; preserve it and inspect its receipt")
	campaign = load(state / "campaign.json")
	obs = load(state / "release-observations/observation-wfqsfjtm/observations.json")
	require(obs["from"] == FROM and obs["to"] == TO and obs["active_review_digests"] == manifest["old"],
		"Original observation differs")
	reviews = {lang: T["private_read"](active / (lang + "-review.json"), load, 16384) for lang in LANGUAGES}
	staged_reviews = {lang: T["private_read"](old_plan / (lang + "-review.json"), load, 16384) for lang in LANGUAGES}
	for lang in LANGUAGES:
		for review in (reviews[lang], staged_reviews[lang]):
			launcher["validate_review"](review, lang, state, campaign)
		require(digest(reviews[lang]) == manifest["old"][lang] and
			digest(staged_reviews[lang]) == manifest["next"][lang], "Descriptor differs")
		require(launcher["reviewed_runtime_matches"](staged_reviews[lang], obs["observations"][lang]),
			"Original target approval does not bind observation")
		launcher["validate_handoff_pair"](reviews[lang], staged_reviews[lang], lang)
	logs = Path(tempfile.mkdtemp(prefix="hook-relocation-", dir=private(state / "deployment-runs")))
	print("PRIVATE_LOGS=" + str(logs), flush=True)
	probe = Path(__file__).resolve().with_name("InspectGraphHookRelocation.php")
	require(probe.is_file(), "Missing diagnostic PHP companion")
	tree = I["tree_files"](git(core, "ls-tree", "-r", "-z", TO["core"]))
	archive = logs / "core.tar"
	archive.write_bytes(git(core, "archive", "--format=tar", TO["core"]))
	def run(root, lang, label, with_probe):
		settings = campaign["binding"]["config"][lang]
		env = os.environ | {"MW_INSTALL_PATH": str(mw), "WD_GRAPH_BASE_SETTINGS": settings["base"],
			"WD_GRAPH_SERVER": settings["server"] or "", "WD_GRAPH_RELOCATION_ROOT": str(root),
			"WD_GRAPH_RELOCATION_CANONICAL": str(core)}
		command = ["php", "-d", "opcache.enable_cli=0"]
		if with_probe:
			command += [str(mw / "maintenance/run.php"), str(probe)]
		else:
			command += [str(root / "maintenance/RunArgumentGraphCampaign.php")]
		command += ["--conf", str(root / "maintenance/ArgumentGraphSettings.php"),
			"--language", lang, "--campaign-id", campaign["tokens"][lang], "--mode", "preflight",
			"--observe-review-installation"]
		for option in ("wiki", "server"):
			if settings.get(option):
				command += ["--" + option, settings[option]]
		log = logs / (lang + "-" + label + ".log")
		with log.open("xb") as out:
			result = subprocess.run(command, cwd=mw, env=env, stdout=out, stderr=subprocess.STDOUT,
				pass_fds=(fd,), timeout=180)
		require(result.returncode == 0, label + "/" + lang + " failed; inspect private log")
		raw = log.read_bytes()
		rows = D["structured_events"](raw, "preflight")
		require(len(rows) == 1, "Missing preflight")
		row = rows[0]
		I["check_installation"](launcher, reviews[lang], active / (lang + "-review.json"), row)
		require(row["reviewed_installation"]["checkpoint_state"] == "unsealed", "Both databases must be unsealed")
		if not with_probe:
			return row
		evidence = D["structured_events"](raw, "hook-relocation")
		require(len(evidence) == 1, "Diagnostic subclass did not execute")
		return row, evidence[0]
	evidence = {}
	with tempfile.TemporaryDirectory(prefix="core-", dir=logs) as tmp:
		stage = Path(tmp) / "checkout"
		stage.mkdir(mode=0o700)
		I["extract_candidate"](archive, stage, tree)
		for lang in LANGUAGES:
			# Standard preflight as well as a subclass which must reproduce it.
			standard = run(core, lang, "installed-official", False)
			installed = run(core, lang, "installed-probe", True)
			staged_official = run(stage, lang, "staged-official", False)
			staged = run(stage, lang, "staged-probe", True)
			I["stable_pair"](standard, installed[0])
			I["stable_pair"](staged_official, staged[0])
			changed = hook_equivalence(installed, staged, obs["observations"][lang], EXPECTED[lang])
			evidence[lang] = {"language": lang, "installed": I["stable_pair"](standard, installed[0]),
				"staged": I["stable_pair"](staged_official, staged[0]),
				"installed_hooks": installed[1], "staged_hooks": staged[1], "changed_hooks": changed}
			print("HOOK_RELOCATION_" + lang.upper() + "=PROVEN", flush=True)
	save(logs / "evidence.json", evidence)
	if not args.apply:
		print("RELOCATION=PROVEN_NOT_APPROVED", flush=True)
		return
	print("Exact reviewed #597 target unchanged; both seals unsealed; path-only proof complete.", flush=True)
	with open("/dev/tty", "w", encoding="utf-8") as tty:
		tty.write("Type APPROUVER-HOOKS to approve the installed FR/EN fingerprints: ")
	with open("/dev/tty", "r", encoding="utf-8") as tty:
		require(tty.readline().strip() == "APPROUVER-HOOKS", "Approval declined")
	# Preserve original approval and all provenance. Save replacement plan
	# and supersession receipt before atomically rebinding the revoked record.
	with T["campaign_lock"](state):
		require(T["load_progress"](state, manifest, load) == progress and
			T["private_read"](state / T["HOLD"], load, 1024) == hold and
			launcher["pending_handoff"](state) is None, "Transition changed")
		require(all(load(active / (lang + "-review.json")) == reviews[lang] for lang in LANGUAGES),
			"Active descriptors changed")
		new_plan.mkdir(mode=0o700)
		new_manifest = manifest | {"next": {}}
		for lang in LANGUAGES:
			old = staged_reviews[lang]
			runtime, compatibility, _ = EXPECTED[lang]
			approval = {"language": lang, "target": TO, "supersedes": digest(old),
				"operator_approval": "APPROUVER-HOOKS", "reason": "verified defining-file relocation",
				"evidence_sha256": digest(evidence[lang]), "original_review": manifest["next"][lang],
				"runtime": runtime, "compatibility": compatibility}
			web = approval | {"scope": "intended-web-deployment"}
			maintenance = approval | {"scope": "maintenance"}
			reader = approval | {"scope": "reader", "web_deployment_sha256": digest(web)}
			new = old | {"maintenance_runtime_sha256": runtime,
				"maintenance_compatibility_sha256": compatibility, "review_sha256": digest(maintenance),
				"web_deployment_sha256": digest(web), "reader_review_sha256": digest(reader)}
			launcher["validate_review"](new, lang, state, campaign)
			launcher["validate_handoff_pair"](reviews[lang], new, lang)
			for name, obj in (("review", new), ("maintenance-evidence", maintenance),
				("web-evidence", web), ("reader-evidence", reader)):
				save(new_plan / (lang + "-" + name + ".json"), obj)
			new_manifest["next"][lang] = digest(new)
		replacement = amend_record(T, manifest, new_manifest, progress)
		save(new_plan / "release.json", new_manifest)
		save(new_plan / "supersession.json", {"original_manifest": manifest, "new_manifest": new_manifest,
			"original_progress": progress, "replacement_progress": replacement,
			"evidence_sha256": digest(evidence), "evidence_directory": str(logs)})
		save(state / T["PROGRESS"], replacement)
	print("APPROVAL=SUPERSEDED_WITH_HOLD_PRESERVED", flush=True)
	# The unchanged official coordinator independently rechecks actual runtime,
	# performs native bootstrap, bounded maintenance, HTTP and hold release.
	sys.exit(subprocess.run([sys.executable, str(mw / "maintenance/deployCompatibleGraphRelease.py"),
		"--target", TO["farm"], "--review-plan", str(new_plan / "release.json"),
		"--apply-reviewed-compatible-release"], cwd=mw, pass_fds=(fd,)).returncode)


if __name__ == "__main__":
	try:
		main()
	except (RuntimeError, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
		print("STOP: " + (type(error).__name__ if isinstance(error, subprocess.SubprocessError) else str(error)),
			file=sys.stderr, flush=True)
		sys.exit(1)
