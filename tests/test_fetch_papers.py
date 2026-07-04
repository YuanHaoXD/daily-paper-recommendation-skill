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
