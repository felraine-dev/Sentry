import json

from sentry_inspector.cli import main


def test_progress_is_opt_in_and_contains_no_paths(tmp_path, capsys):
    for index in range(26):
        (tmp_path / f"private-{index}").write_text("sample")
    for flags in ([], ["--progress"]):
        assert main(["scan", str(tmp_path), "--format", "json", *flags]) == 0
        captured = capsys.readouterr()
        assert json.loads(captured.out)["coverage"]["files_found"] == 26
        assert [json.loads(line) for line in captured.err.splitlines()] == (
            [{"stage": "inspecting", "files": 1}, {"stage": "inspecting", "files": 25}]
            if flags else [])


def test_rules_catalog_is_machine_readable(capsys):
    assert main(["rules", "list", "--format", "json"]) == 0
    rules = json.loads(capsys.readouterr().out)
    assert "AI001" in {r["rule_id"] for r in rules}
    assert not any("pattern" in rule for rule in rules)
