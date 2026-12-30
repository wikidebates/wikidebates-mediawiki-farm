import importlib.util
import pathlib
import tempfile
import unittest
import json
from unittest.mock import patch, Mock
from types import SimpleNamespace
from contextlib import ExitStack, redirect_stdout
from io import StringIO

path=pathlib.Path(__file__).resolve().parents[2] / 'maintenance/rebindGraphScope.py'
spec=importlib.util.spec_from_file_location('candidate',path)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.MW=pathlib.Path('/fixture')
m.CORE=m.MW/'extensions/Wikidebates'
m.MAINT=m.CORE/'maintenance'
m.IDENTITY.update(fr='e'*64,en='f'*64)
m.ACTIVATION_PINS=('1'*40,'2'*40)

class NativeTests(unittest.TestCase):
	def setUp(self):
		self.state={'relation_binding':{}}
		self.review={'x':'review'}
		self.observed={'ready':True,'database_sha256':'a'*64,'coverage_certified':False,
					   'readers_enabled':False,'event':'preflight'}
		self.native={'stable_binding_present':lambda state:'relation_binding' in state,
					 'load':lambda p:self.state,
					 'reviewed_database_matches':lambda r,o,s:s is self.state and o.get('db',True),
					 'reviewed_installation_matches':lambda r,o,s:s is self.state and o.get('installation',True),
					 'shared_review_matches':lambda p,r,o:o.get('shared',True)}
	def test_stable_and_legacy_absent(self):
		self.assertTrue(m.stable_preflight(self.native,self.state,'review',self.review,self.observed))
		self.assertFalse(m.stable_preflight(self.native,{},'review',self.review,self.observed))
	def test_each_refusal(self):
		for key in ('ready','db','installation','shared'):
			with self.subTest(key=key):
				self.assertFalse(m.stable_preflight(self.native,self.state,'review',self.review,self.observed|{key:False}))
	def test_current_database_for_status(self):
		plan={'binding':{'config':{'fr':{'base':str(m.MW/'LocalSettings.php'),'server':'fr.wikidebates.org','wiki':None}}},'tokens':{'fr':'token'},'databases':{'fr':'b'*64}}
		event={'event':'dependency-observation','coverage_certified':False,'readers_enabled':False,
			   'format':'dependency-observation-v1','action':'status','authoritative':False}
		with patch.object(m,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(event).encode()+b'\n')) as run,patch.object(m,'check_seal'):
			m.invoke(self.native,pathlib.Path('/state'),plan,{'fr':('/review',{})},'fr','dependency-observation',(),self.observed)
			cmd=run.call_args.args[0]
			self.assertEqual(cmd[cmd.index('--expected-database')+1],'a'*64)
			self.assertNotIn('b'*64,cmd)
		with patch.object(m,'run') as run:
			with self.assertRaises(m.Refusal): m.invoke(self.native,pathlib.Path('/state'),plan,{'fr':('/review',{})},'fr','dependency-observation',())
			run.assert_not_called()
	def test_proposal_binds_release_bytes_and_reviews(self):
		args=SimpleNamespace(language='fr',farm_target='a'*40,core_target='b'*40)
		w={'contract':'c'*64,'scope_value':'d'*64,'scope_enabled':False,'identity_review':'e'*64,'physical_sha256':'f'*64,'instance_sha256':'0'*64}
		before={l:(dict(w),None) for l in m.LANGS}
		pre={l:{'configured_review_descriptor_sha256':'1'*64} for l in m.LANGS}
		info=path.stat()
		op,p=m.scope_proposal(args,before,pre,b'old',b'new',info)
		self.assertEqual((op,p),m.scope_proposal(args,before,pre,b'old',b'new',info))
		self.assertNotEqual(p,m.scope_proposal(args,before,pre,b'old!',b'new',info)[1])
		self.assertNotEqual(p,m.scope_proposal(args,before,pre,b'old',b'new!',info)[1])
		pre['en']['configured_review_descriptor_sha256']='2'*64
		self.assertNotEqual(p,m.scope_proposal(args,before,pre,b'old',b'new',info)[1])
		args.core_target='0'*40
		self.assertNotEqual(op,m.scope_proposal(args,before,pre,b'old',b'new',info)[0])
	def test_probe_states_and_native_review(self):
		row={'format':'graph-scope-observation-v1','language':'fr','sapi':'cli','contract':'a'*64,
			 'identity_review':'e'*64,'descriptor_sha256':'b'*64,'physical_sha256':'c'*64,
			 'instance_sha256':'d'*64,'clean_fence':True,'publication_rows':0}
		for value, enabled in ((False,False), ('a'*64,True), ('f'*64,False)):
			data=b'WD_SCOPE_PROBE '+json.dumps(row|{'scope_value':value,'scope_enabled':enabled}).encode()
			self.assertEqual(m.parse_probe(data,'fr','cli',None)['scope_disabled'],value is False)
			with self.assertRaises(m.Refusal): m.parse_probe(data,'fr','cli',not enabled)
		for key,value in (('identity_review','0'*64),('clean_fence',False),('descriptor_sha256','bad')):
			data=b'WD_SCOPE_PROBE '+json.dumps(row|{'scope_value':False,'scope_enabled':False,key:value}).encode()
			with self.assertRaises(m.Refusal): m.parse_probe(data,'fr','cli',None)
	def test_absent_or_webmaster_approval_refused(self):
		with tempfile.TemporaryDirectory() as d:
			f=pathlib.Path(d)/'approval.json'
			self.assertFalse(m.root_scope_authorized(f,'a'*64,'b'*64))
			f.write_text(json.dumps({'version':1,'expires_at':9999999999,'approvals':{'a'*64:'b'*64}}))
			self.assertFalse(m.root_scope_authorized(f,'a'*64,'b'*64))
	def test_approval_rechecked_before_rename(self):
		with tempfile.TemporaryDirectory() as d:
			p=pathlib.Path(d); config=p/'settings.php'; config.write_bytes(b'old')
			journal=p/'journal';journal.mkdir()
			old=config.stat()
			with patch.object(m,'run',return_value=SimpleNamespace(returncode=0)),patch.object(m.os,'listxattr',return_value=[]):
				with self.assertRaises(m.Refusal):
					m.install_config(config,journal,b'new','candidate.php',old,lambda: m.require(False,'REVOKED'))
				self.assertEqual(config.read_bytes(),b'old')
				self.assertEqual((journal/'candidate.php').read_bytes(),b'new')

class WorkerTests(unittest.TestCase):
	def run_fixture(self, propose, consent, revoke_after_write=False, current=False, disabled=False, peer_enabled=False):
		with tempfile.TemporaryDirectory() as d,ExitStack() as stack:
			root=pathlib.Path(d)/'wiki'; root.mkdir()
			cfg=root/'LocalSettings_fr.php';cfg.write_bytes(b'original')
			state=pathlib.Path(d)/'state';state.mkdir()
			(state/'launcher.lock').touch()
			updates=pathlib.Path(d)/'files'/'wikidebates-updates';updates.mkdir(parents=True,mode=0o700)
			(updates/'updater.lock').touch()
			args=SimpleNamespace(language='fr',farm_target='a'*40,core_target='b'*40,propose=propose,approval_file=pathlib.Path('/not-real/approval.json'))
			before={'contract':'c'*64,'scope_value':'d'*64,'scope_enabled':False,'identity_review':'e'*64,'physical_sha256':'f'*64,'instance_sha256':'0'*64,'language':'fr','database':'frwikidebates','identities':5,'descriptor_sha256':'a'*64,'scope_disabled':False}
			def probe(lang,enabled=None):
				if enabled is None:
					enabled = current if lang == 'fr' else peer_enabled
				is_disabled = disabled and lang == 'fr'
				return before|{'language':lang,'scope_enabled':enabled,'scope_disabled':is_disabled,'scope_value':False if is_disabled else before['contract'] if enabled else before['scope_value']}
			native={'load':lambda p:{'binding':{'mediawiki':str(root)}},'deployment_hold_allows':lambda *x:True,'pending_handoff':lambda *x:None,'reviewed_inputs':lambda *x:{'fr':('/reviewfr',{}),'en':('/reviewen',{})}}
			funcs={'installed':Mock(),'discover_campaign':lambda:(state,''),'read_private':lambda *x:b'{}','latest_receipt':lambda *x:{},'review_paths':lambda *x:{'fr':'/reviewfr','en':'/reviewen'},'invoke':lambda *x,**k:{'configured_review_descriptor_sha256':'a'*64,'database_sha256':('b' if x[4]=='fr' else 'c')*64},'cli_probe':lambda folder,plan,l,enabled,fds:probe(l,enabled),'http_probe':lambda meta,l,enabled,**k:(probe(l,enabled),'127.0.0.1'),'compare_scope':lambda *x:None,'compare':lambda *x:None,'config_snapshot':lambda l:(cfg,cfg.stat(),cfg.read_bytes()),'approved_replacement':lambda *x:b'candidate','root_scope_authorized':Mock(side_effect=([True,True,True,False] if revoke_after_write else None),return_value=consent),'install_config':Mock(side_effect=lambda path,journal,data,name,info,auth: (auth(),path.write_bytes(data)))}
			for k,v in funcs.items(): stack.enter_context(patch.object(m,k,v))
			stack.enter_context(patch.object(m,'MW',root));stack.enter_context(patch.object(m.Path,'home',return_value=pathlib.Path(d)))
			stack.enter_context(patch.object(m.pwd,'getpwuid',return_value=SimpleNamespace(pw_name='webmaster')))
			stack.enter_context(patch.object(m.os,'chdir'))
			stack.enter_context(patch.object(m.os,'umask'))
			stack.enter_context(patch.dict(m.os.environ,{'WD_FARM_DEPLOY_LOCK_MODE':'exclusive','WD_FARM_DEPLOY_LOCK_FD':'1'}))
			stack.enter_context(patch.object(m.runpy,'run_path',side_effect=[{'validate_inherited_lock':lambda *x:1,'LOCK_DIR':None},native]))
			out=StringIO()
			journal=state/('scope-rebind-v1-'+args.farm_target+'-fr')
			with redirect_stdout(out):
				if not (current or disabled) and not propose and (not consent or revoke_after_write):
					with self.assertRaisesRegex(m.Refusal,'EXACT_OWNER_APPROVAL_REQUIRED'): m.worker_main(args)
				else:
					self.assertEqual(m.worker_main(args),0)
			if current or disabled:
				self.assertIn('DISABLED' if disabled else 'UNCHANGED',out.getvalue())
				funcs['root_scope_authorized'].assert_not_called()
			elif propose:
				self.assertIn('WD_SCOPE_PROPOSAL ',out.getvalue())
				funcs['root_scope_authorized'].assert_not_called()
			if current or disabled or propose or not consent:
				self.assertFalse(journal.exists())
				self.assertEqual(cfg.read_bytes(),b'original')
				funcs['install_config'].assert_not_called()
			else:
				self.assertEqual(cfg.read_bytes(),b'candidate')
				self.assertEqual((journal/'committed.json').is_file(),not revoke_after_write)
				funcs['install_config'].assert_called_once()
				if revoke_after_write:
					self.assertIn('RECONCILIATION_REQUIRED',out.getvalue())
					self.assertTrue((journal/'prepared.json').is_file())
	def test_propose_read_only(self): self.run_fixture(True,False)
	def test_refusal_precedes_receipt_and_write(self): self.run_fixture(False,False)
	def test_authorized_fixture_one_write(self): self.run_fixture(False,True)
	def test_revocation_after_rename_no_replay_or_commit(self): self.run_fixture(False,True,True)
	def test_current_no_write(self): self.run_fixture(False,False,current=True)
	def test_disabled_no_write(self): self.run_fixture(False,False,disabled=True)
	def test_independent_peer_already_current(self): self.run_fixture(False,True,peer_enabled=True)

if __name__=='__main__':unittest.main(verbosity=2)
