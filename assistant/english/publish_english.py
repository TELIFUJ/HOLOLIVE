import gzip,hashlib,json,sys
from pathlib import Path
from datetime import datetime,timezone
source=Path(sys.argv[1]);destination=Path(sys.argv[2]);data=json.loads(source.read_text());cards=data['cards'];coverage=data['coverage']
if not coverage['complete'] or len(cards)!=coverage['expected'] or len({c['page_id'] for c in cards})!=len(cards) or not all(c['language']=='en' and c['image_url'].startswith('https://en.hololive-official-cardgame.com/') and c['source_url'].startswith('https://en.hololive-official-cardgame.com/cardlist/') for c in cards):raise ValueError('Incomplete English catalogue rejected')
latest=destination/'latest.json'
if latest.exists() and len(cards)<json.loads(latest.read_text())['count']*.95:raise ValueError('English coverage dropped more than five percent')
batch=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ');path='batches/'+batch+'/english-cards.json.gz';target=destination/path;target.parent.mkdir(parents=True,exist_ok=True);raw=source.read_bytes();target.write_bytes(gzip.compress(raw,mtime=0))
m={'schema_version':1,'batch_id':batch,'updated_at':data['updated_at'],'count':len(cards),'path':path,'sha256':hashlib.sha256(raw).hexdigest(),'coverage':coverage};temp=destination/'latest.tmp';temp.write_text(json.dumps(m,indent=2));temp.replace(latest);print(json.dumps(m))
