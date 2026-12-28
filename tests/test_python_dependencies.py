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


@pytest.mark.parametrize("ending", ["\\", "\\\n", "\\\r\n"])
def test_dangling_continuation_is_not_a_pin(tmp_path, ending):
    (tmp_path / "requirements.txt").write_bytes(("sample==1 " + ending).encode())
    report = scan(tmp_path)
    assert report["dependencies"] == []
    assert report["skipped"][0]["reason"] == "unsupported_dependency"


def test_hash_in_middle_cannot_turn_invalid_spec_into_pin(tmp_path):
    (tmp_path / "requirements.txt").write_text("sample --hash=sha256:abc ==1\n")
    result = scan(tmp_path)
    assert not result["dependencies"]
    assert result["status"] == "partial"


def test_standard_pyproject_sections(tmp_path):
    (tmp_path / "pyproject.toml").write_text("""
[project]
dependencies = ["Demo_Pkg==1.1", "other>=2", "remote @ https://private.invalid/secret"]
[project.optional-dependencies]
test = ["extra[feature]==1.0"]
[build-system]
requires = ["builder==0.1"]
build-backend = "never_import_me"
[dependency-groups]
dev = ["lint==2", {include-group = "test"}]
test = ["tester"]
""")
    report = scan(tmp_path)
    assert report["status"] == "complete"
    rows = report["dependencies"]
    assert {(r["kind"], r["name"], r["version"]) for r in rows} == {
        ("project", "demo-pkg", "1.1"), ("project", "other", None),
        ("project", "remote", None), ("optional", "extra", "1.0"),
        ("build-system", "builder", "0.1"), ("dependency-group", "lint", "2"),
        ("dependency-group", "tester", None)}
    assert len(rows) == 7
    assert "private.invalid" not in json.dumps(report)


@pytest.mark.parametrize("body,why", [
    ("[project", "invalid_toml"), ("project = 2", "invalid_manifest"),
    ("project.dependencies = 'bad'", "invalid_manifest"),
    ("project.dynamic = ['dependencies']", "dynamic_dependencies"),
    ("[tool.poetry.dependencies]\ndemo = '^2'", "unsupported_dependency"),
    ("project.dependencies = [42]", "unsupported_dependency"),
    ("#" * 131073, "toml_size_limit"),
    ("dependency-groups.test = [{include-group = 'missing'}]", "unsupported_dependency"),
])
def test_partial_pyproject(tmp_path, body, why):
    (tmp_path / "pyproject.toml").write_text(body)
    result = scan(tmp_path)
    assert result["skipped"][0]["reason"] == why
    assert result["status"] == "partial"
