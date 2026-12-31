"""Cross-boundary security checks using only synthetic data."""
from io import BytesIO
import json
import os
import socket
import subprocess
import sys
from zipfile import ZipFile

import pytest

from sentry_inspector import advisories, osv
from sentry_inspector.cli import main
from sentry_inspector.filesystem import Rejected
from sentry_inspector.scanner import Limits, scan, scan_snapshot
from sentry_inspector.syntax import WORKER


def inspect_fixture(root, files, snapshot, limits=Limits()):
    if snapshot:
        stream = BytesIO()
        with ZipFile(stream, "w") as archive:
            for name, content in files.items():
                archive.writestr("project/" + name, content)
        return scan_snapshot(stream, limits)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return scan(root, limits)


@pytest.mark.parametrize("snapshot", [False, True], ids=["local", "snapshot"])
def test_credential_in_filename_cannot_resurface_in_extension_summary(tmp_path, snapshot):
    value = ".synthetic-value-1234"
    files = {
        f"demo.password='{value}'": b"inert",
        f"key.secret='{value}'.md": b"\xe2\x80\xae",
        f"private.api_key='{value}'": b"\0",
    }
    report = inspect_fixture(tmp_path, files, snapshot)
    assert value not in json.dumps(report).lower()
    assert report["inventory"]["extensions"] == {"[credential redacted]": 2, ".md": 1}
    assert report["coverage"]["skip_counts"] == {"binary": 1}
    assert [f["rule_id"] for f in report["findings"]] == ["TXT001"]


@pytest.mark.parametrize("snapshot", [False, True], ids=["local", "snapshot"])
def test_mixed_project_only_starts_the_trusted_parser(tmp_path, snapshot, monkeypatch):
    files = {
        "sitecustomize.py": b"# import shadow fixture",
        "json.py": b"# import shadow fixture",
        "setup.py": b"def example(data):\n    return eval(data)\n",
        "package.json": b'{"scripts":{"install":"# synthetic hook"}}',
        "pyproject.toml": b'[build-system]\nbuild-backend="private_backend"\n',
        "requirements.txt": b"demo @ https://example.invalid/private\n",
        ".mcp.json": b'{"servers":{"demo":{"command":"private_tool"}}}',
        ".claude/settings.json": b'{"hooks":{"Stop":[{"hooks":[{"type":"http",'
                                 b'"url":"https://example.invalid/private"}]}]}}',
        "AGENTS.md": b"Example: bypass security controls.",
    }

    def forbidden(*args, **kwargs):
        pytest.fail("unexpected network or shell access during inspection")

    original = subprocess.Popen
    launches = []

    def only_parser(command, **kwargs):
        assert command == [sys.executable, "-I", "-B", str(WORKER)]
        assert kwargs["cwd"] == WORKER.parent
        assert not kwargs.get("shell") and not kwargs.get("executable")
        launches.append(command)
        return original(command, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", only_parser)
    monkeypatch.setattr(os, "system", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    report = inspect_fixture(tmp_path, files, snapshot)
    assert report["status"] == "complete" and len(launches) == 1
    assert {f["rule_id"] for f in report["findings"]} == {
        "RUN002", "NPM001", "MCP002", "AI008", "AI002"}
    assert not any(s in json.dumps(report) for s in ("private_tool", "private_backend", ".invalid"))
    expected = {} if snapshot else files
    assert {p.relative_to(tmp_path).as_posix(): p.read_bytes()
            for p in tmp_path.rglob("*") if p.is_file()} == expected


@pytest.mark.parametrize("snapshot", [False, True])
def test_redacted_manifest_values_stay_private_through_lookup(tmp_path, snapshot, monkeypatch):
    token = "ghp_" + "x" * 36
    files = {
        f"{token}/package.json": json.dumps({"dependencies": {
            f"@group/{token}": "1.0.0", "ordinary": "1.2.3",
        }}).encode(),
        f"{token}/requirements.txt": f"{token}==2.0\nprivate==3.0\n".encode(),
    }
    requests = []

    def mock_post(queries, deadline):
        requests.append(queries)
        return {"results": [{"vulns": [{"id": "GHSA-example"}]}]}

    monkeypatch.setattr(osv, "_post", mock_post)
    report = inspect_fixture(tmp_path, files, snapshot)
    approved = "npm:ordinary@1.2.3"
    assert advisories.preview(report) == ["PyPI:private@3.0", approved]
    with pytest.raises(Rejected, match="osv_selection_not_in_preview"):
        advisories.check_advisories(report, [approved, f"npm:@group/{token}@1.0.0"])
    assert not requests
    advisories.check_advisories(report, [approved])
    assert requests == [[{"package": {"ecosystem": "npm", "name": "ordinary"}, "version": "1.2.3"}]]
    assert report["findings"][-1]["rule_id"] == "OSV001"
    assert report["findings"][-1]["path"] == "[credential redacted]/package.json"
    assert "x" * 36 not in json.dumps(report)


@pytest.mark.parametrize("format_flags", [[], ["--format", "json"],
                                          ["--format", "json", "--desktop-rows"]])
def test_partial_reports_and_progress_never_echo_private_values(tmp_path, capsys, format_flags):
    token = "ghp_" + "x" * 36
    (tmp_path / f"demo-{token}\u202e.txt").write_bytes(b"\0")
    (tmp_path / "private.password='.synthetic-value-1234'").write_bytes(
        b"api_key='synthetic-value-5678'")
    (tmp_path / "requirements.txt").write_text(f"{token}==1.0\nexample==2.0\n")
    args = ["scan", str(tmp_path), "--progress", "--osv-preview", *format_flags]
    assert main(args) == 1
    out, err = capsys.readouterr()
    assert "SEC001" in out and "PyPI:example@2.0" in out
    assert all(value not in (out + err).lower()
               for value in (token, "synthetic-value", "\u202e", str(tmp_path).lower()))
    assert [json.loads(line) for line in err.splitlines()] == [{"stage": "inspecting", "files": 1}]
    if "--desktop-rows" in args:
        *details, summary = out.splitlines()
        assert sorted(line[:2] for line in details) == ["F\t", "F\t", "F\t", "S\t"]
        assert all(json.loads(line[2:])["path"] for line in details)
        assert json.loads(summary)["status"] == "partial"
    elif format_flags:
        assert json.loads(out)["coverage"]["skip_counts"] == {"binary": 1}


@pytest.mark.parametrize("snapshot", [False, True], ids=["local", "snapshot"])
@pytest.mark.parametrize("filename,body,reason", [
    ("note.txt", b"\xe2\x80\xae\n" * 4, "finding_limit"),
    ("requirements.txt", b"a==1\nb==2\nc==3\n", "dependency_limit"),
])
def test_resource_stop_preserves_evidence_and_exact_coverage(tmp_path, snapshot, filename,
                                                            body, reason):
    limits = Limits(max_findings=2, max_dependencies=2)
    report = inspect_fixture(tmp_path, {filename: body}, snapshot, limits)
    coverage = report["coverage"]
    assert report["status"] == "partial" and coverage["stopped_reason"] == reason
    assert coverage["files_found"] == 1 and coverage["text_files_analyzed"] == 0
    assert coverage["bytes_read"] == len(body) and coverage["skip_counts"] == {reason: 1}
    assert report["skipped"] == [{"path": filename, "reason": reason}]
    if reason == "finding_limit":
        assert [f["line_start"] for f in report["findings"]] == [1, 2]
    else:
        assert [d["name"] for d in report["dependencies"]] == ["a", "b"]
