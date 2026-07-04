# 改动总结：daily-paper-recommendation-skill 四阶段改进

本文档总结了对这个 Hermes 论文推荐 skill 所做的全部改动，以及这些改动如何影响你的日常使用方式。改动分四个阶段完成，每个阶段都有对应的设计文档（`docs/superpowers/specs/`）和实现计划（`docs/superpowers/plans/`）可以回溯细节。

## 一句话总览

原来的版本是一个纯关键词打分脚本，词表硬编码在 Python 里、有几个重复计分和抓取健壮性上的隐藏问题、也没有测试。现在它变成了：**词表可在 `config.yaml` 里自由配置 → 打分逻辑经过修正、不再重复计分 → 启发式打分只做粗筛，真正的排序判断交给大模型一次性批量完成 → 抓取更健壮、失败会被看见 → 关键逻辑有 30 个 pytest 测试兜底**。

---

## 阶段一：打分逻辑配置化

**问题**：`scripts/score_papers.py` 打分用到的全部词表（研究方向、新颖性信号词、证据信号规则、可复用性信号词、扣分规则）都硬编码在 Python 代码里。想换研究方向必须改代码，不符合"这个仓库是给别人下载定制用的"这个定位。

**改动**：
- 新增 `config.yaml` 顶层字段 `scoring_rules`，包含 `domains`/`novelty`/`evidence`/`reusability`/`penalty` 五个子字段，一一对应原来硬编码的五个打分维度。
- `scripts/score_papers.py` 新增 `get_scoring_rules(config)` 做**字段级合并**：`scoring_rules` 下的五个键各自独立回退到代码内置默认值，缺哪个就用哪个的默认值，不需要用户填全。
- `examples/config.example.yaml` 给出完整的、带中文注释的默认配置，可以直接复制过去改。

**对使用方式的影响**：
- **不改配置也能照常运行**——所有默认值和之前硬编码的完全一致。
- 想换研究方向：编辑 `~/scripts/paper-daily/config.yaml` 里的 `scoring_rules`，不用碰任何 `.py` 文件。

---

## 阶段二：消除重复计分 + 启发式预筛/大模型精排两级架构

### Part A：消除跨维度重复计分

**问题**：12 个关键词（`benchmark`/`dataset`/`unified`/`framework`/`generalization`/`transfer`/`pre-training`/`pretraining`/`subspace`/`mask`/`tokenizer`/`large-scale`）同时出现在 2-3 个打分维度里，同一个信号被重复加分，和"不再只看关键词数量"的设计初衷相矛盾。

**改动**：每个词被重新分配到唯一归属维度（比如 `benchmark`/`dataset` 归 evidence，`unified`/`framework` 归 reusability，`pre-training`/`tokenizer` 归 novelty），并加了一个回归测试，断言三个维度的正向词表之间没有交集，防止以后又不小心引入重复。

### Part B：两级筛选架构

**问题**：纯关键词打分本质上理解不了论文语义。想让大模型判断，但如果每篇抓取到的论文都调一次大模型，成本和延迟都太高（可能几十到几百次/天），而且会让脚本自带的 `--dry-run` 复盘功能失去确定性。

**改动**：
```
fetch_papers.py → score_papers.py（启发式打分，Part A 修正后）
                     ↓ 输出 shortlist_YYYY-MM-DD.json（约 20-30 篇候选，push.shortlist_size 控制）
                  【Hermes 一次性批量调用大模型】用 prompts/paper_ranking_v1.md 排序
                     ↓ 输出 ranked_YYYY-MM-DD.json（最终 Top-daily_target 篇，带 llm_reason）
                  下载 PDF / OCR / 深度解读 / 总览（改为读取 ranked_*.json）
```

- `score_papers.py` 的输出文件从 `top_YYYY-MM-DD.json` 改名为 `shortlist_YYYY-MM-DD.json`，截断数量从 `push.daily_target` 改用新增的 `push.shortlist_size`（默认 25）。
- 新增 `prompts/paper_ranking_v1.md`：给大模型的排序 prompt 模板，含打分规则的自然语言描述 + 一个完整示例，用 `{{interest_description}}` 和 `{{shortlist_json}}` 两个占位符。
- 新增 `config.yaml` 字段 `llm_ranking.enabled`（是否启用批量精排）和 `llm_ranking.interest_description`（自由文本描述研究兴趣，供大模型理解语境，比关键词列表更有表达力）。
- `scripts/build_overview_input.py` 默认读取的文件从 `top_{date}.json` 改为 `ranked_{date}.json`（CLI 参数 `--top-json` 改名为 `--ranked-json`）。

**对使用方式的影响**：
- **Hermes cron 流程多了一步**：抓取 → 打分（产出 shortlist）→ **新增：大模型批量精排（产出 ranked）** → 下载 PDF → OCR → 深度解读 → 总览。SKILL.md 的"LLM Batch Re-ranking"一节详细描述了这一步该怎么做。
- 需要在 `config.yaml` 里补充 `llm_ranking.interest_description`，用自然语言写清楚你的研究兴趣（不是关键词列表）。
- 如果不想用大模型精排，把 `llm_ranking.enabled` 设为 `false`，Hermes 会直接把 shortlist 前 `daily_target` 篇原样写成 `ranked_*.json`，等价于阶段一的行为。
- 下载 PDF 等下游步骤现在读的是 `ranked_*.json` 而不是 `shortlist_*.json`——如果你有自定义脚本依赖旧的 `top_*.json` 文件名，需要同步改。

---

## 阶段三：抓取健壮性

**问题**：
1. Papers with Code 源已经失效——实测确认 `paperswithcode.com` 的 API 现在直接 302 重定向到 `huggingface.co/papers/trending`，返回 HTML 不是 JSON，之前一直在悄悄返回空列表。
2. HuggingFace 抓取硬编码只取接口返回的前 30 条，不看发布日期，可能漏掉当天论文或混入过期论文。
3. 没有重试机制，单次网络抖动就会让某个源整体失败，且失败情况在 cron 跑完后完全看不到。

**改动**：
- **删除了 Papers with Code 源**：`fetch_papers_with_code()` 函数、`main()` 里的调用、`config.yaml` 的 `fetch.include_papers_with_code` 字段全部删除。不新增替代源（HuggingFace Daily Papers 已经覆盖类似定位）。
- **HuggingFace 抓取改为按日期过滤**：新增 `days_back` 参数，语义和 arXiv 抓取一致，不再有无关的数量截断。
- **加了重试**：新增 `fetch_url_with_retry()`，失败自动重试 2 次、指数退避（1s/2s），arXiv 和 HuggingFace 抓取都用上了。
- **失败可见**：`fetch_papers.py` 现在额外写出 `fetch_report_YYYY-MM-DD.json`，记录每个源的状态（成功/失败、拿到几篇、失败原因）。

**对使用方式的影响**：
- **`config.yaml` 里不用再写 `include_papers_with_code`**（删了会报错的话说明你的旧配置需要去掉这个字段——不过因为脚本读取用 `.get()` 带默认值，多余字段不会报错，删不删都行）。
- Hermes cron 流程里，"回复简短总结"这一步现在应该读一下 `fetch_report_YYYY-MM-DD.json`，如果某个源状态是 `"failed"`，要在给用户的最终回复里提一句（比如"HF 源今天失败了，推荐只覆盖了 arXiv"），而不是像以前那样完全不告知降级情况。

---

## 阶段四：测试与可维护性

**问题**：`scripts/quality_check.py`（论文深度解读报告的质量门禁，SKILL.md 明确要求每篇精选论文必须通过它）一直是零测试覆盖，尽管它是纯逻辑代码。

**改动**：新增 `tests/test_quality_check.py`，覆盖 `check_file()` 的全部检查分支（缺必需标题、命中旧版 dump 式标题、公式数超限、缺阅读判断词、缺可信度/局限判断词、报告太短）和一条全部满足条件的"黄金路径"，外加 `main()` 的 CLI 退出码/`--soft` 标志行为。

**对使用方式的影响**：无——这一阶段只加测试，不改任何脚本的运行时行为。

---

## 全部改动后的文件清单

```text
~/scripts/paper-daily/
├── config.yaml                    # 新增 scoring_rules / push.shortlist_size / llm_ranking 字段，
│                                  # 删除 fetch.include_papers_with_code
├── fetch_papers.py                # 重试 + HF 日期过滤 + 删除 PwC 源 + fetch_report 输出
├── score_papers.py                # 打分词表可配置 + 消除重复计分 + 输出改名 shortlist_*
├── build_overview_input.py        # 默认读取 ranked_*.json（原 top_*.json）
├── quality_check.py               # 未改逻辑，新增测试
└── prompts/
    ├── deep_read_readable_v1.md
    ├── daily_overview_v1.md
    └── paper_ranking_v1.md        # 新增：大模型批量精排 prompt

~/docs/paper-daily/
├── raw_YYYY-MM-DD.json
├── fetch_report_YYYY-MM-DD.json   # 新增：每个抓取源的状态报告
├── scored_YYYY-MM-DD.json
├── shortlist_YYYY-MM-DD.json      # 原 top_YYYY-MM-DD.json，现在是预筛候选而非最终结果
├── ranked_YYYY-MM-DD.json         # 新增：大模型精排后的最终推荐结果
├── memory.json
├── pdfs/<arxiv_id>.pdf
├── readable_<arxiv_id>.md
├── overview_YYYY-MM-DD.md
└── feishu_links_YYYY-MM-DD.json
```

## 新增/变化的 `config.yaml` 字段速查

| 字段 | 变化 | 说明 |
|---|---|---|
| `scoring_rules` | 新增 | 五维度打分词表，替代硬编码 |
| `push.shortlist_size` | 新增 | 启发式预筛候选数量（默认 25） |
| `push.daily_target` | 含义变化 | 现在是大模型精排后的**最终**推荐数量，不再是启发式截断数量 |
| `llm_ranking.enabled` | 新增 | 是否启用大模型批量精排 |
| `llm_ranking.interest_description` | 新增 | 自由文本研究兴趣描述，供大模型理解语境 |
| `fetch.include_papers_with_code` | 删除 | 源已失效并移除 |

## 如果你从旧版本升级

1. 旧的 `config.yaml` 不改也能继续运行（所有新字段都有默认值），但拿不到大模型精排、抓取健壮性这些新能力。
2. 建议对照 `examples/config.example.yaml` 补上 `push.shortlist_size` 和 `llm_ranking` 两块。
3. 如果你有自定义脚本或 cron 逻辑依赖 `top_YYYY-MM-DD.json` 这个文件名，需要改成读 `ranked_YYYY-MM-DD.json`（这是最终结果）或 `shortlist_YYYY-MM-DD.json`（这是预筛候选，取决于你原来用它做什么）。
4. 跑一下 `python -m pytest tests/ -v` 确认环境正常（30 个测试应该全部通过）。
