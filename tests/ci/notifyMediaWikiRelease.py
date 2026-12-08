#!/usr/bin/env python3
"""Visible, assigned and deduplicated release tracking (trusted main only)."""
import json
import os
import re
import subprocess

FARM = "wikidebates/wikidebates-mediawiki-farm"
MARKER = "<!-- wd-mediawiki-patch-watch -->"
TITLE = "MediaWiki 1.43 — mise à jour automatique"
OWNER = "wikinuma"


def gh(*args):
	raw = subprocess.check_output(["gh", "api", *args], text=True)
	return json.loads(raw) if raw else None


def main():
	if os.environ["GITHUB_REPOSITORY"] != FARM or os.environ["GITHUB_REF"] != "refs/heads/main":
		raise RuntimeError("Trusted main only")
	current, target, number = (os.environ.get(k, "") for k in ("CURRENT", "TARGET", "PR"))
	ok = os.environ.get("PREPARE_RESULT") == "success"
	run = f"https://github.com/{FARM}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
	issues = [i for page in gh(f"repos/{FARM}/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100",
		"--paginate", "--slurp") for i in page if i["title"] == TITLE and MARKER in (i.get("body") or "")
		and i["user"]["login"] == "github-actions[bot]" and "pull_request" not in i]
	if len(issues) > 1:
		raise RuntimeError("Duplicate automatic release tracking issues")
	issue = issues[0] if issues else None
	if ok and current and current == target:
		if issue:
			gh(f"repos/{FARM}/issues/{issue['number']}/comments", "-X", "POST", "-f",
				f"body=MediaWiki {current} est intégré dans main. Le déploiement serveur reste distinct. [Contrôle]({run}).")
			gh(f"repos/{FARM}/issues/{issue['number']}", "-X", "PATCH", "-f", "state=closed")
		return
	state = "Échec de préparation : intervention nécessaire" if not ok else "Candidat en préparation"
	link = ""
	if number and re.fullmatch(r"[1-9][0-9]*", number):
		pr = json.loads(subprocess.check_output(["gh", "pr", "view", number, "--repo", FARM,
			"--json", "url,state,statusCheckRollup"], text=True))
		link = f"\n\nPR : {pr['url']}"
		if any(c.get("conclusion") in ("FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED")
				or c.get("state") in ("FAILURE", "ERROR") for c in pr["statusCheckRollup"]):
			state = "Échec des contrôles : fusion bloquée"
		elif ok:
			state = "PR créée ; validation et fusion protégée"
	body = f"{MARKER}\n@{OWNER} — suivi actif des versions correctives de MediaWiki 1.43.\n\n" \
		f"Version dans main : **{current or 'non déterminée'}**. Version détectée : **{target or 'non déterminée'}**.\n\n" \
		f"État : **{state}**.{link}\n\n" \
		"Le robot ne passe pas à une autre branche et ne contourne pas les tests. " \
		"Le déploiement sur le serveur reste contrôlé."
	# Deduplicate by substantive state; do not generate alerts for repeated runs.
	if issue and issue["body"].split("\n\n[Dernier contrôle]")[0] == body:
		return
	body += f"\n\n[Dernier contrôle]({run})"
	if issue:
		gh(f"repos/{FARM}/issues/{issue['number']}", "-X", "PATCH", "-f", "body=" + body)
		gh(f"repos/{FARM}/issues/{issue['number']}/comments", "-X", "POST", "-f",
			f"body=@{OWNER} — MediaWiki {target or '1.43'} : {state}.{link}\n\n[Contrôle]({run})")
	else:
		gh(f"repos/{FARM}/issues", "-X", "POST", "-f", "title=" + TITLE, "-f", "body=" + body,
			"-f", "assignees[]=" + OWNER)


if __name__ == "__main__":
	main()
