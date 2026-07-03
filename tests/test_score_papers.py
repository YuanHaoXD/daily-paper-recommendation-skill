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
