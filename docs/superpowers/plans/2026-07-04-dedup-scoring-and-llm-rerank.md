# 消除重复计分 + 启发式预筛/大模型精排 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 消除 `score_papers.py` 五维度打分器里跨维度重复计分的关键词，并把它从"直接产出最终推荐"改造成"产出更宽的候选 shortlist"，为后续 Hermes 侧的大模型批量精排腾出空间。

**Architecture:** Part A 只调整 `DEFAULT_NOVELTY`/`DEFAULT_REUSABILITY` 里的词表内容（不改公式），把 12 个跨维度重叠词各自分配到唯一维度。Part B 把 `score_papers.py` 的输出从"最终 Top-N"（`top_*.json`）改名为"预筛 shortlist"（`shortlist_*.json`，数量由新增的 `push.shortlist_size` 控制），下游 `build_overview_input.py` 和文档改为读取一个新的 `ranked_*.json`（大模型精排后的最终结果，由 Hermes 在 cron 流程里生成，不是 Python 脚本）。

**Tech Stack:** Python 3.13, pytest（已有），PyYAML（已有）。不引入任何新依赖，不在 Python 脚本里集成 LLM API 调用。

## Global Constraints

- Part A 不改变任何打分公式/权重结构（`min(c * per_hit, cap)` 这类计算逻辑不变），只调整词表内容归属。
- 去重后 `DEFAULT_NOVELTY["strong"] + DEFAULT_NOVELTY["paradigm"]`、`DEFAULT_REUSABILITY["reusable"]`、`DEFAULT_EVIDENCE` 的 `rules`/`post_numeric_rules` 里所有 `match` 词表两两之间交集必须为空（不含 `DEFAULT_DOMAINS` 和 `penalty` 词表，语义不同不参与此约束）。
- `examples/config.example.yaml` 的 `scoring_rules` 必须继续和 `DEFAULT_*` 常量逐字段一致（沿用第一阶段建立的验证脚本模式）。
- 不在 `score_papers.py` 或任何 Python 脚本里集成 LLM API 调用或 schema 校验——大模型精排完全是 Hermes 的 prompt 步骤，不是可测试的确定性代码单元。
- 现有配置字段（`push.daily_target`、`min_push_score` 等）行为不变，只新增字段，不破坏向后兼容。

---

## File Structure

- **Modify `scripts/score_papers.py`**：Part A 调整 `DEFAULT_NOVELTY`/`DEFAULT_REUSABILITY` 词表；Part B 把 `main()` 里的输出文件名和截断字段从 `top_*`/`push.daily_target` 改为 `shortlist_*`/`push.shortlist_size`。
- **Modify `scripts/build_overview_input.py`**：默认输入文件从 `top_{date}.json` 改为 `ranked_{date}.json`，对应的 CLI 参数从 `--top-json` 改名为 `--ranked-json`。
- **Modify `tests/test_score_papers.py`**：更新受 Part A 影响的现有测试期望值；新增交叉维度重叠回归测试；新增 Part B 的 `main()` 输出文件名/截断行为测试。
- **Create `tests/test_build_overview_input.py`**：验证默认输入文件名解析指向 `ranked_{date}.json`。
- **Modify `examples/config.example.yaml`**：Part A 同步词表；Part B 新增 `push.shortlist_size`、`llm_ranking` 字段。
- **Create `prompts/paper_ranking_v1.md`**：大模型批量精排用的 prompt 模板。
- **Modify `SKILL.md` / `README.md`**：反映新的两级筛选流程、新文件名、新配置字段。

---

### Task 1: 消除跨维度重复计分关键词

**Files:**
- Modify: `scripts/score_papers.py:84-101`（`DEFAULT_NOVELTY`），`scripts/score_papers.py:132-145`（`DEFAULT_REUSABILITY`）
- Test: `tests/test_score_papers.py`

**Interfaces:**
- Consumes: 无新接口，`DEFAULT_NOVELTY`/`DEFAULT_REUSABILITY` 的键名结构不变（`strong`/`paradigm`/`weak_marketing`/`weights` 和 `reusable`/`narrow`/`weights`），只是列表内容变化。
- Produces: 无新函数。后续任务（Task 2）依赖这里最终确定的词表内容去同步 `config.example.yaml`。

- [ ] **Step 1: 写失败测试（先加交叉重叠回归测试）**

在 `tests/test_score_papers.py` 末尾追加：

```python
def test_default_scoring_rules_have_no_cross_dimension_overlap():
    novelty_words = set(score_papers.DEFAULT_NOVELTY["strong"]) | set(score_papers.DEFAULT_NOVELTY["paradigm"])
    reusability_words = set(score_papers.DEFAULT_REUSABILITY["reusable"])
    evidence_words = set()
    for rule in score_papers.DEFAULT_EVIDENCE["rules"]:
        evidence_words.update(rule["match"])
    for rule in score_papers.DEFAULT_EVIDENCE["post_numeric_rules"]:
        evidence_words.update(rule["match"])

    assert novelty_words & reusability_words == set()
    assert novelty_words & evidence_words == set()
    assert reusability_words & evidence_words == set()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_score_papers.py -k no_cross_dimension_overlap -v`
Expected: FAIL — `novelty_words & reusability_words` 应为 `{'unified', 'mask', 'subspace', 'tokenizer', 'pre-training', 'pretraining', 'dataset', 'benchmark'}`，非空集导致断言失败。

- [ ] **Step 3: 修改 `DEFAULT_NOVELTY` 和 `DEFAULT_REUSABILITY`**

把 `scripts/score_papers.py` 里的：

```python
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
```

替换为（`strong` 移除 `unified`/`dataset`/`benchmark`；`paradigm` 移除 `large-scale`/`framework`/`generalization`/`transfer`；`weights` 不变）：

```python
DEFAULT_NOVELTY: dict[str, Any] = {
    "strong": [
        "pre-training", "pretraining", "foundation", "transferable",
        "new modality", "modality expansion", "world model", "latent", "tokenizer",
        "flow matching", "diffusion policy", "mixture", "expert", "mask", "subspace",
        "arithmetic", "compositional", "alignment", "scaling",
    ],
    "paradigm": ["first", "first systematic", "paradigm"],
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
```

把 `scripts/score_papers.py` 里的：

```python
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
```

替换为（`reusable` 移除 `pre-training`/`pretraining`/`dataset`/`benchmark`/`subspace`/`mask`/`tokenizer`；`narrow`/`weights` 不变）：

```python
DEFAULT_REUSABILITY: dict[str, Any] = {
    "reusable": [
        "unified", "framework", "one-shot", "zero-shot", "few-shot",
        "adaptation", "transfer", "generalization", "scalable", "offline",
        "data augmentation",
    ],
    "narrow": ["furniture", "single", "specific", "toy", "case study"],
    "weights": {
        "reusable_per_hit": 1.1,
        "reusable_cap": 9.0,
        "narrow_per_hit": 0.4,
        "narrow_cap": 2.0,
    },
}
```

- [ ] **Step 4: 运行新回归测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -k no_cross_dimension_overlap -v`
Expected: PASS

- [ ] **Step 5: 更新受影响的现有测试**

这次词表调整会改变两个已有测试的期望值（已用实际代码验证过，数值如下）。

把 `tests/test_score_papers.py` 里的：

```python
def test_novelty_score_with_default_rules():
    text = "a unified pre-training framework with large-scale novel results and generalization"
    score, reasons = score_papers.novelty_score(text, score_papers.DEFAULT_NOVELTY)
    assert score == 5.05
    assert reasons == ["机制/范式信号×2", "范式/规模信号×3", "营销式新颖词×1(低权重)"]
```

替换为（`unified`/`framework`/`generalization` 不再命中 novelty，只剩 `pre-training` 和 `novel`）：

```python
def test_novelty_score_with_default_rules():
    text = "a unified pre-training framework with large-scale novel results and generalization"
    score, reasons = score_papers.novelty_score(text, score_papers.DEFAULT_NOVELTY)
    assert score == 1.4
    assert reasons == ["机制/范式信号×1", "营销式新颖词×1(低权重)"]
```

把 `tests/test_score_papers.py` 里的：

```python
def test_score_paper_end_to_end_with_default_rules():
    paper = {
        "id": "2607.00001",
        "title": "Vision-Language-Action Pre-training",
        "abstract": (
            "A unified vision-language-action framework with real-world experiments "
            "on robot manipulation, large-scale generalization, and code available."
        ),
    }
    config = {"whitelist": ["vision-language-action"], "blacklist": []}
    memory = {"read_papers": []}

    result = score_papers.score_paper(paper, config, memory)

    assert result is not None
    assert result["scores"] == {
        "interest_fit": 10.0,
        "method_novelty": 4.8,
        "evidence_strength": 4.6,
        "reusability": 4.4,
        "keyword_coverage": 1.2,
        "penalty": 0.0,
    }
    assert result["primary_domain"] == "VLA/机器人"
    assert result["total_score"] == 6.17
```

替换为（`method_novelty` 只剩 `pre-training` 命中；`reusability` 少了 `pre-training` 这个词，从 4 个命中降到 3 个；`total_score` 相应下降）：

```python
def test_score_paper_end_to_end_with_default_rules():
    paper = {
        "id": "2607.00001",
        "title": "Vision-Language-Action Pre-training",
        "abstract": (
            "A unified vision-language-action framework with real-world experiments "
            "on robot manipulation, large-scale generalization, and code available."
        ),
    }
    config = {"whitelist": ["vision-language-action"], "blacklist": []}
    memory = {"read_papers": []}

    result = score_papers.score_paper(paper, config, memory)

    assert result is not None
    assert result["scores"] == {
        "interest_fit": 10.0,
        "method_novelty": 1.15,
        "evidence_strength": 4.6,
        "reusability": 3.3,
        "keyword_coverage": 1.2,
        "penalty": 0.0,
    }
    assert result["primary_domain"] == "VLA/机器人"
    assert result["total_score"] == 5.17
```

`test_reusability_score_with_default_rules`、`test_evidence_score_with_default_rules`、`test_domain_score_*`、`test_penalty_score_*`、`test_get_scoring_rules_*` 这些测试用到的词都不在本次删除列表里，**不需要修改**（已用实际代码验证过，行为不变）。

- [ ] **Step 6: 运行全部测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -v`
Expected: PASS（全部通过，包括更新后的 2 个测试和新增的 1 个回归测试）

- [ ] **Step 7: Commit**

```bash
git add scripts/score_papers.py tests/test_score_papers.py
git commit -m "fix: reassign cross-dimension keywords to a single canonical scoring dimension"
```

---

### Task 2: 同步 `examples/config.example.yaml` 的去重词表

**Files:**
- Modify: `examples/config.example.yaml:207-256`（`scoring_rules.novelty`），`examples/config.example.yaml:285-318`（`scoring_rules.reusability`）

**Interfaces:**
- Consumes: Task 1 最终确定的 `DEFAULT_NOVELTY`/`DEFAULT_REUSABILITY` 内容
- Produces: 无新接口，纯配置文件同步

- [ ] **Step 1: 修改 `examples/config.example.yaml` 的 `novelty` 块**

把：

```yaml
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
```

改为（每个词后面加注释说明它归属到哪个维度，防止用户以为漏配了）：

```yaml
  # method_novelty 维度：机制/范式新颖性，区别于纯营销式新颖词。
  # 注意：unified/framework/generalization/transfer 归属 reusability 维度，
  # dataset/benchmark/large-scale 归属 evidence 维度，pre-training 等训练范式词归属本维度，
  # 每个词只在唯一维度计分，避免跨维度重复加分。
  novelty:
    # strong: 命中一次得 1.15 分，最多累计到 6.5 分（真正的方法/机制信号）。
    strong:
      - "pre-training"
      - "pretraining"
      - "foundation"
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
    # paradigm: 命中一次得 0.9 分，最多累计到 2.5 分（范式/规模级信号）。
    paradigm:
      - "first"
      - "first systematic"
      - "paradigm"
```

- [ ] **Step 2: 修改 `examples/config.example.yaml` 的 `reusability` 块**

把：

```yaml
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
```

改为：

```yaml
  # reusability 维度：方法是否可复用，而非只适用于单一狭窄场景。
  reusability:
    # reusable: 命中一次得 1.1 分，最多累计到 9.0 分。
    reusable:
      - "unified"
      - "framework"
      - "one-shot"
      - "zero-shot"
      - "few-shot"
      - "adaptation"
      - "transfer"
      - "generalization"
      - "scalable"
      - "offline"
      - "data augmentation"
```

`narrow`/`weights` 块不变，保持原样。

- [ ] **Step 3: 验证 YAML 与 Python 常量逐字段一致**

Run:
```bash
python - <<'EOF'
import sys, yaml
sys.path.insert(0, "scripts")
import score_papers

config = yaml.safe_load(open("examples/config.example.yaml", encoding="utf-8"))
rules = config["scoring_rules"]
assert rules["domains"] == score_papers.DEFAULT_DOMAINS, "domains mismatch"
assert rules["novelty"] == score_papers.DEFAULT_NOVELTY, "novelty mismatch"
assert rules["evidence"] == score_papers.DEFAULT_EVIDENCE, "evidence mismatch"
assert rules["reusability"] == score_papers.DEFAULT_REUSABILITY, "reusability mismatch"
assert rules["penalty"] == score_papers.DEFAULT_PENALTY, "penalty mismatch"
print("config example matches DEFAULT_* constants")
EOF
```
Expected: 输出 `config example matches DEFAULT_* constants`，无 `AssertionError`。

- [ ] **Step 4: Commit**

```bash
git add examples/config.example.yaml
git commit -m "docs: sync config example with deduped novelty/reusability word lists"
```

---

### Task 3: `score_papers.py` 输出改名为 shortlist，截断字段改用 `push.shortlist_size`

**Files:**
- Modify: `scripts/score_papers.py`（`parse_args()` 里的 `--top-k`/`--output-suffix` 帮助文本，`main()` 里的截断和文件名逻辑）
- Test: `tests/test_score_papers.py`

**Interfaces:**
- Consumes: 无
- Produces: `main()` 现在读取 `config["push"]["shortlist_size"]`（默认 25）而非 `config["push"]["daily_target"]` 来决定截断数量；输出文件名从 `top_{today}{suffix}.json` 改为 `shortlist_{today}{suffix}.json`。`--top-k` CLI 参数名不变，但现在覆盖的是 shortlist 大小（不是 daily_target）。这是 Task 4（`build_overview_input.py`）和 Task 6（文档）依赖的新文件名。

- [ ] **Step 1: 写失败测试**

在 `tests/test_score_papers.py` 顶部（`import score_papers` 之后）确认已有 `import json`、`import sys` 的引入；如果没有，追加：

```python
import json
```

（检查文件顶部是否已有 `import json`——当前 `tests/test_score_papers.py` 只有 `import sys` 和 `from pathlib import Path`，需要新增 `import json`。）

在 `tests/test_score_papers.py` 末尾追加：

```python
def test_main_writes_shortlist_file_capped_by_shortlist_size(tmp_path, monkeypatch):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "whitelist:\n"
        "  - test keyword\n"
        "blacklist: []\n"
        "push:\n"
        "  shortlist_size: 2\n"
        "min_push_score: 0\n",
        encoding="utf-8",
    )
    raw_path = tmp_path / "raw_2026-01-01.json"
    papers = [
        {
            "id": f"2601.0000{i}",
            "title": f"Test keyword paper {i}",
            "abstract": "test keyword abstract",
            "source": "arxiv",
        }
        for i in range(1, 5)
    ]
    raw_path.write_text(json.dumps(papers), encoding="utf-8")

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "score_papers.py",
            "--config", str(config_path),
            "--date", "2026-01-01",
            "--output-dir", str(tmp_path),
        ],
    )
    score_papers.main()

    shortlist_path = tmp_path / "shortlist_2026-01-01.json"
    old_top_path = tmp_path / "top_2026-01-01.json"
    assert shortlist_path.exists()
    assert not old_top_path.exists()
    shortlist = json.loads(shortlist_path.read_text(encoding="utf-8"))
    assert len(shortlist) == 2
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_score_papers.py -k main_writes_shortlist -v`
Expected: FAIL — 断言 `shortlist_path.exists()` 失败，因为当前 `main()` 仍然写的是 `top_2026-01-01.json`（4 篇论文全进，因为当前用的是 `push.daily_target` 默认值 5，配置里没写 `daily_target` 所以截断成 4 篇，而不是配置里新写的 `shortlist_size: 2`）。

- [ ] **Step 3: 修改 `scripts/score_papers.py` 的 `main()` 和 `parse_args()`**

把 `parse_args()` 里的：

```python
    ap.add_argument("--output-suffix", default="", help="suffix for output files, e.g. _v2_test -> top_YYYY-MM-DD_v2_test.json")
    ap.add_argument("--top-k", type=int, default=None, help="override push.daily_target")
```

改为：

```python
    ap.add_argument("--output-suffix", default="", help="suffix for output files, e.g. _v2_test -> shortlist_YYYY-MM-DD_v2_test.json")
    ap.add_argument("--top-k", type=int, default=None, help="override push.shortlist_size")
```

把 `main()` 里的：

```python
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
```

改为：

```python
    target = args.top_k or config.get("push", {}).get("shortlist_size", 25)
    min_score = config.get("min_push_score", 1.5)
    shortlist = [p for p in scored if p.get("total_score", 0) >= min_score][:target]

    if not args.dry_run:
        output_dir.mkdir(parents=True, exist_ok=True)
        shortlist_path = output_dir / f"shortlist_{today}{args.output_suffix}.json"
        scored_path = output_dir / f"scored_{today}{args.output_suffix}.json"
        shortlist_path.write_text(json.dumps(shortlist, ensure_ascii=False, indent=2), encoding="utf-8")
        scored_path.write_text(json.dumps(scored, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote {shortlist_path}")
        print(f"Wrote {scored_path}")

    print(f"Raw {len(raw_papers)} -> dedup {len(papers)} -> scored {len(scored)}, shortlist {len(shortlist)} selected (threshold {min_score}):")
    for i, p in enumerate(shortlist, 1):
```

(下面循环体内容不变，仍然打印 `p['total_score']`/`p.get('title', '')` 等字段。)

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -v`
Expected: PASS（全部通过，包括新增的 `test_main_writes_shortlist_file_capped_by_shortlist_size`）

- [ ] **Step 5: Commit**

```bash
git add scripts/score_papers.py tests/test_score_papers.py
git commit -m "feat: rename score_papers.py output to shortlist and cut by push.shortlist_size"
```

---

### Task 4: `build_overview_input.py` 默认读取 `ranked_*.json`

**Files:**
- Modify: `scripts/build_overview_input.py:48-67`
- Test: `tests/test_build_overview_input.py`（新建）

**Interfaces:**
- Consumes: 无
- Produces: `main()` 的 `--top-json` 参数改名为 `--ranked-json`，默认值指向 `doc_dir / f"ranked_{date}.json"` 而非 `doc_dir / f"top_{date}.json"`。这是 Hermes cron 流程（Task 6 文档描述）依赖的新默认路径——大模型精排产出 `ranked_*.json` 后，`build_overview_input.py` 不需要额外传参就能读到它。

- [ ] **Step 1: 写失败测试**

创建 `tests/test_build_overview_input.py`：

```python
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import build_overview_input  # noqa: E402


def test_main_defaults_to_ranked_json(tmp_path, monkeypatch, capsys):
    doc_dir = tmp_path
    ranked_path = doc_dir / "ranked_2026-01-01.json"
    ranked_path.write_text(
        json.dumps([{"id": "2601.00001", "title": "Test Paper", "abstract": "abstract text", "total_score": 5.0}]),
        encoding="utf-8",
    )
    prompt_path = tmp_path / "prompt.md"
    prompt_path.write_text("# rules", encoding="utf-8")

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_overview_input.py",
            "--date", "2026-01-01",
            "--doc-dir", str(doc_dir),
            "--prompt", str(prompt_path),
        ],
    )
    exit_code = build_overview_input.main()

    assert exit_code == 0
    out_path = doc_dir / "overview_input_2026-01-01.md"
    assert out_path.exists()
    assert "Test Paper" in out_path.read_text(encoding="utf-8")
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_build_overview_input.py -v`
Expected: FAIL — `SystemExit`，因为当前代码默认找的是 `doc_dir / f"top_{date}.json"`（不存在，测试只创建了 `ranked_2026-01-01.json`），报错 `top json not found: ...`。

- [ ] **Step 3: 修改 `scripts/build_overview_input.py`**

把：

```python
    ap.add_argument("--doc-dir", default=str(DEFAULT_DOC_DIR), help="directory containing top/readable files")
    ap.add_argument("--prompt", default=str(DEFAULT_PROMPT_PATH), help="daily overview prompt path")
    ap.add_argument("--top-json", default=None)
    ap.add_argument("--output", default=None)
    ap.add_argument("--per-paper-char-limit", type=int, default=5000)
    args = ap.parse_args()

    date = args.date
    doc_dir = Path(args.doc_dir).expanduser()
    prompt_path = Path(args.prompt).expanduser()
    top_path = Path(args.top_json).expanduser() if args.top_json else doc_dir / f"top_{date}.json"
    out_path = Path(args.output).expanduser() if args.output else doc_dir / f"overview_input_{date}.md"

    if not top_path.exists():
        raise SystemExit(f"top json not found: {top_path}")

    papers = json.loads(top_path.read_text(encoding="utf-8"))
```

改为：

```python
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
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_build_overview_input.py -v`
Expected: PASS

- [ ] **Step 5: 运行全部测试套件确认无回归**

Run: `python -m pytest tests/ -v`
Expected: 全部 PASS（`test_score_papers.py` 的所有用例 + 新增的 `test_build_overview_input.py`）

- [ ] **Step 6: Commit**

```bash
git add scripts/build_overview_input.py tests/test_build_overview_input.py
git commit -m "feat: build_overview_input.py reads ranked_*.json instead of top_*.json"
```

---

### Task 5: `examples/config.example.yaml` 新增 `push.shortlist_size` 和 `llm_ranking`

**Files:**
- Modify: `examples/config.example.yaml:62-64`

**Interfaces:**
- Consumes: 无
- Produces: `push.shortlist_size`（默认 25）供 Task 3 的 `score_papers.py` 读取；`llm_ranking.interest_description` 供 Task 6 的文档描述、Hermes 在精排步骤里拼进 `prompts/paper_ranking_v1.md`（Task 6 创建）使用。

- [ ] **Step 1: 修改 `push` 块**

把：

```yaml
push:
  daily_target: 5
  include_classic: true
```

改为：

```yaml
push:
  daily_target: 5        # 最终推荐数量上限；LLM 精排允许返回更少
  shortlist_size: 25      # score_papers.py 启发式预筛产出的候选数量，供 LLM 精排使用
  include_classic: true
```

- [ ] **Step 2: 新增 `llm_ranking` 块**

在 `min_push_score: 1.5` 那一行之后（`push`/`fetch` 块之后，`scoring_v2` 块之前）插入：

```yaml
# 大模型批量精排配置。score_papers.py 产出的 shortlist 由 Hermes 用
# prompts/paper_ranking_v1.md 一次性打包送给大模型排序，产出最终 ranked_YYYY-MM-DD.json。
llm_ranking:
  enabled: true
  # false 时跳过精排，直接取 shortlist 前 push.daily_target 篇作为 ranked 结果。
  interest_description: |
    我主要关注 VLA/机器人操作、多模态大模型(MMLLM/VLM)、触觉/接触感知、
    文档理解、视频 tokenizer、视觉编码器等方向。偏好方法有范式价值、
    实验可信、能复用到多个任务的论文；不太关心纯 benchmark 报告、
    纯垂直应用包装、或者只是套用现有方法到新数据集的论文。
```

- [ ] **Step 3: 验证 YAML 解析**

Run: `python -c "import yaml, pathlib; c = yaml.safe_load(pathlib.Path('examples/config.example.yaml').read_text(encoding='utf-8')); assert c['push']['shortlist_size'] == 25; assert c['llm_ranking']['enabled'] is True; print('ok')"`
Expected: 输出 `ok`，无异常。

- [ ] **Step 4: Commit**

```bash
git add examples/config.example.yaml
git commit -m "docs: add push.shortlist_size and llm_ranking config fields"
```

---

### Task 6: 新增 `prompts/paper_ranking_v1.md`

**Files:**
- Create: `prompts/paper_ranking_v1.md`

**Interfaces:**
- Consumes: 无（Hermes 运行时会把 `llm_ranking.interest_description`（config 里的自由文本）和 shortlist JSON 内容拼接到这个模板里）
- Produces: 这份 prompt 文件被 Task 7 的 SKILL.md 引用，描述 Hermes 精排步骤该怎么用它。

- [ ] **Step 1: 创建 `prompts/paper_ranking_v1.md`**

```markdown
# 论文批量精排提示词 v1

## 角色

你是论文推荐排序助手。你会收到一份候选论文列表（标题+摘要+启发式打分理由），
任务是结合用户的研究兴趣，判断每篇论文的真实价值，选出最值得推荐的几篇并排序。

启发式打分只是关键词层面的粗筛，不能理解论文的实际语义匹配度、方法是否真的有
新意、实验是否真的扎实。你的判断应该基于对标题和摘要内容的实际理解，而不是
简单重复启发式分数或关键词命中数量。

## 用户的研究兴趣

{{interest_description}}

## 打分规则（自然语言，不要求套用固定公式）

对每篇候选论文，综合考虑：

- **方法新颖性**：是不是提出了新的机制/范式，还是只是把已有方法套用到新场景。
- **实验证据**：有没有扎实的真实/仿真实验、有意义的规模、可复现的代码。
- **可复用性**：方法/发现是否能推广到用户关心的其他任务，而不是只在一个很窄的场景里有效。
- **和用户兴趣的语义匹配度**：不是关键词命中，而是论文的实际研究问题是否落在用户关心的方向里。
- **应该降权的情况**：纯 benchmark/纯数据集报告没有新方法；纯垂直应用（医疗、自动驾驶等用户不关心的领域）；纯综述；摘要里全是营销词但没讲清机制。

## 打分示例

候选论文（示例）：

```json
{
  "id": "2607.00001",
  "title": "A Unified Diffusion Policy for Long-Horizon Bimanual Manipulation",
  "abstract": "We present a unified diffusion-policy framework for long-horizon bimanual manipulation, trained on 200 hours of real-robot demonstrations across 15 tasks. The policy generalizes to unseen object configurations without task-specific fine-tuning. Code and pretrained checkpoints are released.",
  "total_score": 7.2,
  "score_reasons": {"novelty": ["机制/范式信号×2"], "evidence": ["真实机器人/真实场景", "摘要含具体规模/数字", "代码/项目可用"], "reusability": ["可复用机制×2"], "penalty": []}
}
```

示例排序理由：

> 这篇论文提出的 diffusion policy 用于双臂长程操作，200 小时真实机器人数据 + 15 个任务的规模让实验证据比较扎实，"无需任务特定微调就能泛化到新物体配置"这一点直接对应可复用性，且代码开源方便验证。属于强推荐，排在前列。

## 输入

候选论文列表（JSON 数组，来自 `shortlist_YYYY-MM-DD.json`）：

```
{{shortlist_json}}
```

## 输出格式

输出一个 JSON 数组，按推荐优先级从高到低排列，每一项包含原始论文字段（`id`/`title`/`abstract`/`link`/`pdf_url` 等）加上一个新字段 `llm_reason`（一两句话说明为什么选中/排在这个位置）。

最多输出用户配置的 `push.daily_target` 篇。如果候选列表里真正值得推荐的论文不足这个数量，可以输出更少——不要为了凑数而推荐价值不高的论文。
```

- [ ] **Step 2: 验证文件存在且包含关键占位符**

Run: `grep -c "{{interest_description}}\|{{shortlist_json}}" prompts/paper_ranking_v1.md`
Expected: 输出 `2`（两个占位符各出现一次）。

- [ ] **Step 3: Commit**

```bash
git add prompts/paper_ranking_v1.md
git commit -m "docs: add paper_ranking_v1 prompt for LLM batch re-ranking"
```

---

### Task 7: 更新 `SKILL.md` 和 `README.md` 反映新的两级筛选流程

**Files:**
- Modify: `SKILL.md`
- Modify: `README.md`

**Interfaces:**
- Consumes: Task 3（`shortlist_*.json` 文件名）、Task 4（`ranked_*.json` 文件名）、Task 5（`push.shortlist_size`/`llm_ranking` 配置字段）、Task 6（`prompts/paper_ranking_v1.md`）
- Produces: 无（纯文档）

- [ ] **Step 1: 修改 `SKILL.md` 的 "Expected Project Layout"**

把：

```text
└── prompts/
    ├── deep_read_readable_v1.md
    └── daily_overview_v1.md

~/docs/paper-daily/
├── raw_YYYY-MM-DD.json
├── scored_YYYY-MM-DD.json
├── top_YYYY-MM-DD.json
├── memory.json
```

改为：

```text
└── prompts/
    ├── deep_read_readable_v1.md
    ├── daily_overview_v1.md
    └── paper_ranking_v1.md

~/docs/paper-daily/
├── raw_YYYY-MM-DD.json
├── scored_YYYY-MM-DD.json
├── shortlist_YYYY-MM-DD.json
├── ranked_YYYY-MM-DD.json
├── memory.json
```

- [ ] **Step 2: 修改 `SKILL.md` 的 "Configuration" 一节**

把：

```markdown
- `push.daily_target`: number of papers to recommend each day.
```

改为：

```markdown
- `push.daily_target`: number of papers to recommend each day (final count after LLM re-ranking).
- `push.shortlist_size`: number of candidates `score_papers.py` hands to the LLM re-ranking step.
- `llm_ranking.enabled` and `llm_ranking.interest_description`: control the LLM batch re-ranking step (see "LLM Batch Re-ranking" below).
```

- [ ] **Step 3: 修改 `SKILL.md` 的 "Scoring System" 一节结尾**

把：

```markdown
Replay without overwriting official outputs:

```bash
python scripts/score_papers.py --date 2026-07-03 --ignore-memory --dry-run --top-k 8
python scripts/score_papers.py --date 2026-07-03 --ignore-memory --output-suffix _test --top-k 8
```

Completion criterion: `top_YYYY-MM-DD.json` contains deduplicated selected papers, and `scored_YYYY-MM-DD.json` contains all scored candidates plus reasons.
```

改为：

```markdown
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
```

- [ ] **Step 4: 修改 `SKILL.md` 的 "Hermes Cron" 步骤列表**

把：

```markdown
Cron prompt must be self-contained. It should include:

1. Fetch papers.
2. Score papers.
3. Download PDFs.
4. OCR PDFs.
5. Generate readable per-paper deep reads.
6. Run quality checks.
7. Generate daily overview.
8. Optionally publish to Feishu/Lark.
9. Update memory only after successful delivery.
10. Reply with a short summary and links.
```

改为：

```markdown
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
```

- [ ] **Step 5: 修改 `SKILL.md` 的 "Verification Checklist"**

把：

```markdown
- [ ] `score_papers.py` generates `scored_YYYY-MM-DD.json` and `top_YYYY-MM-DD.json`.
- [ ] Top papers have no duplicate title or arXiv ID.
```

改为：

```markdown
- [ ] `score_papers.py` generates `scored_YYYY-MM-DD.json` and `shortlist_YYYY-MM-DD.json`.
- [ ] Shortlist papers have no duplicate title or arXiv ID.
- [ ] `ranked_YYYY-MM-DD.json` exists and has at most `push.daily_target` papers.
```

- [ ] **Step 6: 修改 `README.md` 的 "Configure" 一节**

把：

```markdown
- `push.daily_target`: how many papers per day.
```

改为：

```markdown
- `push.daily_target`: how many papers per day (final count after LLM re-ranking).
- `push.shortlist_size`: how many heuristic candidates get handed to the LLM re-ranking step.
- `llm_ranking.interest_description`: free-text description of your research interests, used by the LLM batch re-ranking step (see `SKILL.md`'s "LLM Batch Re-ranking" section).
```

- [ ] **Step 7: 修改 `README.md` 的 "Suggested Cron Shape"**

把：

```text
Every day at 08:00:
1. cd ~/scripts/paper-daily
2. run fetch_papers.py and score_papers.py
3. download top PDFs
4. OCR each PDF
5. use a strong reader model to write readable_<id>.md using prompts/deep_read_readable_v1.md
6. run quality_check.py
7. build overview input and write overview_YYYY-MM-DD.md
8. optionally create Feishu/Lark docs
9. update memory.json only after successful delivery
10. reply with concise links
```

改为：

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

- [ ] **Step 8: 修改 `README.md` 的 "Files" 列表**

把：

```text
prompts/deep_read_readable_v1.md # single-paper writer prompt
prompts/daily_overview_v1.md     # daily overview prompt
```

改为：

```text
prompts/deep_read_readable_v1.md # single-paper writer prompt
prompts/daily_overview_v1.md     # daily overview prompt
prompts/paper_ranking_v1.md      # LLM batch re-ranking prompt
```

- [ ] **Step 9: 验证文档改动**

Run: `grep -n "shortlist_YYYY-MM-DD\|ranked_YYYY-MM-DD\|paper_ranking_v1" SKILL.md README.md`
Expected: 两个文件里都能找到对应的新引用（`SKILL.md` 应包含 `shortlist_YYYY-MM-DD`、`ranked_YYYY-MM-DD`、`paper_ranking_v1`；`README.md` 应至少包含 `paper_ranking_v1`，以及 cron shape 里的 `shortlist_YYYY-MM-DD.json`/`ranked_YYYY-MM-DD.json`）。

- [ ] **Step 10: Commit**

```bash
git add SKILL.md README.md
git commit -m "docs: document two-stage heuristic-prefilter + LLM-rerank pipeline"
```

---

## Post-Plan Verification

全部任务完成后，运行完整测试套件确认没有回归：

```bash
python -m pytest tests/ -v
```

Expected: 全部测试通过（`test_score_papers.py` 全部用例 + `test_build_overview_input.py`）。

再次确认 `examples/config.example.yaml` 与 `DEFAULT_*` 常量一致：

```bash
python - <<'EOF'
import sys, yaml
sys.path.insert(0, "scripts")
import score_papers

config = yaml.safe_load(open("examples/config.example.yaml", encoding="utf-8"))
rules = config["scoring_rules"]
assert rules["domains"] == score_papers.DEFAULT_DOMAINS
assert rules["novelty"] == score_papers.DEFAULT_NOVELTY
assert rules["evidence"] == score_papers.DEFAULT_EVIDENCE
assert rules["reusability"] == score_papers.DEFAULT_REUSABILITY
assert rules["penalty"] == score_papers.DEFAULT_PENALTY
print("config example matches DEFAULT_* constants")
EOF
```
