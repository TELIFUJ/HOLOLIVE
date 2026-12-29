import re,html,json,collections
def plain(t):return html.unescape(re.sub(r'<[^>]*>',' ',t)).strip()
def normalized(s):
 return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',plain(s))).strip()
def price_date(s):
 # Only accept a date attached to this ranking, never a shopping widget.
 t=normalized(re.sub(r'<(script|style)\b[^>]*>.*?</\1>',' ',s,flags=re.S|re.I))
 if '遊々亭' not in t:return None
 m=re.search(r'(?<![\d/])(\d{1,2}/\d{1,2})(?:\s+([01]\d:\d\d|2[0-3]:\d\d))?\s*時点\s*の\s*[^。|]{0,64}?相場',t)
 if not m:m=re.search(r'遊々亭の販売価格の高い順[^。]{0,40}。[^。]{0,180}?\((\d{1,2}/\d{1,2})\s*時点\)',t)
 if not m:return None
 clock=m[2] if m.lastindex==2 else None
 if clock and int(clock[-2:])>=60:return None
 try:return stamp(m[1])+(' '+clock if clock else '')
 except ValueError:return None
def table(s):
 seen=set()
 for block in re.findall(r'<table\b[^>]*>(.*?)</table>',s,re.S|re.I):
  rows=re.findall(r'<tr\b[^>]*>(.*?)</tr>',block,re.S|re.I)
  if not rows:continue
  def cells(row):return [normalized(x) for x in re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>',row,re.S|re.I)]
  headings=cells(rows[0])
  if not {'カード','買取'}.issubset(headings):continue
  price=next((h for h in ('販売','販売価格','相場') if h in headings),None)
  if not price:continue
  ranked='順位' in headings
  if ranked in seen:continue
  seen.add(ranked)
  for row in rows[1:]:
   parts=cells(row)
   if len(parts)!=len(headings):continue
   data=dict(zip(headings,parts))
   label=data['カード'];cell=data[price]
   # 相場 may be an average. Only use the explicit store attribution.
   direct=re.search(r'遊々亭\s*[:¥]?\s*([0-9][0-9,]*)',cell)
   sell=direct[1] if direct else cell.split('円')[0] if price!='相場' or '遊々亭のみ' in cell else ''
   buy=data['買取'].split('円')[0]
   if ranked:
    m=re.fullmatch(r'(.+?)\s+([a-zA-Z0-9+]+)\s+(h[a-zA-Z0-9]+-\d+)',label)
    if not m:continue
    name,rar,k=m.groups()
   else:
    m=re.fullmatch(r'(.+?)\s*\(([^()]+)\)',label)
    if not m:continue
    name,rar=m.groups();k=''
   yield name,rar,k,sell,buy
  if len(seen)==2:break
import urllib.error
import os,sys,datetime as dt,unicodedata,base64,gzip,urllib.request,urllib.parse,time,pathlib,tempfile
P=pathlib.Path
tz=dt.timezone(dt.timedelta(hours=8))
now=dt.datetime.now(tz)
groups=[109,16,3,18,2,29,91,4,97,90,66,38,9,80,81,82,83,84,85,99,100,40,41,36,37,26,27,10,11,12,13,14,15,5]
sets=['hbp%02d'%i for i in range(1,11)]+['heb01']
def dump(v):return json.dumps(v,ensure_ascii=False,separators=(',',':'))
def catalogue():
 old=json.load(open('public/data/price-snapshot.json'))['records']
 match=json.load(open('public/data/price-print-matches.json'))['matches']
 index={k:[c,r,n,match[k][2] if k in match else None] for k,c,r,n,*_ in old}
 ten={}
 for p in json.load(open('public/data/hbp10.json'))['cards']:
  pid=str(p['page_id']);k='hbp04/10184' if pid=='954' else 'ten/'+pid
  val=[p['code'],p['fields']['レアリティ'],p['name_ja'],pid]
  if k in index:assert index[k][0:2]==val[:2] and index[k][3]==pid
  else:index[k]=val
  ten[k]=val+[p['image_url']]
 assert len(index)==3261 and len(ten)==236
 P('public/data/ten27.json').write_text(dump(ten))
 P('scripts/catalog27.b64').write_text(base64.b64encode(gzip.compress(dump(index).encode(),mtime=0)).decode())
 return index
def money(t):
 x=t.strip().replace('¥','').replace('￥','').replace(',','')
 if x.isdigit() and 0<int(x)<10000000:return int(x)
def unique(items):
 a=set(items)
 return next(iter(a)) if len(a)==1 else None
def stamp(md):
 m,d=map(int,md.split('/'));day=dt.date(now.year,m,d)
 if day>now.date()+dt.timedelta(days=1):day=day.replace(year=now.year-1)
 return str(day)
def matchkey(series,n,r,c=''):
 n=re.sub(r'\s+','',unicodedata.normalize('NFKC',n)).lower()
 if series=='hbp10':
  reprint=r=='C' and (('hbp10' in n) if not c else not c.lower().startswith('hbp10-'))
  n=n.split('(')[0]+('#re' if reprint else '')
 return n,r
def collect(index,base,shop):
 q=collections.defaultdict(lambda:[None]*9);dates={}
 # Per SKU: Yuyu-Tei via secondary (sell,buy), Mercard (sell,stock,id), Otachu (buy,date), Mercard buy, common group
 by=collections.defaultdict(list);sr=collections.defaultdict(list)
 for k,(c,r,n,pid) in index.items():
  series='hbp10' if k.startswith('ten/') else k.split('/')[0]
  by[c.lower(),r].append(k);sr[series,c.lower(),r].append(k)
 for g in sets:
  if not (base/g).exists():continue
  s=(base/g).read_text()
  date=price_date(s)
  if not date:
   print('series',g,'missing ranking timestamp or attribution','tables',s.count('<table'),'vendor', '遊々亭' in s,flush=True)
   continue
  dates[g]=date
  records=collections.defaultdict(list); targets=collections.defaultdict(list)
  for n,r,c,a,b in table(s):records[matchkey(g,n,r)].append((c,money(a),money(b)))
  for k,(c,r,n,pid) in index.items():
   if k.startswith(('ten' if g=='hbp10' else g)+'/'):targets[matchkey(g,n,r,c)].append(k)
  for t,ks in targets.items():
   rows=records[t]
   for k in ks[:]:
    exact=[v for v in rows if v[0] and v[0]==index[k][0]]
    if len(exact)==1 and sum(index[u][0]==index[k][0] for u in ks)==1:
     q[k][:2]=exact[0][1:];rows.remove(exact[0]);ks.remove(k)
   if len(ks)!=len(rows) or any(x[0] for x in rows):continue
   for k in ks:
    q[k][:2]=[unique(x[i] for x in rows) for i in [1,2]]
    if len(ks)>1 and any(q[k][:2]):q[k][8]=len(ks)
  linked=[q[k] for k in q if k.startswith(('ten' if g=='hbp10' else g)+'/')]
  sells=sum(bool(v[0]) for v in linked);buys=sum(bool(v[1]) for v in linked)
  print('series',g,'source',date,'matched sell',sells,'buy',buys,flush=True)
  if not sells:dates.pop(g)
 for g in groups:
  found=collections.defaultdict(dict)
  for page in range(1,32):
   f=shop/(('mc'+(str(page) if page>1 else '')) if g==109 else 'pack'+str(g)+('-'+str(page) if page>1 else ''))
   if not f.exists():break
   s=f.read_text()
   title=re.search('<title>【(h[A-Za-z]+[0-9]+)】',s)
   if g not in (109,5) and not title:continue
   series='hbp10' if g==109 else 'promo' if g==5 else title[1].lower()
   for id,t in re.findall(r'<a href="https://www.mercardholo.jp/product/(\d+)" class="item_data_link">(.*?)</a>',s,re.S):
    name=re.search('goods_name">(.*?)</span>',t);code=re.search('model_number_value">(.*?)</span>',t);v=re.search('class="figure">([0-9,]+)',t)
    if not(name and code and v):continue
    c=re.search(r'h[a-zA-Z]+\d*-\d+',code[1],re.I);r=re.search('【(.*?)】',name[1])
    if not c or not r or not money(v[1]):continue
    st=re.search(r'在庫数\s*(\d+)点',plain(t));stock=int(st[1]) if st else 0 if '在庫なし' in plain(t) else None
    found[c[0].lower(),r[1]][id]=[money(v[1]),stock,id]
  for (c,r),offers in found.items():
   keys=sr[series,c,r]
   if c.startswith('hy') and c[2:3].isdigit() and not keys and g!=5:
    keys=sr['yell01',c,r] if len(by[c,r])==1 else []
   if g==5 and r=='P':keys=[k for k in by[c,r] if k.startswith('promo-')]
   if len(offers)==len(keys)==1:q[keys[0]][2:5]=next(iter(offers.values()))
 if (shop/'ot').exists():
  ot=collections.defaultdict(list)
  for row in re.findall('<tr[^>]*>(.*?)</tr>',(shop/'ot').read_text(),re.S):
   cells=list(map(plain,re.findall('<td[^>]*>(.*?)</td>',row,re.S)))
   if len(cells)<5: continue
   c,r,n,v,day=cells[:5]
   if money(v) and re.fullmatch(r'\d{1,2}/\d{1,2}',day):ot[c.lower(),r].append((money(v),stamp(day)))
  for pair,ls in ot.items():
   if len(by[pair])==1 and unique(ls):q[by[pair][0]][5:7]=ls[0]
 if (shop/'buy').exists():
  buy=collections.defaultdict(list)
  for t in (shop/'buy').read_text().split('<div class="tr">')[1:]:
   t=t.split('<!--tr-->')[0];c=re.search(r'h[a-zA-Z]+\d*-\d+',t,re.I);r=re.search(r'【([^】]+)】',t);v=re.search('class="price">([^<]+)',t)
   if c and r and v and money(v[1]):buy[c[0].lower(),r[1]].append(money(v[1]))
  for pair,ls in buy.items():
   if len(by[pair])==1 and unique(ls):q[by[pair][0]][7]=ls[0]
 quotes={k:v for k,v in q.items() if any(v[:8])}
 return dict(day=str(now.date()),captured_at=now.isoformat(timespec='seconds'),source_dates=dates,quotes=quotes)
def report(batch):
 q=batch['quotes']
 for name,keys in [('all',list(q)),('ten',[k for k in q if k.startswith('ten/') or k=='hbp04/10184'])]:
  print(name,len(keys),[sum(q[k][i]!=None for k in keys)for i in range(9)],'sell',sum(bool(q[k][0] or q[k][2])for k in keys),'buy',sum(bool(q[k][1] or q[k][5] or q[k][7])for k in keys))
if __name__=='__main__' and '--build' in sys.argv:
 index=catalogue();b=collect(index,P('/tmp/hca27'),P('/tmp/shops27'));report(b);P('public/data/market27.json').write_text(dump(b))
def get_ranking(fetch,g,wait=time.sleep):
 url='https://anianitarou.com/hocg-'+g+'-souba/'
 for attempt in (1,2):
  try:
   s=fetch(url,g)
  except (urllib.error.URLError,TimeoutError) as exc:
   status=getattr(exc,'code',None)
   print('ranking',g,'attempt',attempt,'request failed',status or type(exc).__name__,flush=True)
   if attempt==2 or status not in (None,500,502,503,504):raise
  else:
   date=price_date(s);rows=sum(1 for _ in table(s))
   print('ranking',g,'attempt',attempt,'HTTP 200','bytes',len(s.encode()),'timestamp',date,'rows',rows,flush=True)
   if date and rows:return
   if re.search(r'captcha|challenge-platform|access denied|just a moment|ご利用を制限|アクセス制限|verify you are human',s,re.I):
    raise ValueError(g+': access or verification page, collection stopped')
   if attempt==2:raise ValueError(g+': no dated price table after one retry, keeping previous batch')
  wait(30)
def live():
 index=json.loads(gzip.decompress(base64.b64decode(P(__file__).with_name('catalog27.b64').read_bytes())))
 with tempfile.TemporaryDirectory() as tmp:
  base=P(tmp)
  def fetch(url,f):
   time.sleep(1.8)
   with urllib.request.urlopen(url,timeout=40) as res:s=res.read().decode('utf8')
   if 'captcha' in s.lower() and '<table' not in s and 'goods_name' not in s:raise ValueError('Verification page')
   (base/f).write_text(s);return s
  for g in sets:get_ranking(fetch,g)
  probe=collect(index,base,base)
  absent=sorted(set(sets)-probe['source_dates'].keys())
  if absent:raise ValueError('Missing or unmatched price series: '+str(absent))
  if '--check-series' in sys.argv:return
  fetch('https://otachu-akiba.com/1gocard/buying_price/hololive-official-card/','ot')
  # Mercard buy page declined hosted requests. Keep offline evidence only.
  for g in groups:
   for page in range(1,32):
    suffix=('?division=4' if g==109 else '')+(('&' if g==109 else '?')+'page='+str(page) if page>1 else '')
    f=('mc'+(str(page) if page>1 else '')) if g==109 else 'pack'+str(g)+('-'+str(page) if page>1 else '')
    s=fetch('https://www.mercardholo.jp/product-group/'+str(g)+suffix,f)
    if 'goods_name' not in s:raise ValueError('No products: '+f)
    if not re.search(r'(?:\?|&|&amp;)page='+str(page+1)+r'(?!\d)',s):break
  batch=collect(index,base,base);report(batch)
  q=batch['quotes'];ten=[v for k,v in q.items() if k.startswith('ten/')]
  missing=sorted(set(sets)-batch['source_dates'].keys())
  sell=sum(bool(v[2] or v[0]) for v in ten);buy=sum(bool(v[1] or v[5] or v[7]) for v in ten)
  print('ten-only sell',sell,'buy',buy,'shared 954 available','hbp04/10184' in q)
  if missing or len(q)<2700 or sell<233 or buy<120:
   raise ValueError(f'Incomplete coverage: missing={missing}, total={len(q)}/2700, ten_sell={sell}/233, ten_buy={buy}/120')
  if '--upload' not in sys.argv:return
  endpoint='https://ktcupyeopcffmtzzpewm.supabase.co/functions/v1/hocg-market-daily'
  url=os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']+'&audience='+urllib.parse.quote(endpoint,safe='')
  req=urllib.request.Request(url,headers={'Authorization':'Bearer '+os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
  with urllib.request.urlopen(req,timeout=20) as res:token=json.load(res)['value']
  req=urllib.request.Request(endpoint,data=dump(batch).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
  with urllib.request.urlopen(req,timeout=45) as res:print(json.load(res))
if __name__=='__main__' and '--build' not in sys.argv:live()
