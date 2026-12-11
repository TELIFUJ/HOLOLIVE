"""Snapshot every page of the official text catalogue; never merge print IDs."""
import argparse
import json
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from collect_characters import BASE, Fetcher, visible
from bs4 import BeautifulSoup

class CatalogueFetcher(Fetcher):
    def __init__(self,directory):
        if not directory.exists():
            super().__init__(directory)
            return
        self.directory=directory
        self.lock=threading.Lock()
        self.last_request=0.0
        self.manifest=json.loads((directory/'manifest.json').read_text())
    def get(self,url,name):
        prior=next((r for r in reversed(self.manifest) if r['url']==url and r['status']==200 and (self.directory/r['file']).exists()),None)
        if prior:
            return BeautifulSoup((self.directory/prior['file']).read_text(),'html.parser'),prior
        return super().get(url,name)


def parse_listing(soup, record):
    cards = []
    for link in soup.select('.cardlist-Result_List > li > a[href], li.ex-item > a[href]'):
        page_id = parse_qs(urlsplit(link['href']).query).get('id', [None])[0]
        code, name = visible(link.select_one('.number')), visible(link.select_one('.name'))
        if not page_id or not code or not name:
            raise ValueError('Catalogue row missing identity')
        fields = {}
        for title in link.select('.info dt'):
            dd = title.find_next_sibling('dd')
            if dd is not None:
                fields[visible(title)] = visible(dd)
        sections = []
        if fields.get('能力テキスト'):
            sections.append({'kind_ja':'能力テキスト','text_ja':fields['能力テキスト']})
        for block in link.select('.center-Txtarea > div'):
            if set(block.get('class', [])) & {'info', 'txtarea-Btn'}:
                continue
            label, full = visible(block.find('p', recursive=False)), visible(block)
            if full:
                sections.append({'kind_ja':label or '能力テキスト','text_ja':full.removeprefix(label).strip() if label else full})
        image = link.select_one('.img img')
        cards.append(dict(page_id=page_id, code=code, name_ja=name,
            source_url=BASE+'/cardlist/?'+urlencode({'id':page_id,'view':'text'}),
            image_url=urljoin(BASE,image['src']) if image else '', fields=fields,
            skills=[], sections=sections, full_text_ja=visible(link.select_one('.center-Txtarea')),
            release_dates=[], illustrator='', rulings=[], rulings_status='detail_not_checked',
            retrieved_at=record['retrieved_at'], source_sha256=record['sha256'],
            evidence_url=record['url'], evidence_kind='official_text_listing'))
    return cards


def collect(output, snapshots):
    fetcher = CatalogueFetcher(snapshots)
    url = BASE+'/cardlist/cardsearch/?keyword=&view=text'
    soup, record = fetcher.get(url,'catalogue-page-1')
    match = re.search(r'検索結果\s*([\d,]+)\s*件',soup.get_text(' ',strip=True))
    if not match:
        raise ValueError('Missing official result count')
    expected = int(match[1].replace(',',''))
    first = parse_listing(soup,record)
    pages = math.ceil(expected/len(first))
    cards = {c['page_id']:c for c in first}
    failures = []
    def page(n):
        s,r=fetcher.get(BASE+'/cardlist/cardsearch_ex?'+urlencode({'keyword':'','view':'text','page':n}),f'catalogue-page-{n}')
        rows=parse_listing(s,r)
        if not rows:
            raise ValueError(f'Empty page {n}')
        return rows
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending={pool.submit(page,n):n for n in range(2,pages+1)}
        for i,task in enumerate(as_completed(pending),1):
            try:
                for card in task.result():
                    cards[card['page_id']]=card
            except Exception as exc:
                failures.append({'page':pending[task],'error':str(exc)})
            if i%10==0 or i==len(pending):
                print(f'pages {i+1}/{pages}; unique cards {len(cards)}/{expected}; failures {len(failures)}',flush=True)
    # Reconcile the first-page/AJAX boundary against product-specific official results.
    # On 2026-12-11 the global page 2 skipped six hSD20 entries.
    supplements=[]
    if not failures and len(cards)<expected:
        boundary_products={re.split(r'-',c['code'])[0] for c in first}
        for product in sorted(boundary_products):
            supplemental_url=BASE+'/cardlist/cardsearch/?'+urlencode({'expansion_name':product,'view':'text'})
            extra,extra_record=fetcher.get(supplemental_url,'boundary-'+product)
            extra_rows=parse_listing(extra,extra_record)
            added=[]
            for card in extra_rows:
                if card['page_id'] not in cards:
                    cards[card['page_id']]=card
                    added.append(card['page_id'])
            supplements.append({'source_url':supplemental_url,'added_page_ids':added})
    if failures or len(cards)!=expected:
        (snapshots/'failures.json').write_text(json.dumps({'expected':expected,'actual':len(cards),'failures':failures},ensure_ascii=False,indent=2))
        raise RuntimeError('Incomplete catalogue; existing published data preserved')
    old=json.loads(output.read_text())
    old_by_id={c['page_id']:c for c in old['cards']}
    for key,card in cards.items():
        prior=old_by_id.get(key)
        if prior and prior.get('rulings_status','detail_checked')=='detail_checked':
            # Keep detail-only evidence with its own actual retrieval timestamp.
            for field in ['rulings','illustrator','release_dates']:
                card[field]=prior.get(field, [] if field!='illustrator' else '')
            card['rulings_status']='detail_checked'
            card['detail_retrieved_at']=prior.get('detail_retrieved_at',prior['retrieved_at'])
            card['detail_source_sha256']=prior.get('detail_source_sha256',prior['source_sha256'])
    member_names=sorted({c['name_ja'] for c in cards.values() if c['fields'].get('カードタイプ') in ['ホロメン','Buzzホロメン','推しホロメン']})
    members=[]
    for name in member_names:
        prior=next((m for m in old['members'] if m['ja']==name),None)
        import hashlib
        member={k:prior[k] for k in ['id','name','ja','zh','aliases']} if prior else dict(id='m-'+hashlib.sha256(name.encode()).hexdigest()[:12],name=name,ja=name,zh=name,aliases=[])
        direct=[c['page_id'] for c in cards.values() if c['name_ja']==name and c['fields'].get('カードタイプ') in ['ホロメン','Buzzホロメン','推しホロメン']]
        related=[c['page_id'] for c in cards.values() if name in c['full_text_ja'] or name in c['name_ja']]
        member.update(direct_cards=direct,result_page_ids=related,parsed_results=len(related),expected_results=len(related),
            collected_results=len(related),search_complete=True,detail_complete=False,
            search_url=BASE+'/cardlist/cardsearch/?'+urlencode({'keyword':name,'view':'text'}),
            relation_method='exact_name_in_official_listing',retrieved_at=record['retrieved_at'])
        member['groups']=sorted({tag for c in cards.values() if c['page_id'] in direct for raw_tag in re.findall(r'#[^#]+',c['fields'].get('タグ','')) for tag in [raw_tag.strip()]})
        members.append(member)
    members.sort(key=lambda m:m['ja'])
    data=dict(schema_version=1,updated_at=datetime.now(timezone.utc).isoformat(),members=members,
        cards=sorted(cards.values(),key=lambda c:int(c['page_id'])),failures=[],pricing_status='not_integrated',automatic_updates=False,
        catalogue=dict(source_url=url,expected_results=expected,collected_results=len(cards),pages=pages,complete=True,
            detail_checked=sum(c['rulings_status']=='detail_checked' for c in cards.values()),boundary_reconciliation=supplements),
        scope_zh='涵蓋本次官方日文卡表的全部條目，成員入口依ホロメン／Buzzホロメン／推しホロメン卡名建立，非事務所現役名單。相關卡依官方卡名及效果原文的完整角色名連結；同義詞、團體標籤與跨角色組合待擴充。未進官方卡表的先行公開卡不在本次範圍。')
    temporary=output.with_suffix('.tmp')
    # Preserve the actual source responses outside the deployed static directory.
    import gzip
    archive=Path(__file__).resolve().parent.parent/'evidence'/('catalogue-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.jsonl.gz')
    archive.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(archive,'wt',encoding='utf-8') as handle:
        for entry in fetcher.manifest:
            import base64
            handle.write(json.dumps({'record':entry,'html_base64':base64.b64encode((snapshots/entry['file']).read_bytes()).decode('ascii')},ensure_ascii=False)+'\n')
    data['catalogue']['source_archive']=str(archive.relative_to(Path(__file__).resolve().parent.parent))
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    temporary.replace(output)
    print(json.dumps({'members':len(members),'cards':len(cards),'detail_checked':data['catalogue']['detail_checked'],'names':member_names},ensure_ascii=False),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--snapshots',type=Path,required=True)
    args=p.parse_args()
    collect(args.output,args.snapshots)
