#!/usr/bin/env python3
import json,sys,zipfile,hashlib
from pathlib import Path
root,out=map(Path,sys.argv[1:]); summary={'scope':'disposable database printer + PageUpdater; not HTTP or ResourceLoader','backend':(root/'backend.txt').read_text().strip() if (root/'backend.txt').exists() else 'unknown','safe_to_deploy':False,'wikis':{}}
files=[]
for lang in ('fr','en'):
 rows={}
 for role in ('seed','0','1','2','3'):
  p=root/f'{lang}-{role}.jsonl';e=root/f'{lang}-{role}.exit'
  if p.exists() and e.exists():
   try:
    data=[json.loads(line) for line in p.read_text().splitlines() if line.strip()]
    assert all(isinstance(r,dict) for r in data)
    rc=int(e.read_text())
    complete=rc==0 and bool(data) and data[-1].get('completed') is True
    if role!='seed':
     complete=complete and all(any(r.get('type')==t for r in data) for t in ('render','unchanged','changed','saved')) and sum(r.get('type')=='refused' for r in data)==2
    rows[role]={'completed':complete,'exit':rc,'events':len(data)}
   except (ValueError,OSError,AssertionError):rows[role]={'completed':False,'invalid_report':True}
   files += [p,e]
  else:rows[role]={'completed':False,'not_run':True}
 summary['wikis'][lang]=rows
summary['completed_roles']=sum(v.get('completed',False) for w in summary['wikis'].values() for k,v in w.items() if k!='seed')
for name in ('prepare.txt','exact-wire.txt','core-sha.txt','backend.txt','php-version.txt'):
 p=root/name
 if p.exists(): files.append(p)
(root/'summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n');files.append(root/'summary.json')
with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED) as z:
 for p in files:z.write(p,p.name)
 z.writestr('SHA256SUMS',''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n' for p in files))
with zipfile.ZipFile(out) as z:assert z.testzip() is None
print(json.dumps(summary,ensure_ascii=False))
