# 消除重复计分 + 启发式预筛/大模型精排两级架构 设计（第二阶段）

## 背景

第一阶段（打分配置化）完成后，暴露出两个问题：

1. `score_papers.py` 的五维度打分器里，有 12 个关键词同时出现在 2-3 个维度的正向词表中（`benchmark`/`dataset`/`unified`/`framework`/`generalization`/`transfer`/`pre-training`/`pretraining`/`subspace`/`mask`/`tokenizer`/`large-scale`），导致同一个信号被重复加分，和 README/SKILL.md 宣称的"不再只看关键词数量"的定位相矛盾。
2. 纯启发式打分本质上是关键词计数的变体，无法真正理解论文的语义匹配度。用户希望引入大模型做语义级别的判断，但纯粹逐篇调用大模型成本和延迟都太高（每天抓取的候选论文可能有几十到几百篇），且会让 `--dry-run` 复盘功能失去确定性。

## 目标

**Part A：消除跨维度重复计分**
- 把 12 个重叠关键词各自分配到唯一的"归属维度"，从其他维度删除。
- 不改变任何打分公式/权重结构，纯粹是词表内容调整。
- 加一个回归测试，检查 `DEFAULT_NOVELTY`/`DEFAULT_REUSABILITY`/`DEFAULT_EVIDENCE` 三个维度的正向词表之间没有交集，防止未来再次引入重复。

**Part B：两级筛选架构（启发式预筛 + 大模型批量精排）**
- 启发式打分器（Part A 修复后）不再直接产出最终推荐列表，而是产出一个更宽的候选 shortlist（20-30 篇）。
- 新增一步：Hermes 在 cron 流程里，用一次性打包的大模型调用，对这个 shortlist 做语义级别的排序，选出最终 `push.daily_target`（默认 5）篇推荐，允许少于该数量（如果候选里没有足够多值得读的）。
- 大模型调用次数从"每篇一次"降为"每天一次"（一次 prompt 里打包整个 shortlist），控制成本和延迟。

## 非目标

- 不改变 OCR / 深度解读 / 每日总览 / Feishu 发布等下游流程的内部逻辑，只改变它们读取的输入文件从 `top_*.json` 变为 `ranked_*.json`。
- 不在 `score_papers.py` 里集成任何 LLM API 调用——大模型精排完全由 Hermes 在 cron 流程里用 prompt 完成，Python 脚本只做机械的抓取/打分/去重，保持"脚本干机械活，大模型干判断活"的现有分工。
- 不给大模型精排引入 schema 校验或重试逻辑——这是 Hermes agent 的推理步骤，不是可独立测试的确定性代码单元。

---

## Part A：跨维度重复计分归属分配表

| 词 | 原本重复出现在 | 归属到 | 理由 |
|---|---|---|---|
| `benchmark`, `dataset` | novelty.strong + reusability.reusable + evidence.rules | **evidence** | "有 benchmark/数据集"本质是实验证据信号 |
| `large-scale` | novelty.paradigm + evidence.rules | **evidence** | 描述实验规模，属于证据强度而非新颖性 |
| `unified`, `framework`, `generalization`, `transfer` | novelty.strong/paradigm + reusability.reusable | **reusability** | 统一框架/泛化/迁移能力本质是可复用性信号 |
| `pre-training`, `pretraining`, `subspace`, `mask`, `tokenizer` | novelty.strong + reusability.reusable | **novelty** | 训练范式/机制层面的信号 |

去重后各词表最终内容：

```python
DEFAULT_NOVELTY = {
    "strong": [
        "pre-training", "pretraining", "foundation", "transferable",
        "new modality", "modality expansion", "world model", "latent", "tokenizer",
        "flow matching", "diffusion policy", "mixture", "expert", "mask", "subspace",
        "arithmetic", "compositional", "alignment", "scaling",
    ],  # 移除 unified/dataset/benchmark，共19项
    "paradigm": ["first", "first systematic", "paradigm"],  # 移除 large-scale/framework/generalization/transfer，共3项
    "weak_marketing": [...],  # 不变
    "weights": {...},  # 不变
}

DEFAULT_REUSABILITY = {
    "reusable": [
        "unified", "framework", "one-shot", "zero-shot", "few-shot",
        "adaptation", "transfer", "generalization", "scalable", "offline",
        "data augmentation",
    ],  # 移除 pre-training/pretraining/dataset/benchmark/subspace/mask/tokenizer，共11项
    "narrow": [...],  # 不变
    "weights": {...},  # 不变
}

DEFAULT_EVIDENCE = {
    "rules": [...],  # 不变（已经拥有 benchmark/dataset/large-scale 的唯一归属权）
    "numeric_pattern": {...},
    "post_numeric_rules": [...],  # 第一阶段修复遗留的结构，不变
}
```

## Part A：验证方式

新增测试 `test_default_scoring_rules_have_no_cross_dimension_overlap`：取 `DEFAULT_NOVELTY["strong"] + DEFAULT_NOVELTY["paradigm"]`、`DEFAULT_REUSABILITY["reusable"]`、`evidence` 里所有 `rules`/`post_numeric_rules` 的 `match` 词表，两两求交集，断言均为空集。

同时需要更新受影响的现有测试期望值（`test_novelty_score_with_default_rules` 等）——具体数值由实现阶段实际运行代码验证后填入 plan，不在 spec 里硬编码猜测值。

---

## Part B：两级筛选架构

### 数据流

```
fetch_papers.py
  → raw_YYYY-MM-DD.json（不变）
  ↓
score_papers.py（Part A 修复后的五维度打分）
  → scored_YYYY-MM-DD.json（不变，全量打分+理由，供审计）
  → shortlist_YYYY-MM-DD.json（新名字，取代原 top_YYYY-MM-DD.json；数量由 push.shortlist_size 控制，默认 25）
  ↓
【新增步骤】Hermes 读取 shortlist_YYYY-MM-DD.json + prompts/paper_ranking_v1.md + config.yaml 的 llm_ranking.interest_description
  → 一次大模型调用，对 shortlist 里的论文做语义排序
  → 写出 ranked_YYYY-MM-DD.json（最终 Top-daily_target，每篇带 llm_reason 字段说明排序理由；允许少于 daily_target 篇）
  ↓
下载 PDF / OCR / 深度解读 / quality_check / 总览 / Feishu（全部读取 ranked_YYYY-MM-DD.json，其余逻辑不变）
```

### config.yaml 新增/调整字段

```yaml
push:
  daily_target: 5        # 不变：最终推荐数量上限（大模型精排允许返回更少）
  shortlist_size: 25      # 新增：score_papers.py 产出的候选数量，供大模型精排使用

llm_ranking:
  enabled: true           # 新增：是否启用大模型精排。false 时直接把 shortlist 前 daily_target 篇当作 ranked 结果（向后兼容/降级路径）
  interest_description: |
    # 新增：自由文本描述研究兴趣，供大模型理解语境（不是关键词匹配）
    我主要关注 VLA/机器人操作、多模态大模型/VLM、触觉感知、文档理解等方向...
```

`score_papers.py` 改动：
- `main()` 里原本用 `push.daily_target` 截断的地方，改用 `push.shortlist_size`（默认回退 25，向后兼容：如果用户 config 里没有这个字段）。
- 输出文件名从 `top_{today}{suffix}.json` 改为 `shortlist_{today}{suffix}.json`。
- `min_push_score` 阈值逻辑不变，只是应用在更宽的候选集上。

### prompts/paper_ranking_v1.md（新文件）

结构参照现有 `prompts/deep_read_readable_v1.md`/`daily_overview_v1.md` 的模式：

- 角色设定：你是论文推荐排序助手，任务是从候选列表里选出对用户最有价值的论文并排序。
- 打分规则的自然语言描述（呼应五维度的语义，但不要求大模型套用具体公式）：方法机制新颖性、实验证据是否扎实、是否可复用超出单一场景、和用户兴趣的语义匹配度，以及应该扣分的情况（纯 benchmark、纯垂直应用、综述等）。
- 一个完整的打分示例：一篇虚构论文的标题+摘要，附上示例排序理由。
- 输入占位说明：`{{interest_description}}`（来自 config）和 `{{shortlist_json}}`（shortlist 文件内容）。
- 输出格式要求：JSON 数组，每项包含原始论文字段 + `llm_reason`（一两句话说明为什么选中/排第几），最多 `daily_target` 项，允许更少。

### SKILL.md / README.md 改动

- "Scoring System" 一节后新增 "LLM Batch Re-ranking" 小节，描述上述数据流、`shortlist_size`/`llm_ranking` 配置项、`prompts/paper_ranking_v1.md` 的用途。
- "Expected Project Layout" 和 "Files" 列表里，`top_YYYY-MM-DD.json` 改为 `shortlist_YYYY-MM-DD.json`，新增 `ranked_YYYY-MM-DD.json`。
- "Hermes Cron" 步骤列表里，在"打分"和"下载 PDF"之间插入"大模型批量精排"步骤；"下载 PDF"步骤明确改为读取 `ranked_*.json`。
- "Verification Checklist" 里把"Top papers 无重复"相关检查项从 `top_*.json` 改为 `ranked_*.json`，并新增一条"`ranked_YYYY-MM-DD.json` 数量 ≤ `push.daily_target`"。

### 向后兼容 / 降级路径

`llm_ranking.enabled: false` 时，跳过大模型精排步骤，直接取 `shortlist_YYYY-MM-DD.json` 前 `push.daily_target` 篇写成 `ranked_YYYY-MM-DD.json`（等价于第一阶段的行为，只是文件名不同）。这个降级逻辑写在 SKILL.md 的流程说明里，由 Hermes 在执行 cron 步骤时判断，不需要额外 Python 代码（Hermes 本来就要读 config 决定要不要跑这一步）。

## 验证方式

**Part A**：见上文"验证方式"小节。

**Part B**（本阶段是流程/文档改动为主，`score_papers.py` 的改动可测试，Hermes 侧的 prompt 步骤无法用 pytest 验证）：
1. `score_papers.py` 改动后，用 `--dry-run` 跑一份历史 `raw_*.json`，确认输出文件名变为 `shortlist_*.json`，数量为 `push.shortlist_size`（而非 `daily_target`）。
2. 确认 `min_push_score` 阈值和排序逻辑不变（只是截断数量变了）。
3. `prompts/paper_ranking_v1.md` 的内容质量、SKILL.md/README.md 文档改动的准确性，由人工审阅（不可自动化测试）。

## 文件改动清单

- `scripts/score_papers.py`：Part A 词表调整；Part B 的 `main()` 截断逻辑改用 `shortlist_size`，输出文件改名。
- `tests/test_score_papers.py`：Part A 新增重叠检测回归测试 + 更新受影响的现有测试期望值；Part B 更新涉及输出文件名/字段名的测试（如有）。
- `examples/config.example.yaml`：Part A 词表调整（保持和 `DEFAULT_*` 一致）；Part B 新增 `push.shortlist_size`、`llm_ranking` 字段。
- `prompts/paper_ranking_v1.md`：新文件（Part B）。
- `SKILL.md` / `README.md`：Part B 的流程/文件列表/checklist 更新。
