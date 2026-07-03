#!/usr/bin/env python3
"""Quality gate for readable daily paper deep-read reports."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

REQUIRED_HEADINGS = [
    "## 30 秒读懂",
    "## 如果你只看一段",
    "## 阅读建议",
    "## 这篇论文在研究版图里的位置",
    "## 论文故事线",
    "## 核心方法：机制解释",
    "## 实验到底证明了什么",
    "## 可信度与局限",
    "## 对你的价值",
    "## 最值得记住的一句话",
]

BAD_TOP_HEADINGS = ["## 一、基本信息", "## 基本信息", "## 二、动机", "## 核心方法（Method）"]


def count_display_formulas(text: str) -> int:
    # Count $$...$$ pairs approximately plus LaTeX display environments.
    return text.count("$$") // 2 + len(re.findall(r"\\begin\{equation\}|\\\[", text))


def check_file(path: Path) -> tuple[bool, list[str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    problems: list[str] = []

    for h in REQUIRED_HEADINGS:
        if h not in text:
            problems.append(f"missing heading: {h}")

    # Top 80 lines should not start with old dump-style structure.
    top = "\n".join(text.splitlines()[:80])
    for h in BAD_TOP_HEADINGS:
        if h in top:
            problems.append(f"old dump-style heading near top: {h}")

    formula_count = count_display_formulas(text)
    if formula_count > 3:
        problems.append(f"too many displayed formulas: {formula_count} > 3")

    # Encourage judgement words.
    if not any(word in text for word in ["必读", "可读", "跳读", "暂不推荐"]):
        problems.append("missing reading judgement: 必读/可读/跳读/暂不推荐")

    if "可信度" not in text and "局限" not in text:
        problems.append("missing credibility/limitation judgement")

    if len(text) < 1800:
        problems.append(f"report too short: {len(text)} chars")

    return not problems, problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+", help="Markdown report paths")
    ap.add_argument("--soft", action="store_true", help="Print warnings but exit 0")
    args = ap.parse_args()

    any_fail = False
    for raw in args.paths:
        path = Path(raw).expanduser()
        ok, problems = check_file(path)
        if ok:
            print(f"OK {path}")
        else:
            any_fail = True
            print(f"FAIL {path}")
            for p in problems:
                print(f"  - {p}")

    return 0 if (args.soft or not any_fail) else 1


if __name__ == "__main__":
    raise SystemExit(main())
