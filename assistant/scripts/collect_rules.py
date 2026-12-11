"""Collect complete JP/EN official Q&A searches and versioned rule sources."""
import argparse,base64,gzip,hashlib,json,math,re,subprocess
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlencode,urljoin,urlsplit
from collect_catalogue import CatalogueFetcher
from collect_characters import visible
import requests

SITES={'ja':'https://hololive-official-cardgame.com','en':'https://en.hololive-official-cardgame.com'}

def parse_rows(soup,record,language):
    rows=[]
    for node in soup.select('.qa-List_Item'):
        title=visible(node.select_one('.qa-List_Ttl'))
        if language=='en':
            english_date=re.search(r'\((\w+ \d{1,2}, \d{4})\)',title)
            if english_date:
                parsed=datetime.strptime(english_date[1],'%B %d, %Y')
                title=title.replace(english_date[1],parsed.strftime('%Y.%m.%d'))
        match=re.search(r'(Q\d+)\s*[（(](\d{4})[./-](\d{1,2})[./-](\d{1,2})',title)
        if not match: raise ValueError('Unparsed Q&A identity: '+title)
        question,answer=node.select_one('.qa-List_Txt-Q'),node.select_one('.qa-List_Txt-A')
        if not question or not answer: raise ValueError('Missing question/answer '+title)
        relation=node.select_one('.relation')
        if relation is None:
            following=node.find_next_sibling()
            if following and 'relation' in following.get('class',[]): relation=following
        codes=sorted(set(x.lower() for x in re.findall(r'h[A-Za-z0-9]+-\d{3}',visible(relation))))
        textq=re.sub(r'^Q\s*','',visible(question));texta=re.sub(r'^A\s*','',visible(answer))
        fingerprint=hashlib.sha256((textq+'\n'+texta+'\n'+','.join(codes)).encode()).hexdigest()
        rows.append(dict(qid=match[1],date=f'{int(match[2]):04d}-{int(match[3]):02d}-{int(match[4]):02d}',
            language=language,question=textq,answer=texta,related_codes=codes,source_url=record['url'],
            retrieved_at=record['retrieved_at'],source_sha256=record['sha256'],text_sha256=fingerprint))
    return rows

def collect(output,snapshots):
    fetcher=CatalogueFetcher(snapshots);results={};coverage={};source_documents=[]
    for language,base in SITES.items():
        query={'keyword':'','keyword_type[0]':'all','search_type':'and','expansion':''}
        initial=base+'/rules/question/search/?'+urlencode(query)
        soup,record=fetcher.get(initial,language+'-qa-1')
        first=parse_rows(soup,record,language)
        count=re.search(r'(?:検索結果|Search\s*Results?|Results?)\s*:?\s*([\d,]+)',soup.get_text(' ',strip=True),re.I)
        if not count:
            number=soup.select_one('.qa-Result_Target_Num .num, .cardlist-Result_Target_Num .num')
            if number: expected=int(number.get_text().replace(',',''))
            else: raise ValueError('No official search count: '+language)
        else: expected=int(count[1].replace(',',''))
        if not first: raise ValueError('Empty first Q&A page: '+language)
        pages=math.ceil(expected/len(first));rows={r['qid']:r for r in first};failures=[]
        def page(n):
            s,r=fetcher.get(base+'/rules/question/search_ex?'+urlencode({**query,'page':n}),f'{language}-qa-{n}')
            batch=parse_rows(s,r,language)
            if not batch: raise ValueError('Empty Q&A page '+str(n))
            return batch
        with ThreadPoolExecutor(max_workers=3) as pool:
            pending={pool.submit(page,n):n for n in range(2,pages+1)}
            for i,task in enumerate(as_completed(pending),1):
                try:
                    for row in task.result():
                        if row['qid'] in rows and row['text_sha256']!=rows[row['qid']]['text_sha256']:raise ValueError('Conflicting Q&A '+row['qid'])
                        rows[row['qid']]=row
                except Exception as exc: failures.append({'page':pending[task],'error':str(exc)})
                if i%10==0 or i==len(pending):print(f'{language}: pages {i+1}/{pages}; Q&A {len(rows)}/{expected}; failures {len(failures)}',flush=True)
        if failures or len(rows)!=expected:raise RuntimeError(json.dumps({'language':language,'expected':expected,'actual':len(rows),'failures':failures}))
        results[language]=sorted(rows.values(),key=lambda r:int(r['qid'][1:]),reverse=True)
        coverage[language]=dict(expected=expected,collected=len(rows),pages=pages,complete=True,source_url=initial)
        rule_soup,rule_record=fetcher.get(base+'/rules/',language+'-rules-index')
        for anchor in rule_soup.select('a[href]'):
            url=urljoin(base,anchor['href'])
            if urlsplit(url).netloc!=urlsplit(base).netloc:continue
            if '.pdf' in url.lower() or any(x in url for x in ['/rules/errata','/rules/deck']):
                document=dict(language=language,title=visible(anchor) or urlsplit(url).path.split('/')[-1],url=url,discovered_at=rule_record['retrieved_at'])
                if any(term in url for term in ['whole_rule','comprehensive_rules']):
                    response=requests.get(url,timeout=(10,45));response.raise_for_status()
                    if not response.content.startswith(b'%PDF'):raise ValueError('Rule document is not a PDF: '+url)
                    filename=language+'-comprehensive.pdf';(snapshots/filename).write_bytes(response.content)
                    pdf_record=dict(url=url,resolved_url=response.url,retrieved_at=datetime.now(timezone.utc).isoformat(),status=response.status_code,sha256=hashlib.sha256(response.content).hexdigest(),file=filename)
                    fetcher.manifest.append(pdf_record);fetcher.save_manifest();document.update(retrieved_at=pdf_record['retrieved_at'],source_sha256=pdf_record['sha256'])
                    try:
                        document['text']=subprocess.run(['pdftotext','-layout',str(snapshots/filename),'-'],check=True,capture_output=True,text=True).stdout
                    except (FileNotFoundError,subprocess.CalledProcessError):document['text_status']='pdf_text_extraction_unavailable'
                source_documents.append(document)
        faq,faq_record=fetcher.get(base+'/rules/question/faq/',language+'-faq')
        source_documents.append(dict(language=language,title='通用 Q&A（索引外獨立來源）',url=faq_record['url'],retrieved_at=faq_record['retrieved_at'],source_sha256=faq_record['sha256'],text=visible(faq.select_one('main') or faq.select_one('#question') or faq.select_one('.page-con'))))
    previous=json.loads(output.read_text()) if output.exists() else None
    now=datetime.now(timezone.utc).isoformat();new=dict(schema_version=1,updated_at=now,coverage=coverage,rulings=results,documents=source_documents)
    oldrows={(lang,r['qid']):r for lang,rows in (previous or {}).get('rulings',{}).items() for r in rows}
    newrows={(lang,r['qid']):r for lang,rows in results.items() for r in rows}
    new['changes']=dict(added=[f'{k[0]}:{k[1]}' for k in newrows.keys()-oldrows.keys()],removed=[f'{k[0]}:{k[1]}' for k in oldrows.keys()-newrows.keys()],modified=[f'{k[0]}:{k[1]}' for k in newrows.keys()&oldrows.keys() if newrows[k]['text_sha256']!=oldrows[k]['text_sha256']],baseline=previous is None)
    english={r['qid']:r for r in results['en']}
    for row in results['ja']:
        counterpart=english.get(row['qid'])
        row['english_alignment']='same_qid_and_related_codes' if counterpart and row['related_codes'] and set(row['related_codes'])==set(counterpart['related_codes']) else 'candidate_same_qid' if counterpart else 'not_available'
        row['zh_status']='not_translated'
    archive=Path(__file__).resolve().parent.parent/'evidence'/('rules-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.jsonl.gz')
    archive.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(archive,'wt',encoding='utf-8') as f:
        for record in fetcher.manifest:f.write(json.dumps({'record':record,'html_base64':base64.b64encode((snapshots/record['file']).read_bytes()).decode()},ensure_ascii=False)+'\n')
    new['source_archive']=str(archive.relative_to(Path(__file__).resolve().parent.parent))
    output.parent.mkdir(parents=True,exist_ok=True);tmp=output.with_suffix('.tmp');tmp.write_text(json.dumps(new,ensure_ascii=False,indent=2)+'\n');tmp.replace(output)
    print(json.dumps({'coverage':coverage,'documents':len(source_documents)},ensure_ascii=False),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--snapshots',type=Path,required=True);args=p.parse_args();collect(args.output,args.snapshots)
