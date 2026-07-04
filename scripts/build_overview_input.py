#!/usr/bin/env python3
"""Build compact input for the daily overview aggregator.

This script does not call any LLM. It collects today's top paper metadata and
existing readable deep-read markdown files into one bounded markdown file that a
Hermes/MiniMax writer can use to create `overview_YYYY-MM-DD.md`.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_DOC_DIR = Path.home() / "docs" / "paper-daily"
DEFAULT_PROMPT_PATH = SCRIPT_DIR / "prompts" / "daily_overview_v1.md"
if not DEFAULT_PROMPT_PATH.exists():
    DEFAULT_PROMPT_PATH = SCRIPT_DIR.parent / "prompts" / "daily_overview_v1.md"


def truncate(text: str, limit: int = 5000) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    head = text[: int(limit * 0.65)]
    tail = text[-int(limit * 0.25) :]
    return head + "\n\n...[中间省略，供总览使用的截断版本]...\n\n" + tail


def find_deep_read(arxiv_id: str, date: str, doc_dir: Path) -> Path | None:
    candidates = [
        doc_dir / f"readable_{arxiv_id}.md",
        doc_dir / f"deep_read_{arxiv_id}.md",
        doc_dir / f"read_{arxiv_id}.md",
        doc_dir / date / f"deep_read_{arxiv_id}.md",
        doc_dir / date / f"readable_{arxiv_id}.md",
    ]
    for p in candidates:
        if p.exists():
            return p
    # fallback glob for ids without version differences
    base = arxiv_id.replace("v1", "").replace("v2", "").rstrip(".")
    matches = sorted(doc_dir.glob(f"*{base}*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    return matches[0] if matches else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--doc-dir", default=str(DEFAULT_DOC_DIR), help="directory containing ranked/readable files")
    ap.add_argument("--prompt", default=str(DEFAULT_PROMPT_PATH), help="daily overview prompt path")
    ap.add_argument("--ranked-json", default=None)
    ap.add_argument("--output", default=None)
    ap.add_argument("--per-paper-char-limit", type=int, default=5000)
    args = ap.parse_args()

    date = args.date
    doc_dir = Path(args.doc_dir).expanduser()
    prompt_path = Path(args.prompt).expanduser()
    ranked_path = Path(args.ranked_json).expanduser() if args.ranked_json else doc_dir / f"ranked_{date}.json"
    out_path = Path(args.output).expanduser() if args.output else doc_dir / f"overview_input_{date}.md"

    if not ranked_path.exists():
        raise SystemExit(f"ranked json not found: {ranked_path}")

    papers = json.loads(ranked_path.read_text(encoding="utf-8"))
    prompt = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else ""

    chunks: list[str] = []
    chunks.append(f"# Daily Overview Aggregator Input — {date}\n")
    chunks.append("## Aggregator Writing Rules\n")
    chunks.append(prompt)
    chunks.append("\n---\n\n## Paper Metadata and Deep Reads\n")

    for idx, p in enumerate(papers, 1):
        arxiv_id = p.get("id", "")
        title = p.get("title", "")
        chunks.append(f"\n### Paper {idx}: {title}\n")
        chunks.append(f"- arXiv: {arxiv_id}\n")
        chunks.append(f"- link: {p.get('link') or p.get('pdf_url') or ''}\n")
        chunks.append(f"- score: {p.get('total_score', '')}\n")
        chunks.append(f"- matched keywords: {', '.join(p.get('whitelist_matched', []))}\n")
        chunks.append(f"- abstract: {p.get('abstract', '').strip()}\n")
        dr = find_deep_read(arxiv_id, date, doc_dir)
        if dr and dr.exists():
            chunks.append(f"\n#### Existing deep-read file: {dr}\n\n")
            chunks.append(truncate(dr.read_text(encoding="utf-8", errors="replace"), args.per_paper_char_limit))
        else:
            chunks.append("\n#### Existing deep-read file: NOT FOUND\n")
        chunks.append("\n\n---\n")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("".join(chunks), encoding="utf-8")
    print(out_path)
    print(f"papers={len(papers)} chars={out_path.stat().st_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
