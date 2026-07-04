# 每日论文推荐 Skill

[English](README.md) | [简体中文](README.zh-CN.md)

一个可复用的 Hermes skill 和脚本合集，用于每日科研论文推荐。

它可以：

- 从 arXiv 和 Hugging Face Daily Papers 抓取近期论文；
- 用可配置的研究兴趣给论文打分；
- 对 arXiv/HF 抓取结果去重；
- 用 PaddleOCR VL / MinerU / 本地兜底方案对精选 PDF 做 OCR；
- 为每篇论文生成可读的中文深度解读笔记；
- 生成带阅读优先级和横向对比的每日总览；
- 可选地把全部内容发布到飞书/Lark 原生文档；
- 配合 Hermes cron 自动运行。

本仓库设计为可下载并自行定制。不提交任何私有 token 或用户专属路径。

## 安装

克隆仓库：

```bash
git clone https://github.com/<your-user>/daily-paper-recommendation-skill.git
cd daily-paper-recommendation-skill
```

把 skill 安装进 Hermes：

```bash
mkdir -p ~/.hermes/skills/research/daily-paper-recommendation
cp SKILL.md ~/.hermes/skills/research/daily-paper-recommendation/SKILL.md
```

安装脚本：

```bash
mkdir -p ~/scripts/paper-daily ~/docs/paper-daily ~/docs/paper-daily/pdfs
cp scripts/*.py ~/scripts/paper-daily/
mkdir -p ~/scripts/paper-daily/prompts
cp prompts/*.md ~/scripts/paper-daily/prompts/
cp examples/config.example.yaml ~/scripts/paper-daily/config.yaml
```

创建 Python 环境：

```bash
python3 -m venv ~/venvs/paper-daily
~/venvs/paper-daily/bin/pip install -U pip pyyaml requests pymupdf
```

可选的 OCR/API 环境变量：

```bash
# PaddleOCR VL
export PADDLEOCR_TOKEN="..."
# 或者
export PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN="..."

# MinerU 兜底方案
export MINERU_TOKEN="..."
```

如果想用飞书/Lark 发布，需要单独安装并配置 `lark-cli`，然后在 `config.yaml` 里填上你的父文件夹 token。

## 配置

编辑：

```bash
nano ~/scripts/paper-daily/config.yaml
```

重要字段：

- `whitelist`：你关心的主题。
- `blacklist`：你不想看到的主题。
- `push.daily_target`：每天推荐几篇（大模型精排之后的最终数量）。
- `push.shortlist_size`：交给大模型精排步骤的启发式候选数量。
- `llm_ranking.interest_description`：自由文本描述你的研究兴趣，供大模型批量精排步骤使用（见 `SKILL.md` 的 "LLM Batch Re-ranking" 一节）。
- `fetch.days_back`：搜索的时间窗口。
- `scoring_v2`：打分权重。
- `scoring_rules`：用于计算这些权重的领域标签，以及 novelty/evidence/reusability/penalty
  关键词列表——编辑这里就能把 skill 重新定位到别的研究方向，不用碰 Python 代码。
  完整带注释的默认配置见 `examples/config.example.yaml`。
- `feishu.enabled`：是否发布到飞书/Lark 文档。

## 基本运行

抓取：

```bash
cd ~/scripts/paper-daily
~/venvs/paper-daily/bin/python fetch_papers.py
```

打分：

```bash
~/venvs/paper-daily/bin/python score_papers.py
```

在不覆盖正式输出的情况下复盘某一天：

```bash
~/venvs/paper-daily/bin/python score_papers.py \
  --date 2026-07-03 \
  --ignore-memory \
  --dry-run \
  --top-k 8
```

## 配合 Hermes 使用

在 Hermes 会话里加载这个 skill：

```text
/skill daily-paper-recommendation
```

然后让 Hermes 执行当天的工作流。如果要配置 cron，需要写一个自包含的任务 prompt，按 `SKILL.md` 里的步骤来。

## 建议的 Cron 结构

脚本类操作用便宜的编排模型，深度解读用更强的阅读模型。

示例意图：

```text
每天 08:00：
1. cd ~/scripts/paper-daily
2. 运行 fetch_papers.py 和 score_papers.py（产出 shortlist_YYYY-MM-DD.json）
3. 用 prompts/paper_ranking_v1.md 让大模型批量精排 shortlist（产出 ranked_YYYY-MM-DD.json）
4. 下载 ranked_YYYY-MM-DD.json 里论文的 PDF
5. 对每个 PDF 做 OCR
6. 用更强的阅读模型，参照 prompts/deep_read_readable_v1.md 写 readable_<id>.md
7. 运行 quality_check.py
8. 构建总览输入并写出 overview_YYYY-MM-DD.md
9. 可选地创建飞书/Lark 文档
10. 只有推送成功后才更新 memory.json
11. 回复简洁的链接
```

## 输出风格

单篇论文报告必须是可读的、有判断力的，而不是信息堆砌：

- 30 秒读懂
- 如果你只看一段
- 阅读建议
- 论文故事线
- 核心方法：机制解释
- 实验到底证明了什么
- 可信度与局限
- 对你的价值
- 最值得记住的一句话

每日总览必须包含：

- 今日一句话总览
- 今天先读哪篇
- 每篇 30 秒卡片
- 横向对比
- 今日趋势与判断
- 最短阅读路线

## 文件

```text
SKILL.md                         # Hermes skill
README.md                        # 英文说明（默认）
README.zh-CN.md                  # 本文件，中文说明
examples/config.example.yaml     # 可编辑的配置模板
scripts/fetch_papers.py          # 抓取近期论文
scripts/score_papers.py          # 打分 + 去重 + memory 排除
scripts/quality_check.py         # 可读报告的质量门禁
scripts/build_overview_input.py  # 汇总每日总览所需输入
scripts/paddleocr_vl.py          # 可选的 PaddleOCR VL 客户端
scripts/mineru.py                # 可选的 MinerU 兜底方案
prompts/deep_read_readable_v1.md # 单篇论文写作 prompt
prompts/daily_overview_v1.md     # 每日总览 prompt
prompts/paper_ranking_v1.md      # 大模型批量精排 prompt
```

## 安全

不要提交：

- API key
- 飞书/Lark 应用密钥
- OCR token
- 生成的 PDF
- 生成的论文报告
- 如果 `memory.json` 包含私密的阅读历史，也不要提交

请用环境变量和本地 `config.yaml` 来管理用户专属配置。

## 许可证

MIT
