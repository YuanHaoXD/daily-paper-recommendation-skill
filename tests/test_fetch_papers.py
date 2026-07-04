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
