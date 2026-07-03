# 打分逻辑配置化改造设计（第一阶段）

## 背景

`daily-paper-recommendation-skill` 定位为"其他用户可以下载并自定义"的技能包，但 `scripts/score_papers.py` 中打分所需的全部词表（研究方向、新颖性信号词、证据信号规则、可复用性信号词、扣分规则）都硬编码在 Python 代码里。新用户想换研究方向（比如从"VLA/机器人"换成"NLP/Agent"），必须修改 Python 源码而不是 `config.yaml`，这与 README 中"designed for other users to install and customize"的定位矛盾。

这是四阶段改进计划（配置化 → 算法修正 → 抓取健壮性 → 测试）里的第一阶段。本设计只覆盖配置化部分。

## 目标

- 把 `domain_score`、`novelty_score`、`evidence_score`、`reusability_score`、`penalty_score` 五个函数用到的全部词表/规则/权重，从硬编码常量迁移到 `config.yaml` 的 `scoring_rules` 字段下。
- 新用户只需编辑 `config.yaml` 就能完全重新定义研究方向和打分规则，不用碰 Python 代码。
- 老用户升级后，即使不改 `config.yaml`，打分行为必须与升级前逐条一致（不能有惊喜的分数变化）。
- `examples/config.example.yaml` 同步给出完整的、带逐字段中文注释的默认配置。

## 非目标

- 不改变五个维度的计算公式本身（如 "命中数 × 单次得分，封顶到 cap" 的算法），只是把里面的常量参数化。算法层面的问题（如同一个词在多个维度重复计分）留给第二阶段"算法修正"处理。
- 不改动 `fetch_papers.py` 或抓取健壮性，那是第三阶段的工作。
- 不新增测试框架，那是第四阶段的工作（但第一阶段的验证方式见下文"验证方式"一节，用于本阶段自证，不等同于正式回归测试）。

## 配置 Schema

新增顶层字段 `scoring_rules`，结构如下（完整带注释版本见下方"config.example.yaml 完整片段"）：

```yaml
scoring_rules:
  domains:            # list[{label, weight, phrases}]  → domain_score
  novelty:             # {strong, paradigm, weak_marketing, weights}  → novelty_score
  evidence:            # {rules: [{match, score, reason}], numeric_pattern}  → evidence_score
  reusability:         # {reusable, narrow, weights}  → reusability_score
  penalty:             # {weak_domains, weak_primary_domain, survey, vertical_app, narrow_app, pure_benchmark}  → penalty_score
```

每个子字段的具体含义见 config.example.yaml 完整片段一节（已在设计讨论中确认，直接照抄进最终文件）。

## config.example.yaml 完整片段

以下内容原样追加到 `examples/config.example.yaml` 末尾（已与用户确认）：

```yaml
# 多维打分规则。这里的每一项都会被 score_papers.py 的 domain_score /
# novelty_score / evidence_score / reusability_score / penalty_score 读取。
# 缺失字段时脚本会退回代码内置的默认值（与本示例一致），
# 所以旧的 config.yaml 不改也能正常运行。
scoring_rules:

  # interest_fit 维度：论文与你研究方向的匹配度（0-10分）。
  # 命中的 phrases 越多、weight 越高，分数越高；命中两个及以上不同 domain 会有 +0.8 的多样性加成。
  # label:   人类可读的方向名称，用于 primary_domain / domain_matched 展示。
  # weight:  该方向的基础分（0-10），决定这个领域对你有多重要。
  # phrases: 命中匹配用的关键词/短语（小写，子串匹配），命中数量在 weight 基础上略微加分，最高到10。
  domains:
    - label: "VLA/机器人"
      weight: 10.0
      phrases:
        - "vision-language-action"
        - "vision language action"
        - " vla"
        - "vla "
        - "robot manipulation"
        - "robot policy"
        - "robotic manipulation"
        - "dexterous"
        - "bimanual"
        - "embodied"
        - "openvla"
        - "action model"
        - "manipulation task"
    - label: "MMLLM/VLM"
      weight: 9.0
      phrases:
        - "multimodal large language model"
        - "multimodal llm"
        - " mllm"
        - "mllm "
        - "vision-language model"
        - "vlm"
        - "qwen-vl"
        - "internvl"
        - "llava"
        - "omni-modal"
    - label: "触觉/接触感知"
      weight: 9.0
      phrases:
        - "tactile"
        - "touch"
        - "visuo-tactile"
        - "contact-rich"
        - "force feedback"
        - "dexterous"
    - label: "文档理解/OCR-Free"
      weight: 8.5
      phrases:
        - "document understanding"
        - "document intelligence"
        - "ocr-free"
        - "layout understanding"
        - "scene text"
        - "text rendering"
        - "document ai"
    - label: "视频Tokenizer/视频表示"
      weight: 8.0
      phrases:
        - "video tokenizer"
        - "video tokenization"
        - "visual tokenization"
        - "video codec"
        - "temporal latent"
        - "spatial-temporal"
    - label: "视觉编码器/表征"
      weight: 7.5
      phrases:
        - "visual encoder"
        - "perception encoder"
        - "visual representation"
        - "clip"
        - "dino"
        - "vision-language pretraining"
    - label: "图像生成/编辑"
      weight: 7.0
      phrases:
        - "text-to-image"
        - "image generation"
        - "image editing"
        - "diffusion model"
        - "visual generation"
    - label: "实时/交互"
      weight: 6.5
      phrases:
        - "real-time"
        - "streaming"
        - "full-duplex"
        - "interaction"

  # method_novelty 维度：机制/范式新颖性，区别于纯营销式新颖词。
  novelty:
    # strong: 命中一次得 1.15 分，最多累计到 6.5 分（真正的方法/机制信号）。
    strong:
      - "pre-training"
      - "pretraining"
      - "foundation"
      - "unified"
      - "transferable"
      - "new modality"
      - "modality expansion"
      - "world model"
      - "latent"
      - "tokenizer"
      - "flow matching"
      - "diffusion policy"
      - "mixture"
      - "expert"
      - "mask"
      - "subspace"
      - "arithmetic"
      - "compositional"
      - "alignment"
      - "scaling"
      - "dataset"
      - "benchmark"
    # paradigm: 命中一次得 0.9 分，最多累计到 2.5 分（范式/规模级信号）。
    paradigm:
      - "first"
      - "first systematic"
      - "large-scale"
      - "paradigm"
      - "framework"
      - "generalization"
      - "transfer"
    # weak_marketing: 命中一次只得 0.25 分，最多累计到 1.0 分（营销词，故意压低权重）。
    weak_marketing:
      - "novel"
      - "state-of-the-art"
      - "outperform"
      - "extensive experiments"
      - "superior performance"
    weights:
      strong_per_hit: 1.15
      strong_cap: 6.5
      paradigm_per_hit: 0.9
      paradigm_cap: 2.5
      weak_marketing_per_hit: 0.25
      weak_marketing_cap: 1.0

  # evidence_strength 维度：摘要级别的实验/数据可信度信号。
  # 每条规则命中即加对应 score，reason 用于 score_reasons 里展示原因。
  # numeric_pattern 是特殊规则：正则匹配摘要里的具体规模数字（小时数/任务数/百分比等）。
  evidence:
    rules:
      - match: ["real robot", "real-world", "on real", "real robots", "real-world experiments"]
        score: 2.5
        reason: "真实机器人/真实场景"
      - match: ["simulation", "simulated", "sim-to-real"]
        score: 1.0
        reason: "仿真实验"
      - match: ["benchmark", "benchmarks", "dataset", "large-scale"]
        score: 1.3
        reason: "数据集/benchmark/规模"
      - match: ["ablation", "extensive experiments", "outperform", "state-of-the-art"]
        score: 1.0
        reason: "对比/消融/实验声明"
      - match: ["code is available", "github.com", "project page", "code available"]
        score: 0.8
        reason: "代码/项目可用"
    numeric_pattern:
      regex: '\b\d+(\.\d+)?\s*(hours?|episodes?|tasks?|demonstrations?|rollouts?|%|k\b|m\b)'
      score: 1.2
      reason: "摘要含具体规模/数字"

  # reusability 维度：方法是否可复用，而非只适用于单一狭窄场景。
  reusability:
    # reusable: 命中一次得 1.1 分，最多累计到 9.0 分。
    reusable:
      - "unified"
      - "framework"
      - "pre-training"
      - "pretraining"
      - "dataset"
      - "benchmark"
      - "one-shot"
      - "zero-shot"
      - "few-shot"
      - "adaptation"
      - "transfer"
      - "generalization"
      - "scalable"
      - "offline"
      - "data augmentation"
      - "subspace"
      - "mask"
      - "tokenizer"
    # narrow: 命中一次扣 0.4 分，最多扣 2.0 分（窄任务信号）。
    narrow:
      - "furniture"
      - "single"
      - "specific"
      - "toy"
      - "case study"
    weights:
      reusable_per_hit: 1.1
      reusable_cap: 9.0
      narrow_per_hit: 0.4
      narrow_cap: 2.0

  # penalty 维度：命中即扣分，扣分累计上限 6.0。
  penalty:
    # 命中与你研究方向弱相关/黑名单邻近方向，扣分较重。
    weak_domains:
      keywords: ["autonomous driving", "medical", "clinical", "drug", "protein", "genomics", "point cloud", "speech recognition", "music generation"]
      score: 4.0
      reason: "命中低兴趣/黑名单相邻方向"
    # 没有匹配到任何强方向，或只匹配到"实时/交互"这种弱方向。
    weak_primary_domain:
      domains: ["", "实时/交互"]
      score: 1.0
      reason: "核心方向弱"
    # 综述/调研类论文降权。
    survey:
      keywords: ["survey", "review"]
      score: 1.0
      reason: "综述/调研类降权"
    # 偏垂直应用领域（不是你的核心方向），除非方法本身特别强。
    vertical_app:
      keywords: ["e-commerce", "industrial anomaly", "anomaly detection", "remote sensing", "medical", "scientific image"]
      score: 1.2
      reason: "偏垂直应用，除非方法特别强"
    # 偏单一应用场景（如只做家具组装），除非论文强调泛化/长程能力。
    narrow_app:
      keywords: ["furniture", "assembly"]
      exceptions: ["generalization", "progress", "long-horizon"]
      score: 0.8
      reason: "偏单一应用"
    # 偏纯 benchmark 论文（没有提出新方法/框架/模型）。
    pure_benchmark:
      keywords: ["benchmarking", "benchmark "]
      exceptions: ["method", "framework", "model", "pre-training", "training"]
      score: 0.8
      reason: "偏纯 benchmark"
```

核心结构要点：

- `domains`：`label`（展示用方向名）、`weight`（基础分 0-10）、`phrases`（命中关键词列表，小写子串匹配）。
- `novelty`：`strong` / `paradigm` / `weak_marketing` 三个词表，加一个 `weights` 块（`*_per_hit` 和 `*_cap`），把"命中一次得多少分、封顶多少"也变成可配置数字。
- `evidence`：`rules` 是一个列表，每条 `{match: [...], score, reason}`，程序按顺序遍历、命中任一 phrase 即累加该条分数；`numeric_pattern` 单独处理（正则表达式 + score + reason），因为它不是词表匹配。
- `reusability`：`reusable` / `narrow` 两个词表 + `weights` 块（同 novelty 的模式）。
- `penalty`：五个子规则块（`weak_domains`、`weak_primary_domain`、`survey`、`vertical_app`、`narrow_app`、`pure_benchmark`），每块自带 `keywords`/`domains`、`score`、`reason`，`narrow_app` 和 `pure_benchmark` 额外带 `exceptions`（命中 exceptions 时不扣分，对应现在代码里的 `not has_any(...)` 逻辑）。

## 代码改动

`scripts/score_papers.py` 中：

1. 新增五个 `DEFAULT_*` 常量（`DEFAULT_DOMAINS`、`DEFAULT_NOVELTY`、`DEFAULT_EVIDENCE`、`DEFAULT_REUSABILITY`、`DEFAULT_PENALTY`），值等于目前硬编码的内容 —— 这是"缺省字段兜底"的来源，保证旧 config 不改也能跑出一样的结果。
2. 每个 `*_score` 函数签名新增一个 `rules: dict` 参数，函数体内不再引用模块级硬编码列表，而是读取传入的 `rules` 字典对应字段。
3. 新增一个小的 helper，例如 `get_scoring_rules(config: dict) -> dict`，负责把 `config.get("scoring_rules", {})` 与 `DEFAULT_*` 做字段级合并（每个子字段独立兜底，而不是整个 `scoring_rules` 缺失才兜底 —— 这样用户只想覆盖 `domains` 而不动其他字段也可以）。
4. `score_paper()` 里调用 `get_scoring_rules(config)` 一次，把结果分别传给五个 `*_score` 函数。

## 错误处理

- 如果 `config.yaml` 里 `scoring_rules` 某个字段类型不对（比如 `domains` 写成字典而不是列表），按"缺省字段兜底"同样的合并逻辑，这种情况不做特殊 schema 校验（YAGNI：这是给用户自己改的配置文件，出错时 Python 原生的 TypeError/KeyError 已经能定位问题所在行为，不需要额外写校验层）。
- 不新增日志或警告机制。这属于第一阶段范围之外的健壮性工作。

## 验证方式（本阶段自证，非正式测试）

1. 用一份历史 `raw_YYYY-MM-DD.json`，分别用改造前代码和改造后代码（此时 config.yaml 未加 `scoring_rules` 字段）跑 `--dry-run`。
2. 对比两次输出的 `scored_*.json`：每篇论文的 `total_score`、`scores` 子字段、`score_reasons` 逐条必须一致（浮点误差容忍 1e-6）。
3. 确认一致后，再在 `config.yaml` 里改一个字段（比如把某个 domain 的 `weight` 改高），确认分数按预期变化，证明配置确实生效。

## 文件改动清单

- `scripts/score_papers.py`：五个 `*_score` 函数签名改动 + 新增 `DEFAULT_*` 常量 + 新增 `get_scoring_rules` helper。
- `examples/config.example.yaml`：新增 `scoring_rules` 完整片段（含逐字段中文注释）。
- `SKILL.md` / `README.md`：在"Scoring System" / "打分规则"相关段落补充一句"打分用到的全部词表现在都在 `config.yaml` 的 `scoring_rules` 下，可自由编辑"。
