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
