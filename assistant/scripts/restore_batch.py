"""Restore a retained successful batch pointer after verifying both payloads."""
import argparse,gzip,hashlib,json,re
from pathlib import Path
from update_pipeline import validate

def restore(destination,batch):
    if not re.fullmatch(r'\d{8}T\d{6}Z',batch):raise ValueError('Invalid batch id')
    manifest=json.loads((destination/'batches'/batch/'manifest.json').read_text());payloads={}
    for key in ['catalogue','rulings']:
        entry=manifest['files'][key]
        if entry['path']!=f'batches/{batch}/{key}.json.gz':raise ValueError('Unexpected batch path')
        raw=gzip.decompress((destination/entry['path']).read_bytes())
        if hashlib.sha256(raw).hexdigest()!=entry['sha256']:raise ValueError('Backup checksum mismatch')
        payloads[key]=json.loads(raw)
    validate(payloads['catalogue'],payloads['rulings'])
    temporary=destination/'restore.tmp';temporary.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n');temporary.replace(destination/'latest.json')
    return manifest

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--destination',required=True,type=Path);p.add_argument('--batch',required=True);args=p.parse_args();m=restore(args.destination,args.batch);print(json.dumps({'restored_batch':m['batch_id'],'counts':m['counts']}))
