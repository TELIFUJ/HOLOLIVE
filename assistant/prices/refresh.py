"""GitHub-hosted public-source collector; short-lived OIDC; no database secrets."""
import argparse, gzip, hashlib, json, os, sys, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ENDPOINT="https://ktcupyeopcffmtzzpewm.supabase.co/functions/v1/hocg-price-refresh"
EVIDENCE=Path("assistant/price-evidence")

def call(body):
    url=os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]+"&audience="+ENDPOINT
    req=Request(url,headers={"Authorization":"Bearer "+os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
    with urlopen(req,timeout=30) as response:
        token=json.load(response)["value"]
    req=Request(ENDPOINT,data=json.dumps(body).encode(),headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"},method="POST")
    try:
        with urlopen(req,timeout=110) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError("Ingestion HTTP "+str(error.code)) from None

def fetch_source(code,mode):
    url="https://yuyu-tei.jp/"+mode+"/hocg/s/search?search_word="+code
    req=Request(url,headers={"User-Agent":"HolocardResearch/0.1 (read-only price verification)"})
    try:
        with urlopen(req,timeout=35) as response:
            status=response.status;data=response.read(1500001)
    except HTTPError as error:
        status=error.code;data=error.read(1500001)
    except (URLError,TimeoutError):
        return {"http_status":None,"error":"Source connection failed or timed out"}
    if len(data)>1500000:
        return {"http_status":None,"error":"Source exceeds configured size limit"}
    html=data.decode("utf-8",errors="replace")
    (EVIDENCE/(code+"-"+mode+".html.gz")).write_bytes(gzip.compress(data))
    return {"http_status":status,"html":html}

def main(smoke=False):
    EVIDENCE.mkdir(parents=True,exist_ok=True)
    codes=json.loads(Path(__file__).with_name("watchlist.json").read_text())
    if smoke:codes=["hBP02-084","hSD12-003","hSD13-003"]
    results=[];errors=[];job=None;summary=None
    try:
        job=call({"action":"job_start","card_codes":codes})
        for code in codes:
            sources={};stop=False
            for mode in ["sell","buy"]:
                source=fetch_source(code,mode);sources[mode]=source
                text=source.get("html","").lower()
                denied=("automated access" in text or "bot access" in text) and ("prohibited" in text or "denied" in text)
                if source["http_status"] in [403,429] or denied:
                    errors.append(code+" "+mode+": source denied access or rate limited; collection stopped")
                    stop=True;break
                time.sleep(2)
            for mode in ["sell","buy"]:
                if mode not in sources:sources[mode]={"http_status":None,"error":"Not requested after source access failure"}
            result=call({"action":"ingest","card_code":code,"sources":sources})
            results.append(result);print(json.dumps(result,ensure_ascii=False),flush=True)
            (EVIDENCE/"report.json").write_text(json.dumps({"job":job,"results":results,"errors":errors},ensure_ascii=False,indent=2))
            if result.get("status")!="succeeded":
                errors.append(code+": ingestion "+str(result.get("status")))
            if stop:break
    except Exception as error:
        errors.append(type(error).__name__+": "+str(error)[:180])
    finally:
        if job:
            try:summary=call({"action":"job_finish","errors":errors})
            except Exception:errors.append("Could not finalize refresh job; check workflow status")
        report={"job":job,"results":results,"errors":errors,"summary":summary}
        (EVIDENCE/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps({"summary":summary,"errors":errors},ensure_ascii=False),flush=True)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
                f.write("## Holocard price refresh\n\nScope: "+str(len(codes))+" card codes; completed "+str(len(results))+".\n\n"+json.dumps(summary,ensure_ascii=False)+"\n")
    return 0 if summary and summary.get("status")=="succeeded" and not errors else 1

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--smoke",action="store_true");sys.exit(main(p.parse_args().smoke))
