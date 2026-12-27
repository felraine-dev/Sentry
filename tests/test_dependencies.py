import json

from sentry_inspector import Limits, scan


def test_declarations(tmp_path):
    data = {"dependencies": {"lib": "1.2.3", "range": "^1.2.0"},
            "devDependencies": {"other": "https://private.invalid/token"}}
    (tmp_path / "package.json").write_text(json.dumps(data))
    result = scan(tmp_path)
    rows = result["dependencies"]
    assert [(d["name"], d["version"], d["status"]) for d in rows] == [
        ("lib", "1.2.3", "unchecked"), ("range", None, "unresolved"),
        ("other", None, "unresolved")]
    assert "private.invalid" not in json.dumps(result)
    assert scan(tmp_path, Limits(max_dependencies=1))["coverage"]["stopped_reason"] == "dependency_limit"


def test_lockfile(tmp_path):
    data = {"lockfileVersion": 3, "packages": {
        "": {}, "node_modules/a/node_modules/@scope/b": {"version": "2.1.0"}}}
    path = tmp_path / "package-lock.json"
    path.write_text(json.dumps(data))
    assert scan(tmp_path)["dependencies"] == [
        dict(ecosystem="npm", name="@scope/b", version="2.1.0", kind="locked",
             path=path.name, status="unchecked")]
    path.write_text('{"lockfileVersion":1}')
    assert scan(tmp_path)["skipped"][0]["reason"] == "unsupported_lockfile"


def test_invalid_dependency(tmp_path):
    (tmp_path / "package.json").write_text('{"dependencies":{"example":[]}}')
    assert scan(tmp_path)["skipped"][0]["reason"] == "unsupported_dependency"
