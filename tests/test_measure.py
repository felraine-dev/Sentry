"""Check the benchmark independently of the scanner's current hit rate."""
import pytest

from measure import EXTENDED, score
from sentry_inspector.rules import BY_ID


CASES = [("one", "", "TXT001"), ("two", "", "SEC001"), ("three", "", ""), ("four", "", "")]


def sample():
    return {
        "status": "complete",
        "coverage": {"files_found": 4, "text_files_analyzed": 4},
        "inventory": {"files": [{"path": name} for name, _, _ in CASES]},
        "findings": [{"path": name, "rule_id": "TXT001"} for name in ("one", "one", "three")],
    }


def test_scoring_counts_unique_files_and_distinguishes_wrong_rule():
    report = sample()
    result = score(CASES, report)
    assert [result[k] for k in ("tp", "fp", "tn", "fn")] == [1, 1, 1, 1]
    assert result["precision"] == result["recall"] == 0.5
    assert result["rule_pairs"]["matched"] == 1
    report["findings"].append({"path": "two", "rule_id": "TXT001"})
    result = score(CASES, report)
    assert result["recall"] == 1.0
    assert result["rule_pairs"]["missed"] == [("two", "SEC001")]
    assert ("two", "TXT001") in result["rule_pairs"]["unexpected"]


def test_partial_or_missing_inputs_cannot_inflate_scores():
    report = sample()
    report["findings"].clear()
    assert score(CASES, report)["precision"] is None
    with pytest.raises(ValueError):
        score(CASES, dict(report, status="partial"))
    report["inventory"]["files"].pop()
    with pytest.raises(ValueError):
        score(CASES, report)


def test_extended_set_labels_all_offline_text_rules():
    assert len(EXTENDED) == len({name.casefold() for name, _, _ in EXTENDED}) == 64
    assert {rule for _, _, labels in EXTENDED for rule in labels.split()} == {
        key for key, rule in BY_ID.items() if rule.scope not in {"file", "online"}}
