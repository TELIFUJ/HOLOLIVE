"""Collect all English official entries; preserve the English namespace and source URLs."""
import argparse,hashlib,json,math,re
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlencode
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'scripts'))
import collect_catalogue as common

BASE='https://en.hololive-official-cardgame.com'
FIELDS={'Card Type':'カードタイプ','Card Set':'収録商品','Rarity':'レアリティ','Bloom Level':'Bloomレベル','Baton Pass':'バトンタッチ','Color':'色','Ability Text':'能力テキスト','Tag':'タグ'}
TYPES={'Oshi':'推しホロメン','holomem':'ホロメン','Buzz holomem':'Buzzホロメン','Support':'サポート','Cheer':'エール'}

def collect(output,snapshots):
 common.BASE=BASE
 f=common.CatalogueFetcher(snapshots)
 url=BASE+'/cardlist/cardsearch/?keyword=&view=text'
 soup,record=f.get(url,'english-page-1')
 count=re.search(r'Search results:\s*([\d,]+)\s*items',soup.get_text(' ',strip=True),re.I)
 if not count:raise ValueError('Official English result count missing')
 expected=int(count[1].replace(',',''));first=common.parse_listing(soup,record)
 pages=math.ceil(expected/len(first));cards={c['page_id']:c for c in first};failures=[]
 def page(n):
  s,r=f.get(BASE+'/cardlist/cardsearch_ex?'+urlencode({'keyword':'','view':'text','page':n}),f'english-page-{n}')
  rows=common.parse_listing(s,r)
  if not rows:raise ValueError('Empty page '+str(n))
  return rows
 with ThreadPoolExecutor(max_workers=3) as pool:
  tasks={pool.submit(page,n):n for n in range(2,pages+1)}
  for i,t in enumerate(as_completed(tasks),1):
   try:
    for c in t.result():cards[c['page_id']]=c
   except Exception as e:failures.append({'page':tasks[t],'error':str(e)})
   if i%15==0 or i==len(tasks):print(json.dumps({'pages_done':i+1,'pages':pages,'cards':len(cards),'expected':expected,'failures':len(failures)}),flush=True)
 if failures or len(cards)!=expected:raise ValueError('Incomplete English catalogue: '+str((len(cards),expected,failures)))
 for c in cards.values():
  c['native_page_id']=c['page_id'];c['page_id']='en-'+c['page_id'];c['language']='en';c['name_en']=c['name_ja'];c['fields_original']=dict(c['fields'])
  c['fields']={FIELDS.get(k,k):TYPES.get(v,v)if k=='Card Type' else v for k,v in c['fields'].items()}
  c['rulings_status']='english_index_pending'
 data={'schema_version':1,'language':'en','updated_at':datetime.now(timezone.utc).isoformat(),'cards':sorted(cards.values(),key=lambda c:int(c['native_page_id'])),'coverage':{'source_url':url,'expected':expected,'collected':len(cards),'pages':pages,'complete':True},'failures':failures}
 output.parent.mkdir(parents=True,exist_ok=True);tmp=output.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')));tmp.replace(output)
 print(json.dumps({'complete':True,'cards':len(cards),'pages':pages}),flush=True)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--snapshots',type=Path,required=True);a=p.parse_args();collect(a.output,a.snapshots)
