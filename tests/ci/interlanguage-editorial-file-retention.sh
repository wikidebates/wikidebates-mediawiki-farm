#!/usr/bin/env bash
# Sourced only at the end of the disposable six-edition integration.
[[ "${CI:-}" == true && "${GITHUB_ACTIONS:-}" == true ]]
[[ "${GITHUB_HEAD_REF:-}" == test/398-editorial-file-retention ]]
[[ "${WD_EDITORIAL_CACHE_LAB:-}" == 1 ]]
test ! -e LocalSettings.php
test "$(git -C extensions/Interlanguage rev-parse HEAD)" = "3cefefda1d8928a544d8b35ae2987e3984cae3e1"
test "$(git -C extensions/Wikidebates rev-parse HEAD)" = "a55f937d51230545ff076459ef21774d9861e45d"
for lang in fr en; do
	mkdir -m 700 "$config/$lang/editorial-html" "$config/$lang/editorial-reading" "$config/$lang/editorial-native"
	cat >> "$config/$lang/LocalSettings.php" <<'PHP'
if ( getenv('CI') !== 'true' || getenv('GITHUB_ACTIONS') !== 'true' ||
	!in_array($wgDBname, ['ill_ci_fr', 'ill_ci_en'], true) ) {
	throw new RuntimeException('Wrong disposable editorial file cache context');
}
wfLoadExtension('Wikidebates');
wfLoadExtension('MinervaFileCache');
$wgParserCacheType = CACHE_DB;
$wgParserCacheExpireTime = 45;
$wgWikidebatesNativeGraphReadReview = [
	'language' => $wgLanguageCode, 'campaign_id' => str_repeat('d', 32),
	'database_sha256' => str_repeat('b', 64), 'capture_sha256' => str_repeat('c', 64),
	'producer_runtime_sha256' => str_repeat('d', 64), 'maintenance_runtime_sha256' => str_repeat('e', 64),
	'review_sha256' => str_repeat('f', 64), 'web_deployment_sha256' => str_repeat('a', 64),
	'reader_review_sha256' => str_repeat('9', 64),
	'schema_sha256' => [
		'wk_argument_graph_change' => str_repeat('1', 64),
		'wk_argument_graph_edge' => str_repeat('2', 64),
		'wk_argument_graph_page' => str_repeat('3', 64),
	],
];
$wgWikidebatesNativeGraphCacheReuse = true;
$wgWikidebatesNativeGraphHtmlCacheReuse = true;
$wgMinervaFileCacheEnabled = true;
$wgMinervaFileCacheDirectory = __DIR__ . '/editorial-html';
$wgMinervaFileCacheEpoch = '1';
$wgMinervaFileCacheTTL = 0;
$wgMinervaFileCacheMaxBytes = 8388608;
$wgMinervaFileCacheDebugHeaders = true;
$wgWikidebatesNativeGraphParentFileRetention = true;
$wgWikidebatesNativeGraphFileReplayReview = [ 'security_epoch' => str_repeat('d', 64), 'legacy_sources' => [] ];
$wgWikidebatesNativeGraphIndirectFileRetention = str_repeat('d', 64);
$wgWikidebatesNativeGraphIndependentFileDeadline = str_repeat('d', 64);
$wgWikidebatesNativeGraphEditorialLanguageLinks = str_repeat('d', 64);
$wgWikidebatesInterlanguageHtmlReplay = false;
$wgWikidebatesInterlanguageHtmlPublication = false;
$wgWikidebatesInterlanguageDurableFileReplay = false;
$wgWikidebatesInterlanguageReadingReplay = false;
$wgWikidebatesNativeGraphStandardVectorProfile = true;
$wgMinervaFileCacheSharedMobileProfile = true;
$wgWikidebatesReadingCacheDirectory = __DIR__ . '/editorial-reading';
$wgWikidebatesReadingCacheTTL = 0;
$wgWikidebatesReadingFragments = true;
$wgWikidebatesReadingSharedFragments = true;
$wgUseFileCache = true;
$wgFileCacheDirectory = __DIR__ . '/editorial-native';
$wgDefaultSkin = 'vector';
$wgMFAutodetectMobileView = true;
PHP
	MW_CONFIG_FILE="$config/$lang/LocalSettings.php" php maintenance/run.php update --quick
	printf '%s\n' 'if (!\MediaWiki\Extension\Wikidebates\Reading\FileSecurityFence::rotate(\MediaWiki\MediaWikiServices::getInstance()->getMainConfig()->get("MinervaFileCacheDirectory"), \MediaWiki\WikiMap\WikiMap::getCurrentWikiId(), null, str_repeat("d",64))) { exit(1); }' | MW_CONFIG_FILE="$config/$lang/LocalSettings.php" php maintenance/run.php eval
done
# Use actual edits and native post-commit jobs, not forged payloads.
edit_page fr 'WD editorial FR source' 'WD public French local content [[en:WD editorial EN peer]]'
edit_page en 'WD editorial EN peer' $'== Summary ==\nWD public English local content\n\n== Parent debates ==\n'
edit_page fr 'WD editorial supplemental' $'== Summary ==\nWD public French supplemental content\n\n== Parent debates ==\n'
edit_page en 'WD editorial supplemental' 'WD public same-title English peer'
run_purges
# Explicitly prove the supplemental/native mappings exist before publication.
test "$(sql ill_ci_fr -e "SELECT COUNT(*) FROM langlinks JOIN page ON page_id=ll_from WHERE page_title='WD_editorial_FR_source' AND ll_lang='en'")" = 1
test "$(sql ill_ci_fr -e "SELECT COUNT(*) FROM interlanguage_links JOIN page ON page_id=ill_from WHERE page_title='WD_editorial_supplemental' AND ill_lang='en'")" = 1
test "$(sql ill_ci_en -e "SELECT COUNT(*) FROM page_props JOIN page ON page_id=pp_page WHERE page_title='WD_editorial_EN_peer' AND pp_propname='wikirouge-langlinks'")" = 1
export WD_EDITORIAL_CONFIG="$config"
python3 - <<'PY'
import os, pathlib, hashlib, gzip, json, time, subprocess, urllib.parse, urllib.request
root = pathlib.Path(os.environ['WD_EDITORIAL_CONFIG'])
ports = {'fr':18782, 'en':18781}
ua = {'vector':'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36',
      'minerva':'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36'}
def query(lang, statement):
    return subprocess.check_output(['mysql','--protocol=TCP','--host=127.0.0.1','--user=root','--batch','--skip-column-names','ill_ci_'+lang,'-e',statement],text=True).strip()
def cli(lang, args, data=None):
    return subprocess.run(['php','maintenance/run.php',*args],input=data,text=True,check=True,timeout=120,
        env=dict(os.environ,MW_CONFIG_FILE=str(root/lang/'LocalSettings.php')))
def edit(lang, name, text):
    cli(lang,['edit','--user','Admin','--summary','Disposable editorial cache fixture',name.replace('_',' ')],text+'\n')
def http(lang, title, skin, expected):
    url = f'http://127.0.0.1:{ports[lang]}/index.php?' + urllib.parse.urlencode({'title':title.replace('_',' ')})
    req=urllib.request.Request(url,headers={'Accept-Language':lang,'User-Agent':ua[skin]})
    with urllib.request.urlopen(req,timeout=30) as resp:
        body=resp.read()
        diag=resp.headers.get('X-Wikidebates-Graph-HTML-Cache')
        assert resp.status==200 and diag==expected,(lang,title,skin,expected,diag)
        assert b'WD public' in body
        return hashlib.sha256(body).hexdigest()
def reading(lang,title, expected=None):
    params={'action':'wikidebatesreading','page':title.replace('_',' '),'format':'json','formatversion':'2','uselang':lang}
    req=urllib.request.Request(f'http://127.0.0.1:{ports[lang]}/api.php?'+urllib.parse.urlencode(params),headers={'Accept-Language':lang})
    with urllib.request.urlopen(req,timeout=30) as resp:
        result=json.loads(resp.read())['wikidebatesreading']
    assert 'WD public' in result['html'],(lang,title,result['source'],len(result['html']))
    if expected: assert result['source']==expected,(lang,title,result['source'])
    return hashlib.sha256(result['html'].encode()).hexdigest()
def files(lang,title,kind):
    digest=hashlib.sha256(title.encode()).hexdigest()
    directory=root/lang/('editorial-html' if kind=='html' else 'editorial-reading')
    pattern='*.reviewed.cache' if kind=='html' else '*.cache'
    result={}
    for path in directory.glob('*/'+digest[:2]+'/'+digest+'/'+pattern):
        st=path.stat()
        result[str(path)]=(st.st_ino,st.st_mtime_ns,hashlib.sha256(path.read_bytes()).hexdigest())
    return result
def entries(snapshot):
    return [json.loads(gzip.decompress(pathlib.Path(x).read_bytes())) for x in snapshot]
subjects={'en':'WD_editorial_EN_peer','fr':'WD_editorial_supplemental'}
snapshots={}; bodies={}; fragments={}; deadlines=[]
for lang,title in subjects.items():
    for skin in ua: bodies[lang,skin]=http(lang,title,skin,'MISS')
    snapshots[lang,'html']=files(lang,title,'html')
    assert len(snapshots[lang,'html'])==2,snapshots[lang,'html']
    for entry in entries(snapshots[lang,'html']):
        assert entry['identity']['format']=='WikidebatesReviewedGraphHTML-1'
        assert entry['retention']['version']==3 and entry['expires']>entry['publication_source_expires']
        deadlines.append(entry['publication_source_expires'])
    fragments[lang]=reading(lang,title,'vector-file')
    snapshots[lang,'reading']=files(lang,title,'reading')
    assert len(snapshots[lang,'reading'])==1,snapshots[lang,'reading']
    assert entries(snapshots[lang,'reading'])[0]['retention']['version']==3
    for skin in ua: assert http(lang,title,skin,'HIT')==bodies[lang,skin]
    assert reading(lang,title,'fragment-cache')==fragments[lang]
print('WD_EDITORIAL_FR_EN_ORIGINAL_V3=PASS',flush=True)
def stable(lang):
    title=subjects[lang]
    for skin in ua: assert http(lang,title,skin,'HIT')==bodies[lang,skin]
    assert reading(lang,title,'fragment-cache')==fragments[lang]
    for kind in ('html','reading'): assert files(lang,title,kind)==snapshots[lang,kind],(lang,title,kind)
rev=query('en',"SELECT page_latest FROM page WHERE page_title='WD_editorial_EN_peer'")
for links in ('[[en:WD editorial EN peer]] [[de:WD editorial alternate]]','[[en:WD editorial EN peer]]','[[en:WD editorial other peer]]'):
    touched=query('en',"SELECT page_touched FROM page WHERE page_title='WD_editorial_EN_peer'")
    time.sleep(2)
    edit('fr','WD_editorial_FR_source','WD public French changed editorial content '+links)
    cli('fr',['runJobs','--type=purgeDependentWikis','--maxjobs=100'])
    assert query('en',"SELECT page_latest FROM page WHERE page_title='WD_editorial_EN_peer'")==rev
    assert query('en',"SELECT page_touched FROM page WHERE page_title='WD_editorial_EN_peer'")!=touched
    stable('en')
# A real same-title peer move in the dependent edition removes/retargets the
# supplemental link and queues the ordinary central purge. The FR file stays.
touch_fr=query('fr',"SELECT page_touched FROM page WHERE page_title='WD_editorial_supplemental'")
time.sleep(2)
cli('en',['moveBatch','--u','Admin'],'WD editorial supplemental|WD editorial supplemental renamed\n')
cli('en',['runJobs','--type=purgeDependentWikis','--maxjobs=100'])
assert query('fr',"SELECT page_touched FROM page WHERE page_title='WD_editorial_supplemental'")!=touch_fr
stable('fr')
print('WD_EDITORIAL_NATIVE_REMOTE_PURGES_PRESERVE_FILES=PASS',flush=True)
wait=max(0,max(deadlines)-int(time.time())+2)
assert wait<=90,wait
time.sleep(wait)
for lang in subjects: stable(lang)
print('WD_EDITORIAL_ORIGINAL_SOURCE_DEADLINE_PASSED=PASS',flush=True)
# Own edit fences retained files, while a local security revocation refuses
# otherwise admissible originals without needing any foreign observation.
edit('en',subjects['en'],'WD public English locally changed content')
assert not files('en',subjects['en'],'html') and not files('en',subjects['en'],'reading')
print('WD_EDITORIAL_OWN_EDIT_HARD_INVALIDATION=PASS',flush=True)
stable('fr')
cli('fr',['eval'], 'if (!\\MediaWiki\\Extension\\Wikidebates\\Reading\\FileSecurityFence::rotate(\\MediaWiki\\MediaWikiServices::getInstance()->getMainConfig()->get("MinervaFileCacheDirectory"), "ill_ci_fr", str_repeat("d",64), "revoked")) { exit(1); }\n')
req=urllib.request.Request('http://127.0.0.1:18782/index.php?'+urllib.parse.urlencode({'title':subjects['fr']}),headers={'Accept-Language':'fr','User-Agent':ua['vector']})
with urllib.request.urlopen(req,timeout=30) as resp:
    assert resp.headers.get('X-Wikidebates-Graph-HTML-Cache')!='HIT'
assert files('fr',subjects['fr'],'html')==snapshots['fr','html']
print('WD_EDITORIAL_LOCAL_SECURITY_REVOCATION=PASS',flush=True)
print('WD_EDITORIAL_FILE_RETENTION_HTTP=PASS',flush=True)
PY
