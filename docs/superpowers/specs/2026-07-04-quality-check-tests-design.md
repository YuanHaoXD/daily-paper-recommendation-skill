# quality_check.py 测试覆盖设计（第四阶段）

## 背景

`scripts/quality_check.py` 是论文深度解读报告的质量门禁：SKILL.md 明确要求"每篇精选论文的 readable 报告必须通过 `quality_check.py`（或修订一次）"。目前这个文件零测试覆盖，尽管它是纯逻辑代码（只读文件、正则匹配、字符串查找，不涉及网络），测试成本很低。

## 目标

- 给 `check_file()` 的每个检查分支各写一个失败用例，加一个全部满足条件的"黄金路径"用例。
- 给 `main()` 的 CLI 行为写测试：多路径混合成功/失败时的退出码，以及 `--soft` 标志的效果。
- 不修改 `quality_check.py` 本身的任何逻辑——这是纯粹的补测试。

## 非目标

- 不改动 `check_file()` 的判定规则（比如公式数上限、字数下限），只测试现有行为。
- 不给 `paddleocr_vl.py`/`mineru.py` 补测试——这两个是可选的、需要 token 的 OCR API 客户端，本阶段不涉及。
- 不引入 CI/GitHub Actions——本阶段只加测试文件本身。

## 设计细节

新建 `tests/test_quality_check.py`，风格与现有 `tests/test_score_papers.py`/`tests/test_fetch_papers.py` 一致（`sys.path.insert` 引入 `scripts/` 目录后 `import quality_check`）。

### `check_file()` 分支测试

`check_file(path: Path) -> tuple[bool, list[str]]` 读取 markdown 文件内容并检查：

1. **缺必需标题**：`REQUIRED_HEADINGS` 里 10 个标题，构造一份缺其中一个的报告，断言 `problems` 里出现对应的 `"missing heading: ..."`。
2. **命中旧版 dump 式标题**：`BAD_TOP_HEADINGS` 里的标题出现在文本前 80 行内，断言出现 `"old dump-style heading near top: ..."`。
3. **公式数超限**：构造一份含 4 对 `$$...$$` 的报告，断言出现 `"too many displayed formulas: 4 > 3"`。
4. **缺阅读判断词**：报告里不含"必读/可读/跳读/暂不推荐"任何一个，断言出现对应 problem。
5. **缺可信度/局限词**：报告里同时不含"可信度"和"局限"，断言出现对应 problem。
6. **报告太短**：构造一份短于 1800 字符的报告（哪怕包含所有必需标题），断言出现 `"report too short: ..."`。
7. **黄金路径**：构造一份满足全部条件的报告（10 个必需标题、无旧式标题、≤3 个公式、含判断词、含可信度/局限词、≥1800 字符），断言 `ok=True` 且 `problems == []`。

### `main()` CLI 测试

用 `tmp_path` 创建若干测试文件，`monkeypatch.setattr(sys, "argv", [...])` 调用 `quality_check.main()`：

1. **全部通过**：多个路径都是黄金路径报告，断言返回码为 `0`。
2. **有失败且不带 `--soft`**：至少一个路径不满足条件，断言返回码为 `1`。
3. **有失败但带 `--soft`**：同上但加 `--soft` 参数，断言返回码为 `0`（即使有失败也不阻塞）。

## 验证方式

`python -m pytest tests/test_quality_check.py -v --basetemp=".pytest_tmp"`，全部通过；再跑一次 `tests/` 全量确认无回归。

## 文件改动清单

- `tests/test_quality_check.py`（新建）：覆盖上述所有用例。
