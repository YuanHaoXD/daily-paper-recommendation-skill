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
