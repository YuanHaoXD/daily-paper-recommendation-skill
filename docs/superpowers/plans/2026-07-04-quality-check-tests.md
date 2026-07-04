# quality_check.py 测试覆盖 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给零测试覆盖的 `scripts/quality_check.py`（论文报告质量门禁）补上完整测试：`check_file()` 每个检查分支各一个用例，`main()` 的 CLI 退出码/`--soft` 行为各一个用例。

**Architecture:** 新建 `tests/test_quality_check.py`，风格与现有 `tests/test_score_papers.py`/`tests/test_fetch_papers.py` 一致。构造报告文本时直接引用 `quality_check.REQUIRED_HEADINGS`/`quality_check.BAD_TOP_HEADINGS`（而不是在测试文件里重新打一遍中文字符串），避免转录错误，也让测试在这些常量以后调整时能保持同步。

**Tech Stack:** Python 3.13，pytest（已有）。不引入新依赖，不修改 `quality_check.py` 本身的任何逻辑。

## Global Constraints

- 只新建测试文件，不修改 `scripts/quality_check.py` 的任何一行。
- 这台机器 pytest 默认临时目录有权限问题（和代码无关），所有 `pytest` 命令都要带 `--basetemp=".pytest_tmp"`，提交前用 `rm -rf .pytest_tmp` 删除。
- 本计划所有测试期望值（问题文案、字符数、退出码）都已经用真实的 `quality_check.py` 代码实际跑过验证，不是手算猜测的。

---

## File Structure

- **Create `tests/test_quality_check.py`**：覆盖 `check_file()` 的 7 个用例（6 个失败分支 + 1 个黄金路径）和 `main()` 的 3 个用例（全部通过、混合失败不带 `--soft`、混合失败带 `--soft`）。

---

### Task 1: `tests/test_quality_check.py` 完整测试覆盖

**Files:**
- Create: `tests/test_quality_check.py`

**Interfaces:**
- Consumes: `quality_check.check_file(path: Path) -> tuple[bool, list[str]]`、`quality_check.main() -> int`、`quality_check.REQUIRED_HEADINGS: list[str]`、`quality_check.BAD_TOP_HEADINGS: list[str]`（均已存在于 `scripts/quality_check.py`，本任务不修改它们）
- Produces: 无新代码接口，纯测试

- [ ] **Step 1: 创建测试文件，写第一批失败测试（黄金路径 + 缺标题）**

创建 `tests/test_quality_check.py`：

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import quality_check as qc  # noqa: E402

FILLER = "这是这一节的正文内容，需要足够长来撑起总字数要求。" * 8


def build_report(
    omit_heading_index: int | None = None,
    extra_top_text: str = "",
    formula_pairs: int = 0,
    include_judgement: bool = True,
    include_credibility: bool = True,
) -> str:
    """Build a synthetic readable-report body for testing check_file()."""
    parts: list[str] = [extra_top_text] if extra_top_text else []
    for i, heading in enumerate(qc.REQUIRED_HEADINGS):
        if i == omit_heading_index:
            continue
        parts.append(heading)
        parts.append(FILLER)
    if include_judgement:
        parts.append("阅读建议：这篇论文属于必读。")
    if include_credibility:
        parts.append("可信度与局限：本节讨论可信度和局限。")
    if formula_pairs:
        parts.append("$$x=1$$ " * formula_pairs)
    return "\n\n".join(parts)


def test_check_file_golden_path_passes(tmp_path):
    path = tmp_path / "report.md"
    path.write_text(build_report(), encoding="utf-8")

    ok, problems = qc.check_file(path)

    assert ok is True
    assert problems == []


def test_check_file_flags_missing_heading(tmp_path):
    path = tmp_path / "report.md"
    path.write_text(build_report(omit_heading_index=1), encoding="utf-8")

    ok, problems = qc.check_file(path)

    assert ok is False
    assert f"missing heading: {qc.REQUIRED_HEADINGS[1]}" in problems
```

- [ ] **Step 2: 运行测试确认通过（这两个测的是已存在的行为，不需要先看到失败）**

Run: `python -m pytest tests/test_quality_check.py -v --basetemp=".pytest_tmp"`
Expected: PASS（2 passed）——因为 `quality_check.py` 本身逻辑已经存在且不变，这两个测试从一开始就该通过，不存在"先写会失败的测试"这一步（没有产品代码要写）。

- [ ] **Step 3: 追加剩余 `check_file()` 分支测试**

在 `tests/test_quality_check.py` 末尾追加：

```python
def test_check_file_flags_old_dump_style_heading_near_top(tmp_path):
    path = tmp_path / "report.md"
    path.write_text(build_report(extra_top_text=qc.BAD_TOP_HEADINGS[0]), encoding="utf-8")

    ok, problems = qc.check_file(path)

    assert ok is False
    assert f"old dump-style heading near top: {qc.BAD_TOP_HEADINGS[0]}" in problems


def test_check_file_flags_too_many_formulas(tmp_path):
    path = tmp_path / "report.md"
    path.write_text(build_report(formula_pairs=4), encoding="utf-8")

    ok, problems = qc.check_file(path)

    assert ok is False
    assert "too many displayed formulas: 4 > 3" in problems


def test_check_file_flags_missing_reading_judgement(tmp_path):
    path = tmp_path / "report.md"
    path.write_text(build_report(include_judgement=False), encoding="utf-8")

    ok, problems = qc.check_file(path)

    assert ok is False
    assert "missing reading judgement: 必读/可读/跳读/暂不推荐" in problems


def test_check_file_flags_missing_credibility_judgement(tmp_path):
    # REQUIRED_HEADINGS[7] ("## 可信度与局限") itself contains the required
    # words, so omitting it is the only way to trigger this check; it also
    # triggers a missing-heading problem for the same heading, which is fine.
    path = tmp_path / "report.md"
    path.write_text(
        build_report(omit_heading_index=7, include_credibility=False), encoding="utf-8"
    )

    ok, problems = qc.check_file(path)

    assert ok is False
    assert "missing credibility/limitation judgement" in problems


def test_check_file_flags_report_too_short(tmp_path):
    path = tmp_path / "report.md"
    path.write_text("too short", encoding="utf-8")

    ok, problems = qc.check_file(path)

    assert ok is False
    assert "report too short: 9 chars" in problems
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_quality_check.py -v --basetemp=".pytest_tmp"`
Expected: PASS（7 passed）

- [ ] **Step 5: 追加 `main()` 的 CLI 行为测试**

在 `tests/test_quality_check.py` 末尾追加：

```python
def test_main_returns_zero_when_all_reports_pass(tmp_path, monkeypatch):
    good_path = tmp_path / "good.md"
    good_path.write_text(build_report(), encoding="utf-8")

    monkeypatch.setattr(sys, "argv", ["quality_check.py", str(good_path)])

    assert qc.main() == 0


def test_main_returns_one_when_a_report_fails_without_soft(tmp_path, monkeypatch):
    good_path = tmp_path / "good.md"
    good_path.write_text(build_report(), encoding="utf-8")
    bad_path = tmp_path / "bad.md"
    bad_path.write_text("too short", encoding="utf-8")

    monkeypatch.setattr(sys, "argv", ["quality_check.py", str(good_path), str(bad_path)])

    assert qc.main() == 1


def test_main_returns_zero_when_a_report_fails_with_soft_flag(tmp_path, monkeypatch):
    good_path = tmp_path / "good.md"
    good_path.write_text(build_report(), encoding="utf-8")
    bad_path = tmp_path / "bad.md"
    bad_path.write_text("too short", encoding="utf-8")

    monkeypatch.setattr(
        sys, "argv", ["quality_check.py", str(good_path), str(bad_path), "--soft"]
    )

    assert qc.main() == 0
```

- [ ] **Step 6: 运行全部测试确认通过**

Run: `python -m pytest tests/test_quality_check.py -v --basetemp=".pytest_tmp"`
Expected: PASS（10 passed）

- [ ] **Step 7: 运行整个仓库的测试套件确认无回归**

Run: `python -m pytest tests/ -v --basetemp=".pytest_tmp"`
Expected: PASS（`test_quality_check.py` 10 个 + 之前阶段累计的 20 个，共 30 个）

- [ ] **Step 8: Commit**

```bash
rm -rf .pytest_tmp
git add tests/test_quality_check.py
git commit -m "test: add full coverage for quality_check.py's check_file() and main()"
```

---

## Post-Plan Verification

```bash
python -m pytest tests/ -v --basetemp=".pytest_tmp"
rm -rf .pytest_tmp
```

Expected: 全部 30 个测试通过。
