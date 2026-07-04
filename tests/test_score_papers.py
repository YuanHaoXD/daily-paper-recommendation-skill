import json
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


def test_novelty_score_with_default_rules():
    text = "a unified pre-training framework with large-scale novel results and generalization"
    score, reasons = score_papers.novelty_score(text, score_papers.DEFAULT_NOVELTY)
    assert score == 1.4
    assert reasons == ["机制/范式信号×1", "营销式新颖词×1(低权重)"]


def test_evidence_score_with_default_rules():
    text = "real-world experiments show state-of-the-art performance with 50 tasks and code available"
    score, reasons = score_papers.evidence_score(text, score_papers.DEFAULT_EVIDENCE)
    assert score == 5.5
    assert reasons == [
        "真实机器人/真实场景",
        "对比/消融/实验声明",
        "摘要含具体规模/数字",
        "代码/项目可用",
    ]


def test_reusability_score_with_default_rules():
    text = "a unified framework enables zero-shot transfer to furniture assembly tasks"
    score, reasons = score_papers.reusability_score(text, score_papers.DEFAULT_REUSABILITY)
    assert score == 4.0
    assert reasons == ["可复用机制×4", "窄任务信号×1"]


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
