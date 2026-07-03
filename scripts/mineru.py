#!/usr/bin/env python3
"""
MinerU API - 文档解析脚本
Token 从环境变量 MINERU_TOKEN 读取
"""

import json
import os
import sys
import time
import requests

BASE_URL = "https://mineru.net/api/v4"
TOKEN = os.environ.get("MINERU_TOKEN", "")

def extract_document(file_path: str, model: str = "vlm", output_dir: str = None) -> dict:
    if not TOKEN:
        return {"success": False, "error": "MINERU_TOKEN not set"}
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"}

    if file_path.startswith("http"):
        payload = {"url": file_path, "model_version": model, "is_ocr": False, "enable_formula": True, "enable_table": True, "language": "ch"}
        resp = requests.post(f"{BASE_URL}/extract/task", headers=headers, json=payload, timeout=30)
    else:
        data = {"files": [{"name": os.path.basename(file_path)}], "model_version": model}
        resp = requests.post(f"{BASE_URL}/file-urls/batch", headers=headers, json=data, timeout=30)
        if resp.status_code != 200:
            return {"success": False, "error": f"HTTP {resp.status_code}"}
        upload_url = resp.json()["data"]["file_urls"][0]
        with open(file_path, "rb") as f:
            requests.put(upload_url, data=f, timeout=60)
        upload_url_public = upload_url.split("?")[0]
        payload = {"url": upload_url_public, "model_version": model}
        resp = requests.post(f"{BASE_URL}/extract/task", headers=headers, json=payload, timeout=30)

    if resp.status_code != 200:
        return {"success": False, "error": f"HTTP {resp.status_code}"}
    task_id = resp.json()["data"]["task_id"]

    start = time.time()
    while time.time() - start < 300:
        resp = requests.get(f"{BASE_URL}/extract/task/{task_id}", headers=headers, timeout=15)
        state = resp.json()["data"]["state"]
        if state == "done":
            zip_url = resp.json()["data"]["full_zip_url"]
            return _extract_md_from_zip(zip_url, output_dir)
        elif state == "failed":
            return {"success": False, "error": resp.json()["data"].get("errorMsg", "?")}
        time.sleep(3)
    return {"success": False, "error": "Timeout"}


def _extract_md_from_zip(zip_url: str, output_dir: str = None) -> dict:
    import zipfile, io
    resp = requests.get(zip_url, timeout=60)
    z = zipfile.ZipFile(io.BytesIO(resp.content))
    for name in z.namelist():
        if name.endswith("full.md"):
            md = z.read(name).decode("utf-8", errors="replace")
            return {"success": True, "markdown": md, "page_count": md.count("##")}
    return {"success": False, "error": "No full.md found"}


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else None
    if not target:
        print("Usage: python mineru.py <file_or_url>")
        sys.exit(1)
    result = extract_document(target)
    if result["success"]:
        print(f"✅ Extracted ({result['page_count']} pages)")
        print(result["markdown"])
    else:
        print(f"❌ {result.get('error')}")
