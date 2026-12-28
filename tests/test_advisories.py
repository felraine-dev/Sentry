import json

import pytest

from sentry_inspector import osv, scan
from sentry_inspector.cli import main


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("attempted network request")
    monkeypatch.setattr(osv, "HTTPSConnection", blocked)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "requirements.txt").write_text(
        "Demo_Pkg==1.0\nprivate-pkg==3\nother>=2\ndemo.pkg==1.0\n"
        "remote @ https://sensitive.invalid/secret\n")
    (tmp_path / "package.json").write_text(
        '{"dependencies":{"@scope/example":"1.2.3","library":"^1.0.0"}}')
    return str(tmp_path)


def run_json(repo, capsys, *args, code=0):
    assert main(["scan", repo, "--format", "json", *args]) == code
    return json.loads(capsys.readouterr().out)


def test_default_and_preview_are_offline(repo, capsys):
    assert "osv" not in scan(repo)
    plain = run_json(repo, capsys)
    assert "osv" not in plain and "osv_preview" not in plain
    preview = run_json(repo, capsys, "--osv-preview")
    assert preview["osv_preview"] == ["PyPI:demo-pkg@1.0", "PyPI:private-pkg@3", "npm:@scope/example@1.2.3"]
    assert main(["scan", repo, "--osv-preview"]) == 0
    assert "No vulnerability lookups performed" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["PyPI:demo-pkg@1.1", "PyPI:other@2", "*", "https://private.invalid"])
def test_invalid_selection_sends_nothing(repo, capsys, bad):
    result = run_json(repo, capsys, "--osv", "PyPI:demo-pkg@1.0", "--osv", bad, code=2)
    assert result["error"] == "osv_selection_not_in_preview"
    assert bad not in json.dumps(result)


def test_only_approved_coordinates_sent_and_mapped(repo, capsys, monkeypatch):
    def fake(queries, deadline):
        assert queries == [
            {"package": {"ecosystem": "npm", "name": "@scope/example"}, "version": "1.2.3"},
            {"package": {"ecosystem": "PyPI", "name": "demo-pkg"}, "version": "1.0"},
        ]
        return {"results": [{}, {"vulns": [{"id": "GHSA-a-b-c"}]}]}

    monkeypatch.setattr(osv, "_post", fake)
    args = ["--osv", "npm:@scope/example@1.2.3", "--osv", "PyPI:demo-pkg@1.0",
            "--osv", "PyPI:demo-pkg@1.0"]
    result = run_json(repo, capsys, *args)
    statuses = [r["status"] for r in result["dependencies"]]
    assert statuses.count("no_known_match") == 1
    assert statuses.count("matched") == 2
    assert statuses.count("unresolved") == 3
    assert statuses.count("unchecked") == 1
    finding, = result["findings"]
    assert finding["rule_id"] == "OSV001" and finding["source"] == "osv.dev"
    assert finding["path"] == "requirements.txt"
    assert finding["references"] == ["https://osv.dev/vulnerability/GHSA-a-b-c"]
    assert result["osv"]["results"]["PyPI:demo-pkg@1.0"]["ids"] == ["GHSA-a-b-c"]
    assert main(["scan", repo, *args]) == 0
    text = capsys.readouterr().out
    assert "GHSA-a-b-c" in text and "private-pkg" not in text


def test_failed_lookup_preserves_scan(repo, capsys, monkeypatch):
    def fail(*args):
        raise TimeoutError("sensitive")
    monkeypatch.setattr(osv, "_post", fail)
    result = run_json(repo, capsys, "--osv", "PyPI:demo-pkg@1.0", code=1)
    assert result["status"] == "partial"
    assert result["osv"]["results"]["PyPI:demo-pkg@1.0"] == {"status": "lookup_failed"}
    assert result["coverage"]["files_found"] == 2
    assert "sensitive" not in json.dumps(result)


def test_match_respects_finding_limit(repo, capsys, monkeypatch):
    monkeypatch.setattr(osv, "_post", lambda *args: {"results": [{"vulns": [{"id": "TEST-1"}]}]})
    from pathlib import Path
    (Path(repo) / "note.md").write_text("\u202e", encoding="utf-8")
    result = run_json(repo, capsys, "--osv", "PyPI:demo-pkg@1.0", "--max-findings", "1", code=1)
    assert len(result["findings"]) == 1
    assert result["osv"]["omitted_findings"] == 1
    assert result["osv"]["results"]["PyPI:demo-pkg@1.0"]["ids"] == ["TEST-1"]
