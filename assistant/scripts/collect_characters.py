"""Collect the current official keyword results for the four selected members."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

BASE = "https://hololive-official-cardgame.com"
MEMBERS = [
    {"id": "risu", "name": "Ayunda Risu", "ja": "アユンダ・リス", "zh": "Risu", "aliases": ["risu", "リス", "松鼠"]},
    {"id": "raden", "name": "Raden", "ja": "儒烏風亭らでん", "zh": "儒烏風亭らでん", "aliases": ["raden", "らでん", "儒烏風亭"]},
    {"id": "ririka", "name": "Ririka", "ja": "一条莉々華", "zh": "一条莉々華", "aliases": ["ririka", "莉莉華", "莉々華", "一条"]},
    {"id": "botan", "name": "Shishiro Botan", "ja": "獅白ぼたん", "zh": "獅白ぼたん", "aliases": ["botan", "獅白", "ししろん"]},
]


def visible(node):
    if node is None:
        return ""
    copy = BeautifulSoup(str(node), "html.parser")
    for image in copy.select("img"):
        image.replace_with("[" + image.get("alt", "") + "]")
    return copy.get_text(" ", strip=True)


class Fetcher:
    def __init__(self, directory):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=False)
        self.lock = threading.Lock()
        self.manifest = []
        self.last_request = 0.0

    def get(self, url, name):
        failure = None
        for attempt in range(3):
            with self.lock:
                wait = max(0.0, 0.35 - (time.monotonic() - self.last_request))
                if wait:
                    time.sleep(wait)
                self.last_request = time.monotonic()
            try:
                response = requests.get(url, timeout=(10, 35), headers={"User-Agent": "HolocardMemberCatalogue/0.1 (read-only)"})
                record = {
                    "url": url, "resolved_url": response.url,
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "status": response.status_code,
                    "source_state": "url_missing" if response.status_code in (404,410) else "fetch_failed" if response.status_code>=400 else "ok",
                    "sha256": hashlib.sha256(response.content).hexdigest(),
                    "file": f"{name}-{attempt}.html",
                }
                (self.directory / record["file"]).write_bytes(response.content)
                with self.lock:
                    self.manifest.append(record)
                    self.save_manifest()
                response.raise_for_status()
                return BeautifulSoup(response.content, "html.parser"), record
            except requests.RequestException as error:
                failure = str(error)
                if attempt < 2:
                    time.sleep(2 ** attempt)
        raise RuntimeError(f"Source request failed: {url}: {failure}")

    def save_manifest(self):
        temporary = self.directory / "manifest.tmp"
        temporary.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2))
        temporary.replace(self.directory / "manifest.json")


def detail_ids(soup):
    found = []
    for link in soup.select("a[href]"):
        parsed = urlsplit(urljoin(BASE, link["href"]))
        if parsed.netloc == urlsplit(BASE).netloc and parsed.path == "/cardlist/":
            value = parse_qs(parsed.query).get("id", [None])[0]
            if value and value.isdigit():
                found.append(value)
    return sorted(set(found), key=int)


def get_member_urls(member, fetcher):
    query = {"keyword": member["ja"], "view": "text"}
    url = BASE + "/cardlist/cardsearch/?" + urlencode(query)
    soup, record = fetcher.get(url, member["id"] + "-search")
    count = re.search(r"検索結果\s*([\d,]+)\s*件", soup.get_text(" ", strip=True))
    if not count:
        raise ValueError(f"No source count for {member['id']}")
    expected = int(count[1].replace(",", ""))
    ids = set(detail_ids(soup))
    for page in range(2, 42):
        if len(ids) >= expected:
            break
        url_page = BASE + "/cardlist/cardsearch_ex?" + urlencode({**query, "page": page})
        page_soup, _ = fetcher.get(url_page, member["id"] + f"-page-{page}")
        batch = set(detail_ids(page_soup))
        if not batch - ids:
            break
        ids.update(batch)
    return {
        **member, "search_url": url, "expected_results": expected,
        "collected_results": len(ids), "search_complete": len(ids) == expected,
        "result_page_ids": sorted(ids, key=int), "retrieved_at": record["retrieved_at"],
    }


def parse_card(page_id, fetcher):
    url = BASE + "/cardlist/?" + urlencode({"id": page_id, "view": "text"})
    soup, record = fetcher.get(url, "card-" + page_id)
    return parse_card_html(page_id, soup, record, url)


def parse_card_html(page_id, soup, record, url):
    code = visible(soup.select_one("p.number span"))
    name = visible(soup.select_one("h1.name"))
    if not code or not name:
        raise ValueError(f"Missing card identity: {page_id}")
    fields = {}
    for title in soup.select(".txt-Inner .info dt"):
        value = title.find_next_sibling("dd")
        if value:
            fields[visible(title)] = visible(value)
    skills = []
    for node in soup.select(".txt-Inner > div.skill"):
        paragraphs = node.find_all("p", recursive=False)
        if paragraphs:
            skills.append({"kind_ja": visible(paragraphs[0]), "text_ja": "\n".join(visible(p) for p in paragraphs[1:])})
    # Some card types use other text blocks. Always retain the full visible card text.
    full_text = visible(soup.select_one(".txt-Inner"))
    sections = []
    for block in soup.select(".txt-Inner > div"):
        if set(block.get("class", [])) & {"info", "illustrator"}:
            continue
        label = visible(block.find("p", recursive=False))
        full = visible(block)
        if full:
            sections.append({"kind_ja": label or "能力テキスト", "text_ja": full.removeprefix(label).strip() if label else full})
    release_dates = sorted({f"{int(y):04d}-{int(m):02d}-{int(d):02d}" for y,m,d in re.findall(r"(\d{4})年(\d{1,2})月(\d{1,2})日", visible(soup.select_one(".cardlist-Detail_Products")))})
    rulings = []
    for node in soup.select(".qa-List_Item"):
        title = visible(node.select_one(".qa-List_Ttl"))
        match = re.search(r"(Q\d+)\s*[（(](\d{4})[./-](\d{2})[./-](\d{2})", title)
        relation = node.find_next_sibling()
        related = visible(relation) if relation and "relation" in relation.get("class", []) else ""
        question = node.select_one(".qa-List_Txt-Q")
        answer = node.select_one(".qa-List_Txt-A")
        if not match or not question or not answer:
            raise ValueError(f"Malformed ruling on {page_id}: {title}")
        rulings.append({
            "qid": match[1], "date": "-".join(match.group(i) for i in (2, 3, 4)),
            "question_ja": re.sub(r"^Q\s*", "", visible(question)),
            "answer_ja": re.sub(r"^A\s*", "", visible(answer)),
            "related_codes": sorted(set(re.findall(r"h[A-Za-z0-9]+-\d{3}", related))),
        })
    image = soup.find("img", src=lambda value: value and "/cardlist/" in value)
    image_url = urljoin(BASE, image["src"]) if image else ""
    illustration = visible(soup.select_one(".ill-name span"))
    return {
        "page_id": page_id, "code": code, "name_ja": name,
        "source_url": url, "image_url": image_url, "fields": fields,
        "skills": skills, "sections": sections, "release_dates": release_dates,
        "full_text_ja": full_text, "illustrator": illustration,
        "rulings": rulings, "retrieved_at": record["retrieved_at"],
        "source_sha256": record["sha256"],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--snapshots", required=True, type=Path)
    args = parser.parse_args()
    fetcher = Fetcher(args.snapshots)
    members = []
    for member in MEMBERS:
        result = get_member_urls(member, fetcher)
        members.append(result)
        print(f"{member['id']}: {result['collected_results']}/{result['expected_results']} result links", flush=True)
    page_ids = sorted({value for member in members for value in member["result_page_ids"]}, key=int)
    cards = []
    failures = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = {pool.submit(parse_card, page_id, fetcher): page_id for page_id in page_ids}
        for index, task in enumerate(as_completed(pending), 1):
            page_id = pending[task]
            try:
                cards.append(task.result())
            except Exception as error:
                failures.append({"page_id": page_id, "error": str(error)})
            if index % 10 == 0 or index == len(page_ids):
                print(f"details: {index}/{len(page_ids)}, failures: {len(failures)}", flush=True)
    cards.sort(key=lambda card: (card["code"], int(card["page_id"])))
    for member in members:
        member["direct_cards"] = [card["page_id"] for card in cards if member["ja"] in card["name_ja"] and card["page_id"] in member["result_page_ids"]]
        member["parsed_results"] = sum(card["page_id"] in member["result_page_ids"] for card in cards)
        member["detail_complete"] = member["parsed_results"] == member["expected_results"] and member["search_complete"]
    data = {
        "schema_version": 1, "updated_at": datetime.now(timezone.utc).isoformat(),
        "members": members, "cards": cards, "failures": failures,
        "scope_zh": "依四位角色日文名查詢官方卡表，角色卡與提及角色的卡片分別呈現。官方社群先行公開但尚未進卡表的卡片待補。",
        "pricing_status": "not_integrated", "automatic_updates": False,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    temporary.replace(args.output)
    print(json.dumps({"total_details": len(cards), "failures": failures, "members": [{key: member[key] for key in ["id", "expected_results", "collected_results", "parsed_results", "detail_complete", "direct_cards"]} for member in members]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

