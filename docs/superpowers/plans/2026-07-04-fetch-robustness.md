# 抓取健壮性改进 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 `scripts/fetch_papers.py` 更健壮：删除已确认失效的 Papers with Code 源，修复 HuggingFace 抓取的日期过滤缺失，给网络请求加重试，并把每个源的成功/失败状态写进 `fetch_report_YYYY-MM-DD.json`，让降级情况在 cron 流程里可见。

**Architecture:** 新增一个通用的 `fetch_url_with_retry()` helper（失败重试 2 次，指数退避），`fetch_arxiv_papers()` 和 `fetch_huggingface_papers()` 都改用它发请求。`fetch_arxiv_papers()` 新增一个可选的 `failed_categories` 输出参数（不改变原有返回值类型，保持向后兼容）；`fetch_huggingface_papers()` 新增 `days_back` 参数做日期过滤，且不再在函数内部吞掉异常，改为在 `main()` 的调用点用 `try/except` 捕获并记录状态。`main()` 最终把两个源的状态汇总写成 `fetch_report_{date}.json`。

**Tech Stack:** Python 3.13 标准库（`urllib`/`json`/`time`/`xml.etree.ElementTree`），pytest（已有）。不引入新依赖。

## Global Constraints

- Papers with Code 源已实测确认失效（`https://paperswithcode.com/api/v1/papers/...` 现在 302 重定向到 `https://huggingface.co/papers/trending`，返回 HTML 不是 JSON），本计划删除它，不新增替代源。
- 不给重试次数/退避时间做成 `config.yaml` 可配置项——保持硬编码常量（`max_retries=2`，退避 `2**attempt` 秒），这是内部实现细节。
- 不改变 `score_papers.py`、`build_overview_input.py` 或任何下游脚本的逻辑，只改 `scripts/fetch_papers.py` 及其输出。
- 每个任务完成后，`scripts/fetch_papers.py` 必须保持可运行、不引入静默的数据损坏（比如把 tuple 错误地塞进本该是纯 dict 列表的 `all_papers`）——涉及函数签名变化时，优先用带默认值的可选参数保持调用点向后兼容，而不是改变返回值类型。

---

## File Structure

- **Modify `scripts/fetch_papers.py`**：新增 `fetch_url_with_retry()`；`fetch_arxiv_papers()` 改用重试 helper + 新增可选 `failed_categories` 参数；`fetch_huggingface_papers()` 加 `days_back` 过滤、改用重试 helper、不再内部吞异常；删除 `fetch_papers_with_code()`；`main()` 汇总状态并写 `fetch_report_*.json`。
- **Create `tests/test_fetch_papers.py`**：覆盖以上所有改动，全部用 `monkeypatch` 模拟网络请求，不发真实请求。
- **Modify `examples/config.example.yaml`**：删除 `fetch.include_papers_with_code` 字段。
- **Modify `SKILL.md` / `README.md`**：三源改两源的表述；提及 `fetch_report_YYYY-MM-DD.json`。

---

### Task 1: `fetch_url_with_retry()` 重试 helper

**Files:**
- Modify: `scripts/fetch_papers.py`（在 `load_config()` 之后、`fetch_arxiv_papers()` 之前新增函数）
- Test: `tests/test_fetch_papers.py`（新建）

**Interfaces:**
- Produces: `fetch_url_with_retry(url: str, headers: dict, max_retries: int = 2, timeout: int = 30) -> bytes`，供 Task 2（`fetch_arxiv_papers`）和 Task 3（`fetch_huggingface_papers`）调用。

- [ ] **Step 1: 创建测试文件并写第一个失败测试**

创建 `tests/test_fetch_papers.py`：

```python
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import fetch_papers  # noqa: E402


def test_fetch_url_with_retry_succeeds_after_transient_failures(monkeypatch):
    monkeypatch.setattr(fetch_papers.time, "sleep", lambda s: None)
    call_count = {"n": 0}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"ok-response"

    def fake_urlopen(req, timeout=30):
        call_count["n"] += 1
        if call_count["n"] < 3:
            raise TimeoutError("simulated timeout")
        return FakeResponse()

    monkeypatch.setattr(fetch_papers.urllib.request, "urlopen", fake_urlopen)

    result = fetch_papers.fetch_url_with_retry(
        "http://example.com", headers={"User-Agent": "test"}, max_retries=2
    )

    assert result == b"ok-response"
    assert call_count["n"] == 3


def test_fetch_url_with_retry_raises_after_exhausting_retries(monkeypatch):
    monkeypatch.setattr(fetch_papers.time, "sleep", lambda s: None)

    def always_fail(req, timeout=30):
        raise TimeoutError("simulated timeout")

    monkeypatch.setattr(fetch_papers.urllib.request, "urlopen", always_fail)

    with pytest.raises(TimeoutError):
        fetch_papers.fetch_url_with_retry(
            "http://example.com", headers={"User-Agent": "test"}, max_retries=2
        )
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_fetch_papers.py -v --basetemp=".pytest_tmp"`
Expected: FAIL — `AttributeError: module 'fetch_papers' has no attribute 'fetch_url_with_retry'`

（这台机器上 pytest 默认的 tmp 目录有权限问题，跟代码无关；后续所有 Run 命令都带上 `--basetemp=".pytest_tmp"`，用完记得 `rm -rf .pytest_tmp`。）

- [ ] **Step 3: 在 `scripts/fetch_papers.py` 里新增 `fetch_url_with_retry()`**

在 `load_config()` 函数定义之后、`fetch_arxiv_papers()` 函数定义之前插入：

```python
def fetch_url_with_retry(url: str, headers: dict, max_retries: int = 2, timeout: int = 30) -> bytes:
    """GET a URL with up to max_retries retries on failure, exponential backoff (1s, 2s, ...)."""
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

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_fetch_papers.py -v --basetemp=".pytest_tmp"`
Expected: PASS（2 passed）

- [ ] **Step 5: Commit**

```bash
rm -rf .pytest_tmp
git add scripts/fetch_papers.py tests/test_fetch_papers.py
git commit -m "feat: add fetch_url_with_retry helper with exponential backoff"
```

---

### Task 2: `fetch_arxiv_papers()` 改用重试 helper，新增可选 `failed_categories` 参数

**Files:**
- Modify: `scripts/fetch_papers.py:22-71`（原 `fetch_arxiv_papers` 函数）
- Test: `tests/test_fetch_papers.py`

**Interfaces:**
- Consumes: `fetch_url_with_retry`（Task 1）
- Produces: `fetch_arxiv_papers(categories, days_back=2, max_per_category=50, failed_categories: list | None = None) -> list[dict]`。返回值类型不变（仍是 `list[dict]`），只是新增一个可选的输出参数——不传时行为和现在完全一样，`main()` 调用点不需要改动。Task 5 会传入一个列表来收集失败的分类。

- [ ] **Step 1: 写失败测试**

在 `tests/test_fetch_papers.py` 追加：

```python
ARXIV_XML_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/{arxiv_id}</id>
    <published>{published}</published>
    <title>{title}</title>
    <summary>{summary}</summary>
    <author><name>Test Author</name></author>
    <category term="cs.CV"/>
  </entry>
</feed>"""


def test_fetch_arxiv_papers_continues_after_one_category_fails(monkeypatch):
    monkeypatch.setattr(fetch_papers.time, "sleep", lambda s: None)
    published = datetime.utcnow().strftime("%Y-%m-%dT00:00:00Z")
    good_xml = ARXIV_XML_TEMPLATE.format(
        arxiv_id="2607.00001v1", published=published, title="Good Paper", summary="abstract text"
    )

    def fake_fetch(url, headers, max_retries=2, timeout=30):
        if "cs.CV" in url:
            return good_xml.encode("utf-8")
        raise TimeoutError("simulated failure")

    monkeypatch.setattr(fetch_papers, "fetch_url_with_retry", fake_fetch)

    failed = []
    papers = fetch_papers.fetch_arxiv_papers(["cs.CV", "cs.RO"], days_back=2, failed_categories=failed)

    assert len(papers) == 1
    assert papers[0]["id"] == "2607.00001v1"
    assert failed == ["cs.RO"]


def test_fetch_arxiv_papers_works_without_failed_categories_arg(monkeypatch):
    monkeypatch.setattr(fetch_papers.time, "sleep", lambda s: None)

    def always_fail(url, headers, max_retries=2, timeout=30):
        raise TimeoutError("simulated failure")

    monkeypatch.setattr(fetch_papers, "fetch_url_with_retry", always_fail)

    papers = fetch_papers.fetch_arxiv_papers(["cs.CV"], days_back=2)

    assert papers == []
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_fetch_papers.py -v --basetemp=".pytest_tmp"`
Expected: FAIL — `fetch_arxiv_papers()` 目前直接调用 `urllib.request.urlopen`，不读 `fetch_papers.fetch_url_with_retry`，所以 mock 不会生效；且当前函数签名没有 `failed_categories` 参数，会报 `TypeError: fetch_arxiv_papers() got an unexpected keyword argument 'failed_categories'`。

- [ ] **Step 3: 修改 `fetch_arxiv_papers()`**

把：

```python
def fetch_arxiv_papers(categories, days_back=2, max_per_category=50):
    """arXiv API 抓取"""
    papers = []
    since_date = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y%m%d")
    
    for cat in categories:
        base_url = "http://export.arxiv.org/api/query"
        params = {
            "search_query": f"cat:{cat}",
            "start": 0,
            "max_results": max_per_category,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        url = f"{base_url}?{urllib.parse.urlencode(params)}"
        
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "PaperDaily/1.0"})
            with urllib.request.urlopen(req, timeout=30) as response:
                xml_data = response.read().decode("utf-8")
            
            ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
            root = ET.fromstring(xml_data)
            
            for entry in root.findall("atom:entry", ns):
                arxiv_id = entry.find("atom:id", ns).text.strip().split("/abs/")[-1]
                pub_date = entry.find("atom:published", ns).text.strip()[:10].replace("-", "")
                
                if pub_date < since_date:
                    continue
                
                paper = {
                    "id": arxiv_id,
                    "title": entry.find("atom:title", ns).text.strip().replace("\n", " "),
                    "abstract": entry.find("atom:summary", ns).text.strip().replace("\n", " "),
                    "published": entry.find("atom:published", ns).text.strip(),
                    "authors": [a.find("atom:name", ns).text.strip() for a in entry.findall("atom:author", ns)],
                    "categories": [c.get("term") for c in entry.findall("atom:category", ns)],
                    "link": f"https://arxiv.org/abs/{arxiv_id}",
                    "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}.pdf",
                    "source": "arxiv",
                }
                papers.append(paper)
            
        except Exception as e:
            print(f"[arXiv] {cat} 失败: {e}")
        
        time.sleep(0.5)
    
    return papers
```

替换为：

```python
def fetch_arxiv_papers(categories, days_back=2, max_per_category=50, failed_categories: list | None = None):
    """arXiv API 抓取"""
    papers = []
    since_date = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y%m%d")

    for cat in categories:
        base_url = "http://export.arxiv.org/api/query"
        params = {
            "search_query": f"cat:{cat}",
            "start": 0,
            "max_results": max_per_category,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        url = f"{base_url}?{urllib.parse.urlencode(params)}"

        try:
            xml_data = fetch_url_with_retry(url, headers={"User-Agent": "PaperDaily/1.0"}).decode("utf-8")

            ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
            root = ET.fromstring(xml_data)

            for entry in root.findall("atom:entry", ns):
                arxiv_id = entry.find("atom:id", ns).text.strip().split("/abs/")[-1]
                pub_date = entry.find("atom:published", ns).text.strip()[:10].replace("-", "")

                if pub_date < since_date:
                    continue

                paper = {
                    "id": arxiv_id,
                    "title": entry.find("atom:title", ns).text.strip().replace("\n", " "),
                    "abstract": entry.find("atom:summary", ns).text.strip().replace("\n", " "),
                    "published": entry.find("atom:published", ns).text.strip(),
                    "authors": [a.find("atom:name", ns).text.strip() for a in entry.findall("atom:author", ns)],
                    "categories": [c.get("term") for c in entry.findall("atom:category", ns)],
                    "link": f"https://arxiv.org/abs/{arxiv_id}",
                    "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}.pdf",
                    "source": "arxiv",
                }
                papers.append(paper)

        except Exception as e:
            print(f"[arXiv] {cat} 失败: {e}")
            if failed_categories is not None:
                failed_categories.append(cat)

        time.sleep(0.5)

    return papers
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_fetch_papers.py -v --basetemp=".pytest_tmp"`
Expected: PASS（4 passed）

- [ ] **Step 5: Commit**

```bash
rm -rf .pytest_tmp
git add scripts/fetch_papers.py tests/test_fetch_papers.py
git commit -m "feat: fetch_arxiv_papers uses retry helper and reports failed categories"
```

---

### Task 3: `fetch_huggingface_papers()` 按 `days_back` 过滤，改用重试 helper

**Files:**
- Modify: `scripts/fetch_papers.py:73-101`（原 `fetch_huggingface_papers` 函数），`scripts/fetch_papers.py` 的 `main()` 里 HuggingFace 那一段调用
- Test: `tests/test_fetch_papers.py`

**Interfaces:**
- Consumes: `fetch_url_with_retry`（Task 1）
- Produces: `fetch_huggingface_papers(days_back: int = 2) -> list[dict]`。这个函数不再在内部捕获异常——调用失败时会把异常传给调用者（`main()`）。这是有意的行为变化：因为 Task 5 需要在 `main()` 里区分"HF 成功但 0 篇"和"HF 请求本身失败"，异常必须能传出来。

**重要说明（避免破坏 `main()` 的既有行为）：** 因为这个函数从"内部吞异常返回空列表"改成"异常往外抛"，如果不同步给 `main()` 里调用它的地方加 `try/except`，HuggingFace 一旦网络抖动就会让整个脚本崩溃（比现在的行为更差）。所以这个任务除了改函数本身，还要把 `main()` 里调用 `fetch_huggingface_papers()` 的那一小段包一层 `try/except`（只做"捕获打印、跳过"，不涉及本任务之外的 `fetch_report` 汇总逻辑——那是 Task 5 的事）。这不是提前做 Task 5 的工作，而是这个任务本身要保持脚本整体不崩溃所必须的最小改动。

- [ ] **Step 1: 写失败测试**

在 `tests/test_fetch_papers.py` 追加：

```python
def test_fetch_huggingface_papers_filters_by_days_back(monkeypatch):
    now = datetime.utcnow()
    recent_date = (now - timedelta(days=1)).strftime("%Y-%m-%dT00:00:00.000Z")
    old_date = (now - timedelta(days=30)).strftime("%Y-%m-%dT00:00:00.000Z")
    fake_data = [
        {
            "publishedAt": recent_date,
            "upvotes": 5,
            "paper": {"id": "2607.00001", "title": "Recent Paper", "summary": "abstract"},
        },
        {
            "publishedAt": old_date,
            "upvotes": 1,
            "paper": {"id": "2601.00002", "title": "Old Paper", "summary": "abstract"},
        },
    ]

    monkeypatch.setattr(
        fetch_papers,
        "fetch_url_with_retry",
        lambda *args, **kwargs: json.dumps(fake_data).encode("utf-8"),
    )

    papers = fetch_papers.fetch_huggingface_papers(days_back=2)

    assert len(papers) == 1
    assert papers[0]["id"] == "hf_2607.00001"


def test_fetch_huggingface_papers_propagates_errors_to_caller(monkeypatch):
    def always_fail(*args, **kwargs):
        raise TimeoutError("simulated HF outage")

    monkeypatch.setattr(fetch_papers, "fetch_url_with_retry", always_fail)

    with pytest.raises(TimeoutError):
        fetch_papers.fetch_huggingface_papers(days_back=2)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_fetch_papers.py -v --basetemp=".pytest_tmp"`
Expected: FAIL — 当前函数没有 `days_back` 参数（`TypeError: fetch_huggingface_papers() got an unexpected keyword argument 'days_back'`），且内部会吞掉异常返回 `[]` 而不是往外抛。

- [ ] **Step 3: 修改 `fetch_huggingface_papers()`**

把：

```python
def fetch_huggingface_papers():
    """HuggingFace Daily Papers"""
    papers = []
    try:
        req = urllib.request.Request(
            "https://huggingface.co/api/daily_papers",
            headers={"User-Agent": "PaperDaily/1.0"}
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
        
        for item in data[:30]:
            p = item.get("paper", {})
            papers.append({
                "id": f"hf_{p.get('id', '')}",
                "title": p.get("title", "").strip(),
                "abstract": p.get("summary", "").strip(),
                "authors": [a.get("name", "") if isinstance(a, dict) else str(a) for a in p.get("authors", [])],
                "published": item.get("publishedAt", ""),
                "upvotes": item.get("upvotes", 0),
                "link": f"https://huggingface.co/papers/{p.get('id', '')}",
                "pdf_url": f"https://arxiv.org/pdf/{p.get('id', '')}" if p.get("id", "").startswith("24") else "",
                "source": "huggingface",
                "categories": [],
            })
    except Exception as e:
        print(f"[HF] 失败: {e}")
    
    return papers
```

替换为：

```python
def fetch_huggingface_papers(days_back: int = 2):
    """HuggingFace Daily Papers，按 days_back 过滤发布日期（和 fetch_arxiv_papers 语义一致）"""
    since_date = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y%m%d")
    papers = []

    body = fetch_url_with_retry(
        "https://huggingface.co/api/daily_papers",
        headers={"User-Agent": "PaperDaily/1.0"},
    )
    data = json.loads(body.decode("utf-8"))

    for item in data:
        pub_date = (item.get("publishedAt") or "")[:10].replace("-", "")
        if pub_date < since_date:
            continue

        p = item.get("paper", {})
        papers.append({
            "id": f"hf_{p.get('id', '')}",
            "title": p.get("title", "").strip(),
            "abstract": p.get("summary", "").strip(),
            "authors": [a.get("name", "") if isinstance(a, dict) else str(a) for a in p.get("authors", [])],
            "published": item.get("publishedAt", ""),
            "upvotes": item.get("upvotes", 0),
            "link": f"https://huggingface.co/papers/{p.get('id', '')}",
            "pdf_url": f"https://arxiv.org/pdf/{p.get('id', '')}" if p.get("id", "").startswith("24") else "",
            "source": "huggingface",
            "categories": [],
        })

    return papers
```

- [ ] **Step 4: 修改 `main()` 里调用 `fetch_huggingface_papers()` 的地方**

把：

```python
    # HuggingFace
    if fetch_config.get("include_huggingface", True):
        all_papers.extend(fetch_huggingface_papers())
```

改为：

```python
    # HuggingFace
    if fetch_config.get("include_huggingface", True):
        try:
            all_papers.extend(fetch_huggingface_papers(days_back=fetch_config.get("days_back", 2)))
        except Exception as e:
            print(f"[HF] 失败: {e}")
```

- [ ] **Step 5: 运行测试确认通过**

Run: `python -m pytest tests/test_fetch_papers.py -v --basetemp=".pytest_tmp"`
Expected: PASS（6 passed）

- [ ] **Step 6: Commit**

```bash
rm -rf .pytest_tmp
git add scripts/fetch_papers.py tests/test_fetch_papers.py
git commit -m "feat: fetch_huggingface_papers filters by days_back and propagates errors"
```

---

### Task 4: 删除已失效的 Papers with Code 源

**Files:**
- Modify: `scripts/fetch_papers.py`（删除 `fetch_papers_with_code()` 函数和 `main()` 里对应调用）
- Modify: `examples/config.example.yaml`（删除 `fetch.include_papers_with_code` 字段）

**Interfaces:**
- Consumes: 无
- Produces: 无（纯删除）

- [ ] **Step 1: 从 `scripts/fetch_papers.py` 删除 `fetch_papers_with_code()` 函数**

删除整个函数（`fetch_huggingface_papers` 之后、`main()` 之前的这一段）：

```python
def fetch_papers_with_code():
    """Papers with Code"""
    papers = []
    try:
        req = urllib.request.Request(
            "https://paperswithcode.com/api/v1/papers/?ordering=-published",
            headers={"User-Agent": "PaperDaily/1.0", "Accept": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
        
        for item in data.get("results", [])[:20]:
            papers.append({
                "id": f"pwc_{item.get('id', '')}",
                "title": item.get("title", "").strip(),
                "abstract": item.get("abstract", "").strip(),
                "authors": [a.get("name", "") if isinstance(a, dict) else str(a) for a in item.get("authors", [])],
                "published": item.get("published", ""),
                "link": item.get("url", ""),
                "pdf_url": item.get("pdf_url", ""),
                "source": "papers_with_code",
                "categories": [],
                "upvotes": item.get("upvotes", 0),
            })
    except Exception as e:
        print(f"[PwC] 失败: {e}")
    
    return papers
```

- [ ] **Step 2: 从 `main()` 删除 Papers with Code 的调用**

删除：

```python
    # Papers with Code
    if fetch_config.get("include_papers_with_code", True):
        all_papers.extend(fetch_papers_with_code())
```

- [ ] **Step 3: 从 `examples/config.example.yaml` 删除 `include_papers_with_code` 字段**

把：

```yaml
fetch:
  arxiv_categories:
    - cs.CV
    - cs.CL
    - cs.RO
    - cs.AI
  days_back: 10
  max_per_category: 50
  include_huggingface: true
  include_papers_with_code: true
```

改为：

```yaml
fetch:
  arxiv_categories:
    - cs.CV
    - cs.CL
    - cs.RO
    - cs.AI
  days_back: 10
  max_per_category: 50
  include_huggingface: true
```

- [ ] **Step 4: 运行全部测试确认没有回归**

Run: `python -m pytest tests/ -v --basetemp=".pytest_tmp"`
Expected: PASS（全部通过，`test_fetch_papers.py` 6 个 + 之前阶段的 12 个，共 18 个）

- [ ] **Step 5: 验证 YAML 仍可解析**

Run: `python -c "import yaml, pathlib; c = yaml.safe_load(pathlib.Path('examples/config.example.yaml').read_text(encoding='utf-8')); assert 'include_papers_with_code' not in c['fetch']; print('ok')"`
Expected: 输出 `ok`

- [ ] **Step 6: Commit**

```bash
rm -rf .pytest_tmp
git add scripts/fetch_papers.py examples/config.example.yaml
git commit -m "fix: remove Papers with Code source (API now redirects to Hugging Face)"
```

---

### Task 5: `main()` 汇总每个源的状态，写 `fetch_report_YYYY-MM-DD.json`

**Files:**
- Modify: `scripts/fetch_papers.py`（`main()` 函数）
- Test: `tests/test_fetch_papers.py`

**Interfaces:**
- Consumes: Task 2 的 `fetch_arxiv_papers(..., failed_categories=...)`，Task 3 的 `fetch_huggingface_papers(days_back=...)` 及其 `try/except` 调用点
- Produces: `main()` 额外写出 `fetch_report_{today}.json`，结构为 `{"date": today, "sources": {"arxiv": {...}, "huggingface": {...}}}`。这是 Task 6 文档需要引用的文件名。

- [ ] **Step 1: 写失败测试**

在 `tests/test_fetch_papers.py` 追加：

```python
def test_main_writes_fetch_report_with_source_statuses(tmp_path, monkeypatch):
    monkeypatch.setattr(
        fetch_papers,
        "load_config",
        lambda: {
            "fetch": {
                "arxiv_categories": ["cs.CV"],
                "days_back": 2,
                "max_per_category": 50,
                "include_huggingface": True,
            },
            "paths": {"output_dir": str(tmp_path)},
        },
    )

    def fake_arxiv(categories, days_back, max_per_category, failed_categories=None):
        if failed_categories is not None:
            failed_categories.append("cs.CV")
        return []

    def fake_hf(days_back):
        raise TimeoutError("simulated HF outage")

    monkeypatch.setattr(fetch_papers, "fetch_arxiv_papers", fake_arxiv)
    monkeypatch.setattr(fetch_papers, "fetch_huggingface_papers", fake_hf)

    fetch_papers.main()

    today = datetime.now().strftime("%Y-%m-%d")
    report_path = tmp_path / f"fetch_report_{today}.json"
    assert report_path.exists()

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["sources"]["arxiv"]["status"] == "failed"
    assert report["sources"]["arxiv"]["categories_failed"] == ["cs.CV"]
    assert report["sources"]["huggingface"]["status"] == "failed"
    assert "simulated HF outage" in report["sources"]["huggingface"]["error"]


def test_main_reports_ok_status_when_sources_succeed(tmp_path, monkeypatch):
    monkeypatch.setattr(
        fetch_papers,
        "load_config",
        lambda: {
            "fetch": {
                "arxiv_categories": ["cs.CV"],
                "days_back": 2,
                "max_per_category": 50,
                "include_huggingface": True,
            },
            "paths": {"output_dir": str(tmp_path)},
        },
    )

    def fake_arxiv(categories, days_back, max_per_category, failed_categories=None):
        return [{"id": "2607.00001", "title": "A", "abstract": "a", "source": "arxiv"}]

    def fake_hf(days_back):
        return [{"id": "hf_2607.00002", "title": "B", "abstract": "b", "source": "huggingface"}]

    monkeypatch.setattr(fetch_papers, "fetch_arxiv_papers", fake_arxiv)
    monkeypatch.setattr(fetch_papers, "fetch_huggingface_papers", fake_hf)

    fetch_papers.main()

    today = datetime.now().strftime("%Y-%m-%d")
    report = json.loads((tmp_path / f"fetch_report_{today}.json").read_text(encoding="utf-8"))
    assert report["sources"]["arxiv"] == {"status": "ok", "count": 1, "categories_failed": []}
    assert report["sources"]["huggingface"] == {"status": "ok", "count": 1}

    raw = json.loads((tmp_path / f"raw_{today}.json").read_text(encoding="utf-8"))
    assert len(raw) == 2
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_fetch_papers.py -v --basetemp=".pytest_tmp"`
Expected: FAIL — `fetch_report_{today}.json` 尚不存在，因为 `main()` 目前不写这个文件；`fake_arxiv` 的 `failed_categories` 关键字参数当前 `main()` 调用点不会传，所以 arxiv 状态也不会按预期填充。

- [ ] **Step 3: 修改 `main()`**

把（Task 3、Task 4 完成后 `main()` 的状态）：

```python
def main():
    config = load_config()
    fetch_config = config.get("fetch", {})
    
    all_papers = []
    
    # arXiv
    all_papers.extend(fetch_arxiv_papers(
        categories=fetch_config.get("arxiv_categories", ["cs.CV", "cs.CL"]),
        days_back=fetch_config.get("days_back", 2),
        max_per_category=fetch_config.get("max_per_category", 50),
    ))
    
    # HuggingFace
    if fetch_config.get("include_huggingface", True):
        try:
            all_papers.extend(fetch_huggingface_papers(days_back=fetch_config.get("days_back", 2)))
        except Exception as e:
            print(f"[HF] 失败: {e}")
    
    # 去重
    seen = set()
    unique = []
    for p in all_papers:
        key = p.get("id", "") or p.get("title", "")
        if key not in seen:
            seen.add(key)
            unique.append(p)
    
    # 保存
    output_dir = Path(config.get("paths", {}).get("output_dir", "~/docs/paper-daily")).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    raw_path = output_dir / f"raw_{today}.json"
    
    with open(raw_path, "w", encoding="utf-8") as f:
        json.dump(unique, f, ensure_ascii=False, indent=2)
    
    print(f"\n共抓取 {len(unique)} 篇去重论文，已保存: {raw_path}")
    return str(raw_path)
```

替换为：

```python
def main():
    config = load_config()
    fetch_config = config.get("fetch", {})

    all_papers = []
    sources_report = {}

    # arXiv
    arxiv_failed_categories = []
    arxiv_papers = fetch_arxiv_papers(
        categories=fetch_config.get("arxiv_categories", ["cs.CV", "cs.CL"]),
        days_back=fetch_config.get("days_back", 2),
        max_per_category=fetch_config.get("max_per_category", 50),
        failed_categories=arxiv_failed_categories,
    )
    all_papers.extend(arxiv_papers)
    sources_report["arxiv"] = {
        "status": "failed" if not arxiv_papers and arxiv_failed_categories else "ok",
        "count": len(arxiv_papers),
        "categories_failed": arxiv_failed_categories,
    }

    # HuggingFace
    if fetch_config.get("include_huggingface", True):
        try:
            hf_papers = fetch_huggingface_papers(days_back=fetch_config.get("days_back", 2))
            all_papers.extend(hf_papers)
            sources_report["huggingface"] = {"status": "ok", "count": len(hf_papers)}
        except Exception as e:
            print(f"[HF] 失败: {e}")
            sources_report["huggingface"] = {"status": "failed", "count": 0, "error": str(e)}

    # 去重
    seen = set()
    unique = []
    for p in all_papers:
        key = p.get("id", "") or p.get("title", "")
        if key not in seen:
            seen.add(key)
            unique.append(p)

    # 保存
    output_dir = Path(config.get("paths", {}).get("output_dir", "~/docs/paper-daily")).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    raw_path = output_dir / f"raw_{today}.json"

    with open(raw_path, "w", encoding="utf-8") as f:
        json.dump(unique, f, ensure_ascii=False, indent=2)

    report_path = output_dir / f"fetch_report_{today}.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({"date": today, "sources": sources_report}, f, ensure_ascii=False, indent=2)

    print(f"\n共抓取 {len(unique)} 篇去重论文，已保存: {raw_path}")
    print(f"抓取报告已保存: {report_path}")
    return str(raw_path)
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_fetch_papers.py -v --basetemp=".pytest_tmp"`
Expected: PASS（8 passed）

- [ ] **Step 5: 运行全部测试确认无回归**

Run: `python -m pytest tests/ -v --basetemp=".pytest_tmp"`
Expected: 全部 PASS（`test_fetch_papers.py` 8 个 + 之前阶段的 12 个，共 20 个）

- [ ] **Step 6: Commit**

```bash
rm -rf .pytest_tmp
git add scripts/fetch_papers.py tests/test_fetch_papers.py
git commit -m "feat: main() writes fetch_report_*.json summarizing per-source status"
```

---

### Task 6: 更新 `SKILL.md` 和 `README.md`

**Files:**
- Modify: `README.md:7`
- Modify: `SKILL.md`（在 "Expected Project Layout" 和 "Hermes Cron"/"Verification Checklist" 附近补充）

**Interfaces:**
- Consumes: Task 5 的 `fetch_report_YYYY-MM-DD.json` 文件名
- Produces: 无（纯文档）

- [ ] **Step 1: 修改 `README.md` 第 7 行**

把：

```markdown
- fetch recent papers from arXiv, Hugging Face Daily Papers, and Papers with Code;
```

改为：

```markdown
- fetch recent papers from arXiv and Hugging Face Daily Papers;
```

- [ ] **Step 2: 修改 `SKILL.md` 的 "Expected Project Layout"**

找到这一段（`raw_YYYY-MM-DD.json` 那一行附近）：

```text
~/docs/paper-daily/
├── raw_YYYY-MM-DD.json
├── scored_YYYY-MM-DD.json
├── shortlist_YYYY-MM-DD.json
├── ranked_YYYY-MM-DD.json
├── memory.json
```

改为：

```text
~/docs/paper-daily/
├── raw_YYYY-MM-DD.json
├── fetch_report_YYYY-MM-DD.json
├── scored_YYYY-MM-DD.json
├── shortlist_YYYY-MM-DD.json
├── ranked_YYYY-MM-DD.json
├── memory.json
```

- [ ] **Step 3: 修改 `SKILL.md` 的 "Verification Checklist"**

找到这一行：

```markdown
- [ ] `fetch_papers.py` generates `raw_YYYY-MM-DD.json`.
```

改为：

```markdown
- [ ] `fetch_papers.py` generates `raw_YYYY-MM-DD.json` and `fetch_report_YYYY-MM-DD.json`.
- [ ] If `fetch_report_YYYY-MM-DD.json` shows any source with `status: "failed"`, the final reply to the user mentions the degradation (e.g. "HuggingFace source failed today, recommendations are arXiv-only").
```

- [ ] **Step 4: 验证文档改动**

Run: `grep -n "fetch_report_YYYY-MM-DD\|Papers with Code" SKILL.md README.md`
Expected: `SKILL.md` 里能找到 `fetch_report_YYYY-MM-DD` 两处；`README.md` 和 `SKILL.md` 里都找不到任何 `Papers with Code`（grep 无匹配即为通过，这一半可以用 `grep -c "Papers with Code" SKILL.md README.md` 确认输出均为 `0`）。

- [ ] **Step 5: Commit**

```bash
git add SKILL.md README.md
git commit -m "docs: document fetch_report_*.json and drop Papers with Code from source list"
```

---

## Post-Plan Verification

全部任务完成后，运行完整测试套件确认没有回归：

```bash
python -m pytest tests/ -v --basetemp=".pytest_tmp"
rm -rf .pytest_tmp
```

Expected: 全部测试通过（`test_fetch_papers.py` 8 个 + 之前阶段累计的 12 个，共 20 个）。
