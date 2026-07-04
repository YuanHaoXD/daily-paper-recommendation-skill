#!/usr/bin/env python3
"""
论文抓取器 - 从多个平台获取最新论文
只做抓取，打分和总结由 Hermes Agent 完成
"""

import json
import time
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

import yaml

def load_config() -> dict:
    config_path = Path(__file__).parent / "config.yaml"
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def fetch_url_with_retry(url: str, headers: dict, max_retries: int = 2, timeout: int = 30) -> bytes:
    """GET a URL with up to max_retries retries on failure, exponential backoff (1s, 2s, ...)."""
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read()
        except Exception as e:
            last_error = e
            if attempt < max_retries:
                time.sleep(2 ** attempt)
    raise last_error

def fetch_arxiv_papers(categories, days_back=2, max_per_category=50, failed_categories: list | None = None):
    """arXiv API 抓取"""
    papers = []
    since_date = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y%m%d")

    for cat in categories:
        base_url = "http://export.arxiv.org/api/query"
        params = {
            "search_query": f"cat:{cat}",
            "start": 0,
            "max_results": max_per_category,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        url = f"{base_url}?{urllib.parse.urlencode(params)}"

        try:
            xml_data = fetch_url_with_retry(url, headers={"User-Agent": "PaperDaily/1.0"}).decode("utf-8")

            ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
            root = ET.fromstring(xml_data)

            for entry in root.findall("atom:entry", ns):
                arxiv_id = entry.find("atom:id", ns).text.strip().split("/abs/")[-1]
                pub_date = entry.find("atom:published", ns).text.strip()[:10].replace("-", "")

                if pub_date < since_date:
                    continue

                paper = {
                    "id": arxiv_id,
                    "title": entry.find("atom:title", ns).text.strip().replace("\n", " "),
                    "abstract": entry.find("atom:summary", ns).text.strip().replace("\n", " "),
                    "published": entry.find("atom:published", ns).text.strip(),
                    "authors": [a.find("atom:name", ns).text.strip() for a in entry.findall("atom:author", ns)],
                    "categories": [c.get("term") for c in entry.findall("atom:category", ns)],
                    "link": f"https://arxiv.org/abs/{arxiv_id}",
                    "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}.pdf",
                    "source": "arxiv",
                }
                papers.append(paper)

        except Exception as e:
            print(f"[arXiv] {cat} 失败: {e}")
            if failed_categories is not None:
                failed_categories.append(cat)

        time.sleep(0.5)

    return papers

def fetch_huggingface_papers(days_back: int = 2):
    """HuggingFace Daily Papers，按 days_back 过滤发布日期（和 fetch_arxiv_papers 语义一致）"""
    since_date = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y%m%d")
    papers = []

    body = fetch_url_with_retry(
        "https://huggingface.co/api/daily_papers",
        headers={"User-Agent": "PaperDaily/1.0"},
    )
    data = json.loads(body.decode("utf-8"))

    for item in data:
        pub_date = (item.get("publishedAt") or "")[:10].replace("-", "")
        if pub_date < since_date:
            continue

        p = item.get("paper", {})
        papers.append({
            "id": f"hf_{p.get('id', '')}",
            "title": p.get("title", "").strip(),
            "abstract": p.get("summary", "").strip(),
            "authors": [a.get("name", "") if isinstance(a, dict) else str(a) for a in p.get("authors", [])],
            "published": item.get("publishedAt", ""),
            "upvotes": item.get("upvotes", 0),
            "link": f"https://huggingface.co/papers/{p.get('id', '')}",
            "pdf_url": f"https://arxiv.org/pdf/{p.get('id', '')}" if p.get("id", "").startswith("24") else "",
            "source": "huggingface",
            "categories": [],
        })

    return papers

def fetch_papers_with_code():
    """Papers with Code"""
    papers = []
    try:
        req = urllib.request.Request(
            "https://paperswithcode.com/api/v1/papers/?ordering=-published",
            headers={"User-Agent": "PaperDaily/1.0", "Accept": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
        
        for item in data.get("results", [])[:20]:
            papers.append({
                "id": f"pwc_{item.get('id', '')}",
                "title": item.get("title", "").strip(),
                "abstract": item.get("abstract", "").strip(),
                "authors": [a.get("name", "") if isinstance(a, dict) else str(a) for a in item.get("authors", [])],
                "published": item.get("published", ""),
                "link": item.get("url", ""),
                "pdf_url": item.get("pdf_url", ""),
                "source": "papers_with_code",
                "categories": [],
                "upvotes": item.get("upvotes", 0),
            })
    except Exception as e:
        print(f"[PwC] 失败: {e}")
    
    return papers

def main():
    config = load_config()
    fetch_config = config.get("fetch", {})
    
    all_papers = []
    
    # arXiv
    all_papers.extend(fetch_arxiv_papers(
        categories=fetch_config.get("arxiv_categories", ["cs.CV", "cs.CL"]),
        days_back=fetch_config.get("days_back", 2),
        max_per_category=fetch_config.get("max_per_category", 50),
    ))
    
    # HuggingFace
    if fetch_config.get("include_huggingface", True):
        try:
            all_papers.extend(fetch_huggingface_papers(days_back=fetch_config.get("days_back", 2)))
        except Exception as e:
            print(f"[HF] 失败: {e}")
    
    # Papers with Code
    if fetch_config.get("include_papers_with_code", True):
        all_papers.extend(fetch_papers_with_code())
    
    # 去重
    seen = set()
    unique = []
    for p in all_papers:
        key = p.get("id", "") or p.get("title", "")
        if key not in seen:
            seen.add(key)
            unique.append(p)
    
    # 保存
    output_dir = Path(config.get("paths", {}).get("output_dir", "~/docs/paper-daily")).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    raw_path = output_dir / f"raw_{today}.json"
    
    with open(raw_path, "w", encoding="utf-8") as f:
        json.dump(unique, f, ensure_ascii=False, indent=2)
    
    print(f"\n共抓取 {len(unique)} 篇去重论文，已保存: {raw_path}")
    return str(raw_path)

if __name__ == "__main__":
    main()
