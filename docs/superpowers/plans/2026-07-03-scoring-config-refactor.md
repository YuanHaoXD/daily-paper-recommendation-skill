# 打分逻辑配置化改造 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `scripts/score_papers.py` 里五个打分维度函数（`domain_score`/`novelty_score`/`evidence_score`/`reusability_score`/`penalty_score`）用到的硬编码词表/规则/权重迁移到 `config.yaml` 的 `scoring_rules` 字段下，让用户不改 Python 代码就能自定义研究方向和打分规则。

**Architecture:** 每个 `*_score` 函数新增一个 `rules` 形参，替换掉函数体内引用的模块级硬编码常量；新增 `DEFAULT_*` 常量保存当前硬编码值，新增 `get_scoring_rules(config)` 做字段级合并（`scoring_rules` 下 `domains`/`novelty`/`evidence`/`reusability`/`penalty` 五个键各自独立回退到默认值）；`score_paper()` 调用一次 `get_scoring_rules()` 后把对应子字典传给各函数。

**Tech Stack:** Python 3.13, PyYAML（已在用），pytest 8.3（新增测试依赖，仅用于本仓库开发时验证，不影响运行时依赖）。

## Global Constraints

- 默认配置（`config.yaml` 不含 `scoring_rules` 字段，或该字段为空）时，重构后 `score_paper()` 对任意输入的 `total_score`、`scores`、`score_reasons` 必须与重构前逐条一致（浮点误差容忍 1e-9） —— 来自 spec「老用户升级后...打分行为必须与升级前逐条一致」。
- 字段级合并粒度：`scoring_rules.domains`/`novelty`/`evidence`/`reusability`/`penalty` 五个顶层键各自独立回退默认值；不做更深层的逐字段合并（spec 明确排除 schema 校验，YAGNI）。
- 不改变五个维度的计算公式本身（命中数 × 单次得分、封顶到 cap 的算法不变），只参数化常量 —— 来自 spec「非目标」。
- 不新增运行时依赖；测试用的 `pytest` 只在开发/CI 环境需要，不写入 `examples/config.example.yaml` 或 README 的运行时安装步骤。

---

## File Structure

- **Modify `scripts/score_papers.py`**：新增 `DEFAULT_DOMAINS`/`DEFAULT_NOVELTY`/`DEFAULT_EVIDENCE`/`DEFAULT_REUSABILITY`/`DEFAULT_PENALTY` 常量、新增 `get_scoring_rules(config)` 函数、五个 `*_score` 函数签名各加一个 `rules` 参数、`score_paper()` 内部改为调用 `get_scoring_rules()` 并按维度传参。
- **Create `tests/test_score_papers.py`**：单元测试文件，覆盖 `get_scoring_rules` 合并逻辑、五个 `*_score` 函数的默认值行为、以及一个端到端 `score_paper()` 回归测试。
- **Modify `examples/config.example.yaml`**：追加完整的 `scoring_rules` 块（含中文注释），供新用户直接参考/编辑。
- **Modify `SKILL.md`**：在 "Scoring System" 一节补充一句，说明打分词表现在可在 `config.yaml` 里自定义。
- **Modify `README.md`**：在 "Configure" 一节补充 `scoring_rules` 说明。

Tests 需要 import `scripts/score_papers.py`，由于它是脚本而非包，测试文件用 `sys.path` 注入 `scripts/` 目录后 `import score_papers`。

---

### Task 1: `get_scoring_rules()` 合并逻辑 + `DEFAULT_*` 常量

**Files:**
- Modify: `scripts/score_papers.py` (在 `CONFIG_PATH` 常量定义之后，新增常量和函数)
- Test: `tests/test_score_papers.py` (新建)

**Interfaces:**
- Produces: `get_scoring_rules(config: dict) -> dict` — 返回 `{"domains": list[dict], "novelty": dict, "evidence": dict, "reusability": dict, "penalty": dict}`。
- Produces: `DEFAULT_DOMAINS: list[dict]`, `DEFAULT_NOVELTY: dict`, `DEFAULT_EVIDENCE: dict`, `DEFAULT_REUSABILITY: dict`, `DEFAULT_PENALTY: dict` — 后续任务里 `*_score` 函数的默认值来源。

- [ ] **Step 1: 创建测试文件并写第一个失败测试**

创建 `tests/test_score_papers.py`：

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import score_papers  # noqa: E402


def test_get_scoring_rules_defaults_when_config_empty():
    result = score_papers.get_scoring_rules({})
    assert result["domains"] == score_papers.DEFAULT_DOMAINS
    assert result["novelty"] == score_papers.DEFAULT_NOVELTY
    assert result["evidence"] == score_papers.DEFAULT_EVIDENCE
    assert result["reusability"] == score_papers.DEFAULT_REUSABILITY
    assert result["penalty"] == score_papers.DEFAULT_PENALTY


def test_get_scoring_rules_field_level_override():
    custom_domains = [{"label": "Test", "weight": 5.0, "phrases": ["testphrase"]}]
    config = {"scoring_rules": {"domains": custom_domains}}
    result = score_papers.get_scoring_rules(config)
    assert result["domains"] == custom_domains
    # 其他字段没被用户覆盖，应保持默认值
    assert result["novelty"] == score_papers.DEFAULT_NOVELTY
    assert result["penalty"] == score_papers.DEFAULT_PENALTY
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_score_papers.py -v`
Expected: FAIL，报错 `AttributeError: module 'score_papers' has no attribute 'get_scoring_rules'`（或 `DEFAULT_DOMAINS` 不存在）。

- [ ] **Step 3: 在 `scripts/score_papers.py` 里新增常量和函数**

在文件顶部 `DEFAULT_MEMORY_PATH = DEFAULT_OUTPUT_DIR / "memory.json"` 这一行之后插入：

```python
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
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -v`
Expected: PASS（2 passed）

- [ ] **Step 5: Commit**

```bash
git add scripts/score_papers.py tests/test_score_papers.py
git commit -m "feat: add scoring_rules defaults and field-level config merge"
```

---

### Task 2: 重构 `domain_score()` 读取 `rules["domains"]`

**Files:**
- Modify: `scripts/score_papers.py:46-92`（原 `domain_score` 函数）
- Test: `tests/test_score_papers.py`

**Interfaces:**
- Consumes: `DEFAULT_DOMAINS`（Task 1 已定义）
- Produces: `domain_score(text: str, domains: list[dict]) -> tuple[float, list[str], str]`（新增 `domains` 形参，供 Task 7 的 `score_paper()` 调用）

- [ ] **Step 1: 写失败测试**

在 `tests/test_score_papers.py` 追加：

```python
def test_domain_score_single_domain_with_default_rules():
    text = "vision-language-action model for robot manipulation with real-time feedback"
    score, matched, primary = score_papers.domain_score(text, score_papers.DEFAULT_DOMAINS)
    assert score == 10.0
    assert matched == ["VLA/机器人", "实时/交互"]
    assert primary == "VLA/机器人"


def test_domain_score_custom_rules():
    custom_domains = [{"label": "Test", "weight": 5.0, "phrases": ["testphrase"]}]
    score, matched, primary = score_papers.domain_score("this has testphrase in it", custom_domains)
    assert score == 5.0
    assert matched == ["Test"]
    assert primary == "Test"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_score_papers.py -k domain_score -v`
Expected: FAIL，`TypeError: domain_score() missing 1 required positional argument: 'domains'`（当前函数签名是 `domain_score(text)`）。

- [ ] **Step 3: 修改 `domain_score()` 签名和函数体**

把原来的函数：

```python
def domain_score(text: str) -> tuple[float, list[str], str]:
    """User-interest fit. Returns score 0-10, matched domain labels, primary domain."""
    domains: list[tuple[str, float, list[str]]] = [
        ("VLA/机器人", 10.0, [...]),
        ...
    ]
    matched: list[str] = []
    best = 0.0
    primary = ""
    for label, weight, phrases in domains:
        c = count_any(text, phrases)
        ...
```

替换为：

```python
def domain_score(text: str, domains: list[dict[str, Any]]) -> tuple[float, list[str], str]:
    """User-interest fit. Returns score 0-10, matched domain labels, primary domain."""
    matched: list[str] = []
    best = 0.0
    primary = ""
    for d in domains:
        label, weight, phrases = d["label"], d["weight"], d["phrases"]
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
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -k domain_score -v`
Expected: PASS（2 passed）

- [ ] **Step 5: Commit**

```bash
git add scripts/score_papers.py tests/test_score_papers.py
git commit -m "feat: parameterize domain_score with configurable domains"
```

---

### Task 3: 重构 `novelty_score()` 读取 `rules["novelty"]`

**Files:**
- Modify: `scripts/score_papers.py:95-119`（原 `novelty_score` 函数）
- Test: `tests/test_score_papers.py`

**Interfaces:**
- Consumes: `DEFAULT_NOVELTY`（Task 1）
- Produces: `novelty_score(text: str, novelty: dict) -> tuple[float, list[str]]`（新增 `novelty` 形参）

- [ ] **Step 1: 写失败测试**

```python
def test_novelty_score_with_default_rules():
    text = "a unified pre-training framework with large-scale novel results and generalization"
    score, reasons = score_papers.novelty_score(text, score_papers.DEFAULT_NOVELTY)
    assert score == 5.05
    assert reasons == ["机制/范式信号×2", "范式/规模信号×3", "营销式新颖词×1(低权重)"]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_score_papers.py -k novelty_score -v`
Expected: FAIL，`TypeError: novelty_score() missing 1 required positional argument: 'novelty'`

- [ ] **Step 3: 修改 `novelty_score()` 签名和函数体**

替换为：

```python
def novelty_score(text: str, novelty: dict[str, Any]) -> tuple[float, list[str]]:
    """Mechanism/paradigm novelty, not marketing novelty."""
    strong = novelty["strong"]
    paradigm = novelty["paradigm"]
    weak_marketing = novelty["weak_marketing"]
    weights = novelty["weights"]
    reasons: list[str] = []
    score = 0.0
    c_strong = count_any(text, strong)
    c_para = count_any(text, paradigm)
    c_weak = count_any(text, weak_marketing)
    score += min(c_strong * weights["strong_per_hit"], weights["strong_cap"])
    score += min(c_para * weights["paradigm_per_hit"], weights["paradigm_cap"])
    score += min(c_weak * weights["weak_marketing_per_hit"], weights["weak_marketing_cap"])
    if c_strong:
        reasons.append(f"机制/范式信号×{c_strong}")
    if c_para:
        reasons.append(f"范式/规模信号×{c_para}")
    if c_weak:
        reasons.append(f"营销式新颖词×{c_weak}(低权重)")
    return round(min(score, 10.0), 2), reasons
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -k novelty_score -v`
Expected: PASS（1 passed）

- [ ] **Step 5: Commit**

```bash
git add scripts/score_papers.py tests/test_score_papers.py
git commit -m "feat: parameterize novelty_score with configurable rules"
```

---

### Task 4: 重构 `evidence_score()` 读取 `rules["evidence"]`

**Files:**
- Modify: `scripts/score_papers.py:122-138`（原 `evidence_score` 函数）
- Test: `tests/test_score_papers.py`

**Interfaces:**
- Consumes: `DEFAULT_EVIDENCE`（Task 1）
- Produces: `evidence_score(text: str, evidence: dict) -> tuple[float, list[str]]`（新增 `evidence` 形参）

- [ ] **Step 1: 写失败测试**

```python
def test_evidence_score_with_default_rules():
    text = "real-world experiments show state-of-the-art performance with 50 tasks and code available"
    score, reasons = score_papers.evidence_score(text, score_papers.DEFAULT_EVIDENCE)
    assert score == 5.5
    assert reasons == [
        "真实机器人/真实场景",
        "对比/消融/实验声明",
        "代码/项目可用",
        "摘要含具体规模/数字",
    ]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_score_papers.py -k evidence_score -v`
Expected: FAIL，`TypeError: evidence_score() missing 1 required positional argument: 'evidence'`

- [ ] **Step 3: 修改 `evidence_score()` 签名和函数体**

替换为：

```python
def evidence_score(text: str, evidence: dict[str, Any]) -> tuple[float, list[str]]:
    """Experiment/data credibility from abstract-level evidence."""
    reasons: list[str] = []
    score = 0.0
    for rule in evidence["rules"]:
        if has_any(text, rule["match"]):
            score += rule["score"]
            reasons.append(rule["reason"])
    numeric_pattern = evidence["numeric_pattern"]
    if re.search(numeric_pattern["regex"], text):
        score += numeric_pattern["score"]
        reasons.append(numeric_pattern["reason"])
    return round(min(score, 10.0), 2), reasons
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -k evidence_score -v`
Expected: PASS（1 passed）

- [ ] **Step 5: Commit**

```bash
git add scripts/score_papers.py tests/test_score_papers.py
git commit -m "feat: parameterize evidence_score with configurable rules"
```

---

### Task 5: 重构 `reusability_score()` 读取 `rules["reusability"]`

**Files:**
- Modify: `scripts/score_papers.py:141-157`（原 `reusability_score` 函数）
- Test: `tests/test_score_papers.py`

**Interfaces:**
- Consumes: `DEFAULT_REUSABILITY`（Task 1）
- Produces: `reusability_score(text: str, reusability: dict) -> tuple[float, list[str]]`（新增 `reusability` 形参）

- [ ] **Step 1: 写失败测试**

```python
def test_reusability_score_with_default_rules():
    text = "a unified framework enables zero-shot transfer to furniture assembly tasks"
    score, reasons = score_papers.reusability_score(text, score_papers.DEFAULT_REUSABILITY)
    assert score == 4.0
    assert reasons == ["可复用机制×4", "窄任务信号×1"]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_score_papers.py -k reusability_score -v`
Expected: FAIL，`TypeError: reusability_score() missing 1 required positional argument: 'reusability'`

- [ ] **Step 3: 修改 `reusability_score()` 签名和函数体**

替换为：

```python
def reusability_score(text: str, reusability: dict[str, Any]) -> tuple[float, list[str]]:
    """Whether the idea is reusable beyond one narrow setting."""
    reusable = reusability["reusable"]
    narrow = reusability["narrow"]
    weights = reusability["weights"]
    c = count_any(text, reusable)
    n = count_any(text, narrow)
    score = min(c * weights["reusable_per_hit"], weights["reusable_cap"]) - min(n * weights["narrow_per_hit"], weights["narrow_cap"])
    reasons = []
    if c:
        reasons.append(f"可复用机制×{c}")
    if n:
        reasons.append(f"窄任务信号×{n}")
    return round(max(0.0, min(score, 10.0)), 2), reasons
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -k reusability_score -v`
Expected: PASS（1 passed）

- [ ] **Step 5: Commit**

```bash
git add scripts/score_papers.py tests/test_score_papers.py
git commit -m "feat: parameterize reusability_score with configurable rules"
```

---

### Task 6: 重构 `penalty_score()` 读取 `rules["penalty"]`

**Files:**
- Modify: `scripts/score_papers.py:160-180`（原 `penalty_score` 函数）
- Test: `tests/test_score_papers.py`

**Interfaces:**
- Consumes: `DEFAULT_PENALTY`（Task 1）
- Produces: `penalty_score(text: str, primary_domain: str, penalty: dict) -> tuple[float, list[str]]`（新增 `penalty` 形参）

- [ ] **Step 1: 写失败测试**

```python
def test_penalty_score_with_default_rules_caps_at_six():
    # Note: "benchmarking methods" contains "method", which is a pure_benchmark
    # exception, so that rule does NOT fire even though "benchmarking" matches.
    text = "a survey of autonomous driving benchmarking methods for furniture assembly"
    score, reasons = score_papers.penalty_score(text, "", score_papers.DEFAULT_PENALTY)
    assert score == 6.0  # 4.0 + 1.0 + 1.0 + 0.8 = 6.8, capped to 6.0
    assert reasons == [
        "命中低兴趣/黑名单相邻方向",
        "核心方向弱",
        "综述/调研类降权",
        "偏单一应用",
    ]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_score_papers.py -k penalty_score -v`
Expected: FAIL，`TypeError: penalty_score() missing 1 required positional argument: 'penalty'`

- [ ] **Step 3: 修改 `penalty_score()` 签名和函数体**

替换为：

```python
def penalty_score(text: str, primary_domain: str, penalty: dict[str, Any]) -> tuple[float, list[str]]:
    """Subtract points for likely low-value papers."""
    total = 0.0
    reasons: list[str] = []

    weak_domains = penalty["weak_domains"]
    if has_any(text, weak_domains["keywords"]):
        total += weak_domains["score"]
        reasons.append(weak_domains["reason"])

    weak_primary = penalty["weak_primary_domain"]
    if primary_domain in weak_primary["domains"]:
        total += weak_primary["score"]
        reasons.append(weak_primary["reason"])

    survey = penalty["survey"]
    if has_any(text, survey["keywords"]):
        total += survey["score"]
        reasons.append(survey["reason"])

    vertical_app = penalty["vertical_app"]
    if has_any(text, vertical_app["keywords"]):
        total += vertical_app["score"]
        reasons.append(vertical_app["reason"])

    narrow_app = penalty["narrow_app"]
    if has_any(text, narrow_app["keywords"]) and not has_any(text, narrow_app["exceptions"]):
        total += narrow_app["score"]
        reasons.append(narrow_app["reason"])

    pure_benchmark = penalty["pure_benchmark"]
    if has_any(text, pure_benchmark["keywords"]) and not has_any(text, pure_benchmark["exceptions"]):
        total += pure_benchmark["score"]
        reasons.append(pure_benchmark["reason"])

    return round(min(total, 6.0), 2), reasons
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -k penalty_score -v`
Expected: PASS（1 passed）

- [ ] **Step 5: Commit**

```bash
git add scripts/score_papers.py tests/test_score_papers.py
git commit -m "feat: parameterize penalty_score with configurable rules"
```

---

### Task 7: 在 `score_paper()` 里接线 `get_scoring_rules()`，端到端回归测试

**Files:**
- Modify: `scripts/score_papers.py:183-245`（`score_paper()` 函数体，Task 1-6 已改的五个函数调用点）
- Test: `tests/test_score_papers.py`

**Interfaces:**
- Consumes: `get_scoring_rules`（Task 1）、`domain_score`/`novelty_score`/`evidence_score`/`reusability_score`/`penalty_score` 新签名（Task 2-6）
- Produces: `score_paper()` 对外接口保持不变（`score_paper(paper: dict, config: dict, memory: dict) -> dict | None`），仅内部实现改变。

- [ ] **Step 1: 写失败测试（端到端回归）**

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

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_score_papers.py -k end_to_end -v`
Expected: FAIL —— 此时 `score_paper()` 内部仍以旧方式调用 `domain_score(text)` 等（缺少 `rules` 参数），会抛 `TypeError`。

- [ ] **Step 3: 修改 `score_paper()` 内部调用**

把：

```python
    interest, domains, primary = domain_score(text)
    novelty, novelty_reasons = novelty_score(text)
    evidence, evidence_reasons = evidence_score(text)
    reuse, reuse_reasons = reusability_score(text)
    penalty, penalty_reasons = penalty_score(text, primary)
```

替换为：

```python
    rules = get_scoring_rules(config)
    interest, domains, primary = domain_score(text, rules["domains"])
    novelty, novelty_reasons = novelty_score(text, rules["novelty"])
    evidence, evidence_reasons = evidence_score(text, rules["evidence"])
    reuse, reuse_reasons = reusability_score(text, rules["reusability"])
    penalty, penalty_reasons = penalty_score(text, primary, rules["penalty"])
```

- [ ] **Step 4: 运行全部测试确认通过**

Run: `python -m pytest tests/test_score_papers.py -v`
Expected: PASS（全部用例通过，包括 Task 1-7 累计的所有测试）

- [ ] **Step 5: Commit**

```bash
git add scripts/score_papers.py tests/test_score_papers.py
git commit -m "feat: wire get_scoring_rules into score_paper for end-to-end config support"
```

---

### Task 8: 更新 `examples/config.example.yaml`

**Files:**
- Modify: `examples/config.example.yaml`（在文件末尾追加 `scoring_rules` 块）

**Interfaces:**
- Consumes: 无（纯配置文件）
- Produces: 供新用户复制到 `~/scripts/paper-daily/config.yaml` 的可编辑默认配置。

- [ ] **Step 1: 在文件末尾追加 `scoring_rules` 块**

在 `examples/config.example.yaml` 末尾（`llm:` 块之后）追加：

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

- [ ] **Step 2: 验证 YAML 可解析**

Run: `python -c "import yaml, pathlib; yaml.safe_load(pathlib.Path('examples/config.example.yaml').read_text(encoding='utf-8')); print('ok')"`
Expected: 输出 `ok`，无异常。

- [ ] **Step 3: 验证内容与 `DEFAULT_*` 常量逐字段一致**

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
git commit -m "docs: add scoring_rules block to config example"
```

---

### Task 9: 更新 `SKILL.md` 和 `README.md` 说明

**Files:**
- Modify: `SKILL.md`（"Scoring System" 一节，约第 88-116 行）
- Modify: `README.md`（"Configure" 一节，约第 65-80 行）

**Interfaces:**
- Consumes: 无
- Produces: 无（纯文档）

- [ ] **Step 1: 修改 `SKILL.md` 的 "Scoring System" 一节**

找到这一段（`SKILL.md` 第 116 行附近）：

```markdown
Every scored paper should include `score_reasons` so rankings can be audited.
```

在其后追加一段：

```markdown

All domain labels, novelty/evidence/reusability keyword lists, and penalty
rules used above live under `scoring_rules` in `config.yaml` (see
`examples/config.example.yaml` for the fully commented default). Editing
`config.yaml` is enough to retarget this skill at a different research
area — no changes to `score_papers.py` are needed. Missing fields fall back
to the script's built-in defaults, so existing `config.yaml` files keep
working unchanged after upgrading.
```

- [ ] **Step 2: 修改 `README.md` 的 "Configure" 一节**

找到这一段（`README.md` 第 79 行附近）：

```markdown
- `scoring_v2`: ranking weights.
```

改为：

```markdown
- `scoring_v2`: ranking weights.
- `scoring_rules`: the domain labels and novelty/evidence/reusability/penalty
  keyword lists used to compute those weights — edit this to retarget the
  skill at a different research area without touching Python code. See
  `examples/config.example.yaml` for the fully commented default.
```

- [ ] **Step 3: 验证文档改动**

Run: `grep -n "scoring_rules" SKILL.md README.md`
Expected: 两个文件里都能找到刚才新增的 `scoring_rules` 引用。

- [ ] **Step 4: Commit**

```bash
git add SKILL.md README.md
git commit -m "docs: document scoring_rules customization in SKILL.md and README.md"
```

---

## Post-Plan Verification

全部任务完成后，运行完整测试套件确认没有回归：

```bash
python -m pytest tests/test_score_papers.py -v
```

Expected: 全部测试通过（Task 1-7 累计约 10 个测试用例）。
