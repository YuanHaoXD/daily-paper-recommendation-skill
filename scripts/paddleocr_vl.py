#!/usr/bin/env python3
"""
PaddleOCR-VL-1.6 - 官方标准版（form-data 请求）
测试用：确认 form-data 能提取论文图表
"""
import base64
import json
import os
import sys
import time
import requests

TOKEN = os.environ.get("PADDLEOCR_TOKEN", "") or os.environ.get("PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN", "")
MODEL = "PaddleOCR-VL-1.6"
JOB_URL = "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"


def run(file_path: str, output_dir: str, scenario: str = "academic"):
    headers = {"Authorization": "bearer " + TOKEN}

    # 组装 optionalPayload（form-data 方式）
    if scenario == "academic":
        optional_payload = {
            "useDocOrientationClassify": True,
            "useDocUnwarping": True,
            "useChartRecognition": True,
            "useLayoutDetection": True,
            "layoutThreshold": 0.5,
            "layoutShapeMode": "auto",
            "mergeLayoutBlocks": True,
            "formatBlockContent": True,
        }
    else:
        optional_payload = {
            "useDocOrientationClassify": False,
            "useDocUnwarping": False,
            "useChartRecognition": False,
        }

    if file_path.startswith("http"):
        headers["Content-Type"] = "application/json"
        payload = {
            "fileUrl": file_path,
            "model": MODEL,
            "optionalPayload": optional_payload,
        }
        resp = requests.post(JOB_URL, json=payload, headers=headers)
    else:
        if not os.path.exists(file_path):
            print(f"❌ 文件不存在: {file_path}")
            sys.exit(1)
        # ⭐ 关键修复：form-data + files={"file": f}
        data = {
            "model": MODEL,
            "optionalPayload": json.dumps(optional_payload),
        }
        with open(file_path, "rb") as f:
            resp = requests.post(JOB_URL, headers=headers, data=data, files={"file": f})

    if resp.status_code != 200:
        print(f"❌ 提交失败: {resp.status_code} - {resp.text[:200]}")
        sys.exit(1)

    job_id = resp.json()["data"]["jobId"]
    print(f"job_id: {job_id}, 轮询中...")

    while True:
        r = requests.get(f"{JOB_URL}/{job_id}", headers=headers)
        state = r.json()["data"]["state"]
        if state == "done":
            print("✅ 完成")
            break
        elif state == "failed":
            print(f"❌ 失败: {r.json()['data']['errorMsg']}")
            sys.exit(1)
        print(f"  state: {state}")
        time.sleep(3)

    # 下载结果
    jsonl_url = r.json()["data"]["resultUrl"]["jsonUrl"]
    lines = requests.get(jsonl_url).text.strip().split("\n")

    os.makedirs(output_dir, exist_ok=True)
    total_md = ""
    total_images = 0

    for line in lines:
        line = line.strip()
        if not line:
            continue
        result = json.loads(line)["result"]
        for i, res in enumerate(result.get("layoutParsingResults", [])):
            md = res.get("markdown", {})
            text = md.get("text", "")
            images = md.get("images", {})
            output_images = res.get("outputImages", {})

            total_md += text + "\n\n"

            # 保存页 md
            with open(os.path.join(output_dir, f"page_{i:03d}.md"), "w") as f:
                f.write(text)

            # 图片下载已关闭 — 只需要 Markdown 文本，不提取图片（节省时间和空间）

    # 保存汇总 md
    with open(os.path.join(output_dir, "full_markdown.md"), "w") as f:
        f.write(total_md)

    print(f"\n✅ 完成: {len(lines)} 页, {total_images} 张图片, {len(total_md)} 字符")
    return {"pages": len(lines), "images": total_images, "md_len": len(total_md)}


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python paddleocr_vl.py <pdf_or_url> <output_dir> [academic|standard]")
        sys.exit(2)
    file_path = sys.argv[1]
    output_dir = sys.argv[2]
    scenario = sys.argv[3] if len(sys.argv) > 3 else "academic"

    result = run(file_path, output_dir, scenario)
    print(json.dumps(result, indent=2))
