---
name: daily-paper-recommendation
description: "Use when setting up, customizing, running, or maintaining a reusable daily paper recommendation workflow: fetch recent papers, score by user interests, OCR PDFs, generate readable deep reads plus a daily overview, optionally archive to Feishu/Lark docs, and schedule via Hermes cron."
version: 1.0.0
author: YuanHaoXD + Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [research, papers, arxiv, daily-digest, paper-reading, ocr, lark, feishu, cron, recommendation]
    related_skills: [hermes-agent]
---

# Daily Paper Recommendation

## Overview

This skill defines a reusable daily research-paper recommendation workflow. It fetches recent papers, scores them against a configurable interest profile, downloads/OCRs PDFs, generates readable deep-read notes for each selected paper, creates a daily overview, and optionally publishes everything to Feishu/Lark native documents.

The goal is not to dump paper details. The goal is to help a researcher quickly decide what to read today, why it matters, what can be skipped, and how each paper fits into the broader research landscape.

This repository version is designed for other users to install and customize. It avoids hardcoded private tokens and keeps all user-specific values in `config.yaml` or environment variables.

## When to Use

Use this skill when you want to:

- Build a daily paper recommendation assistant.
- Customize research keywords, blacklists, scoring weights, or daily top-k.
- Generate readable full-paper deep reads instead of abstract-only summaries.
- Produce a daily overview comparing all selected papers.
- Archive paper recommendations to Feishu/Lark docs.
- Run the workflow from Hermes cron.
- Debug or maintain an existing daily-paper pipeline.

Do not use it for:

- One-off single-paper Q&A.
- Non-paper blog/news digests.
- Tasks that do not need PDF reading.

## Expected Project Layout

Recommended installation layout:

```text
~/scripts/paper-daily/
├── config.yaml
├── fetch_papers.py
├── score_papers.py
├── quality_check.py
├── build_overview_input.py
├── paddleocr_vl.py              # optional, requires PaddleOCR token
├── mineru.py                    # optional fallback, requires MinerU token
└── prompts/
    ├── deep_read_readable_v1.md
    ├── daily_overview_v1.md
    └── paper_ranking_v1.md

~/docs/paper-daily/
├── raw_YYYY-MM-DD.json
├── fetch_report_YYYY-MM-DD.json
├── scored_YYYY-MM-DD.json
├── shortlist_YYYY-MM-DD.json
├── ranked_YYYY-MM-DD.json
├── memory.json
├── pdfs/<arxiv_id>.pdf
├── readable_<arxiv_id>.md
├── overview_YYYY-MM-DD.md
└── feishu_links_YYYY-MM-DD.json
```

Completion criterion: scripts live under a scripts directory, generated documents under a docs directory, and secrets never appear in repo files.

## Configuration

Copy `examples/config.example.yaml` to `~/scripts/paper-daily/config.yaml` and edit it.

Important knobs:

- `whitelist`: research terms that should be considered.
- `blacklist`: terms to exclude.
- `push.daily_target`: number of papers to recommend each day (final count after LLM re-ranking).
- `push.shortlist_size`: number of candidates `score_papers.py` hands to the LLM re-ranking step.
- `llm_ranking.enabled` and `llm_ranking.interest_description`: control the LLM batch re-ranking step (see "LLM Batch Re-ranking" below).
- `fetch.arxiv_categories`: arXiv categories to scan.
- `fetch.days_back`: how far back to search.
- `scoring_v2`: multi-dimensional scoring weights.
- `paths.output_dir`: where generated files are written.
- `feishu.enabled` and `feishu.folder_token`: optional Feishu/Lark delivery.
- `llm.reader_model`: the stronger model used for deep reads.

## Scoring System

Use `scripts/score_papers.py`. It avoids simple keyword-count ranking and scores each paper across these dimensions:

```python
scores = {
    "interest_fit":      # fit to user interests / configured domains
    "method_novelty":    # mechanism or paradigm novelty
    "evidence_strength": # real-world/sim/benchmark/code/scale evidence
    "reusability":       # whether the idea is reusable beyond one narrow case
    "keyword_coverage":  # low-weight whitelist coverage
    "penalty":           # vertical app, pure benchmark, weak fit, survey, etc.
}
```

Default weighted sum:

```python
total = (
  interest_fit      * 0.34 +
  method_novelty    * 0.22 +
  evidence_strength * 0.18 +
  reusability       * 0.18 +
  keyword_coverage  * 0.08 -
  penalty           * 1.0
)
```

Every scored paper should include `score_reasons` so rankings can be audited.

All domain labels, novelty/evidence/reusability keyword lists, and penalty
rules used above live under `scoring_rules` in `config.yaml` (see
`examples/config.example.yaml` for the fully commented default). Editing
`config.yaml` is enough to retarget this skill at a different research
area — no changes to `score_papers.py` are needed. Missing fields fall back
to the script's built-in defaults, so existing `config.yaml` files keep
working unchanged after upgrading.

Replay without overwriting official outputs:

```bash
python scripts/score_papers.py --date 2026-07-03 --ignore-memory --dry-run --top-k 8
python scripts/score_papers.py --date 2026-07-03 --ignore-memory --output-suffix _test --top-k 8
```

Completion criterion: `shortlist_YYYY-MM-DD.json` contains a wider deduplicated candidate list (`push.shortlist_size` papers), and `scored_YYYY-MM-DD.json` contains all scored candidates plus reasons. `shortlist_YYYY-MM-DD.json` is not the final recommendation — see "LLM Batch Re-ranking" below.

## LLM Batch Re-ranking

`score_papers.py`'s heuristic scorer is a keyword-level pre-filter, not a semantic judge. After it produces `shortlist_YYYY-MM-DD.json`, Hermes performs one batch LLM call (not one call per paper) to re-rank the shortlist semantically:

1. Read `shortlist_YYYY-MM-DD.json`, `prompts/paper_ranking_v1.md`, and `config.yaml`'s `llm_ranking.interest_description`.
2. Substitute `{{interest_description}}` and `{{shortlist_json}}` into the prompt template.
3. Send one LLM call with the filled-in prompt.
4. Parse the model's JSON array response (each item is a shortlist paper plus an `llm_reason` field) and write it to `ranked_YYYY-MM-DD.json`. The array may have fewer than `push.daily_target` items if the model judges fewer papers are worth recommending.

If `llm_ranking.enabled` is `false`, skip this step: copy the first `push.daily_target` papers from `shortlist_YYYY-MM-DD.json` into `ranked_YYYY-MM-DD.json` unchanged (no `llm_reason` field).

Completion criterion: `ranked_YYYY-MM-DD.json` exists, contains at most `push.daily_target` papers, and every paper in it has an `llm_reason` field unless `llm_ranking.enabled` is `false`.

## PDF and OCR

Preferred extraction hierarchy:

1. PaddleOCR VL, if configured.
2. MinerU, if configured.
3. PyMuPDF or another local fallback.

For PaddleOCR, use form-data file upload and verify that `full_markdown.md` exists after extraction.

Completion criterion for each selected paper:

```text
/tmp/paddle_ocr/<arxiv_id>/full_markdown.md
```

If no OCR provider is configured, you can still run fetch/score and ask the user to install an OCR backend before deep reading.

## Readable Deep Read

Single-paper notes must be reader-first, not paper-section dumps. Use `prompts/deep_read_readable_v1.md`.

Required sections:

```markdown
# Paper Title

## 30 秒读懂
...

## 如果你只看一段
...

## 阅读建议
- 结论：必读 / 可读 / 跳读 / 暂不推荐

## 这篇论文在研究版图里的位置
...

## 论文故事线
...

## 核心方法：机制解释
...

## 实验到底证明了什么
...

## 可信度与局限
...

## 对你的价值
...

## 最值得记住的一句话
...
```

Quality rules:

- Start with conclusions, not metadata.
- Keep at most 3 displayed formulas.
- Explain every kept formula in plain language.
- Include a reading judgement.
- Include credibility and limitations.
- Connect the paper to the configured user interests.

Run the quality gate:

```bash
python scripts/quality_check.py ~/docs/paper-daily/readable_<arxiv_id>.md --soft
```

Completion criterion: every selected paper passes `quality_check.py` or is revised once.

## Daily Overview

After all selected papers have readable deep reads, generate a daily overview using `prompts/daily_overview_v1.md`.

Build overview input:

```bash
python scripts/build_overview_input.py --date YYYY-MM-DD
```

The final overview should be written to:

```text
~/docs/paper-daily/overview_YYYY-MM-DD.md
```

Required overview sections:

- 今日一句话总览
- 今天先读哪篇
- 每篇 30 秒卡片
- 横向对比
- 今日趋势与判断
- 最短阅读路线

Completion criterion: the overview helps the user choose reading order and skip low-value papers; it must not merely concatenate per-paper summaries.

## Optional Feishu/Lark Delivery

If `lark-cli` is configured, create native docs rather than sending long chat Markdown.

Daily folder structure:

```text
YYYY-MM-DD/
├── 00 今日论文速览
├── 01 <paper short title>
├── 02 <paper short title>
└── ...
```

Commands:

```bash
lark-cli drive +create-folder --name "YYYY-MM-DD" --folder-token "$FEISHU_PARENT_FOLDER_TOKEN"

cd ~/docs/paper-daily
lark-cli docs +create --title "00 今日论文速览 YYYY-MM-DD" \
  --doc-format markdown \
  --content @overview_YYYY-MM-DD.md \
  --parent-token "$DAY_FOLDER_TOKEN"

lark-cli docs +create --title "01 <paper short title>" \
  --doc-format markdown \
  --content @readable_<arxiv_id>.md \
  --parent-token "$DAY_FOLDER_TOKEN"
```

Important: `@file` paths must be relative to the current working directory.

Completion criterion: generated links are saved to `feishu_links_YYYY-MM-DD.json` and the final user message contains only concise links.

## Hermes Cron

Recommended split:

- Cheap orchestrator model for scripts/file operations.
- Strong reader model for full-paper deep reads and overview writing.

Cron prompt must be self-contained. It should include:

1. Fetch papers.
2. Score papers (produces `shortlist_YYYY-MM-DD.json`).
3. LLM batch re-rank the shortlist using `prompts/paper_ranking_v1.md` (produces `ranked_YYYY-MM-DD.json`).
4. Download PDFs for papers in `ranked_YYYY-MM-DD.json`.
5. OCR PDFs.
6. Generate readable per-paper deep reads.
7. Run quality checks.
8. Generate daily overview (reads `ranked_YYYY-MM-DD.json` via `build_overview_input.py`).
9. Optionally publish to Feishu/Lark.
10. Update memory only after successful delivery.
11. Reply with a short summary and links.

Completion criterion: `hermes cron list` shows the job active, last run OK, model/provider pinned, and delivery target configured.

## Memory

Use `memory.json` to avoid rereading papers:

```json
{
  "read_papers": ["2607.01067v1"],
  "last_updated": "2026-07-03"
}
```

Only append IDs for papers that were successfully deep-read and delivered. Do not mark a paper as read after score/OCR only.

## Customization Recipes

### Focus on a new research area

Edit `whitelist`, `blacklist`, and optionally `fetch.arxiv_categories`.

### Change daily paper count

```yaml
push:
  daily_target: 3
```

### Prefer novelty over relevance

Increase `scoring_v2.method_novelty` and `scoring_v2.reusability`; decrease `interest_fit` slightly.

### Prefer experimentally solid work

Increase `scoring_v2.evidence_strength`.

### Run a one-off topic day

Do not permanently change config. Use a temporary config or targeted arXiv search, then reuse the same OCR/deep-read/overview pipeline.

## Verification Checklist

- [ ] `config.yaml` exists and contains no secrets.
- [ ] `fetch_papers.py` generates `raw_YYYY-MM-DD.json` and `fetch_report_YYYY-MM-DD.json`.
- [ ] If `fetch_report_YYYY-MM-DD.json` shows any source with `status: "failed"`, the final reply to the user mentions the degradation (e.g. "HuggingFace source failed today, recommendations are arXiv-only").
- [ ] `score_papers.py` generates `scored_YYYY-MM-DD.json` and `shortlist_YYYY-MM-DD.json`.
- [ ] Shortlist papers have no duplicate title or arXiv ID.
- [ ] `ranked_YYYY-MM-DD.json` exists and has at most `push.daily_target` papers.
- [ ] Each PDF exists under `pdfs/`.
- [ ] Each OCR output has `full_markdown.md`.
- [ ] Each readable deep-read passes `quality_check.py`.
- [ ] `overview_YYYY-MM-DD.md` exists.
- [ ] Optional Feishu/Lark docs are created and links saved.
- [ ] `memory.json` is updated only after successful delivery.
- [ ] Cron job is active and pinned to stable model/provider.

## Common Pitfalls

1. **Ranking by keyword count.** Use scoring v2 and inspect `score_reasons`.
2. **No daily overview.** Users need a reading map before opening per-paper notes.
3. **Information-dump deep reads.** If notes begin with “basic info / motivation / method / experiments,” revise them.
4. **Too many formulas.** Keep at most 3 and explain them.
5. **Updating memory too early.** Only mark delivered papers as read.
6. **Uploading Markdown files instead of native docs.** Use `lark-cli docs +create --doc-format markdown` for Feishu/Lark.
7. **Using absolute `@file` paths with lark-cli.** `@file` must be relative to cwd.
8. **Cron prompt depends on current chat.** Cron sessions are fresh; the prompt must include paths and all steps.
9. **Hardcoding secrets.** Use environment variables, never commit API keys or tokens.
