"""Publish one validated catalogue+rules batch atomically; failed runs keep latest."""
import argparse,gzip,hashlib,json,os,shutil,subprocess,sys,tempfile
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent

def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def validate(catalogue,rules):
    cards=catalogue['cards'];ids=[c['page_id'] for c in cards]
    if not cards or not catalogue['members']:raise ValueError('Empty catalogue rejected')
    if len(set(ids))!=len(ids) or len(cards)!=catalogue['catalogue']['expected_results']:raise ValueError('Catalogue coverage mismatch')
    if catalogue['failures']:raise ValueError('Catalogue fetch failures')
    if not all(c['image_url'] and c['code'] and c['full_text_ja'] for c in cards):raise ValueError('Incomplete card row')
    for lang in ['ja','en']:
        rows=rules['rulings'][lang]
        if len(rows)!=rules['coverage'][lang]['expected'] or len({r['qid'] for r in rows})!=len(rows):raise ValueError('Q&A coverage mismatch '+lang)
    return {'cards':len(cards),'members':len(catalogue['members']),'rulings':{l:len(rules['rulings'][l]) for l in ['ja','en']}}

def prepare_batch(destination,catalogue_path,rules_path,previous=None):
    catalogue=json.loads(catalogue_path.read_text());rules=json.loads(rules_path.read_text());counts=validate(catalogue,rules)
    old={c['page_id']:c for c in previous['cards']} if previous else {}
    current={c['page_id']:c for c in catalogue['cards']}
    stable=lambda c:{k:c.get(k) for k in ['code','name_ja','image_url','fields','sections']}
    changed={'baseline':previous is None,'added':sorted(current.keys()-old.keys()),'removed':sorted(old.keys()-current.keys()),'modified':sorted(k for k in old.keys()&current.keys() if digest(stable(old[k]))!=digest(stable(current[k])))}
    if previous and len(current)<len(old)*.95:raise ValueError('Card count dropped more than 5%; manual investigation required')
    batch=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ');stage=destination/'batches'/batch;stage.mkdir(parents=True,exist_ok=False)
    manifest={'schema_version':1,'batch_id':batch,'updated_at':datetime.now(timezone.utc).isoformat(),'counts':counts,'changes':changed,'rules_changes':rules['changes'],'files':{},'update_method':'github_actions','translation_status':'curated_subset_nonofficial','supabase_status':'inactive_not_used'}
    for key,path in [('catalogue',catalogue_path),('rulings',rules_path)]:
        content=path.read_bytes();name=key+'.json.gz';(stage/name).write_bytes(gzip.compress(content,mtime=0))
        manifest['files'][key]={'path':f'batches/{batch}/{name}','sha256':hashlib.sha256(content).hexdigest()}
    (stage/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    destination.mkdir(parents=True,exist_ok=True);temporary=destination/'latest.tmp';temporary.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n');temporary.replace(destination/'latest.json')
    return manifest

def main():
    p=argparse.ArgumentParser();p.add_argument('--destination',type=Path,default=ROOT/'assistant/data');p.add_argument('--seed',action='store_true');args=p.parse_args()
    catalogue=ROOT/'dist/data/characters.json';rules=ROOT/'dist/data/rulings.json'
    previous=json.loads(catalogue.read_text()) if catalogue.exists() else None
    if not args.seed:
        # Hydrate last successful data before collecting, including retained detail evidence.
        latest=args.destination/'latest.json'
        if latest.exists():
            m=json.loads(latest.read_text())
            for key,target in [('catalogue',catalogue),('rulings',rules)]:
                entry=m['files'][key];raw=gzip.decompress((args.destination/entry['path']).read_bytes())
                if hashlib.sha256(raw).hexdigest()!=entry['sha256']:raise ValueError('Previous batch checksum mismatch')
                target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
            previous=json.loads(catalogue.read_text())
        with tempfile.TemporaryDirectory(prefix='holocard-run-') as scratch:
            try:
                for script,out,folder in [('collect_catalogue.py',catalogue,'cards'),('collect_rules.py',rules,'rules')]:
                    subprocess.run([sys.executable,str(ROOT/'scripts'/script),'--output',str(out),'--snapshots',str(Path(scratch)/folder)],cwd=ROOT,check=True)
            except Exception:
                failed=ROOT/'evidence'/('failed-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
                shutil.copytree(scratch,failed)
                raise
    manifest=prepare_batch(args.destination,catalogue,rules,previous)
    print(json.dumps({'batch_id':manifest['batch_id'],'counts':manifest['counts'],'changes':manifest['changes']},ensure_ascii=False),flush=True)

if __name__=='__main__':main()
