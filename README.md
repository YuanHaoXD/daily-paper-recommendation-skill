# Daily Paper Recommendation Skill

[English](README.md) | [简体中文](README.zh-CN.md)

A reusable Hermes skill and script bundle for daily research-paper recommendations.

It can:

- fetch recent papers from arXiv and Hugging Face Daily Papers;
- score papers using configurable research interests;
- deduplicate arXiv/HF duplicates;
- OCR selected PDFs with PaddleOCR VL / MinerU / local fallback;
- generate readable Chinese deep-read notes for each paper;
- generate a daily overview with reading priority and cross-paper comparison;
- optionally publish everything to Feishu/Lark native docs;
- run automatically with Hermes cron.

This repo is meant to be downloaded and customized. No private token or user-specific path is committed.

## Install

Clone the repo:

```bash
git clone https://github.com/<your-user>/daily-paper-recommendation-skill.git
cd daily-paper-recommendation-skill
```

Install the skill into Hermes:

```bash
mkdir -p ~/.hermes/skills/research/daily-paper-recommendation
cp SKILL.md ~/.hermes/skills/research/daily-paper-recommendation/SKILL.md
```

Install scripts:

```bash
mkdir -p ~/scripts/paper-daily ~/docs/paper-daily ~/docs/paper-daily/pdfs
cp scripts/*.py ~/scripts/paper-daily/
mkdir -p ~/scripts/paper-daily/prompts
cp prompts/*.md ~/scripts/paper-daily/prompts/
cp examples/config.example.yaml ~/scripts/paper-daily/config.yaml
```

Create Python environment:

```bash
python3 -m venv ~/venvs/paper-daily
~/venvs/paper-daily/bin/pip install -U pip pyyaml requests pymupdf
```

Optional OCR/API environment variables:

```bash
# PaddleOCR VL
export PADDLEOCR_TOKEN="..."
# or
export PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN="..."

# MinerU fallback
export MINERU_TOKEN="..."
```

If you want Feishu/Lark delivery, install and configure `lark-cli` separately, then set your parent folder token in `config.yaml`.

## Configure

Edit:

```bash
nano ~/scripts/paper-daily/config.yaml
```

Important fields:

- `whitelist`: topics you care about.
- `blacklist`: topics you do not want.
- `push.daily_target`: how many papers per day (final count after LLM re-ranking).
- `push.shortlist_size`: how many heuristic candidates get handed to the LLM re-ranking step.
- `llm_ranking.interest_description`: free-text description of your research interests, used by the LLM batch re-ranking step (see `SKILL.md`'s "LLM Batch Re-ranking" section).
- `fetch.days_back`: search window.
- `scoring_v2`: ranking weights.
- `scoring_rules`: the domain labels and novelty/evidence/reusability/penalty
  keyword lists used to compute those weights — edit this to retarget the
  skill at a different research area without touching Python code. See
  `examples/config.example.yaml` for the fully commented default.
- `feishu.enabled`: whether to publish to Feishu/Lark docs.

## Basic Run

Fetch:

```bash
cd ~/scripts/paper-daily
~/venvs/paper-daily/bin/python fetch_papers.py
```

Score:

```bash
~/venvs/paper-daily/bin/python score_papers.py
```

Replay a previous day without overwriting official outputs:

```bash
~/venvs/paper-daily/bin/python score_papers.py \
  --date 2026-07-03 \
  --ignore-memory \
  --dry-run \
  --top-k 8
```

## Use with Hermes

Load the skill in a Hermes session:

```text
/skill daily-paper-recommendation
```

Then ask Hermes to run the workflow for today. For cron, create a self-contained job prompt that follows the steps in `SKILL.md`.

## Suggested Cron Shape

Use a cheap orchestrator model for scripts and a stronger reader model for deep reads.

Example intent:

```text
Every day at 08:00:
1. cd ~/scripts/paper-daily
2. run fetch_papers.py and score_papers.py (produces shortlist_YYYY-MM-DD.json)
3. LLM batch re-rank the shortlist using prompts/paper_ranking_v1.md (produces ranked_YYYY-MM-DD.json)
4. download PDFs for papers in ranked_YYYY-MM-DD.json
5. OCR each PDF
6. use a strong reader model to write readable_<id>.md using prompts/deep_read_readable_v1.md
7. run quality_check.py
8. build overview input and write overview_YYYY-MM-DD.md
9. optionally create Feishu/Lark docs
10. update memory.json only after successful delivery
11. reply with concise links
```

## Output Style

Single-paper reports must be readable and judgement-driven:

- 30 秒读懂
- 如果你只看一段
- 阅读建议
- 论文故事线
- 核心方法：机制解释
- 实验到底证明了什么
- 可信度与局限
- 对你的价值
- 最值得记住的一句话

Daily overview must include:

- 今日一句话总览
- 今天先读哪篇
- 每篇 30 秒卡片
- 横向对比
- 今日趋势与判断
- 最短阅读路线

## Files

```text
SKILL.md                         # Hermes skill
README.md                        # this file
examples/config.example.yaml     # editable config template
scripts/fetch_papers.py          # fetch recent papers
scripts/score_papers.py          # score + dedupe + memory exclusion
scripts/quality_check.py         # readable-report quality gate
scripts/build_overview_input.py  # aggregate input for daily overview
scripts/paddleocr_vl.py          # optional PaddleOCR VL client
scripts/mineru.py                # optional MinerU fallback
prompts/deep_read_readable_v1.md # single-paper writer prompt
prompts/daily_overview_v1.md     # daily overview prompt
prompts/paper_ranking_v1.md      # LLM batch re-ranking prompt
```

## Security

Do not commit:

- API keys
- Feishu/Lark app secrets
- OCR tokens
- generated PDFs
- generated paper reports
- `memory.json` if it contains private reading history

Use environment variables and local `config.yaml` for user-specific settings.

## License

MIT
