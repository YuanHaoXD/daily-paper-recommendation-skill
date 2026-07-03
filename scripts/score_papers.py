#!/usr/bin/env python3
"""
论文评分器 v2 - 面向用户兴趣的多维启发式排序。

设计目标：
- 不再只看关键词数量。
- 优先推送：VLA/MMLLM/文档理解/视频 tokenizer/视觉编码器等方向中，方法有范式价值、实验可信、对用户可复用的论文。
- 降低：纯 benchmark、纯应用包装、只有营销词但无机制、与用户兴趣弱相关的论文。
- 新论文外部 citation/GitHub/PwC 信号通常不可用，所以只用 title+abstract 的稳定信号。
"""
from __future__ import annotations

import argparse
import json
import re
import yaml
from datetime import datetime
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).parent / "config.yaml"
DEFAULT_OUTPUT_DIR = Path.home() / "docs" / "paper-daily"
DEFAULT_MEMORY_PATH = DEFAULT_OUTPUT_DIR / "memory.json"

DEFAULT_DOMAINS: list[dict[str, Any]] = [
    {
        "label": "VLA/机器人",
        "weight": 10.0,
        "phrases": [
            "vision-language-action", "vision language action", " vla", "vla ",
            "robot manipulation", "robot policy", "robotic manipulation", "dexterous",
            "bimanual", "embodied", "openvla", "action model", "manipulation task",
        ],
    },
    {
        "label": "MMLLM/VLM",
        "weight": 9.0,
        "phrases": [
            "multimodal large language model", "multimodal llm", " mllm", "mllm ",
            "vision-language model", "vlm", "qwen-vl", "internvl", "llava", "omni-modal",
        ],
    },
    {
        "label": "触觉/接触感知",
        "weight": 9.0,
        "phrases": ["tactile", "touch", "visuo-tactile", "contact-rich", "force feedback", "dexterous"],
    },
    {
        "label": "文档理解/OCR-Free",
        "weight": 8.5,
        "phrases": [
            "document understanding", "document intelligence", "ocr-free", "layout understanding",
            "scene text", "text rendering", "document ai",
        ],
    },
    {
        "label": "视频Tokenizer/视频表示",
        "weight": 8.0,
        "phrases": [
            "video tokenizer", "video tokenization", "visual tokenization", "video codec",
            "temporal latent", "spatial-temporal",
        ],
    },
    {
        "label": "视觉编码器/表征",
        "weight": 7.5,
        "phrases": [
            "visual encoder", "perception encoder", "visual representation", "clip", "dino",
            "vision-language pretraining",
        ],
    },
    {
        "label": "图像生成/编辑",
        "weight": 7.0,
        "phrases": ["text-to-image", "image generation", "image editing", "diffusion model", "visual generation"],
    },
    {
        "label": "实时/交互",
        "weight": 6.5,
        "phrases": ["real-time", "streaming", "full-duplex", "interaction"],
    },
]

DEFAULT_NOVELTY: dict[str, Any] = {
    "strong": [
        "pre-training", "pretraining", "foundation", "unified", "transferable",
        "new modality", "modality expansion", "world model", "latent", "tokenizer",
        "flow matching", "diffusion policy", "mixture", "expert", "mask", "subspace",
        "arithmetic", "compositional", "alignment", "scaling", "dataset", "benchmark",
    ],
    "paradigm": ["first", "first systematic", "large-scale", "paradigm", "framework", "generalization", "transfer"],
    "weak_marketing": ["novel", "state-of-the-art", "outperform", "extensive experiments", "superior performance"],
    "weights": {
        "strong_per_hit": 1.15,
        "strong_cap": 6.5,
        "paradigm_per_hit": 0.9,
        "paradigm_cap": 2.5,
        "weak_marketing_per_hit": 0.25,
        "weak_marketing_cap": 1.0,
    },
}

DEFAULT_EVIDENCE: dict[str, Any] = {
    "rules": [
        {
            "match": ["real robot", "real-world", "on real", "real robots", "real-world experiments"],
            "score": 2.5,
            "reason": "真实机器人/真实场景",
        },
        {"match": ["simulation", "simulated", "sim-to-real"], "score": 1.0, "reason": "仿真实验"},
        {"match": ["benchmark", "benchmarks", "dataset", "large-scale"], "score": 1.3, "reason": "数据集/benchmark/规模"},
        {
            "match": ["ablation", "extensive experiments", "outperform", "state-of-the-art"],
            "score": 1.0,
            "reason": "对比/消融/实验声明",
        },
        {
            "match": ["code is available", "github.com", "project page", "code available"],
            "score": 0.8,
            "reason": "代码/项目可用",
        },
    ],
    "numeric_pattern": {
        "regex": r"\b\d+(\.\d+)?\s*(hours?|episodes?|tasks?|demonstrations?|rollouts?|%|k\b|m\b)",
        "score": 1.2,
        "reason": "摘要含具体规模/数字",
    },
}

DEFAULT_REUSABILITY: dict[str, Any] = {
    "reusable": [
        "unified", "framework", "pre-training", "pretraining", "dataset", "benchmark",
        "one-shot", "zero-shot", "few-shot", "adaptation", "transfer", "generalization",
        "scalable", "offline", "data augmentation", "subspace", "mask", "tokenizer",
    ],
    "narrow": ["furniture", "single", "specific", "toy", "case study"],
    "weights": {
        "reusable_per_hit": 1.1,
        "reusable_cap": 9.0,
        "narrow_per_hit": 0.4,
        "narrow_cap": 2.0,
    },
}

DEFAULT_PENALTY: dict[str, Any] = {
    "weak_domains": {
        "keywords": [
            "autonomous driving", "medical", "clinical", "drug", "protein", "genomics",
            "point cloud", "speech recognition", "music generation",
        ],
        "score": 4.0,
        "reason": "命中低兴趣/黑名单相邻方向",
    },
    "weak_primary_domain": {"domains": ["", "实时/交互"], "score": 1.0, "reason": "核心方向弱"},
    "survey": {"keywords": ["survey", "review"], "score": 1.0, "reason": "综述/调研类降权"},
    "vertical_app": {
        "keywords": ["e-commerce", "industrial anomaly", "anomaly detection", "remote sensing", "medical", "scientific image"],
        "score": 1.2,
        "reason": "偏垂直应用，除非方法特别强",
    },
    "narrow_app": {
        "keywords": ["furniture", "assembly"],
        "exceptions": ["generalization", "progress", "long-horizon"],
        "score": 0.8,
        "reason": "偏单一应用",
    },
    "pure_benchmark": {
        "keywords": ["benchmarking", "benchmark "],
        "exceptions": ["method", "framework", "model", "pre-training", "training"],
        "score": 0.8,
        "reason": "偏纯 benchmark",
    },
}


def get_scoring_rules(config: dict[str, Any]) -> dict[str, Any]:
    """Field-level merge: each of the five scoring_rules keys falls back to its DEFAULT_* independently."""
    user_rules = config.get("scoring_rules") or {}
    return {
        "domains": user_rules.get("domains", DEFAULT_DOMAINS),
        "novelty": user_rules.get("novelty", DEFAULT_NOVELTY),
        "evidence": user_rules.get("evidence", DEFAULT_EVIDENCE),
        "reusability": user_rules.get("reusability", DEFAULT_REUSABILITY),
        "penalty": user_rules.get("penalty", DEFAULT_PENALTY),
    }


def load_config(config_path: Path = CONFIG_PATH) -> dict[str, Any]:
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_memory(memory_path: Path = DEFAULT_MEMORY_PATH) -> dict[str, Any]:
    if memory_path.exists():
        with open(memory_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"read_papers": [], "last_updated": ""}


def has_any(text: str, phrases: list[str]) -> bool:
    return any(p in text for p in phrases)


def count_any(text: str, phrases: list[str]) -> int:
    return sum(1 for p in phrases if p in text)


def domain_score(text: str) -> tuple[float, list[str], str]:
    """User-interest fit. Returns score 0-10, matched domain labels, primary domain."""
    domains: list[tuple[str, float, list[str]]] = [
        ("VLA/机器人", 10.0, [
            "vision-language-action", "vision language action", " vla", "vla ",
            "robot manipulation", "robot policy", "robotic manipulation", "dexterous",
            "bimanual", "embodied", "openvla", "action model", "manipulation task",
        ]),
        ("MMLLM/VLM", 9.0, [
            "multimodal large language model", "multimodal llm", " mllm", "mllm ",
            "vision-language model", "vlm", "qwen-vl", "internvl", "llava", "omni-modal",
        ]),
        ("触觉/接触感知", 9.0, [
            "tactile", "touch", "visuo-tactile", "contact-rich", "force feedback", "dexterous",
        ]),
        ("文档理解/OCR-Free", 8.5, [
            "document understanding", "document intelligence", "ocr-free", "layout understanding",
            "scene text", "text rendering", "document ai",
        ]),
        ("视频Tokenizer/视频表示", 8.0, [
            "video tokenizer", "video tokenization", "visual tokenization", "video codec",
            "temporal latent", "spatial-temporal",
        ]),
        ("视觉编码器/表征", 7.5, [
            "visual encoder", "perception encoder", "visual representation", "clip", "dino",
            "vision-language pretraining",
        ]),
        ("图像生成/编辑", 7.0, [
            "text-to-image", "image generation", "image editing", "diffusion model", "visual generation",
        ]),
        ("实时/交互", 6.5, ["real-time", "streaming", "full-duplex", "interaction"]),
    ]
    matched: list[str] = []
    best = 0.0
    primary = ""
    for label, weight, phrases in domains:
        c = count_any(text, phrases)
        if c:
            matched.append(label)
            # One strong hit gets most of domain score; multiple domains add diversity bonus later.
            score = min(weight + min(c - 1, 3) * 0.3, 10.0)
            if score > best:
                best = score
                primary = label
    if len(matched) >= 2:
        best = min(best + 0.8, 10.0)
    return round(best, 2), matched, primary


def novelty_score(text: str) -> tuple[float, list[str]]:
    """Mechanism/paradigm novelty, not marketing novelty."""
    strong = [
        "pre-training", "pretraining", "foundation", "unified", "transferable",
        "new modality", "modality expansion", "world model", "latent", "tokenizer",
        "flow matching", "diffusion policy", "mixture", "expert", "mask", "subspace",
        "arithmetic", "compositional", "alignment", "scaling", "dataset", "benchmark",
    ]
    paradigm = ["first", "first systematic", "large-scale", "paradigm", "framework", "generalization", "transfer"]
    weak_marketing = ["novel", "state-of-the-art", "outperform", "extensive experiments", "superior performance"]
    reasons: list[str] = []
    score = 0.0
    c_strong = count_any(text, strong)
    c_para = count_any(text, paradigm)
    c_weak = count_any(text, weak_marketing)
    score += min(c_strong * 1.15, 6.5)
    score += min(c_para * 0.9, 2.5)
    score += min(c_weak * 0.25, 1.0)  # marketing words should not dominate
    if c_strong:
        reasons.append(f"机制/范式信号×{c_strong}")
    if c_para:
        reasons.append(f"范式/规模信号×{c_para}")
    if c_weak:
        reasons.append(f"营销式新颖词×{c_weak}(低权重)")
    return round(min(score, 10.0), 2), reasons


def evidence_score(text: str) -> tuple[float, list[str]]:
    """Experiment/data credibility from abstract-level evidence."""
    reasons: list[str] = []
    score = 0.0
    if has_any(text, ["real robot", "real-world", "on real", "real robots", "real-world experiments"]):
        score += 2.5; reasons.append("真实机器人/真实场景")
    if has_any(text, ["simulation", "simulated", "sim-to-real"]):
        score += 1.0; reasons.append("仿真实验")
    if has_any(text, ["benchmark", "benchmarks", "dataset", "large-scale"]):
        score += 1.3; reasons.append("数据集/benchmark/规模")
    if has_any(text, ["ablation", "extensive experiments", "outperform", "state-of-the-art"]):
        score += 1.0; reasons.append("对比/消融/实验声明")
    if re.search(r"\b\d+(\.\d+)?\s*(hours?|episodes?|tasks?|demonstrations?|rollouts?|%|k\b|m\b)", text):
        score += 1.2; reasons.append("摘要含具体规模/数字")
    if has_any(text, ["code is available", "github.com", "project page", "code available"]):
        score += 0.8; reasons.append("代码/项目可用")
    return round(min(score, 10.0), 2), reasons


def reusability_score(text: str) -> tuple[float, list[str]]:
    """Whether the idea is reusable beyond one narrow setting."""
    reusable = [
        "unified", "framework", "pre-training", "pretraining", "dataset", "benchmark",
        "one-shot", "zero-shot", "few-shot", "adaptation", "transfer", "generalization",
        "scalable", "offline", "data augmentation", "subspace", "mask", "tokenizer",
    ]
    narrow = ["furniture", "single", "specific", "toy", "case study"]
    c = count_any(text, reusable)
    n = count_any(text, narrow)
    score = min(c * 1.1, 9.0) - min(n * 0.4, 2.0)
    reasons = []
    if c:
        reasons.append(f"可复用机制×{c}")
    if n:
        reasons.append(f"窄任务信号×{n}")
    return round(max(0.0, min(score, 10.0)), 2), reasons


def penalty_score(text: str, primary_domain: str) -> tuple[float, list[str]]:
    """Subtract points for likely low-value papers."""
    penalty = 0.0
    reasons: list[str] = []
    weak_domains = [
        "autonomous driving", "medical", "clinical", "drug", "protein", "genomics",
        "point cloud", "speech recognition", "music generation",
    ]
    if has_any(text, weak_domains):
        penalty += 4.0; reasons.append("命中低兴趣/黑名单相邻方向")
    if primary_domain == "" or primary_domain == "实时/交互":
        penalty += 1.0; reasons.append("核心方向弱")
    if has_any(text, ["survey", "review"]):
        penalty += 1.0; reasons.append("综述/调研类降权")
    if has_any(text, ["e-commerce", "industrial anomaly", "anomaly detection", "remote sensing", "medical", "scientific image"]):
        penalty += 1.2; reasons.append("偏垂直应用，除非方法特别强")
    if has_any(text, ["furniture", "assembly"]) and not has_any(text, ["generalization", "progress", "long-horizon"]):
        penalty += 0.8; reasons.append("偏单一应用")
    if has_any(text, ["benchmarking", "benchmark "]) and not has_any(text, ["method", "framework", "model", "pre-training", "training"]):
        penalty += 0.8; reasons.append("偏纯 benchmark")
    return round(min(penalty, 6.0), 2), reasons


def score_paper(paper: dict[str, Any], config: dict[str, Any], memory: dict[str, Any]) -> dict[str, Any] | None:
    arxiv_id = paper.get("id", "")
    title = paper.get("title", "")
    abstract = paper.get("abstract", "")
    text = (title + " " + abstract).lower()

    if arxiv_id in memory.get("read_papers", []):
        return None

    blacklist = [kw.lower() for kw in config.get("blacklist", [])]
    if any(kw in text for kw in blacklist):
        return None

    whitelist = [kw.lower() for kw in config.get("whitelist", [])]
    matched = [kw for kw in whitelist if kw in text]
    if not matched:
        return None

    interest, domains, primary = domain_score(text)
    novelty, novelty_reasons = novelty_score(text)
    evidence, evidence_reasons = evidence_score(text)
    reuse, reuse_reasons = reusability_score(text)
    penalty, penalty_reasons = penalty_score(text, primary)

    weights = config.get("scoring_v2", {
        "interest_fit": 0.34,
        "method_novelty": 0.22,
        "evidence_strength": 0.18,
        "reusability": 0.18,
        "keyword_coverage": 0.08,
        "penalty": 1.0,
    })

    keyword_coverage = min(len(matched) * 1.2, 10.0)
    total = (
        interest * weights.get("interest_fit", 0.34)
        + novelty * weights.get("method_novelty", 0.22)
        + evidence * weights.get("evidence_strength", 0.18)
        + reuse * weights.get("reusability", 0.18)
        + keyword_coverage * weights.get("keyword_coverage", 0.08)
        - penalty * weights.get("penalty", 1.0)
    )
    total = max(0.0, min(10.0, total))

    paper["scores"] = {
        "interest_fit": interest,
        "method_novelty": novelty,
        "evidence_strength": evidence,
        "reusability": reuse,
        "keyword_coverage": round(keyword_coverage, 2),
        "penalty": penalty,
    }
    paper["total_score"] = round(total, 2)
    paper["primary_domain"] = primary
    paper["domain_matched"] = domains
    paper["whitelist_matched"] = matched[:8]
    paper["score_reasons"] = {
        "novelty": novelty_reasons,
        "evidence": evidence_reasons,
        "reusability": reuse_reasons,
        "penalty": penalty_reasons,
    }
    return paper


def normalize_title(title: str) -> str:
    title = title.lower().strip()
    title = re.sub(r"[^a-z0-9]+", " ", title)
    return re.sub(r"\s+", " ", title).strip()


def paper_keys(paper: dict[str, Any]) -> tuple[str, str]:
    raw_id = (paper.get("id") or "").strip().lower()
    # arXiv id may appear as 2607.00666v1 or hf_2607.00666.
    m = re.search(r"(\d{4}\.\d{4,5})", raw_id)
    arxiv_key = m.group(1) if m else raw_id.split("v")[0]
    title_key = normalize_title(paper.get("title") or "")
    return arxiv_key, title_key


def dedupe_papers(papers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate multi-source fetch results by arXiv id OR normalized title.

    Prefer arXiv records over HF/PwC duplicates because arXiv metadata has
    canonical abs/pdf links and categories.
    """
    sorted_papers = sorted(papers, key=lambda p: 0 if p.get("source") == "arxiv" else 1)
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    out: list[dict[str, Any]] = []
    for paper in sorted_papers:
        arxiv_key, title_key = paper_keys(paper)
        if (arxiv_key and arxiv_key in seen_ids) or (title_key and title_key in seen_titles):
            continue
        if arxiv_key:
            seen_ids.add(arxiv_key)
        if title_key:
            seen_titles.add(title_key)
        out.append(paper)
    return out


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Score daily papers with user-interest heuristics")
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"), help="date for raw_YYYY-MM-DD.json")
    ap.add_argument("--config", default=str(CONFIG_PATH), help="config.yaml path")
    ap.add_argument("--output-dir", default=None, help="override output directory")
    ap.add_argument("--ignore-memory", action="store_true", help="do not exclude memory.json read_papers; useful for replay tests")
    ap.add_argument("--output-suffix", default="", help="suffix for output files, e.g. _v2_test -> top_YYYY-MM-DD_v2_test.json")
    ap.add_argument("--top-k", type=int, default=None, help="override push.daily_target")
    ap.add_argument("--dry-run", action="store_true", help="print ranking without writing top/scored JSON")
    return ap.parse_args()


def main() -> None:
    args = parse_args()
    config = load_config(Path(args.config).expanduser())
    output_dir = Path(args.output_dir).expanduser() if args.output_dir else Path(config.get("paths", {}).get("output_dir", DEFAULT_OUTPUT_DIR)).expanduser()
    memory_path = Path(config.get("memory", {}).get("file_path", output_dir / "memory.json")).expanduser()
    memory = {"read_papers": [], "last_updated": ""} if args.ignore_memory else load_memory(memory_path)
    today = args.date
    raw_path = output_dir / f"raw_{today}.json"

    if not raw_path.exists():
        print(f"Error: {raw_path} not found")
        return

    raw_papers = json.loads(raw_path.read_text(encoding="utf-8"))
    papers = dedupe_papers(raw_papers)
    scored: list[dict[str, Any]] = []
    for paper in papers:
        result = score_paper(paper, config, memory)
        if result:
            scored.append(result)

    scored.sort(key=lambda x: x.get("total_score", 0), reverse=True)

    target = args.top_k or config.get("push", {}).get("daily_target", 5)
    min_score = config.get("min_push_score", 1.5)
    top = [p for p in scored if p.get("total_score", 0) >= min_score][:target]

    if not args.dry_run:
        output_dir.mkdir(parents=True, exist_ok=True)
        top_path = output_dir / f"top_{today}{args.output_suffix}.json"
        scored_path = output_dir / f"scored_{today}{args.output_suffix}.json"
        top_path.write_text(json.dumps(top, ensure_ascii=False, indent=2), encoding="utf-8")
        scored_path.write_text(json.dumps(scored, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote {top_path}")
        print(f"Wrote {scored_path}")

    print(f"Raw {len(raw_papers)} -> dedup {len(papers)} -> scored {len(scored)}, top {len(top)} selected (threshold {min_score}):")
    for i, p in enumerate(top, 1):
        print(f"  {i}. [{p['total_score']}/10] {p.get('title', '')[:90]}")
        print(f"     domain: {p.get('primary_domain')} | scores: {p.get('scores')}")
        print(f"     reasons: {p.get('score_reasons')}")
        print(f"     keywords: {p.get('whitelist_matched', [])}")


if __name__ == "__main__":
    main()
