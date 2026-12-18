from pathlib import Path
import argparse, getpass, hashlib, json, os, runpy, shutil, subprocess, sys, tempfile, time

os.umask(0o077)
parser = argparse.ArgumentParser(description="Explicit, narrowly scoped PHP 8.4.28 to 8.4.29 graph recovery")
parser.add_argument("--resume", type=Path, help="Reuse an already approved private repair folder")
args = parser.parse_args()
mw = Path.cwd().resolve()
core = mw / "extensions/Wikidebates"
maint = core / "maintenance"
home = Path.home()
state = home / "wd-graph-experiment-7e7eba0/state"
updates = home / "files/wikidebates-updates"
reviews = home / "files/wikidebates-graph-reviews"
langs = ("fr", "en")
oldphp, newphp, mwversion = "8.4.28", "8.4.29", "1.43.14"
L = runpy.run_path(str(maint / "runArgumentGraphCampaign.py"))
I = runpy.run_path(str(mw / "maintenance/inspectGraphRelease.py"))
D = runpy.run_path(str(mw / "maintenance/deployCompatibleGraphRelease.py"))
T = runpy.run_path(str(mw / "maintenance/GraphReleaseTransition.py"))
U = runpy.run_path(str(mw / "maintenance/updateWikidebates.py"))
H = runpy.run_path(str(mw / "maintenance/withFarmDeploymentLock.py"))
require = D["require"]
load, save = L["load"], L["save"]
require(mw == D["PRODUCTION"], "Unexpected MediaWiki installation")
require(os.environ.get("WD_FARM_DEPLOY_LOCK_MODE") == "exclusive", "Exclusive lock required")
fd = H["validate_inherited_lock"](H["LOCK_DIR"], os.environ["WD_FARM_DEPLOY_LOCK_FD"], "exclusive")
for p in (state, updates, reviews):
    L["private_dir"](p)
for p in (state / "deployment-review-hold.json", state / "deployment-release-progress.json", updates / "pending.json"):
    require(not os.path.lexists(p), "Existing transition: " + p.name)
intent_path = state / "review-handoff.json"
if args.resume:
    folder = args.resume.absolute()
    require(folder.parent == updates and folder.name.startswith("php-runtime-" + newphp + "-"),
            "Expected an exact private repair folder")
    require(folder.is_dir() and not folder.is_symlink(), "Missing private repair folder")
    L["private_dir"](folder)
else:
    require(not os.path.lexists(intent_path), "Existing handoff; resume the recorded approval, do not restart")
    folder = Path(tempfile.mkdtemp(prefix="php-runtime-" + newphp + "-", dir=updates))
print("PRIVATE_REPAIR=" + str(folder), flush=True)

def run(label, cmd, env=None):
    r = subprocess.run(cmd, cwd=mw, env=env, pass_fds=(fd,),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    with tempfile.NamedTemporaryFile(prefix=label + "-", suffix=".log", dir=folder, delete=False) as log:
        log.write(r.stdout)
    require(r.returncode == 0, label + " failed; private log retained")
    return r.stdout

php = shutil.which("php")
require(php is not None, "PHP missing")
require(run("php-version", [php, "-r", "echo PHP_VERSION;"]).decode() == newphp,
        "Expected exact PHP " + newphp)
run("git-check", ["bash", str(mw / "maintenance/inspectFarmDeployment.sh")])
def pair():
    return {key: subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"],
            text=True, pass_fds=(fd,)).strip() for key, repo in (("farm", mw), ("core", core))}
pins = pair()
print("GIT_PAIR=" + json.dumps(pins), flush=True)
plan = load(state / "campaign.json")
require(plan["binding"]["mediawiki"] == str(mw), "Campaign checkout differs")
paths = {lang: reviews / (lang + "-review.json") for lang in langs}
active = {lang: load(paths[lang]) for lang in langs}
old = active if not args.resume else {lang: load(folder / (lang + "-previous.json")) for lang in langs}
config = U["file_hashes"](mw, U["CONFIGS"])
prior, drift = {}, set()

for lang in langs:
    L["validate_review"](old[lang], lang, state, plan)
    for p in sorted(updates.glob("*/evidence.json"), reverse=True):
        try:
            r = T["private_read"](p, load, 1024 * 1024)
            ev = r["reviews"][lang]
            candidate = r["target"][lang]
            if not all(T["digest"](ev[k]) == old[lang][field] for k, field in (
                ("maintenance", "review_sha256"), ("web", "web_deployment_sha256"),
                ("reader", "reader_review_sha256"))):
                continue
            if ev["maintenance"]["candidate"] != candidate or not L["reviewed_runtime_matches"](old[lang], candidate):
                continue
            require(ev["maintenance"]["to"] == pins, "Approved Git pair differs")
            require(ev["maintenance"]["configuration"] == r["configuration"], "Config proof differs")
            drift.update(k for k in config if config[k] != r["configuration"].get(k))
            prior[lang] = candidate
            break
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            continue
    require(lang in prior, "No authenticated prior runtime for " + lang)
require(drift <= {"LocalSettings_fr.php", "LocalSettings_en.php"},
        "Unexpected configuration changes; no handoff")
print("CONFIG_CHANGED_SINCE_APPROVAL=" + json.dumps(sorted(drift)), flush=True)

def version_digest(version, lang):
    values = (mwversion, version, lang, "wikidebates-argument-map-v3")
    wire = "a:4:{" + "".join('i:%d;s:%d:"%s";' % (i, len(x), x)
                            for i, x in enumerate(values)) + "}"
    return hashlib.sha256(wire.encode("ascii")).hexdigest()

base = [sys.executable, str(maint / "runArgumentGraphCampaign.py"),
        "--mediawiki", str(mw), "--directory", str(state), "--php", php,
        "--mode", "maintain-reviewed"]
selectors = {}
for lang in langs:
    s = plan["binding"]["config"][lang]
    base += ["--" + lang + "-config", s["base"], "--" + lang + "-review", str(paths[lang])]
    selectors[lang] = []
    for key in ("wiki", "server"):
        if s[key] is not None:
            base += ["--" + lang + "-" + key, s[key]]
            selectors[lang] += ["--" + key, s[key]]

def observe(lang, phase, no_opcache=False):
    s = plan["binding"]["config"][lang]
    env = os.environ | {"MW_INSTALL_PATH": str(mw), "WD_GRAPH_BASE_SETTINGS": s["base"],
                        "WD_GRAPH_SERVER": s["server"] or ""}
    raw = run(phase + "-" + lang, [php] + (["-d", "opcache.enable_cli=0"] if no_opcache else []) +
              [str(maint / "RunArgumentGraphCampaign.php"), "--conf", str(maint / "ArgumentGraphSettings.php"),
               "--language", lang, "--campaign-id", plan["tokens"][lang], "--mode", "preflight",
               "--observe-review-installation"] + selectors[lang], env)
    rows = D["structured_events"](raw, "preflight")
    require(len(rows) == 1, "Missing preflight " + lang)
    I["check_installation"](L, load(paths[lang]), paths[lang], rows[0])
    return rows[0]

def api(lang, label, params):
    cmd = ["curl", "-fsS", "--max-time", "25", "--proto", "=https",
           "--header", "Cache-Control: no-cache", "--get",
           "https://" + lang + ".wikidebates.org/w/api.php"]
    for k, v in ({"format": "json", "formatversion": "2", "maxage": "0", "smaxage": "0",
                  "curtimestamp": "1"} | params).items():
        cmd += ["--data-urlencode", k + "=" + str(v)]
    return json.loads(run(label + "-" + lang, cmd))

def web_version(lang, phase):
    g = api(lang, phase, {"action": "query", "meta": "siteinfo", "siprop": "general"})["query"]["general"]
    require(g.get("generator") == "MediaWiki " + mwversion and g.get("phpversion") == newphp
            and g.get("phpsapi") == "fpm-fcgi", "Unexpected HTTP runtime: " + lang)
    return {k: g[k] for k in ("generator", "phpversion", "phpsapi")}

target, web = {}, {}
for lang in langs:
    target[lang] = I["stable_pair"](observe(lang, "preflight-normal"), observe(lang, "preflight-no-opcache", True))
    a, b = prior[lang]["runtime_parts"], target[lang]["runtime_parts"]
    require(set(a) == set(b) and {k for k in a if a[k] != b[k]} == {"versions_sha256"},
            "Other runtime component changed: " + lang)
    require(a["versions_sha256"] == version_digest(oldphp, lang) and
            b["versions_sha256"] == version_digest(newphp, lang),
            "Not the exact approved PHP patch transition: " + lang)
    web[lang] = web_version(lang, "web-before")
    print(lang + ": EXACT_PHP_PATCH_ONLY; CLI_AND_FPM=8.4.29", flush=True)

if not args.resume:
    print("Review the Git pair and any changed language config files before approving.", flush=True)
    if drift:
        print("Only approve if these are intentional, previously approved scope/config changes.", flush=True)
    print("Type APPROUVER-PHP-8.4.29 to authorize the exact maintenance AND web/reader transition:", flush=True)
    with open("/dev/tty", "r") as tty:
        require(tty.readline().strip() == "APPROUVER-PHP-8.4.29", "Not approved; no active changes")
    require(pair() == pins and U["file_hashes"](mw, U["CONFIGS"]) == config
            and all(load(paths[x]) == old[x] for x in langs), "Inputs changed during review")
    for lang in langs:
        again = I["stable_pair"](observe(lang, "confirm-normal"), observe(lang, "confirm-no-opcache", True))
        require(again == target[lang] and web_version(lang, "web-confirm") == web[lang],
                "Runtime changed during review: " + lang)

    next_review, evidence = {}, {}
    for lang in langs:
        ev = {"language": lang, "from": pins, "to": pins, "old": T["digest"](old[lang]),
              "configuration": config, "candidate": target[lang], "predecessor": prior[lang],
              "php_from": oldphp, "php_to": newphp, "operator": getpass.getuser(),
              "approved_at": int(time.time()), "scope": "explicit reviewed PHP-only security update"}
        w = ev | {"kind": "web", "http_runtime": web[lang], "previous_web": old[lang]["web_deployment_sha256"]}
        reader = ev | {"kind": "reader", "web_deployment_sha256": T["digest"](w),
                       "previous_reader": old[lang]["reader_review_sha256"]}
        next_review[lang] = old[lang] | {"maintenance_runtime_sha256": target[lang]["runtime_sha256"],
            "maintenance_compatibility_sha256": target[lang]["maintenance_compatibility_sha256"],
            "review_sha256": T["digest"](ev), "web_deployment_sha256": T["digest"](w),
            "reader_review_sha256": T["digest"](reader)}
        L["validate_review"](next_review[lang], lang, state, plan)
        L["validate_handoff_pair"](old[lang], next_review[lang], lang)
        save(folder / (lang + "-previous.json"), old[lang])
        save(folder / (lang + "-review.json"), next_review[lang])
        evidence[lang] = {"maintenance": ev, "web": w, "reader": reader}
    save(folder / "evidence.json", {"configuration": config, "before": prior, "target": target, "reviews": evidence})
    print("APPROVAL_SAVED=" + str(folder), flush=True)
else:
    record = T["private_read"](folder / "evidence.json", load, 1024 * 1024)
    require(record["configuration"] == config and record["before"] == prior, "Recorded predecessor/config differs")
    next_review = {lang: load(folder / (lang + "-review.json")) for lang in langs}
    for lang in langs:
        ev = record["reviews"][lang]
        approved = record["target"][lang]
        L["validate_review"](next_review[lang], lang, state, plan)
        L["validate_handoff_pair"](old[lang], next_review[lang], lang)
        require(all(T["digest"](ev[k]) == next_review[lang][field] for k, field in (
            ("maintenance", "review_sha256"), ("web", "web_deployment_sha256"),
            ("reader", "reader_review_sha256"))), "Stored approval differs")
        require(ev["maintenance"]["candidate"] == approved and ev["maintenance"]["to"] == pins
                and ev["maintenance"]["configuration"] == config
                and ev["maintenance"]["old"] == T["digest"](old[lang])
                and ev["maintenance"]["php_from"] == oldphp and ev["maintenance"]["php_to"] == newphp
                and ev["web"]["http_runtime"] == web[lang]
                and L["reviewed_runtime_matches"](next_review[lang], target[lang]),
                "Approved patch transition differs")
        require(all(approved[k] == target[lang][k] for k in (
            "runtime_sha256", "maintenance_compatibility_sha256", "runtime_parts", "database_sha256")),
                "Current runtime differs from approval")
        require(active[lang] in (old[lang], next_review[lang]), "Active review outside approved endpoints")
    print("APPROVAL_RESUMED=" + str(folder), flush=True)
positive = base + ["--reviewed-checkpoint-seconds", "300", *D["MAINTENANCE_OPTIONS"]]
if os.path.lexists(intent_path):
    intent = L["pending_handoff"](state)
    require(intent.get("selection") == "forward" and set(intent["wikis"]) == set(langs), "Another handoff pending")
    for lang in langs:
        require(intent["wikis"][lang] == {"active_path": str(paths[lang]), "old": old[lang],
                                        "new": next_review[lang]}, "Pending handoff differs")
    raw = run("resume-select", positive + ["--confirm", "select-reviewed-graph-handoff",
                                          "--select-review-handoff", "forward"])
elif all(load(paths[x]) == old[x] for x in langs):
    rev = run("revoke", base + ["--reviewed-checkpoint-seconds", "0", "--confirm", "revoke-reviewed-graph"])
    require(D["revoked"](rev), "Revocation not confirmed")
    print("OLD_SEALS=REVOKED", flush=True)
    extra = sum((["--" + x + "-next-review", str(folder / (x + "-review.json"))] for x in langs), [])
    raw = run("bootstrap", positive + ["--confirm", "bootstrap-reviewed-graph-handoff",
                                       "--bootstrap-review-handoff"] + extra)
else:
    require(all(load(paths[x]) == next_review[x] for x in langs), "Mixed reviews without native handoff")
    raw = run("renew-existing", positive + ["--confirm", "maintain-reviewed-graph"])
require(D["published"](raw, int(time.time())), "Transition did not publish both seals")
require(all(load(paths[x]) == next_review[x] for x in langs), "Selected reviews differ")
print("NEW_SEALS=PUBLISHED", flush=True)
for lang in langs:
    require(web_version(lang, "web-after") == web[lang], "HTTP runtime changed")
    for mode in ("modified", "active"):
        result = api(lang, "canary-" + mode, {"action": "parse", "contentmodel": "wikitext",
            "text": "{{#recentdebates:" + mode + "|limit=5|publish=no}}",
            "prop": "text", "usearticle": "1", "redirects": "1", "useskin": "vector", "uselang": lang})
        require(D["panel_available"](result, {"wk-recent-debates-list", "aucun-contenu"}),
                "HTTP graph canary failed: " + lang + "/" + mode)
    print(lang + ": HTTP_CANARIES=PASS", flush=True)
if os.path.lexists(intent_path):
    raw = run("complete", positive + ["--confirm", "complete-reviewed-graph-handoff", "--complete-review-handoff"])
    require(D["published"](raw, int(time.time())), "Completion did not publish both seals")
require(not os.path.lexists(state / "review-handoff.json"), "Handoff remains pending")
print("PHP_RUNTIME_REPAIR=COMPLETE", flush=True)
