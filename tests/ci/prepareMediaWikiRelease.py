#!/usr/bin/env python3
"""Build a same-series release candidate in disposable, trusted-main CI.

No upstream code or Composer plugins/scripts run while preparing a candidate.
Production is never accessed. The normal Farm coordinator owns the merge.
"""
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

FARM = "wikidebates/wikidebates-mediawiki-farm"
FARM_URL = "https://github.com/" + FARM + ".git"
UPSTREAM = "https://github.com/wikimedia/mediawiki.git"
VENDOR = "https://github.com/wikimedia/mediawiki-vendor.git"
SERIES = "1.43"
PREFIX = "auto-mediawiki/"
VERSION = re.compile(r"1\.43\.(0|[1-9][0-9]*)")
SHA = re.compile(r"[0-9a-f]{40}")


def require(condition, message):
	if not condition:
		raise RuntimeError(message)


def git(*args, cwd=None, data=None, env=None):
	return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "--literal-pathspecs", *args],
		cwd=cwd, input=data, stdout=subprocess.PIPE, check=True, env=env).stdout


def string(*args, **kwargs):
	return git(*args, **kwargs).decode().strip()


def gh(*args):
	return json.loads(subprocess.check_output(["gh", "api", *args], text=True))


def version(text):
	match = re.search(r"define\(\s*['\"]MW_VERSION['\"]\s*,\s*['\"]([^'\"]+)['\"]", text)
	require(match and VERSION.fullmatch(match[1]), "Installed MediaWiki is outside the configured stable series")
	return match[1]


def stable_tags(refs):
	tags = {}
	for line in refs.splitlines():
		sha, ref = line.split("\t")
		tag = ref.removeprefix("refs/tags/")
		if VERSION.fullmatch(tag) and SHA.fullmatch(sha):
			require(tag not in tags, "Duplicate stable tag")
			tags[tag] = sha
	require(tags, "No stable MediaWiki 1.43 tags returned")
	return tags


def patch_number(tag):
	require(VERSION.fullmatch(tag), "Not a stable MediaWiki 1.43 release")
	return int(tag.rsplit(".", 1)[1])


def output(**values):
	with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
		for key, value in values.items():
			require("\n" not in str(value), "Multiline workflow output")
			out.write(f"{key}={value}\n")


def pulls():
	return [pr for page in gh(f"repos/{FARM}/pulls?state=open&base=main&per_page=100",
		"--paginate", "--slurp") for pr in page]


def identity(ref):
	match = re.fullmatch(PREFIX + r"(1\.43\.(?:0|[1-9][0-9]*))-([0-9a-f]{40})-([0-9a-f]{40})", ref)
	return match.groups() if match else None


def discover(rehearsal=False):
	base = string("rev-parse", "HEAD")
	current = version(Path("includes/Defines.php").read_text())
	tags = stable_tags(string("ls-remote", "--tags", "--refs", UPSTREAM, "refs/tags/1.43.*"))
	require(current in tags, "Installed version lacks an official stable tag")
	target = max(tags, key=patch_number)
	require(patch_number(target) >= patch_number(current), "Official release list regressed")
	output(base=base, current=current, target=target, old_tag=tags[current], new_tag=tags[target])
	if target == current:
		output(build="false")
		return
	if rehearsal:
		output(build="true")
		return
	for pr in pulls():
		parsed = identity(pr["head"]["ref"])
		if parsed and parsed[:2] == (target, base) and pr["head"]["repo"]["full_name"] == FARM:
			output(build="false", pr=pr["number"])
			return
	output(build="true")


def tree_entry(ref, path):
	raw = git("ls-tree", "-z", ref, "--", path)
	if not raw:
		return None
	meta, actual = raw.rstrip(b"\0").decode().split("\t", 1)
	require(actual == path, "Unexpected tree entry")
	mode, kind, sha = meta.split()
	return mode, sha


def changes(old, new):
	fields = git("diff", "--raw", "--no-abbrev", "--no-renames", "-z", old, new).split(b"\0")
	require(fields[-1] == b"" and len(fields) % 2 == 1, "Invalid Git diff inventory")
	for i in range(0, len(fields) - 1, 2):
		a, b, before, after, status = fields[i].decode().removeprefix(":").split()
		yield fields[i + 1].decode(), a, b, before, after


def regular_paths(delta):
	paths = []
	for path, a, b, _, _ in delta:
		if "160000" in (a, b):
			require(a == b == "160000" or (a == "000000" or b == "000000"), "Gitlink type change: " + path)
			continue
		require(not path.startswith((".github/", "tests/ci/", "extensions/", "skins/", "vendor/"))
			and path not in (".gitmodules", ".gitattributes", "composer.lock", "composer.local.json"),
			"Upstream change overlaps protected Farm paths: " + path)
		require(a in ("000000", "100644", "100755") and b in ("000000", "100644", "100755"),
			"Review unusual file type: " + path)
		paths.append(path)
	return paths


def release_version(value):
	"""Parse only unambiguous exact stable package versions, never Composer ranges."""
	if not isinstance(value, str):
		return None
	match = re.fullmatch(r"v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value)
	return tuple(map(int, match.groups())) if match else None


def independent_version_decision(before, local, after):
	"""Reconcile trusted same-major forward releases, not private or range overrides."""
	versions = [release_version(value) for value in (before, local, after)]
	if not all(versions) or versions[0][0] == 0 or len({v[0] for v in versions}) != 1:
		return None
	old, current, new = versions
	if old < current < new:
		return "advance"
	if old < new < current:
		return "keep"
	return None


def matching_official_package(existing, old, new):
	"""A different pin must still identify the same upstream source repository."""
	if not all(isinstance(item, dict) for item in (existing, old, new)):
		return False
	return (
		existing.get("name") == old.get("name") == new.get("name")
		and all(isinstance(item.get("source"), dict) for item in (existing, old, new))
		and all(item["source"].get("type") == "git" for item in (existing, old, new))
		and existing["source"].get("url") == old["source"].get("url") == new["source"].get("url")
		and all(SHA.fullmatch(item["source"].get("reference", "")) for item in (existing, old, new))
	)


def merge_manifest(farm, old, new):
	"""Merge independent constraint changes, never upstream configuration or scripts."""
	require(all(isinstance(value, dict) for value in (farm, old, new)),
		"Expected Composer manifest objects")
	updates = []
	for section in sorted(old.keys() | new.keys()):
		if old.get(section) == new.get(section) and (section in old) == (section in new):
			continue
		require(section in ("require", "require-dev"), "Review upstream Composer section: " + section)
		before, after, local = old.get(section), new.get(section), farm.get(section)
		require(all(isinstance(value, dict) for value in (before, after, local)),
			"Review changed Composer requirement section: " + section)
		require(before.keys() == after.keys(), "Upstream Composer requirement addition/removal requires review")
		for name in sorted(before):
			if before[name] == after[name]:
				continue
			require(isinstance(before[name], str) and isinstance(after[name], str),
				"Review non-string Composer constraint: " + name)
			if local.get(name) == after[name]:
				continue
			if local.get(name) == before[name]:
				updates.append((section, name, after[name]))
				continue
			decision = independent_version_decision(before[name], local.get(name), after[name])
			require(decision is not None, "Independent Composer constraint requires review: " + name)
			if decision == "advance":
				updates.append((section, name, after[name]))
			# Keep already-newer compatible pins unchanged until an official release overtakes them.
	# Do not partially mutate the Farm manifest if a later conflict is found.
	for section, name, constraint in updates:
		farm[section][name] = constraint
	return updates


def apply_core(old, new, delta):
	paths = regular_paths(delta)
	updates = []
	require("includes/Defines.php" in paths, "Missing official version change")
	if "composer.json" in paths:
		paths.remove("composer.json")
		path = Path("composer.json")
		original = path.read_text()
		farm = json.loads(original)
		updates = merge_manifest(farm,
			json.loads(git("show", old + ":composer.json")),
			json.loads(git("show", new + ":composer.json")))
		if updates:
			# Preserve the existing Composer-generated four-space JSON layout.
			path.write_text(json.dumps(farm, ensure_ascii=False, indent=4) + "\n")
			git("add", "composer.json")
		for section, name, constraint in updates:
			print(f"Composer {section}/{name}: {constraint}")
	patch = git("diff", "--binary", "--full-index", "--no-renames", old, new, "--", *paths)
	git("apply", "--index", "--3way", "-", data=patch)
	return updates


def records(lock):
	packages = lock["packages"]
	result = {p["name"]: p for p in packages}
	require(len(result) == len(packages), "Duplicate Composer lock records")
	return result


def merge_lock(farm, old, new, new_hash):
	"""Use official exact records, not an unconstrained Composer update."""
	before, after, existing = records(old), records(new), records(farm)
	require(before.keys() == after.keys(), "Upstream vendor package addition/removal requires review")
	changed = []
	for name, candidate in after.items():
		if candidate == before[name] or name not in existing:
			continue
		if existing[name] == candidate:
			continue
		if existing[name] != before[name]:
			decision = independent_version_decision(before[name].get("version"),
				existing[name].get("version"), candidate.get("version"))
			require(decision is not None and matching_official_package(existing[name], before[name], candidate),
				"Independent Composer version requires review: " + name)
			if decision == "keep":
				continue
		existing[name] = candidate
		changed.append(name)
	farm["packages"] = [existing[p["name"]] for p in farm["packages"]]
	farm["content-hash"] = new_hash
	return changed


def local_composer_requirements():
	"""Protect local Composer requirements omitted by --no-plugins resolution."""
	path = Path("composer.local.json")
	if not path.is_file():
		return set()
	manifest = json.loads(path.read_text())
	require(isinstance(manifest, dict), "Invalid local Composer manifest")
	names = set()
	for section in ("require", "require-dev"):
		values = manifest.get(section, {})
		require(isinstance(values, dict), "Invalid local Composer requirement section: " + section)
		names.update(values)
	return names


def refresh_dev_lock(lock_path, manifest_updates):
	"""Resolve only exact upstream dev pins; keep the official production lock immutable.

	Composer is allowed to resolve metadata but cannot install packages,
	execute scripts/plugins, or modify unrelated lock records.
	"""
	target = {name: constraint for section, name, constraint in manifest_updates if section == "require-dev"}
	if not target:
		return []
	before = json.loads(lock_path.read_text())
	previous = records({"packages": before["packages-dev"]})
	require(target.keys() <= previous.keys(), "Official dev dependency missing from Farm lock")
	subprocess.run(["composer", "update", *sorted(target),
		"--no-install", "--minimal-changes", "--no-interaction", "--no-progress",
		"--no-plugins", "--no-scripts", "--no-audit"], check=True)
	after = json.loads(lock_path.read_text())
	require(before.keys() == after.keys(), "Composer modified lock section inventory")
	for section in before:
		if section not in ("packages", "packages-dev"):
			require(before[section] == after[section],
				"Composer modified protected lock section: " + section)
	production_before = records(before)
	production_after = records(after)
	require(production_after.keys() <= production_before.keys(),
		"Composer added an unreviewed production dependency")
	for name, record in production_after.items():
		require(record == production_before[name],
			"Composer modified protected production dependency: " + name)
	removed = production_before.keys() - production_after.keys()
	manifest = json.loads(Path("composer.json").read_text())
	local_requirements = local_composer_requirements()
	active_requirements = set(manifest.get("require", {})) | set(manifest.get("require-dev", {}))
	for package in after["packages"] + after["packages-dev"]:
		active_requirements.update(package.get("require", {}).keys())
	for name in removed:
		if name in local_requirements:
			# --no-plugins cannot see composer.local.json's merge-plugin requirements.
			# Restore the *unchanged* existing package, never resolve a new version.
			production_after[name] = production_before[name]
			continue
		require(name not in active_requirements,
			"Composer removed a required production dependency: " + name)
	if removed & local_requirements:
		after["packages"] = [production_after[p["name"]] for p in before["packages"]
			if p["name"] in production_after]
		lock_path.write_text(json.dumps(after, ensure_ascii=False, indent=4) + "\\n")
	current = records({"packages": after["packages-dev"]})
	require(previous.keys() == current.keys(), "Composer modified dev package inventory")
	for name, record in previous.items():
		if name not in target:
			require(current[name] == record, "Composer modified unrelated dev dependency: " + name)
	for name, constraint in target.items():
		require(current[name]["version"] == constraint, "Composer selected an unapproved dev version: " + name)
	return sorted(target)


def read_remote_objects(url, shas, filename=None):
	with tempfile.TemporaryDirectory() as directory:
		git("init", "--bare", "-q", cwd=directory)
		git("fetch", "--no-tags", "--depth=1000" if filename is None else "--depth=1", url,
			*dict.fromkeys(shas), cwd=directory)
		if filename is not None:
			return [json.loads(git("show", sha + ":" + filename, cwd=directory)) for sha in shas]
		a, b = shas
		for left, right, result in ((a, b, "advance"), (b, a, "keep")):
			check = subprocess.run(["git", "merge-base", "--is-ancestor", left, right], cwd=directory)
			if check.returncode == 0:
				return result
			require(check.returncode == 1, "Cannot verify official gitlink ancestry")
		raise RuntimeError("Diverged or unproven official gitlink ancestry")


def composer_hash(path):
	composer = shutil.which("composer")
	require(composer, "Composer executable unavailable")
	# setup-php can install an extensionless Composer PHAR. PHP's phar://
	# wrapper requires a recognized archive suffix when opening by pathname.
	# Use Composer's own hashing implementation, not a local imitation.
	with tempfile.TemporaryDirectory() as directory:
		archive = Path(directory) / "composer.phar"
		shutil.copyfile(Path(composer).resolve(), archive)
		result = subprocess.check_output(["php", "-r",
			'require "phar://" . $argv[1] . "/vendor/autoload.php"; '
			'echo \\Composer\\Package\\Locker::getContentHash(file_get_contents($argv[2]));',
			str(archive), str(path)], text=True).strip()
	require(re.fullmatch(r"[0-9a-f]{32}", result), "Invalid Composer content hash")
	return result


def official_url(path, url, branch):
	if branch != "REL1_43" or not re.fullmatch(r"(extensions|skins)/[A-Za-z0-9_-]+", path):
		return False
	kind, name = path.split("/")
	return url in (f"https://github.com/wikimedia/mediawiki-{kind}-{name}.git",
		f"https://github.com/wikimedia/mediawiki-{kind}-{name}",
		f"https://gerrit.wikimedia.org/r/mediawiki/{kind}/{name}",
		f"https://gerrit.wikimedia.org/r/mediawiki/{kind}/{name}.git")


def update_gitlinks(delta, base):
	config = {}
	for line in string("config", "--file", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$").splitlines():
		key, path = line.split(None, 1)
		config[path] = key.removesuffix(".path")
	report = []
	for path, a, b, _, target in delta:
		if "160000" not in (a, b) or path == "vendor":
			continue
		pin = tree_entry(base, path)
		if pin is None or pin[0] != "160000" or path not in config:
			report.append(f"{path}: not installed as an upstream gitlink; unchanged")
			continue
		key = config[path]
		url = string("config", "--file", ".gitmodules", "--get", key + ".url")
		branch = subprocess.run(["git", "config", "--file", ".gitmodules", "--get", key + ".branch"],
			stdout=subprocess.PIPE, text=True).stdout.strip()
		if not official_url(path, url, branch):
			report.append(f"{path}: custom or separately managed pin preserved")
			continue
		require(b == "160000", "Upstream removed installed gitlink: " + path)
		if pin[1] == target:
			continue
		decision = read_remote_objects(url, [pin[1], target])
		if decision == "advance":
			git("update-index", "--cacheinfo", "160000", target, path)
		report.append(f"{path}: {decision} {target}")
	return report


def prepare():
	current, target, base, old_tag, new_tag = (os.environ[k] for k in ("CURRENT", "TARGET", "BASE", "OLD_TAG", "NEW_TAG"))
	require(patch_number(target) > patch_number(current), "Not a forward patch release")
	require(string("rev-parse", "HEAD") == base and not string("status", "--porcelain", "--untracked-files=no"),
		"Expected clean exact Farm base")
	lock_path = Path("composer.lock")
	lock = json.loads(lock_path.read_text())
	require(lock["content-hash"] == composer_hash(Path("composer.json")), "Existing Composer lock is stale")
	git("fetch", "--no-tags", "--depth=1000", UPSTREAM,
		f"refs/tags/{current}:refs/wd-upstream/old", f"refs/tags/{target}:refs/wd-upstream/new")
	for ref, expected in (("old", old_tag), ("new", new_tag)):
		require(SHA.fullmatch(expected) and string("rev-parse", "refs/wd-upstream/" + ref) == expected,
			"Official tag moved during detection")
	old, new = (string("rev-parse", f"refs/wd-upstream/{ref}^{{commit}}") for ref in ("old", "new"))
	require(version(git("show", old + ":includes/Defines.php").decode()) == current, "Old tag/version mismatch")
	require(version(git("show", new + ":includes/Defines.php").decode()) == target, "New tag/version mismatch")
	git("merge-base", "--is-ancestor", old, new)
	delta = list(changes(old, new))
	manifest_updates = apply_core(old, new, delta)
	require(version(Path("includes/Defines.php").read_text()) == target, "Candidate version mismatch")
	vendor_pins = [tree_entry(ref, "vendor") for ref in (old, new)]
	require(all(entry and entry[0] == "160000" for entry in vendor_pins), "Official vendor gitlink missing")
	old_lock, new_lock = read_remote_objects(VENDOR, [entry[1] for entry in vendor_pins], "composer.lock")
	updated = merge_lock(lock, old_lock, new_lock, composer_hash(Path("composer.json")))
	# Preserve the Farm's existing generated Composer lock formatting.
	lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=4) + "\n")
	dev_updated = refresh_dev_lock(lock_path, manifest_updates)
	git("add", "composer.lock")
	report = update_gitlinks(delta, base)
	git("diff", "--cached", "--check")
	subprocess.run(["composer", "validate", "--no-check-all", "--no-check-publish", "--no-plugins", "--no-scripts"],
		check=True)
	subprocess.run(["composer", "install", "--dry-run", "--no-interaction", "--no-progress", "--no-plugins", "--no-scripts"],
		check=True)
	git("-c", "user.name=Wikidebates release automation", "-c", "user.email=wikidebates-release@users.noreply.github.com",
		"commit", "-m", f"Update MediaWiki {current} to {target}")
	require(not string("status", "--porcelain", "--untracked-files=no"), "Unstaged candidate changes")
	tree = string("rev-parse", "HEAD^{tree}")
	branch = f"{PREFIX}{target}-{base}-{tree}"
	manifest = {"base": base, "current": current, "target": target, "branch": branch,
		"tree": tree, "old": old, "new": new, "packages": updated, "dev_packages": dev_updated, "gitlinks": report}
	Path(os.environ["RUNNER_TEMP"], "wd-mediawiki-candidate.json").write_text(json.dumps(manifest, indent=2))
	output(branch=branch)
	print(json.dumps(manifest, indent=2))


def publish():
	data = json.loads(Path(os.environ["RUNNER_TEMP"], "wd-mediawiki-candidate.json").read_text())
	base, branch, target = (data[key] for key in ("base", "branch", "target"))
	require(identity(branch) == (target, base, string("rev-parse", "HEAD^{tree}"))
		and string("rev-parse", "HEAD^") == base, "Prepared candidate identity changed")
	require(gh(f"repos/{FARM}/branches/main")["commit"]["sha"] == base, "Farm main advanced; regenerate")
	# Only the trusted publication step receives the installation token. Never
	# pass it to the upstream fetch or to Composer, and never persist it in Git.
	ref = "refs/heads/" + branch
	remote = string("ls-remote", "--heads", FARM_URL, ref)
	if not remote:
		env = {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
			"GIT_CONFIG_VALUE_0": "AUTHORIZATION: basic " +
				base64.b64encode(("x-access-token:" + os.environ["GH_TOKEN"]).encode()).decode()}
		git("push", FARM_URL, "HEAD:" + ref, env=env)
	else:
		sha = remote.split("\t")[0]
		commit = gh(f"repos/{FARM}/git/commits/{sha}")
		require(commit["tree"]["sha"] == data["tree"] and [p["sha"] for p in commit["parents"]] == [base],
			"Existing immutable release branch has a different identity")
	existing = gh(f"repos/{FARM}/pulls?state=all&head=wikidebates:{branch}&base=main&per_page=100")
	if existing:
		require(len(existing) == 1 and existing[0]["state"] == "open", "Release PR was explicitly closed; review required")
		pr = existing[0]
	else:
		require(gh(f"repos/{FARM}/branches/main")["commit"]["sha"] == base, "Farm main advanced before PR creation")
		body = ("Automated stable MediaWiki 1.43 patch release. Exact official delta, "
			"three-way application preserving Farm customizations, exact vendor lock records and "
			"fast-forward-only official gitlinks. Private/custom forks are preserved and audited separately.\n\n"
			f"Official comparison: https://github.com/wikimedia/mediawiki/compare/{data['old']}...{data['new']}\n"
			f"Farm base: {base}\nTree: {data['tree']}\n"
			"Composer updates: " + ", ".join(data["packages"]) + "\n\n" + "\n".join(data["gitlinks"]) +
			"\n\nThe protected coordinator merges only after the exact public CI checks succeed. "
			"Production still requires private-skin and graph-runtime review, with the normal deployment lock.")
		pr = gh(f"repos/{FARM}/pulls", "-X", "POST", "-f", f"title=MediaWiki {target} — stable patch update",
			"-f", f"head={branch}", "-f", "base=main", "-f", "body=" + body)
	output(pr=pr["number"])
	bot = os.environ["APP_SLUG"] + "[bot]"
	for previous in pulls():
		parsed = identity(previous["head"]["ref"])
		if previous["number"] != pr["number"] and parsed and previous["user"]["login"] == bot:
			gh(f"repos/{FARM}/pulls/{previous['number']}", "-X", "PATCH", "-f", "state=closed")


if __name__ == "__main__":
	require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_REPOSITORY") == FARM,
		"Run only in canonical disposable Farm CI")
	action = sys.argv[1]
	if action in ("discover-rehearsal", "prepare-rehearsal"):
		require(os.environ.get("GITHUB_EVENT_NAME") == "pull_request"
			and not os.environ.get("GH_TOKEN"), "Rehearsal must be unprivileged pull request CI")
		if action == "discover-rehearsal":
			discover(rehearsal=True)
		else:
			prepare()
	else:
		require(os.environ.get("GITHUB_REF") == "refs/heads/main", "Run publication only on trusted Farm main")
		{"discover": discover, "prepare": prepare, "publish": publish}[action]()
