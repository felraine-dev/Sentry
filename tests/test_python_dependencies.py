import json

import pytest

from sentry_inspector import Limits, scan


def test_requirements(tmp_path):
    (tmp_path / "requirements.txt").write_text(
        "# ignored\nMy_Demo.lib[extra]==1.2RC1 ; python_version < '3.9' # dev\n"
        "pinned==2.0 \\\n    --hash=sha256:" + "a" * 64 + "\n"
        "range>=1,<2\nwild==2.*\nlocal==1+secret\nunpinned\n"
        "example @ https://private.invalid/secret\n", encoding="utf-8")
    report = scan(tmp_path)
    assert report["status"] == "complete"
    rows = report["dependencies"]
    assert [(r["name"], r["version"]) for r in rows[:2]] == [
        ("my-demo-lib", "1.2rc1"), ("pinned", "2.0")]
    assert rows[0]["conditional"] and rows[0]["status"] == "unchecked"
    assert len(rows) == 7 and all(r["ecosystem"] == "PyPI" for r in rows)
    assert all(r["status"] == "unresolved" for r in rows[2:])
    assert "private.invalid" not in json.dumps(report)
    assert "secret" not in json.dumps(rows)
    assert scan(tmp_path, Limits(max_dependencies=2))["coverage"]["stopped_reason"] == "dependency_limit"


@pytest.mark.parametrize("value", [
    "-r ../other.txt", "-e git+https://example.invalid/src",
    "--index-url https://private.invalid", "not a requirement",
    "something==" + "1" * 5000, "foo; " + "(" * 1500,
])
def test_bad_line_does_not_hide_later_pins(tmp_path, value):
    (tmp_path / "requirements.txt").write_text(value + "\nlater==1.0\n")
    result = scan(tmp_path)
    assert result["status"] == "partial"
    assert result["skipped"][0]["reason"] == "unsupported_dependency"
    assert [r["name"] for r in result["dependencies"]] == ["later"]


def test_secret_shaped_name_redacted_before_normalizing(tmp_path):
    secret = "ghp_" + "Z" * 36
    (tmp_path / "requirements.txt").write_text(secret + "==1.0")
    report = scan(tmp_path)
    assert report["dependencies"][0]["name"] == "[credential redacted]"
    assert "zzzzzz" not in json.dumps(report).lower()
