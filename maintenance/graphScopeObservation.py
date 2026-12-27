"""Bind private native scope observations to reviewed release evidence.

No HTTP endpoint, configuration mutation, or approval. A
trusted adapter supplies the actual authenticated CLI and FPM results,
staged derivation and native dependency status; these are not MCP input.
"""
from dataclasses import dataclass, field, replace
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from graphScopeContinuity import LANGUAGES, Refused, digest, require, valid_hex
from graphScopeRecovery import Observation

OBSERVATION_FIELDS = {
	"format", "language", "descriptor_sha256", "contract", "scope_value", "scope_enabled",
	"sapi", "epoch", "observed_at", "identity_review", "physical_sha256", "instance_sha256",
	"publication_rows", "clean_fence",
}
DERIVATION_FIELDS = {"format", "language", "descriptor_sha256", "contract"}
# A receipt collected earlier is not a fresh observation. The caller's
# clock is the local trusted host clock, not a request timestamp.
MAX_AGE = 20


@dataclass(frozen=True)
class ScopeWitness:
	language: str
	descriptor_sha256: str = field(repr=False)
	contract: str = field(repr=False)
	scope_value: str | bool = field(repr=False)
	scope_enabled: bool
	epoch: int
	identity_review: str = field(repr=False)
	physical_sha256: str = field(repr=False)
	instance_sha256: str = field(repr=False)
	observed_at: int


def predecessor_matches(plan, witness):
	return (type(witness) is ScopeWitness and valid_hex(witness.contract) and
		witness.scope_value == plan.previous_contract and valid_hex(witness.scope_value) and
		((witness.scope_enabled is False and witness.contract != witness.scope_value)
		 if plan.recover_stale is True else
		 (witness.scope_enabled is True and witness.contract == witness.scope_value)))


def revalidated_predecessor(historical, current, now):
	"""A new clean bracket may advance epoch, never contract or identity."""
	require(type(historical) is ScopeWitness and fresh(current, now) and
		type(historical.observed_at) is int and 0 < historical.observed_at <= current.observed_at and
		type(historical.epoch) is int and 0 < historical.epoch <= current.epoch and
		replace(historical, epoch=current.epoch, observed_at=current.observed_at) == current,
		"SCOPE_PREDECESSOR_CHANGED")


def predecessor_witness_digest(plan, witness, expected_previous_review):
	"""Canonical commitment to the exact authenticated pre-handoff witness.

	No freshness claim is made during recovery. The caller must capture
	the witness while fresh and authorize this commitment before handoff.
	Re-observing a different predecessor after approval cannot replace it.
	"""
	require(type(witness) is ScopeWitness and witness.language == plan.language and
		valid_hex(expected_previous_review) and
		witness.descriptor_sha256 == expected_previous_review and
		predecessor_matches(plan, witness) and
		type(witness.epoch) is int and witness.epoch > 0 and
		type(witness.observed_at) is int and witness.observed_at > 0 and
		all(valid_hex(value) for value in (witness.identity_review,
			witness.physical_sha256, witness.instance_sha256)), "SCOPE_PREDECESSOR_BINDING")
	return digest(json.dumps({
		"type": "wikidebates-graph-scope-predecessor-witness-v1",
		"language": witness.language,
		"descriptor_sha256": witness.descriptor_sha256,
		"contract": witness.contract,
		"scope_value": witness.scope_value,
		"scope_enabled": witness.scope_enabled,
		"epoch": witness.epoch,
		"identity_review": witness.identity_review,
		"physical_sha256": witness.physical_sha256,
		"instance_sha256": witness.instance_sha256,
		"observed_at": witness.observed_at,
	}, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii"))


def derived_contract(result, lang, expected_descriptor):
	require(lang in LANGUAGES and valid_hex(expected_descriptor) and type(result) is dict and
		set(result) == DERIVATION_FIELDS and result["format"] == "graph-scope-derived-v1" and
		result["language"] == lang and result["descriptor_sha256"] == expected_descriptor and
		valid_hex(result["contract"]), "SCOPE_DERIVATION")
	return result["contract"]


def check_sapi(result, lang, sapi, descriptor, identity_review, now):
	require(type(result) is dict and set(result) == OBSERVATION_FIELDS and
		result["format"] == "graph-scope-observation-v1" and
		result["language"] == lang and result["sapi"] == sapi and
		result["descriptor_sha256"] == descriptor and result["identity_review"] == identity_review and
		all(valid_hex(result[key]) for key in ("contract", "descriptor_sha256",
			"identity_review", "physical_sha256", "instance_sha256")), "SCOPE_SAPI_BINDING")
	require(result["scope_value"] is False or valid_hex(result["scope_value"]),
		"SCOPE_SAPI_LITERAL")
	require(type(result["scope_enabled"]) is bool and
		result["scope_enabled"] == (result["scope_value"] == result["contract"]) and
		result["clean_fence"] is True and type(result["epoch"]) is int and result["epoch"] > 0 and
		type(result["publication_rows"]) is int and
		result["publication_rows"] in ((0, 1) if result["scope_enabled"] else (0,)),
		"SCOPE_SAPI_FENCE")
	require(type(now) is int and type(result["observed_at"]) is int and
		0 <= now - result["observed_at"] <= MAX_AGE, "SCOPE_SAPI_STALE")


def guarded_probe_prefix(lang, ips, token, expires_at, *, invalidate=False):
	"""Exact V2 request guard; no request-controlled path or action."""
	require(lang in LANGUAGES and valid_hex(token) and type(expires_at) is int and
		type(invalidate) is bool and type(ips) is list and 1 <= len(ips) <= 8,
		"SCOPE_PROBE_ARGUMENTS")
	try:
		addresses = [ipaddress.IPv4Address(ip) for ip in ips]
		require(all(type(ip) is str and str(address) == ip and not address.is_multicast and
			not address.is_unspecified for ip, address in zip(ips, addresses)) and
			len(set(ips)) == len(ips), "SCOPE_PROBE_ARGUMENTS")
	except (ValueError, TypeError):
		raise Refused("SCOPE_PROBE_ARGUMENTS") from None
	allowed = ", ".join("'" + ip + "'" for ip in ips)
	host = lang + ".wikidebates.org"
	token_hash = digest(token.encode("ascii"))
	source = f"""<?php
if ( PHP_SAPI !== 'fpm-fcgi' || ( $_SERVER['REQUEST_METHOD'] ?? '' ) !== 'GET' ||
	( $_SERVER['HTTP_HOST'] ?? '' ) !== '{host}' ||
	!in_array( $_SERVER['REMOTE_ADDR'] ?? '', [ {allowed} ], true ) ||
	!in_array( $_SERVER['HTTPS'] ?? '', [ 'on', '1' ], true ) ||
	time() > {expires_at} ||
	!hash_equals( '{token_hash}', hash( 'sha256', $_SERVER['HTTP_X_WD_SCOPE_TOKEN'] ?? '' ) ) ) {{
	http_response_code( 404 ); exit;
}}
header( 'Cache-Control: private, no-store, max-age=0' );
"""
	if invalidate:
		source += f"""$local = __DIR__ . '/LocalSettings_{lang}.php';
if ( function_exists( 'opcache_is_script_cached' ) && opcache_is_script_cached( $local ) &&
	( !function_exists( 'opcache_invalidate' ) || !opcache_invalidate( $local, true ) ) ) {{
	http_response_code( 500 ); exit;
}}
"""
	return source


def guarded_probe_source(lang, ips, token, expires_at, *, invalidate=False, staged_evidence=None):
	"""Fixed native observation body behind the V2 guard."""
	body = (guarded_probe_prefix(lang, ips, token, expires_at, invalidate=invalidate) +
		"""define( 'MW_ENTRY_POINT', 'index' );
require __DIR__ . '/includes/WebStart.php';
require_once __DIR__ . '/maintenance/GraphScopeContractEvidence.php';
header( 'Content-Type: text/plain' );
echo 'WD_SCOPE_PROBE ' . json_encode( GraphScopeContractEvidence::observe(), JSON_THROW_ON_ERROR ) . "\n";
""").encode("ascii")
	if staged_evidence is not None:
		# Supplied only by the locked preparation adapter after verifying
		# the frozen helper's Git blob. Never an HTTP argument.
		require(not invalidate and isinstance(staged_evidence, Path) and
			staged_evidence.is_absolute(), "SCOPE_PREPARATION_EVIDENCE")
		# The random probe itself is a fresh PHP file. Inline the fixed
		# reviewed class so a stale staged-helper OPcache entry cannot
		# masquerade as an observation of the exact reviewed source.
		helper = staged_evidence.read_bytes()
		require(0 < len(helper) <= 65536 and helper.startswith(b"<?php\n") and
			b"?>" not in helper, "SCOPE_PREPARATION_EVIDENCE")
		body = body.replace(b"require_once __DIR__ . '/maintenance/GraphScopeContractEvidence.php';",
			helper[len(b"<?php\n"):])
	return body


def observe_fpm_https(*, folder, transport, lang, ip, probe_name, token,
		expected_descriptor, identity_review):
	"""Read the fixed operator V2 probe through its existing local TLS route.

	The independently authorized, root-owned operator selects the actual
	Apache vhost/public certificate and stages transport.json as before.
	Only the non-root worker calls this library under the delivery locks.
	It does NOT create an endpoint, grant consent, invalidate OPcache or
	accept a caller-supplied URL/action. The guarded probe must emit exactly
	one WD_SCOPE_PROBE line from GraphScopeContractEvidence::observe().
	"""
	require(os.geteuid() != 0 and lang in LANGUAGES and valid_hex(token) and
		isinstance(probe_name, str) and re.fullmatch(r"wd-scope-[0-9a-f]{48}\.php", probe_name),
		"SCOPE_HTTPS_ARGUMENTS")
	require(type(transport) is dict and set(transport) == {"ips", "certs"} and
		type(transport["ips"]) is list and 1 <= len(transport["ips"]) <= 8 and
		type(transport["certs"]) is dict and set(transport["certs"]) == set(LANGUAGES) and
		isinstance(ip, str) and ip in transport["ips"], "SCOPE_HTTPS_ROUTE")
	try:
		address = ipaddress.IPv4Address(ip)
		require(not address.is_multicast and not address.is_unspecified, "SCOPE_HTTPS_ROUTE")
		folder = Path(folder)
		info = folder.lstat()
		require(folder.is_absolute() and folder.resolve(strict=True) == folder and
			stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and
			stat.S_IMODE(info.st_mode) == 0o700, "SCOPE_HTTPS_PRIVATE")
		cert = folder / (lang + ".pem")
		row = transport["certs"][lang]
		require(type(row) is dict and set(row) == {"path", "pin"} and row["path"] == str(cert) and
			isinstance(row["pin"], str) and re.fullmatch(r"sha256//[A-Za-z0-9+/]{43}=", row["pin"]),
			"SCOPE_HTTPS_CERTIFICATE")
		info = cert.lstat()
		require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
			stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1 and
			0 < info.st_size <= 1048576, "SCOPE_HTTPS_CERTIFICATE")
		# V2's root-selected address must still be local, not a remote endpoint.
		if ip != "127.0.0.1":
			locals_result = subprocess.run(["/usr/sbin/ip", "-j", "-4", "addr", "show"],
				stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, check=True)
			require(len(locals_result.stdout) <= 65536, "SCOPE_HTTPS_ROUTE")
			local = {a["local"] for interface in json.loads(locals_result.stdout)
				for a in interface.get("addr_info", []) if a.get("family") == "inet"}
			require(ip in local, "SCOPE_HTTPS_ROUTE")
		host = lang + ".wikidebates.org"
		# Same V2 TLS verification and private header, with no curlrc,
		# redirect, proxy, response-body disclosure or arbitrary request.
		cmd = ["/usr/bin/curl", "-q", "--noproxy", "*", "--proto", "=https",
			"--resolve", host + ":443:" + ip, "--cacert", str(cert), "--pinnedpubkey", row["pin"],
			"--connect-timeout", "2", "--max-time", "7", "--silent", "--show-error",
			"--fail", "--max-filesize", "16384", "--max-redirs", "0",
			"--write-out", "\n%{http_code}", "-K", "-", "https://" + host + "/w/" + probe_name]
		headers = ('header = "X-WD-Scope-Token: ' + token + '"\nheader = "Cache-Control: no-store"\n').encode()
		result = subprocess.run(cmd, input=headers, stdout=subprocess.PIPE,
			stderr=subprocess.PIPE, timeout=9)
		require(result.returncode == 0 and len(result.stdout) <= 16389 and
			result.stdout.endswith(b"\n200"), "SCOPE_HTTPS_REFUSED")
		body = result.stdout[:-4].rstrip(b"\r\n")
		require(body.startswith(b"WD_SCOPE_PROBE ") and len(body.splitlines()) == 1,
			"SCOPE_HTTPS_OUTPUT")

		def unique_fields(pairs):
			data = dict(pairs)
			require(len(data) == len(pairs), "SCOPE_HTTPS_OUTPUT")
			return data

		value = json.loads(body[len(b"WD_SCOPE_PROBE "):], object_pairs_hook=unique_fields)
		check_sapi(value, lang, "fpm-fcgi", expected_descriptor, identity_review, int(time.time()))
		return value
	except Refused:
		raise
	except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
		raise Refused("SCOPE_HTTPS_UNAVAILABLE") from None



# V2 used MediaWiki's existing eval maintenance entry point and the fixed
# native dependency-observation status action. No request-controlled PHP,
# maintenance name, confirmation, shell command or SQL is accepted here.
CLI_SCOPE = (b"require_once getenv('MW_INSTALL_PATH') . '/maintenance/GraphScopeContractEvidence.php'; "
	b"echo 'WD_SCOPE_PROBE ' . json_encode(GraphScopeContractEvidence::observe(), JSON_THROW_ON_ERROR) . PHP_EOL;\n")


def native_scope_callbacks(*, farm, state, active, campaign, expected_reviews, identities, fds,
		staged_evidence=None):
	"""Bind the installed V2 CLI and native status paths to one campaign."""
	farm, state, active = map(Path, (farm, state, active))
	require(os.geteuid() != 0 and type(campaign) is dict and
		all(p.is_absolute() and p.resolve(strict=True) == p for p in (farm, state, active)),
		"SCOPE_CLI_BINDING")
	binding = campaign.get("binding")
	require(type(binding) is dict and binding.get("mediawiki") == str(farm) and
		type(binding.get("config")) is dict and set(binding["config"]) == set(LANGUAGES) and
		type(campaign.get("tokens")) is dict and set(campaign["tokens"]) == set(LANGUAGES) and
		type(campaign.get("databases")) is dict and set(campaign["databases"]) == set(LANGUAGES) and
		all(valid_hex(campaign["databases"][l]) and
			isinstance(campaign["tokens"][l], str) and
			re.fullmatch(r"[0-9a-f]{32}", campaign["tokens"][l]) for l in LANGUAGES) and
		campaign["databases"]["fr"] != campaign["databases"]["en"], "SCOPE_CLI_BINDING")
	maintenance = farm / "extensions/Wikidebates/maintenance"

	def command(lang, kind):
		require(lang in LANGUAGES, "SCOPE_CLI_BINDING")
		settings = binding["config"][lang]
		require(type(settings) is dict and set(settings) == {"base", "wiki", "server"} and
			settings["base"] in (str(farm / "LocalSettings.php"), str(farm / ("LocalSettings_" + lang + ".php"))) and
			all(v is None or (type(v) is str and 0 < len(v) <= 255 and
				not v.startswith("-") and not any(ord(ch) < 32 for ch in v))
				for v in (settings["wiki"], settings["server"])) and
			not (settings["wiki"] and settings["server"]), "SCOPE_CLI_BINDING")
		selectors = [item for key in ("wiki", "server") if settings[key]
			for item in ("--" + key, settings[key])]
		env = os.environ | {"MW_INSTALL_PATH": str(farm),
			"WD_GRAPH_BASE_SETTINGS": settings["base"], "WD_GRAPH_SERVER": settings["server"] or ""}
		base = ["/usr/bin/php", "-d", "opcache.enable_cli=0"]
		conf = ["--conf", str(maintenance / "ArgumentGraphSettings.php")]
		if kind == "scope":
			argv = base + [str(farm / "maintenance/run.php"), "eval"] + conf + selectors
			data, prefix, event = CLI_SCOPE, b"WD_SCOPE_PROBE ", None
			if staged_evidence is not None:
				require(isinstance(staged_evidence, Path) and staged_evidence.is_absolute(),
					"SCOPE_PREPARATION_EVIDENCE")
				env["WD_SCOPE_EVIDENCE_FILE"] = str(staged_evidence)
				data = data.replace(b"getenv('MW_INSTALL_PATH') . '/maintenance/GraphScopeContractEvidence.php'",
					b"getenv('WD_SCOPE_EVIDENCE_FILE')")
		else:
			argv = base + [str(maintenance / "RunArgumentGraphCampaign.php")] + conf + selectors + [
				"--language", lang, "--campaign-id", campaign["tokens"][lang], "--mode", "dependency-observation",
				"--expected-database", campaign["databases"][lang], "--state", str(state / (lang + ".json")),
				"--reviewed-maintenance-file", str(active / (lang + "-review.json")),
				"--confirm", "dependency-observation-status", "--dependency-observation-action", "status"]
			data, prefix, event = b"", b"", "dependency-observation"
		try:
			r = subprocess.run(argv, cwd=farm, env=env, input=data, pass_fds=fds,
				stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=40)
			require(r.returncode == 0 and len(r.stdout) <= 65536, "SCOPE_CLI_REFUSED")
			rows = []
			def unique_fields(pairs):
				result = dict(pairs)
				require(len(result) == len(pairs), "SCOPE_CLI_OUTPUT")
				return result
			for line in r.stdout.splitlines():
				if prefix and not line.startswith(prefix):
					continue
				try:
					row = json.loads(line[len(prefix):], object_pairs_hook=unique_fields)
				except (ValueError, UnicodeError):
					require(not prefix, "SCOPE_CLI_OUTPUT")
					continue
				if prefix or (type(row) is dict and row.get("event") == event):
					rows.append(row)
			require(len(rows) == 1, "SCOPE_CLI_OUTPUT")
			row = rows[0]
			if kind == "scope":
				check_sapi(row, lang, "cli", expected_reviews[lang], identities[lang], int(time.time()))
			return row
		except Refused:
			raise
		except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
			raise Refused("SCOPE_CLI_UNAVAILABLE") from None

	return lambda lang: command(lang, "scope"), lambda lang: command(lang, "status")


def compare_sapis(cli, fpm, *, lang, expected_descriptor, identity_review, now):
	require(lang in LANGUAGES and valid_hex(expected_descriptor) and valid_hex(identity_review),
		"SCOPE_EXPECTED_BINDING")
	check_sapi(cli, lang, "cli", expected_descriptor, identity_review, now)
	check_sapi(fpm, lang, "fpm-fcgi", expected_descriptor, identity_review, now)
	# Exact physical DB binding, current epoch and actual scope, not just
	# the descriptor's derived digest. Separate observations may differ in
	# time, not in authority or state. Concurrent edits cause a refusal.
	require(all(cli[key] == fpm[key] for key in OBSERVATION_FIELDS - {"sapi", "observed_at"}),
		"SCOPE_SAPI_DIVERGED")
	return ScopeWitness(lang, expected_descriptor, cli["contract"], cli["scope_value"],
		cli["scope_enabled"], cli["epoch"], identity_review, cli["physical_sha256"],
		cli["instance_sha256"], min(cli["observed_at"], fpm["observed_at"]))


def seal_current(status):
	# The V2 operator helper and the native dependency observation use the
	# same fields. This is a check of a fresh native status, not a way to
	# infer the planner seal from the global fence.
	if type(status) is not dict or type(status.get("seal")) is not dict:
		return False
	seal = status["seal"]
	return (status.get("event") == "dependency-observation" and
		status.get("format") == "dependency-observation-v1" and
		status.get("action") == "status" and status.get("authoritative") is False and
		status.get("coverage_certified") is False and status.get("readers_enabled") is False and
		status.get("ready") is True and status.get("generation_matches_observed") is True and
		"build" in status and status["build"] is None and status.get("scope_storage") == "owned" and
		seal.get("storage") == "owned" and seal.get("ready") is True and
		seal.get("conflict") is False and type(seal.get("matched_triggers")) is int and
		seal["matched_triggers"] == 15 and seal.get("planner_current") is True and
		seal.get("audit_parked") is False and seal.get("binding_available") is True)


@dataclass(frozen=True)
class SealWitness:
	witness: ScopeWitness = field(repr=False)
	observed_at: int
	current: bool


def fresh(witness, now):
	return (isinstance(witness, ScopeWitness) and type(now) is int and
		type(witness.observed_at) is int and 0 <= now - witness.observed_at <= MAX_AGE)


def same_witness(first, second):
	return (isinstance(first, ScopeWitness) and isinstance(second, ScopeWitness) and
		replace(first, observed_at=0) == replace(second, observed_at=0))


def bracket_seal(before, status, after, *, observed_at, now):
	"""Bind a native status call between authenticated same-epoch SAPI pairs.

	The native report has no independent epoch or timestamp field. The
	trusted adapter records completion time of the exact status command
	for this language under the same locks, and re-observes both SAPIs.
	No receipt cached from a prior invocation can establish this witness.
	"""
	require(fresh(before, now) and fresh(after, now) and same_witness(before, after) and
		type(observed_at) is int and before.observed_at <= observed_at <= after.observed_at,
		"SCOPE_SEAL_BRACKET")
	return SealWitness(after, observed_at, seal_current(status))


def capture_seals(*, cli, fpm, native_status, expected_reviews, identities, clock=time.time):
	"""Collect the two fresh native seals for the local V2 delivery adapter.

	The existing adapter holds the Farm/updater/campaign locks and owns
	the authenticated CLI, fixed HTTPS and reviewed native status calls.
	This helper only composes those calls; it grants no authority.
	"""
	require(all(type(values) is dict and set(values) == set(LANGUAGES) and
		all(valid_hex(value) for value in values.values())
		for values in (expected_reviews, identities)), "SCOPE_EXPECTED_BINDING")
	seals = {}
	for lang in LANGUAGES:
		def pair():
			a, b = cli(lang), fpm(lang)
			return compare_sapis(a, b, lang=lang, expected_descriptor=expected_reviews[lang],
				identity_review=identities[lang], now=int(clock()))
		before = pair()
		status = native_status(lang)
		observed_at = int(clock())
		after = pair()
		seals[lang] = bracket_seal(before, status, after,
			observed_at=observed_at, now=int(clock()))
	now = int(clock())
	require(all(fresh(seal.witness, now) and 0 <= now - seal.observed_at <= MAX_AGE
		for seal in seals.values()), "SCOPE_NATIVE_STATUS")
	return seals


def preserved_opt_in(before, next_derivation, *, lang, previous_review, next_review, now, recover_stale=False):
	"""Return a classification and the native derived successor contract.

	Disabled stays disabled. A stale literal is not proof of opt-in at
	the predecessor. This checks only observation/derivation; callers
	still verify lineage, exact configuration and review/approval.
	"""
	require(fresh(before, now) and before.language == lang and
		before.descriptor_sha256 == previous_review, "SCOPE_PREDECESSOR")
	contract = derived_contract(next_derivation, lang, next_review)
	require(type(recover_stale) is bool, "SCOPE_PREDECESSOR")
	if recover_stale:
		require(before.scope_enabled is False and valid_hex(before.scope_value) and
			valid_hex(before.contract) and before.scope_value != before.contract and
			before.scope_value != contract, "SCOPE_PREDECESSOR_NOT_STALE")
		return "recover", contract
	if before.scope_value is False and not before.scope_enabled:
		return "disabled", contract
	require(before.scope_enabled is True and before.scope_value == before.contract and
		valid_hex(before.contract), "SCOPE_PREDECESSOR_NOT_ENABLED")
	return ("unchanged" if before.contract == contract else "rotate"), contract


def recovery_observation(*, plan, installed, operation_digest, journal_operation_digest,
		authorized, review_matches, witness, expected_reviews, predecessor_witness,
		seals, live_configuration, now):
	"""Project the verified actual SAPI pair into the existing reducer.

	The adapter supplies freshly bracketed native status for *both* wikis
	under the same locks, authenticated journal and consent, and fresh
	actual review/installation checks. The historic predecessor witness
	must be bound by the approved plan. These are not user inputs.
	"""
	require(type(expected_reviews) is dict and set(expected_reviews) == set(LANGUAGES) and
		all(valid_hex(value) for value in expected_reviews.values()), "SCOPE_EXPECTED_BINDING")
	require(fresh(witness, now) and isinstance(predecessor_witness, ScopeWitness) and
		witness.language == predecessor_witness.language == plan.language and
		witness.descriptor_sha256 == expected_reviews[plan.language] and
		witness.contract == plan.reviewed_contract and
		predecessor_matches(plan, predecessor_witness) and
		type(predecessor_witness.observed_at) is int and
		0 < predecessor_witness.observed_at <= witness.observed_at and
		(witness.identity_review, witness.physical_sha256, witness.instance_sha256) ==
		(predecessor_witness.identity_review, predecessor_witness.physical_sha256,
			predecessor_witness.instance_sha256), "SCOPE_RUNTIME_BINDING")
	require(type(seals) is dict and set(seals) == set(LANGUAGES), "SCOPE_NATIVE_STATUS")
	for lang in LANGUAGES:
		seal = seals[lang]
		require(isinstance(seal, SealWitness) and fresh(seal.witness, now) and
			type(seal.observed_at) is int and 0 <= now - seal.observed_at <= MAX_AGE and
			seal.observed_at <= seal.witness.observed_at and
			seal.witness.language == lang and seal.witness.descriptor_sha256 == expected_reviews[lang],
			"SCOPE_NATIVE_STATUS")
	require(same_witness(seals[plan.language].witness, witness), "SCOPE_NATIVE_STATUS")
	return Observation(installed, operation_digest, journal_operation_digest, authorized,
		review_matches, all(seals[lang].current is True for lang in LANGUAGES),
		witness.contract, witness.contract, witness.scope_value, witness.scope_value,
		live_configuration, predecessor_witness)
