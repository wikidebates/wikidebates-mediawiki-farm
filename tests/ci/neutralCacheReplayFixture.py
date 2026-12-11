#!/usr/bin/env python3
"""CI-only actual neutral Git checkout and real cache replay fixture.

This deliberately does not invoke the production updater or certify a release.
The separate orchestration fixture exercises the actual updater with synthetic
native boundaries. Here the actual pinned MediaWiki cache validators and
loopback HTTP/CLI are exercised across the same narrow class of Git delta.
"""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "extensions/Wikidebates"
PIN = "65965b906bfc64be51cbfeeaca472cf4e8fd6978"
TARGET_FILE = "tests/ci/testRunCacheMaintenance.py"
RECORD = Path(os.environ["RUNNER_TEMP"]) / "wd-neutral-cache-checkouts.json"
METHOD = "\n\t/** TEST ONLY: replay real cache bytes across two actual neutral Git merges. */\n\tpublic function probeNeutralCheckout( string $argument, callable $checkout ): void {\n\t\t$cases = [\n\t\t\t'vector' => [ 'vector', VectorCacheEligibility::REVIEWED_DESKTOP_UA ],\n\t\t\t'android' => [ 'minerva', 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36' ],\n\t\t\t'iphone' => [ 'minerva', 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 Version/17.6 Mobile/15E148 Safari/604.1' ],\n\t\t];\n\t\t// Warm three independent exact variants, never install a profile.\n\t\tcheck( !is_file( $this->state . '/profile-review.json' ), 'Exact variant fixture, no sharing approval' );\n\t\t$before = $this->renderCount();\n\t\t$bodies = [];\n\t\tforeach ( $cases as $name => [ $skin, $ua ] ) {\n\t\t\t$cold = $this->request( $argument, $skin, [], [], $ua );\n\t\t\tsame( 'MISS', $cold['cache'], 'Cold neutral-release fixture ' . $name );\n\t\t\t$bodies[$name] = hash( 'sha256', $cold['body'] );\n\t\t}\n\t\tsame( $before + 3, $this->renderCount(), 'Three independent exact cold variants' );\n\t\t$snapshot = function () use ( $argument, $cases, $bodies ): array {\n\t\t\t$before = $this->renderCount();\n\t\t\tforeach ( $cases as $name => [ $skin, $ua ] ) {\n\t\t\t\t$r = $this->request( $argument, $skin, [], [], $ua );\n\t\t\t\tsame( 'HIT', $r['cache'], 'Exact variant still admitted: ' . $name );\n\t\t\t\tsame( $bodies[$name], hash( 'sha256', $r['body'] ), 'Exact HTML bytes: ' . $name );\n\t\t\t\t$this->transport( $r );\n\t\t\t}\n\t\t\tsame( $before, $this->renderCount(), 'No new skin render on three HTTP hits' );\n\t\t\t$key = hash( 'sha256', \\MediaWiki\\Title\\Title::newFromText( $argument )->getPrefixedDBkey() );\n\t\t\t$files = [];\n\t\t\tforeach ( glob( $this->state . '/html/*/' . substr( $key, 0, 2 ) . '/' . $key . '/*' ) as $path ) {\n\t\t\t\tif ( !str_ends_with( $path, '.reviewed.cache' ) && basename( $path ) !== 'generation' ) {\n\t\t\t\t\tcontinue;\n\t\t\t\t}\n\t\t\t\tclearstatcache( true, $path );\n\t\t\t\tcheck( is_file( $path ) && !is_link( $path ), 'Ordinary reviewed cache fixture file' );\n\t\t\t\t$files[$path] = [ hash_file( 'sha256', $path ), fileinode( $path ), filemtime( $path ) ];\n\t\t\t}\n\t\t\tcheck( count( array_filter( array_keys( $files ), static fn ( $path ) =>\n\t\t\t\tstr_ends_with( $path, '.reviewed.cache' ) ) ) === 3, 'Exactly three reviewed HTML files' );\n\t\t\tksort( $files );\n\t\t\treturn $files;\n\t\t};\n\t\t$local = function () use ( $argument ): void {\n\t\t\t$id = \\MediaWiki\\Title\\Title::newFromText( $argument )->getArticleID();\n\t\t\t$target = '--page-id=' . $id;\n\t\t\t$before = $this->renderCount();\n\t\t\t$r = $this->profileMaintenance( [ 'Wikidebates:prepareVectorViewCache', $target, '--json' ] );\n\t\t\tcheck( preg_match( '/\"state\"\\s*:\\s*\"LOCAL_HIT\"/', $r ), 'Actual Vector CLI exact local hit: ' . $r );\n\t\t\tforeach ( [ 'android', 'iphone' ] as $device ) {\n\t\t\t\t$r = $this->profileMaintenance( [ 'MinervaFileCache:prewarm', $target, '--device=' . $device, '--skip-valid' ] );\n\t\t\t\tcheck( preg_match( '/\"LOCAL_HIT\"\\s*:\\s*1\\b/', $r ), 'Actual mobile CLI local hit: ' . $r );\n\t\t\t}\n\t\t\tsame( $before, $this->renderCount(), 'Three independent CLI local hits need no skin render' );\n\t\t};\n\t\t$local();\n\t\t$direct = $this->readApi( $argument, 'vector', 'parser', 'neutral-direct-cold' );\n\t\t$this->readApi( $argument, 'minerva', 'fragment-cache', 'neutral-direct-warm' );\n\t\t$files = $snapshot();\n\t\t$directFiles = $this->readingSnapshot( $argument );\n\t\tcheck( $directFiles !== [], 'Direct reading fixture exists' );\n\t\t$before = $this->renderCount();\n\t\t$checkout( 1 );\n\t\tsame( $files, $snapshot(), 'Actual neutral Git checkout preserves HTML files and generations' );\n\t\t$local();\n\t\t$after = $this->readApi( $argument, 'minerva', 'fragment-cache', 'neutral-direct-after-checkout' );\n\t\tsame( $direct['html'], $after['html'], 'Direct Reading exact bytes survive checkout' );\n\t\tsame( $directFiles, $this->readingSnapshot( $argument ), 'Direct fragment file unchanged' );\n\t\tsame( $before, $this->renderCount(), 'No additional render for direct-phase replay' );\n\t\t// Second independent neutral checkout exercises an HTML-derived fragment.\n\t\t$derived = $this->targetedDerived( $argument );\n\t\t$derivedFiles = $this->readingSnapshot( $argument );\n\t\tcheck( $derivedFiles !== [], 'Derived fragment exists' );\n\t\t$before = $this->renderCount();\n\t\t$checkout( 2 );\n\t\tsame( $files, $snapshot(), 'Second checkout preserves all original HTML files' );\n\t\t$local();\n\t\t$after = $this->readApi( $argument, 'vector', 'fragment-cache', 'neutral-derived-after-checkout' );\n\t\tsame( $derived['html'], $after['html'], 'Derived Reading exact bytes survive checkout' );\n\t\tsame( $derivedFiles, $this->readingSnapshot( $argument ), 'Derived fragment file unchanged' );\n\t\tsame( $before, $this->renderCount(), 'No additional render for derived-phase replay' );\n\t\t$this->setFlag( 'deny-parent', true );\n\t\ttry {\n\t\t\tforeach ( $cases as [ $skin, $ua ] ) {\n\t\t\t\t$r = $this->request( $argument, $skin, [], [], $ua );\n\t\t\t\tcheck( !in_array( $r['cache'], [ 'HIT', 'MISS' ], true ), 'Real parent permission still vetoes retained cache' );\n\t\t\t}\n\t\t} finally { $this->setFlag( 'deny-parent', false ); }\n\t\tsame( $files, $snapshot(), 'Restored permission re-admits unchanged original files' );\n\t\techo 'WD_NEUTRAL_CACHE_REPLAY ' . json_encode( [\n\t\t\t'language' => $this->language, 'actual_neutral_git_checkouts' => 2,\n\t\t\t'exact_html_variants' => 3, 'http_hits' => true, 'cli_local_hits' => true,\n\t\t\t'html_file_identity_preserved' => true, 'direct_fragment_preserved' => true,\n\t\t\t'derived_fragment_preserved' => true, 'additional_skin_renders' => 0,\n\t\t\t'permission_veto' => true, 'production_authority' => false,\n\t\t], JSON_THROW_ON_ERROR ) . \"\\n\";\n\t}\n\n"
PROBE = "\t\tif ( getenv( 'WD_TEST_NEUTRAL_RELEASE_REPLAY' ) === '1' ) {\n\t\t\t$epoch = $publish();\n\t\t\t$original = $hit( $b );\n\t\t\tcheck( $original instanceof ParserOutput, 'Original real ParserCache is admitted' );\n\t\t\t$proof = $original->getExtensionData( GraphRenderCache::DATA_KEY );\n\t\t\t$expiry = $original->getCacheExpiry();\n\t\t\t$cacheTime = $original->getCacheTime();\n\t\t\t$direct = $fragment();\n\t\t\tsame( 'fragment-cache', $direct['source'], 'Original direct CLI fragment exists' );\n\t\t\t$commit();\n\t\t\t$httpLab->probeNeutralCheckout( $b, static function ( int $phase ) use (\n\t\t\t\t$epoch, $contract, $language, $publish, $hit, $b, $original, $proof,\n\t\t\t\t$expiry, $cacheTime, $fragment, $direct, $commit\n\t\t\t): void {\n\t\t\t\t$process = proc_open( [ 'python3', MW_INSTALL_PATH . '/tests/ci/neutralCacheReplayFixture.py',\n\t\t\t\t\t'apply', (string)$phase ], [ STDIN, STDOUT, STDERR ], $pipes, MW_INSTALL_PATH );\n\t\t\t\tcheck( is_resource( $process ) && proc_close( $process ) === 0, 'Actual neutral checkout succeeds' );\n\t\t\t\tsame( $contract, GraphReadReview::configuredContract( $language ), 'Configured contract unchanged' );\n\t\t\t\tsame( $epoch, $publish(), 'Ordinary fixture renewal keeps generation after checkout' );\n\t\t\t\t$next = $hit( $b );\n\t\t\t\tcheck( $next instanceof ParserOutput, 'Original ParserCache still admitted after checkout' );\n\t\t\t\tsame( $proof, $next->getExtensionData( GraphRenderCache::DATA_KEY ), 'Original ParserCache proof unchanged' );\n\t\t\t\tsame( $original->getText(), $next->getText(), 'Original ParserCache bytes unchanged' );\n\t\t\t\tsame( $expiry, $next->getCacheExpiry(), 'Original parser expiry unchanged' );\n\t\t\t\tsame( $cacheTime, $next->getCacheTime(), 'Original parser cache timestamp unchanged' );\n\t\t\t\t$r = $fragment();\n\t\t\t\tsame( 'fragment-cache', $r['source'], 'Direct CLI fragment retained after checkout' );\n\t\t\t\tsame( $direct['html'], $r['html'], 'Direct CLI fragment bytes unchanged' );\n\t\t\t\t$commit();\n\t\t\t} );\n\t\t\t// A genuine current-certificate expiry must still close admission.\n\t\t\t$db->update( Journal::TABLE, [ 'wagc_valid_until' => time() - 1 ],\n\t\t\t\t[ 'wagc_namespace' => -1, 'wagc_title' => '', 'wagc_page' => 0 ], __METHOD__ );\n\t\t\t$commit();\n\t\t\tcheck( !$hit( $b ), 'Expired current certificate rejects original ParserCache' );\n\t\t\t$httpLab->assertLocal( $b, false );\n\t\t\t$httpLab->closed( $b, [ $alpha, $beta ], 'wk-graph-navigation-unavailable' );\n\t\t\t$httpLab->readApi( $b, 'vector', 'parser', 'neutral-expired-current-certificate' );\n\t\t\techo 'WD_NEUTRAL_PARSER_REPLAY ' . json_encode( [\n\t\t\t\t'language' => $language, 'parser_bytes_proof_expiry_preserved' => true,\n\t\t\t\t'direct_cli_fragment_preserved' => true, 'generation_preserved' => true,\n\t\t\t\t'expired_certificate_veto' => true, 'production_authority' => false,\n\t\t\t], JSON_THROW_ON_ERROR ) . \"\\n\";\n\t\t\treturn;\n\t\t}\n"


def git(*args, root=ROOT):
	return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.STDOUT)


def replace_once(path, anchor, replacement):
	text = path.read_text()
	if text.count(anchor) != 1:
		raise RuntimeError("Unexpected pinned fixture anchor: " + path.name)
	path.write_text(text.replace(anchor, replacement))


def guard():
	if (os.environ.get("CI") != "true" or os.environ.get("GITHUB_ACTIONS") != "true" or
			os.environ.get("WD_TEST_DISPOSABLE_MARIADB") != "1" or
			not Path(os.environ["WD_TEST_MARIADB_SOCKET"]).is_socket() or
			not Path(os.environ["WD_TEST_MARIADB_SOCKET"]).parent.name.startswith("wikidebates-lab-") or
			not ROOT.is_relative_to(Path(os.environ["GITHUB_WORKSPACE"]).resolve()) or
			(ROOT / "LocalSettings.php").exists() or
			git("rev-parse", "HEAD", root=CORE).decode().strip() != PIN):
		raise RuntimeError("Only a guarded disposable exact Core HTTP fixture is permitted")
	# The pinned runtime sources must remain unmodified. Only two existing
	# test files are injected in the disposable checkout.
	changed = set(git("diff", "--name-only", root=CORE).decode().splitlines())
	if not changed <= {"tests/argumentGraphHttpLab.php", "tests/argumentGraphRecentDebates.php"}:
		raise RuntimeError("Unexpected Core fixture source modifications")


def delta(before, after):
	raw = git("diff", "--raw", "--no-abbrev", "-z", "--no-renames", before, after, "--")
	d = runpy.run_path(str(ROOT / "maintenance/deployCompatibleGraphRelease.py"))
	if (not d["dispatcher_neutral_delta"](raw) or
			d["changes"](raw) != [(TARGET_FILE, "100644", "100644")]):
		raise RuntimeError("Not the exact neutral test-file delta")


def prepare():
	guard()
	if RECORD.exists():
		raise RuntimeError("Fixture already prepared")
	if git("status", "--porcelain", "--untracked-files=no", "--ignore-submodules=all").strip():
		raise RuntimeError("Unexpected dirty tracked Farm fixture")
	old = git("rev-parse", "HEAD").decode().strip()
	git("config", "user.name", "Neutral cache fixture")
	git("config", "user.email", "fixture@example.invalid")
	git("switch", "-c", "wd-neutral-fixture-target")
	targets = []
	for phase in (1, 2):
		with (ROOT / TARGET_FILE).open("a") as out:
			out.write("\n# Disposable neutral fixture phase " + str(phase) + "\n")
		git("add", "--", TARGET_FILE)
		git("-c", "core.hooksPath=/dev/null", "commit", "-m", "Disposable neutral fixture")
		targets.append(git("rev-parse", "HEAD").decode().strip())
		delta(old if phase == 1 else targets[0], targets[-1])
	git("switch", "-c", "wd-neutral-fixture-before", old)
	RECORD.write_text(json.dumps({"old": old, "targets": targets}))
	lab = CORE / "tests/argumentGraphHttpLab.php"
	recent = CORE / "tests/argumentGraphRecentDebates.php"
	for path in (lab, recent):
		if path.read_bytes() != git("show", "HEAD:" + str(path.relative_to(CORE)), root=CORE):
			raise RuntimeError("Fixture differs from pinned source")
	replace_once(lab, "\n\tpublic function close(): void {", METHOD + "\n\tpublic function close(): void {")
	replace_once(recent, "getenv( 'WD_TEST_REVIEWED_PARALLEL' ) !== '1' ) {",
		"getenv( 'WD_TEST_REVIEWED_PARALLEL' ) !== '1' &&\n\tgetenv( 'WD_TEST_NEUTRAL_RELEASE_REPLAY' ) !== '1' ) {")
	replace_once(recent, "\t\tif (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {",
		PROBE + "\t\tif (getenv('WD_TEST_REVIEWED_PARALLEL') === '1') {")
	print("NEUTRAL_CACHE_FIXTURE_PREPARED=PASS", flush=True)


def apply(phase):
	guard()
	if phase not in (1, 2):
		raise RuntimeError("Unknown fixture phase")
	record = json.loads(RECORD.read_text())
	before = record["old"] if phase == 1 else record["targets"][0]
	target = record["targets"][phase - 1]
	if git("rev-parse", "HEAD").decode().strip() != before:
		raise RuntimeError("Unexpected predecessor checkout")
	delta(before, target)
	git("-c", "core.hooksPath=/dev/null", "-c", "submodule.recurse=false",
		"merge", "--ff-only", "--no-overwrite-ignore", target)
	if git("rev-parse", "HEAD").decode().strip() != target:
		raise RuntimeError("Neutral checkout did not reach target")
	guard()
	print("NEUTRAL_GIT_CHECKOUT=" + str(phase), flush=True)


if __name__ == "__main__":
	if sys.argv[1:] == ["prepare"]:
		prepare()
	elif len(sys.argv) == 3 and sys.argv[1] == "apply":
		apply(int(sys.argv[2]))
	else:
		raise RuntimeError("Expected fixture prepare or apply")
