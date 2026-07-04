# 抓取健壮性改进设计（第三阶段）

## 背景

`scripts/fetch_papers.py` 从 arXiv、HuggingFace Daily Papers、Papers with Code 三个源抓取论文。实测发现：

1. **Papers with Code 源已失效。** `https://paperswithcode.com/api/v1/papers/...` 现在直接 302 重定向到 `https://huggingface.co/papers/trending`，返回 HTML 而非 JSON。当前代码里 `fetch_papers_with_code()` 会在 `json.loads()` 时抛异常，被外层 `except Exception` 吞掉，只打印一行 `[PwC] 失败: ...` 然后返回空列表——这个源实际上已经长期悄悄失效，用户毫无察觉。
2. **HuggingFace 抓取没有日期过滤。** `fetch_huggingface_papers()` 硬编码只取接口返回结果的前 30 条（`data[:30]`），不检查发布日期。实测该接口一次最多返回约 50 条、跨度可达一两周，直接截取前 30 条既可能漏掉当天的论文（如果当天排在 30 名之后），也可能混入超出 `days_back` 窗口的旧论文。
3. **没有重试机制，单次网络抖动会让某个源整体失败且不可见。** 当前每个源的抓取用 `try/except Exception` 包裹，失败只打印一行到 stdout，`main()` 里没有把"某个源失败了"这件事传递到最终输出，cron 跑完用户完全看不到降级情况。

## 目标

- 删除已失效的 Papers with Code 源（函数、调用点、相关配置字段）。
- `fetch_huggingface_papers()` 改为按 `days_back` 过滤 `publishedAt` 日期（复用与 arXiv 相同的窗口语义），不再做无关日期的硬编码数量截断。
- 为 HTTP 请求增加简单的重试机制（失败重试 2 次，指数退避），arXiv 按分类的抓取循环和 HuggingFace 抓取都复用同一个重试 helper。
- 抓取结束后额外写一份 `fetch_report_YYYY-MM-DD.json`，记录每个源的状态（成功/失败、拿到的论文数、失败时的错误信息），让降级情况在 cron 流程的最终输出里可见，而不是只打印在脚本执行时的 stdout 里。

## 非目标

- 不新增替代 Papers with Code 的论文源——HuggingFace Daily Papers 已经覆盖类似的"热门论文"定位（且 PwC 现在本身就重定向到 HF），不属于本阶段范围。
- 不给重试次数/退避时间做成 `config.yaml` 里的可配置项——这是内部实现细节，硬编码常量足够（YAGNI，遵循第一阶段"不做不必要的 schema 校验/配置化"的判断）。
- 不改变 `score_papers.py`、`build_overview_input.py` 或任何下游脚本的逻辑，只改 `fetch_papers.py` 本身和它的输出文件。

## 设计细节

### 1. 删除 Papers with Code

删除 `fetch_papers_with_code()` 函数、`main()` 里 `if fetch_config.get("include_papers_with_code", True): all_papers.extend(fetch_papers_with_code())` 这一段调用，以及 `examples/config.example.yaml` 里 `fetch.include_papers_with_code` 字段。`SKILL.md`/`README.md` 里提到"arXiv, Hugging Face Daily Papers, and Papers with Code"三源的地方，改为只提 arXiv 和 HuggingFace 两源。

### 2. HuggingFace 抓取加日期过滤

`fetch_huggingface_papers()` 新增 `days_back` 参数（和 `fetch_arxiv_papers` 保持一致的语义：`since_date = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y%m%d")`）。遍历接口返回的全部条目（不再硬编码 `[:30]`），用条目的 `publishedAt` 字段（取前 10 位 `YYYY-MM-DD` 转成 `YYYYMMDD` 后比较）过滤掉早于 `since_date` 的论文，其余全部保留。`main()` 调用处传入 `fetch_config.get("days_back", 2)`，和调用 `fetch_arxiv_papers` 时用的是同一个配置值。

### 3. 重试机制

新增一个模块级 helper：

```python
def fetch_url_with_retry(url: str, headers: dict, max_retries: int = 2, timeout: int = 30) -> bytes:
    """GET a URL with up to max_retries retries on network/timeout errors, exponential backoff (1s, 2s, ...)."""
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read()
        except Exception as e:
            last_error = e
            if attempt < max_retries:
                time.sleep(2 ** attempt)
    raise last_error
```

`fetch_arxiv_papers()`（按分类循环里的请求）和 `fetch_huggingface_papers()` 都改用这个 helper 发请求，而不是各自直接调用 `urllib.request.urlopen`。外层 `try/except` 仍然保留，用于捕获重试耗尽后抛出的最终异常（以及 JSON 解析失败等非网络错误），行为上不改变"单个源失败不影响其他源"这一既有设计，只是把"网络抖动一次就放弃"改成"重试 2 次都失败才放弃"。

### 4. 失败可见性：`fetch_report_YYYY-MM-DD.json`

`main()` 在抓取每个源时记录一个状态字典，抓取全部完成后写入 `fetch_report_{today}.json`（与 `raw_{today}.json` 同目录），内容示例：

```json
{
  "date": "2026-07-04",
  "sources": {
    "arxiv": {"status": "ok", "count": 187, "categories_failed": []},
    "huggingface": {"status": "failed", "count": 0, "error": "HTTPError: 503 Service Unavailable"}
  }
}
```

`arxiv` 因为是按分类循环抓取的，`categories_failed` 记录具体哪些分类失败了（其余分类成功的论文仍然计入 `raw_*.json`），而不是把整个 arXiv 源标记为非黑即白的成功/失败。`huggingface` 只有一个请求，状态就是简单的 `ok`/`failed`。

`SKILL.md` 的 Hermes Cron 步骤和 Verification Checklist 里补充一句：读取 `fetch_report_YYYY-MM-DD.json`，如果有源失败，在最终回复里明确告知用户（而不是让用户误以为今天的推荐覆盖了所有源）。

## 验证方式

- 用 mock 的 HTTP 响应（或者直接对着已抓取的历史 `raw_*.json` 反推）测试 `fetch_huggingface_papers()` 的日期过滤逻辑：构造几条不同 `publishedAt` 的假数据，断言只有窗口内的被保留。
- 测试 `fetch_url_with_retry()`：mock 一个先失败 N 次再成功的请求，断言重试次数符合预期；mock 一个持续失败的请求，断言重试耗尽后抛出原始异常。
- 测试 `main()` 写出的 `fetch_report_{date}.json` 结构：某个源抛异常时，报告里该源状态为 `failed` 且带 `error` 字段；正常时状态为 `ok` 且 `count` 等于该源贡献的论文数。
- 不新增依赖（继续只用标准库 `urllib`/`json`/`time` + 已有的 `pyyaml`）。

## 文件改动清单

- `scripts/fetch_papers.py`：删除 `fetch_papers_with_code()`；`fetch_huggingface_papers()` 加日期过滤；新增 `fetch_url_with_retry()`；`main()` 记录并写出 `fetch_report_*.json`。
- `tests/test_fetch_papers.py`（新建）：覆盖上述"验证方式"里列的测试。
- `examples/config.example.yaml`：删除 `fetch.include_papers_with_code` 字段。
- `SKILL.md` / `README.md`：三源改为两源的表述；提及 `fetch_report_YYYY-MM-DD.json` 及其在 cron 流程/Verification Checklist 里的用途。
