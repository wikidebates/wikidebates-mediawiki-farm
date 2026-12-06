#!/usr/bin/env python3
"""Verify the captured bytes and generate the eight precise lab definitions."""
import argparse, hashlib, json, os, re, subprocess, zipfile
from pathlib import Path, PurePosixPath
ROOT=Path(__file__).resolve().parent
ROLES={
 'fr': [('Arguments pour','Débat','Argument pour','arguments-pour',';'),('Arguments contre','Débat','Argument contre','arguments-contre',';'),('Justifications','Argument','Justification','justifications','@@@'),('Objections','Argument','Objection','objections',';')],
 'en': [('Pro arguments','Debate','Pro argument','pro-arguments',';'),('Con arguments','Debate','Con argument','con-arguments',';'),('Justifications','Argument','Justification','justifications','@@@'),('Objections','Argument','Objection','objections',';')]
}
def digest(data): return hashlib.sha256(data).hexdigest()
def main():
 p=argparse.ArgumentParser();p.add_argument('out',type=Path);a=p.parse_args();out=a.out
 out.mkdir(mode=0o700,parents=False,exist_ok=False)
 with zipfile.ZipFile(ROOT/'capture.zip') as z:
  assert z.testzip() is None
  assert len(z.namelist())==len(set(z.namelist()))
  manifest=json.loads(z.read('manifest.json'));assert manifest['format']=='wd-category-lab-input-v1' and manifest['source_trees_identical'] and not manifest['wiki_edits_requested']
  w=manifest['wikis'];assert w['fr']['files']==w['en']['files']
  pf=out/'PageFormsWikidebates';pf.mkdir()
  for name,sha in w['fr']['files'].items():
   path=PurePosixPath(name);assert not path.is_absolute() and '..' not in path.parts
   data=z.read(w['fr']['prefix']+'/'+name);assert digest(data)==sha,name
   target=pf/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
  for lang,roles in ROLES.items():
   rows=[json.loads(line) for line in z.read(lang+'.jsonl').splitlines()]
   sources=[x for x in rows if x['type']=='public-source' and x['status']=='ok']
   for s in sources:assert digest(s['source'].encode())==s['sha256']
   forms=[]
   for title,parent,child,field,delimiter in roles:
    r=next(s for s in sources if s['namespace']==106 and s['title']==title)
    code='require $argv[1]; echo json_encode(FieldVariants::prepare(stream_get_contents(STDIN),$argv[2],"category"),JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE);'
    data=json.loads(subprocess.check_output([os.environ.get('WD_LAB_PHP','php'),'-r',code,str(ROOT/'FieldVariants.php'),lang],input=r['source'].encode()))
    assert 'delimiter='+delimiter in data['parts']
    form=data['form']
    assert form.count('values from category=Arguments')==1
    assert '{{{for template|'+child+'|' in form and 'embed in field='+parent+'['+field+']' in form
    assert '{{{field|'+('titre-affiché' if lang=='fr' else 'displayed-title')+'|' in form
    # Prove the only change in includeonly was the target literal field.
    original=re.search(r'<includeonly>(.*?)</includeonly>',r['source'],re.S|re.I).group(1)
    def mask(s):return re.sub(r'\{\{\{field\|page\|input type=tokens[^{}]*\}\}\}','<TARGET>',s)
    assert mask(original)==mask(form)
    forms.append(dict(title=title,parent=parent,child=child,field=field,delimiter=delimiter,source=form,revision=r['revision'],sha256=r['sha256']))
   (out/(lang+'.json')).write_text(json.dumps({'lang':lang,'templates':[s for s in sources if s['namespace']==10],'forms':forms,'missing':[x['title'] for x in rows if x['type']=='public-source' and x['status']!='ok']},ensure_ascii=False,indent=2)+'\n')
   print(lang, 'four full definitions verified, delimiters:', [f['delimiter'] for f in forms])
 print(len(w['fr']['files']),'captured files verified; no network or wiki access')
if __name__=='__main__':main()
