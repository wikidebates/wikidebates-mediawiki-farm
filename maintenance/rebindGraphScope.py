#!/usr/bin/env python3
"""Rebind an already approved scoped graph contract after an exact reviewed release.
Root selects local TLS; all wiki operations are non-root. No new graph authority.
Exceptional recovery only: reuse the stable native binding and independent approval.
Neutral deliveries require no operation, configuration change or approval here.
Proposal only until independent operator approves the exact payload. No automatic replay.
"""
import argparse
import base64
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import runpy
import secrets
import shlex
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

MW = CORE = MAINT = WRAPPER = None
PINS = {}
ACTIVATION_PINS = None
SHA = re.compile(r'[0-9a-f]{40}\Z')
LANGS = ('fr', 'en')
IDENTITY = {}
HEX = re.compile(r'[0-9a-f]{64}\Z')
STAMP = re.compile(r'[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}\Z')
SETTING = 'wgWikidebatesNativeGraphScopedReadContract'

class Refusal(Exception):
	pass

def require(value, reason):
	if not value:
		raise Refusal(reason)

# Exact independent approval reader from reviewed Farm #945.
Refused = Refusal
LANGUAGES = LANGS
MAX_JSON = 65536

def valid_hex(value):
	return isinstance(value, str) and HEX.fullmatch(value) is not None

def canonical(path):
	p = Path(path)
	require(p.is_absolute() and p.resolve(strict=True) == p, "EVIDENCE_PATH")
	return p

def identity(info):
	# Reading may change atime. Compare identity and mutation metadata, not
	# atime, at each boundary. No path or private bytes in error messages.
	return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
		info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

def unchanged(fd, name, parent, before):
	require(identity(os.fstat(fd)) == identity(before) ==
		identity(os.stat(name, dir_fd=parent, follow_symlinks=False)),
		"PRIVATE_EVIDENCE_CHANGED")


def unique_object(items):
	result = {}
	for key, value in items:
		require(key not in result, "RECEIPT_DUPLICATE_KEY")
		result[key] = value
	return result

def invalid_constant(_):
	raise Refused("RECEIPT_JSON")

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

def scope_digest(value):
	return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode('ascii')).hexdigest()

def scope_proposal(args, before, preflights, original, candidate, info):
	operation = scope_digest({'kind': 'scope-recover-installed-v1', 'language': args.language,
		'farm': args.farm_target, 'core': args.core_target})
	payload = scope_digest({'operation': operation, 'source': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
		'activation': ACTIVATION_PINS,
		'before': hashlib.sha256(original).hexdigest(), 'after': hashlib.sha256(candidate).hexdigest(),
		'file': {k: getattr(info, k) for k in ('st_dev', 'st_ino', 'st_uid', 'st_gid', 'st_mode', 'st_mtime_ns')},
		'readers': {l: {k: before[l][0][k] for k in ('contract', 'scope_value', 'scope_enabled',
			'identity_review', 'physical_sha256', 'instance_sha256')} for l in LANGS},
		'reviews': {l: preflights[l]['configured_review_descriptor_sha256'] for l in LANGS}})
	return operation, payload

def stable_preflight(native, state, path, review, observation):
	return (native['stable_binding_present'](state) and observation.get('ready') is True and
		native['reviewed_database_matches'](review, observation, state) and
		native['reviewed_installation_matches'](review, observation, state) and
		native['shared_review_matches'](path, review, observation))

def run(argv, *, data=None, env=None, fds=(), timeout=25):
	p = subprocess.run([str(x) for x in argv], input=data, stdout=subprocess.PIPE,
		stderr=subprocess.PIPE, env=env, pass_fds=fds, timeout=timeout)
	return p

def out(argv, **kwargs):
	p = run(argv, **kwargs)
	require(p.returncode == 0, 'COMMAND_FAILED_' + str(p.returncode))
	return p.stdout

def canonical_private(path, directory=False):
	s = path.lstat()
	require(path.is_absolute() and path.resolve() == path and s.st_uid == os.getuid(), 'PRIVATE_PATH')
	require((stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o700) if directory else
		(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and stat.S_IMODE(s.st_mode) == 0o600), 'PRIVATE_MODE')
	return s

def read_private(path, max_size=4194304):
	s = canonical_private(path)
	require(s.st_size <= max_size, 'PRIVATE_SIZE')
	return path.read_bytes()

def sync_dir(path):
	fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
	try:
		os.fsync(fd)
	finally:
		os.close(fd)

def durable(path, data, mode=0o600):
	fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
	with os.fdopen(fd, 'wb') as f:
		f.write(data)
		f.flush()
		os.fsync(f.fileno())
	sync_dir(path.parent)

def mark(journal, name, data):
	durable(journal / (name + '.json'), (json.dumps(data, sort_keys=True) + '\n').encode())

def installed():
	for root, sha in PINS.items():
		require(out(['git', '-C', root, 'rev-parse', 'HEAD']).decode().strip() == sha, 'PIN_MISMATCH')
		require(not out(['git', '--no-optional-locks', '-C', root, 'status', '--porcelain',
			'--untracked-files=no', '--ignore-submodules=untracked']).strip(), 'TRACKED_DRIFT')
	link = out(['git', '-C', MW, 'ls-tree', 'HEAD', '--', 'extensions/Wikidebates']).decode().strip()
	require(link == '160000 commit ' + PINS[CORE] + '\textensions/Wikidebates', 'CORE_GITLINK_MISMATCH')

# Root reads public certificate only. Never use an unverified HTTPS route.
def public_certificate(host, listing):
	matches = []
	for line in listing.splitlines():
		m = re.search(r'(?:port 443 namevhost|\S+:443)\s+' + re.escape(host) + r'\s+\((/[^():]+):(\d+)\)\s*$', line)
		if m:
			matches.append((Path(m.group(1)), int(m.group(2))))
	require(len(set(matches)) == 1, 'HTTPS_VHOST_NOT_UNIQUE')
	path, line = matches[0]
	path = path.resolve(strict=True)
	s = path.stat()
	require(path.is_relative_to(Path('/etc/apache2')) and stat.S_ISREG(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o022 and s.st_size <= 262144, 'VHOST_FILE')
	lines = path.read_text().splitlines()
	require(1 <= line <= len(lines), 'VHOST_LINE')
	start = line - 1
	while start >= 0 and not re.match(r'^\s*<VirtualHost\b', lines[start], re.I):
		start -= 1
	require(start >= 0, 'VHOST_BLOCK')
	end = start + 1
	while end < len(lines) and not re.match(r'^\s*</VirtualHost\s*>', lines[end], re.I):
		end += 1
	require(end < len(lines) and start <= line-1 <= end, 'VHOST_BLOCK')
	values = {}
	for raw in lines[start+1:end]:
		try:
			args = shlex.split(raw, comments=True)
		except ValueError:
			continue
		if len(args) == 2 and args[0].lower() in ('servername', 'sslcertificatefile'):
			values.setdefault(args[0].lower(), []).append(args[1])
	require(values.get('servername') == [host] and len(values.get('sslcertificatefile', [])) == 1, 'VHOST_CERTIFICATE_NOT_LITERAL')
	cert = Path(values['sslcertificatefile'][0]).resolve(strict=True)
	s = cert.stat()
	require(stat.S_ISREG(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o022 and s.st_size <= 1048576, 'CERTIFICATE_FILE')
	pem = out(['openssl', 'x509', '-in', cert, '-outform', 'PEM'])
	out(['openssl', 'x509', '-checkend', '120', '-noout'], data=pem)
	# curl below verifies the hostname and expiry as well as this exact public key.
	pub = out(['openssl', 'x509', '-pubkey', '-noout'], data=pem)
	der = out(['openssl', 'pkey', '-pubin', '-outform', 'DER'], data=pub)
	pin = 'sha256//' + base64.b64encode(hashlib.sha256(der).digest()).decode()
	return pem, pin

def local_ips():
	rows = json.loads(out(['ip', '-j', '-4', 'addr', 'show']))
	ips = {'127.0.0.1'}
	for row in rows:
		for info in row.get('addr_info', []):
			if info.get('family') == 'inet':
				ip = ipaddress.IPv4Address(info['local'])
				if not (ip.is_multicast or ip.is_unspecified):
					ips.add(str(ip))
	require(len(ips) <= 8, 'LOCAL_ADDRESSES_LIMIT')
	return sorted(ips, key=lambda x: (x != '127.0.0.1', x))

def root_main(args):
	require(os.geteuid() == 0 and not args.worker, 'ROOT_ORCHESTRATOR_REQUIRED')
	me = Path(__file__).resolve()
	s = me.stat()
	require(s.st_uid == 0 and not s.st_mode & 0o022 and stat.S_ISREG(s.st_mode), 'ROOT_SCRIPT_OWNERSHIP')
	for parent in me.parents:
		info = parent.lstat()
		require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022, 'ROOT_SCRIPT_OWNERSHIP')
	user = pwd.getpwnam('webmaster')
	p = run(['apache2ctl', '-S'])
	require(p.returncode == 0, 'APACHE_VHOST_UNAVAILABLE')
	listing = (p.stdout + p.stderr).decode(errors='replace')
	with tempfile.TemporaryDirectory(prefix='wd-scope-worker-', dir='/tmp') as tmp:
		folder = Path(tmp)
		worker = folder / 'worker.py'
		durable(worker, me.read_bytes())
		meta = {'ips': local_ips(), 'certs': {}}
		for lang in LANGS:
			pem, pin = public_certificate(lang + '.wikidebates.org', listing)
			cert = folder / (lang + '.pem')
			durable(cert, pem)
			meta['certs'][lang] = {'path': str(cert), 'pin': pin}
		durable(folder / 'transport.json', json.dumps(meta).encode())
		# Only the worker user can access this temporary directory; root does not run its code.
		for path in folder.iterdir():
			os.chown(path, user.pw_uid, user.pw_gid)
		os.chown(folder, user.pw_uid, user.pw_gid)
		p = subprocess.run(['runuser', '-u', 'webmaster', '--', '/usr/bin/python3', str(WRAPPER),
			'--wait', '60', '--', '/usr/bin/python3', '-I', '-B', str(worker),
			'--worker', '--language', args.language, '--confirm', args.confirm,
			'--farm-target', args.farm_target, '--core-target', args.core_target,
			'--farm-root', str(MW), '--activation-farm', ACTIVATION_PINS[0], '--activation-core', ACTIVATION_PINS[1],
			'--identity-fr', IDENTITY['fr'], '--identity-en', IDENTITY['en'],
			*(['--propose'] if args.propose else ['--approval-file', str(args.approval_file)])], cwd='/')
		return p.returncode

def discover_campaign():
	found = {}
	for line in out(['crontab', '-l']).decode().splitlines():
		fields = line.strip().split(maxsplit=5)
		if len(fields) != 6 or fields[:5] != ['*'] * 5:
			continue
		try:
			argv = shlex.split(fields[5])
			if len(argv) != 2 or argv[0] not in ('/bin/sh', '/bin/bash'):
				continue
			p = Path(argv[1])
			canonical_private(p.parent, True)
			s = read_private(p, 32768).decode()
			if 'maintain-reviewed' in s and ('runArgumentGraphDependencyObservation.py' in s or 'runArgumentGraphCampaign.py' in s):
				if (p.parent / 'campaign.json').is_file():
					found[p.parent] = s
		except (OSError, ValueError, Refusal):
			continue
	require(len(found) == 1, 'CAMPAIGN_NOT_UNIQUE')
	return next(iter(found.items()))

def one_event(data, event):
	rows = []
	for line in data.splitlines():
		try:
			r = json.loads(line)
		except (ValueError, TypeError):
			continue
		if isinstance(r, dict) and r.get('event') == event:
			rows.append(r)
	require(len(rows) == 1, 'EVENT_NOT_UNIQUE_' + event.upper())
	return rows[0]

def latest_receipt(state):
	root = state / 'maintenance-runs'
	canonical_private(root, True)
	runs = sorted((p for p in root.iterdir() if STAMP.fullmatch(p.name) and not p.is_symlink() and p.is_dir()), reverse=True)[:48]
	for folder in runs:
		if not (folder / 'summary.json').is_file():
			continue
		canonical_private(folder, True)
		summary = json.loads(read_private(folder / 'summary.json'))
		require(summary.get('status') == 'complete' and summary.get('mode') == 'maintain-reviewed', 'LATEST_CRON_NOT_COMPLETE')
		require(0 <= time.time() - (folder / 'summary.json').stat().st_mtime <= 180, 'CRON_NOT_FRESH')
		pre, maintained = {}, {}
		for lang in LANGS:
			pre[lang] = one_event(read_private(folder / (lang + '-preflight.jsonl')), 'preflight')
			maintained[lang] = one_event(read_private(folder / (lang + '-maintain-reviewed.jsonl')), 'maintained')
			m = maintained[lang]
			require(m.get('pending_count_after_observed') == 0 and m.get('reviewed_maintenance_checkpoint', {}).get('status') == 'checkpoint-written', 'CRON_CHECKPOINT')
			o = m.get('dependency_observation', {})
			check_seal(o, maintenance=True)
		return pre
	raise Refusal('CRON_REPORT_MISSING')

def check_seal(o, maintenance=False):
	seal = o.get('seal') or {}
	require(o.get('schema_ready' if maintenance else 'ready') is True and
		o.get('generation_matches_observed') is True and o.get('build') is None and
		o.get('scope_storage') == 'owned' and seal.get('storage') == 'owned' and
		seal.get('ready') is True and seal.get('conflict') is False and
		seal.get('matched_triggers') == 15 and seal.get('planner_current') is True and
		seal.get('audit_parked') is False and seal.get('binding_available') is True, 'SEAL_NOT_CURRENT')

def review_paths(state, cron, pre):
	candidates = set()
	# Match the active configured path hash, never pick a descriptor by name alone.
	for base in (state, state.parent):
		for p in base.iterdir():
			if p.suffix == '.json':
				candidates.add(p)
			if base == state and p.is_dir() and not p.is_symlink() and 'review' in p.name.lower():
				for child in p.iterdir():
					if child.suffix == '.json':
						candidates.add(child)
	for token in re.findall(r'/[A-Za-z0-9_./-]+\.json\b', cron):
		candidates.add(Path(token))
	require(len(candidates) <= 512, 'REVIEW_CANDIDATES_LIMIT')
	paths = {}
	for lang in LANGS:
		wanted = pre[lang].get('configured_review_source_sha256')
		require(isinstance(wanted, str) and HEX.fullmatch(wanted), 'REVIEW_SOURCE_MISSING')
		matches = [p for p in candidates if hashlib.sha256(os.fsencode(str(p))).hexdigest() == wanted]
		require(len(matches) == 1, 'ACTIVE_REVIEW_NOT_FOUND_' + lang.upper())
		paths[lang] = matches[0]
	return paths

def invoke(native, state, plan, reviews, lang, mode, fds, observed=None):
	settings = plan['binding']['config'][lang]
	base = Path(settings['base'])
	require(base == MW / 'LocalSettings.php' or base == MW / ('LocalSettings_' + lang + '.php'), 'CONFIG_BASE_UNEXPECTED')
	env = os.environ | {'MW_INSTALL_PATH': str(MW), 'WD_GRAPH_BASE_SETTINGS': str(base), 'WD_GRAPH_SERVER': settings['server'] or ''}
	cmd = ['/usr/bin/php', str(MAINT / 'RunArgumentGraphCampaign.php'), '--conf', str(MAINT / 'ArgumentGraphSettings.php'),
		'--language', lang, '--campaign-id', plan['tokens'][lang], '--mode', mode]
	for option in ('wiki', 'server'):
		if settings[option]:
			cmd += ['--' + option, settings[option]]
	if mode == 'preflight':
		cmd += ['--observe-review-installation']
	else:
		require(isinstance(observed, dict) and valid_hex(observed.get('database_sha256')), 'CURRENT_DATABASE_PREFLIGHT_REQUIRED')
		cmd += ['--expected-database', observed['database_sha256'], '--state', str(state / (lang + '.json')),
			'--reviewed-maintenance-file', str(reviews[lang][0]), '--confirm', 'dependency-observation-status',
			'--dependency-observation-action', 'status']
	p = run(cmd, env=env, fds=fds, timeout=40)
	require(p.returncode == 0, lang.upper() + '_NATIVE_' + mode.upper() + '_FAILED')
	e = one_event(p.stdout, mode)
	require(e.get('coverage_certified') is False and e.get('readers_enabled') is False, 'NATIVE_REPORT_FORMAT')
	if mode == 'preflight':
		path, review = reviews[lang]
		saved = native['load'](state / (lang + '.json'))
		require(stable_preflight(native, saved, path, review, e), lang.upper() + '_REVIEW_PREFLIGHT')
	else:
		require(e.get('format') == 'dependency-observation-v1' and e.get('action') == 'status' and e.get('authoritative') is False, 'NATIVE_STATUS_FORMAT')
		check_seal(e)
	return e

# Shared fixed probe; returns hashes and booleans only. No raw database credentials,
# no arbitrary PHP/SQL supplied by an HTTP request, and no graph repair.
def probe_source():
	# One native observer, exercised also by the actual CLI/FPM CI fixture.
	path = MW / 'maintenance/GraphScopeContractEvidence.php'
	return ("<?php\ntry {\n"
		"require_once '" + str(path) + "';\n"
		"echo 'WD_SCOPE_PROBE ' . json_encode( GraphScopeContractEvidence::observe(), JSON_THROW_ON_ERROR ) . \"\\n\";\n"
		"} catch ( Throwable $e ) { if ( PHP_SAPI !== 'cli' ) { http_response_code( 500 ); } "
		"echo 'WD_SCOPE_PROBE_REFUSED'; }\n")


def parse_probe(data, lang, sapi, enabled):
	lines = [line for line in data.splitlines() if line.startswith(b'WD_SCOPE_PROBE ')]
	require(len(lines) == 1, lang.upper() + '_PROBE_OUTPUT')
	r = json.loads(lines[0].split(b' ', 1)[1])
	value = r.get('scope_value')
	active = r.get('scope_enabled')
	require(r.get('format') == 'graph-scope-observation-v1' and
		r.get('language') == lang and r.get('sapi') == sapi and valid_hex(r.get('contract')) and
		r.get('identity_review') == IDENTITY[lang] and r.get('clean_fence') is True and
		all(valid_hex(r.get(key)) for key in ('descriptor_sha256', 'physical_sha256', 'instance_sha256')) and
		type(active) is bool and (value is False or valid_hex(value)) and active == (value == r['contract']) and
		(enabled is None or active is enabled) and type(r.get('publication_rows')) is int and
		r['publication_rows'] in ((0, 1) if active else (0,)), lang.upper() + '_PROBE_REFUSED')
	r['scope_disabled'] = value is False
	return r


def cli_probe(folder, plan, lang, enabled, fds):
	file = folder / ('probe-' + secrets.token_hex(8) + '.php')
	durable(file, probe_source().encode())
	try:
		settings = plan['binding']['config'][lang]
		env = os.environ | {'MW_INSTALL_PATH': str(MW), 'WD_GRAPH_BASE_SETTINGS': settings['base'], 'WD_GRAPH_SERVER': settings['server'] or ''}
		cmd = ['/usr/bin/php', str(MW / 'maintenance/run.php'), 'eval', '--conf', str(MAINT / 'ArgumentGraphSettings.php')]
		for option in ('wiki', 'server'):
			if settings[option]:
				cmd += ['--' + option, settings[option]]
		line = ('require ' + json.dumps(str(file)) + ';\n').encode()
		require(len(line) <= 1023, 'CLI_REQUIRE_LENGTH')
		p = run(cmd, data=line, env=env, fds=fds, timeout=20)
		require(p.returncode == 0, lang.upper() + '_CLI_EXIT')
		return parse_probe(p.stdout, lang, 'cli', enabled)
	finally:
		file.unlink(missing_ok=True)

def http_probe(meta, lang, enabled, invalidate=False, selected=None):
	host = lang + '.wikidebates.org'
	token = secrets.token_hex(32)
	digest = hashlib.sha256(token.encode()).hexdigest()
	file = MW / ('wd-scope-' + secrets.token_hex(24) + '.php')
	ips = ','.join("'" + ip + "'" for ip in meta['ips'])
	guard = f'''<?php
if ( PHP_SAPI !== 'fpm-fcgi' || ( $_SERVER['REQUEST_METHOD'] ?? '' ) !== 'GET' ||
	( $_SERVER['HTTP_HOST'] ?? '' ) !== '{host}' || !in_array( $_SERVER['REMOTE_ADDR'] ?? '', [ {ips} ], true ) ||
	!in_array( $_SERVER['HTTPS'] ?? '', [ 'on', '1' ], true ) || time() > {int(time.time())+90} ||
	!hash_equals( '{digest}', hash( 'sha256', $_SERVER['HTTP_X_WD_SCOPE_TOKEN'] ?? '' ) ) ) {{
	http_response_code( 404 ); exit;
}}
header( 'Cache-Control: private, no-store, max-age=0' );
'''
	if invalidate:
		# Only this known local config, never reset all OPcache or touch other files.
		guard += f'''$local = '{MW / ('LocalSettings_' + lang + '.php')}';
if ( function_exists( 'opcache_is_script_cached' ) && opcache_is_script_cached( $local ) &&
	( !function_exists( 'opcache_invalidate' ) || !opcache_invalidate( $local, true ) ) ) {{
	http_response_code( 500 ); exit;
}}
'''
	guard += "define( 'MW_ENTRY_POINT', 'index' );\nrequire __DIR__ . '/includes/WebStart.php';\n"
	source = guard + probe_source().removeprefix('<?php\n')
	durable(file, source.encode())
	try:
		require(run(['/usr/bin/php', '-l', file]).returncode == 0, 'FPM_PROBE_SYNTAX')
		for ip in ([selected] if selected else meta['ips']):
			cert = meta['certs'][lang]
			cmd = ['curl', '--noproxy', '*', '--proto', '=https', '--resolve', host + ':443:' + ip,
				'--cacert', cert['path'], '--pinnedpubkey', cert['pin'], '--connect-timeout', '2', '--max-time', '7',
				'--silent', '--show-error', '--fail', '--max-filesize', '16384', '-K', '-', 'https://' + host + '/w/' + file.name]
			p = run(cmd, data=('header = "X-WD-Scope-Token: ' + token + '"\nheader = "Cache-Control: no-store"\n').encode(), timeout=9)
			if p.returncode == 0:
				return parse_probe(p.stdout, lang, 'fpm-fcgi', enabled), ip
		raise Refusal(lang.upper() + '_LOCAL_TLS_OR_FPM_REFUSED')
	finally:
		file.unlink(missing_ok=True)

def compare(a, b):
	for key in ('language', 'contract', 'descriptor_sha256', 'identity_review', 'physical_sha256', 'instance_sha256'):
		require(a.get(key) == b.get(key), 'SAPI_OR_CONTRACT_MISMATCH_' + key.upper())

def compare_scope(a, b):
	compare(a, b)
	for key in ('scope_value', 'scope_enabled', 'scope_disabled'):
		require(a.get(key) == b.get(key), 'SAPI_SCOPE_MISMATCH')


def approved_replacement(state, lang, original, old, new):
	# The root copy is standalone; load reviewed installed modules only in
	# the non-root worker, after its exact installed-release and lock checks.
	require(os.geteuid() != 0, 'WEBMASTER_REQUIRED')
	sys.path.insert(0, str(MW / 'maintenance'))
	from graphScopeContinuity import verify_lineage, replacement, successor, Refused, MAX_HISTORY
	from graphScopeEvidence import load_history, GitHistory
	try:
		activation, receipts = load_history(state, lang)
		git = GitHistory(MW)
		history = verify_lineage(lang, activation, ACTIVATION_PINS, receipts, old, git)
		successor(history.last_pair, (PINS[MW], PINS[CORE]), git)
		require(new not in history.contracts and history.prior_rebinds < MAX_HISTORY, 'INVALID_SUCCESSOR_SCOPE')
		candidate = replacement(original, old, new)
	except Refused as e:
		raise Refusal(str(e)) from None
	print('WD_SCOPE_LINEAGE=PASS; PRIOR_REBINDS=' + str(history.prior_rebinds), flush=True)
	return candidate


def config_snapshot(lang):
	path = MW / ('LocalSettings_' + lang + '.php')
	# LocalSettings is an existing application file, not a private receipt.
	# Preserve its existing read permissions; never allow non-owner writes.
	s = path.lstat()
	require(path.is_absolute() and path.resolve() == path and s.st_uid == os.getuid(), 'CONFIG_PATH_OR_OWNER')
	mode = stat.S_IMODE(s.st_mode)
	print('WD_SCOPE_CONFIG_METADATA ' + json.dumps({'language': lang, 'mode': format(mode, '04o'),
		'regular': stat.S_ISREG(s.st_mode), 'links': s.st_nlink}), flush=True)
	require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1, 'CONFIG_TYPE_OR_LINKS')
	require(mode in (0o600, 0o640, 0o644), 'CONFIG_MODE_REFUSED')
	# Atomic replacement must not silently discard a named ACL or security label.
	require(not os.listxattr(path, follow_symlinks=False), 'CONFIG_EXTENDED_METADATA_REFUSED')
	require(s.st_size <= 262144, 'CONFIG_SIZE')
	require(run(['git', '-C', MW, 'ls-files', '--error-unmatch', '--', path.name]).returncode == 1, 'CONFIG_TRACKED')
	data = path.read_bytes()
	# No early return, declaration, closing tag or inline content: append is unambiguous.
	php = r'''$tokens=token_get_all(stream_get_contents(STDIN), TOKEN_PARSE);$opens=0;foreach($tokens as $t){if(!is_array($t))continue;if($t[0]===T_OPEN_TAG)$opens++;if(in_array($t[0],[T_CLOSE_TAG,T_INLINE_HTML,T_FUNCTION,T_FN,T_RETURN,T_EXIT,T_HALT_COMPILER],true))exit(2);}exit($opens===1?0:3);'''
	require(run(['/usr/bin/php', '-r', php], data=data).returncode == 0, 'CONFIG_TOKEN_SHAPE')
	return path, s, data

def config_unchanged(path, info, data):
	s = path.lstat()
	return stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and not os.listxattr(path, follow_symlinks=False) and (s.st_dev, s.st_ino, s.st_uid, s.st_gid, s.st_mode, s.st_mtime_ns) == (
		info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode, info.st_mtime_ns) and path.read_bytes() == data

def install_config(path, journal, data, name, original, authorize):
	stage = journal / name
	durable(stage, data, stat.S_IMODE(original.st_mode))
	os.chmod(stage, stat.S_IMODE(original.st_mode))
	if stage.stat().st_gid != original.st_gid:
		os.chown(stage, -1, original.st_gid)
	require(not os.listxattr(stage, follow_symlinks=False), 'CONFIG_STAGE_EXTENDED_METADATA_REFUSED')
	require(run(['/usr/bin/php', '-l', stage]).returncode == 0, 'CONFIG_SYNTAX')
	require(stage.stat().st_dev == path.parent.stat().st_dev, 'CONFIG_ATOMIC_FILESYSTEM')
	authorize()
	os.replace(stage, path)
	sync_dir(path.parent)
	sync_dir(journal)

def worker_main(args):
	require(pwd.getpwuid(os.geteuid()).pw_name == 'webmaster', 'WEBMASTER_REQUIRED')
	os.umask(0o077)
	os.chdir(MW)
	folder = Path(__file__).resolve().parent
	meta = json.loads(read_private(folder / 'transport.json'))
	installed()
	helper = runpy.run_path(str(WRAPPER))
	require(os.environ.get('WD_FARM_DEPLOY_LOCK_MODE') == 'exclusive', 'EXCLUSIVE_LOCK_REQUIRED')
	farm_fd = helper['validate_inherited_lock'](helper['LOCK_DIR'], os.environ.get('WD_FARM_DEPLOY_LOCK_FD'), 'exclusive')
	native = runpy.run_path(str(MAINT / 'runArgumentGraphCampaign.py'))
	state, cron = discover_campaign()
	updates = Path.home() / 'files/wikidebates-updates'
	canonical_private(updates, True)
	with (updates / 'updater.lock').open('r') as updater_lock, (state / 'launcher.lock').open('r') as lock:
		try:
			fcntl.flock(updater_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
			fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
		except BlockingIOError:
			print('WD_SCOPE_REBIND=LOCK_BUSY; NO_CHANGE', flush=True)
			return 75
		fds = (farm_fd, updater_lock.fileno(), lock.fileno())
		require(not os.path.lexists(updates / 'pending.json') and native['deployment_hold_allows'](state, None) and
			native['pending_handoff'](state) is None, 'DEPLOYMENT_OR_HANDOFF')
		plan = native['load'](state / 'campaign.json')
		require(plan.get('binding', {}).get('mediawiki') == str(MW), 'CAMPAIGN_BINDING')
		pre = latest_receipt(state)
		paths = review_paths(state, cron, pre)
		reviews = native['reviewed_inputs'](SimpleNamespace(**{lang + '_review': paths[lang] for lang in LANGS}), MAINT, MW, state, plan)
		lang = args.language
		before, preflights = {}, {}
		for l in LANGS:
			preflights[l] = invoke(native, state, plan, reviews, l, 'preflight', fds)
			invoke(native, state, plan, reviews, l, 'dependency-observation', fds, preflights[l])
			a = cli_probe(folder, plan, l, None, fds)
			b, ip = http_probe(meta, l, a['scope_enabled'])
			require(a['descriptor_sha256'] == preflights[l]['configured_review_descriptor_sha256'], 'CLI_REVIEW_MISMATCH')
			compare_scope(a, b)
			before[l] = (a, ip)
		require(preflights['fr']['database_sha256'] != preflights['en']['database_sha256'], 'SAME_DATABASE')
		print('WD_SCOPE_PREFLIGHT=PASS; BOTH_SEALS_AND_CLI_FPM_VALID', flush=True)
		# Ordinary releases retain the exact contract; a disabled scope must
		# never be enabled by this recovery path. No approval or write needed.
		if before[lang][0]['scope_enabled'] or before[lang][0]['scope_disabled']:
			print('WD_SCOPE_REBIND=' + ('UNCHANGED' if before[lang][0]['scope_enabled'] else 'DISABLED') + '; LANGUAGE=' + lang.upper(), flush=True)
			return 0
		path, info, original = config_snapshot(lang)
		journal = state / ('scope-rebind-v1-' + args.farm_target + '-' + lang)
		require(not journal.exists() and not journal.is_symlink(), 'REBIND_RECEIPT_EXISTS')
		# Never place a backup of private configuration beneath the webroot.
		require(not state.is_relative_to(MW) and state.stat().st_dev == path.parent.stat().st_dev, 'PRIVATE_ATOMIC_BACKUP_PATH')
		contract = before[lang][0]['contract']
		old = before[lang][0]['scope_value']
		candidate = approved_replacement(state, lang, original, old, contract)
		# Proposal: no journal, config write, or OPcache invalidation.
		operation, payload = scope_proposal(args, before, preflights, original, candidate, info)
		installed()
		require(config_unchanged(path, info, original), 'CONFIG_CHANGED_BEFORE_APPROVAL')
		if args.propose:
			print('WD_SCOPE_PROPOSAL ' + json.dumps({'language': lang, 'operation': operation, 'payload': payload}), flush=True)
			return 0
		def authorized():
			require(root_scope_authorized(args.approval_file, operation, payload), 'EXACT_OWNER_APPROVAL_REQUIRED')
		authorized()
		journal.mkdir(mode=0o700)
		sync_dir(state)
		durable(journal / 'original.php', original)
		mark(journal, 'prepared', {'language': lang, 'farm': args.farm_target, 'core': args.core_target,
			'previous_contract': old, 'reviewed_contract': contract, 'before_sha256': hashlib.sha256(original).hexdigest(),
			'after_sha256': hashlib.sha256(candidate).hexdigest(), 'mtime_ns': info.st_mtime_ns,
			'atime_ns': info.st_atime_ns, 'mode': stat.S_IMODE(info.st_mode), 'gid': info.st_gid})
		installed()
		require(config_unchanged(path, info, original), 'CONFIG_CHANGED_BEFORE_WRITE')
		try:
			authorized()
			install_config(path, journal, candidate, 'candidate.php', info, authorized)
			authorized()
			# Verify the actual FPM config, not just the value on disk. Invalidate only the edited file.
			for l in LANGS:
				enabled = True if l == lang else before[l][0]['scope_enabled']
				a = cli_probe(folder, plan, l, enabled, fds)
				authorized()
				b, _ = http_probe(meta, l, enabled, invalidate=l == lang, selected=before[l][1])
				compare_scope(a, b)
				compare(a, before[l][0])
				require(a['scope_value'] == (contract if l == lang else before[l][0]['scope_value']), 'SCOPE_VALUE_CHANGED')
				current = invoke(native, state, plan, reviews, l, 'preflight', fds)
				require(current['configured_review_descriptor_sha256'] == preflights[l]['configured_review_descriptor_sha256'], 'REVIEW_CHANGED')
				invoke(native, state, plan, reviews, l, 'dependency-observation', fds, current)
			require(path.read_bytes() == candidate, 'CONFIG_CHANGED_AFTER_WRITE')
			installed()
			authorized()
			mark(journal, 'committed', {'language': lang, 'scope_enabled': True, 'cli_fpm': True, 'both_seals_current': True})
		except BaseException:
			# Preserve the durable receipt. Ambiguity is not permission
			# for a second rename, automatic restore, or replay.
			print('WD_SCOPE_REBIND=RECONCILIATION_REQUIRED; DO_NOT_REPLAY', flush=True)
			raise
		print('WD_SCOPE_REBIND=COMPLETE; LANGUAGE=' + lang.upper(), flush=True)
		return 0

def main():
	global MW, CORE, MAINT, WRAPPER, ACTIVATION_PINS
	p = argparse.ArgumentParser(description=__doc__)
	p.add_argument('--language', required=True, choices=LANGS)
	p.add_argument('--confirm', required=True)
	p.add_argument('--farm-target', required=True)
	p.add_argument('--core-target', required=True)
	p.add_argument('--farm-root', required=True, type=Path)
	p.add_argument('--activation-farm', required=True)
	p.add_argument('--activation-core', required=True)
	p.add_argument('--identity-fr', required=True)
	p.add_argument('--identity-en', required=True)
	mode = p.add_mutually_exclusive_group(required=True)
	mode.add_argument('--propose', action='store_true', help='Observe exact recovery; do not write configuration or receipts')
	mode.add_argument('--approval-file', type=Path, help='Existing independent, root-owned exact approval.json')
	p.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
	args = p.parse_args()
	require(args.confirm == 'rebind-' + args.language + '-scope', 'CONFIRMATION_REQUIRED')
	require(SHA.fullmatch(args.farm_target) and SHA.fullmatch(args.core_target), 'EXACT_RELEASE_REQUIRED')
	require(args.propose or args.approval_file.is_absolute(), 'EXACT_OWNER_APPROVAL_REQUIRED')
	require(SHA.fullmatch(args.activation_farm) and SHA.fullmatch(args.activation_core) and
		valid_hex(args.identity_fr) and valid_hex(args.identity_en), 'REVIEWED_ANCHOR_REQUIRED')
	MW = args.farm_root
	require(MW.is_absolute() and MW.resolve(strict=True) == MW and re.fullmatch(r'/[A-Za-z0-9_./-]+', str(MW)), 'FARM_ROOT')
	CORE = MW / 'extensions/Wikidebates'
	MAINT = CORE / 'maintenance'
	WRAPPER = MW / 'maintenance/withFarmDeploymentLock.py'
	ACTIVATION_PINS = (args.activation_farm, args.activation_core)
	IDENTITY.update(fr=args.identity_fr, en=args.identity_en)
	PINS.update({MW: args.farm_target, CORE: args.core_target})
	return worker_main(args) if args.worker else root_main(args)

if __name__ == '__main__':
	try:
		sys.exit(main())
	except Refusal as e:
		print('WD_SCOPE_REFUSED=' + (str(e) if re.fullmatch(r'[A-Z_a-z0-9-]{1,100}', str(e)) else 'REFUSAL'), flush=True)
		sys.exit(1)
	except Exception as e:
		print('WD_SCOPE_STOPPED=' + type(e).__name__, flush=True)
		sys.exit(1)
