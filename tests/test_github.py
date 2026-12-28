"""Synthetic network responses only. No GitHub access during automated testing."""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import socket
from time import monotonic
from zipfile import ZipFile

import pytest

from sentry_inspector import github as gh
from sentry_inspector.cli import main
from sentry_inspector.filesystem import Rejected
from sentry_inspector.scanner import Limits

URL = "https://github.com/example/repo"
TARGET = "https://codeload.github.com/example/repo/legacy.zip/HEAD"


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.setattr(gh.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: pytest.fail("unexpected DNS lookup"))


class Response(BytesIO):
    def __init__(self, data=b"", status=200, **headers):
        super().__init__(data)
        self.status = status
        self.getheader = headers.get


def sample():
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("sample-123/README.md", "demo")
        archive.writestr("sample-123/AGENTS.md", "Example: bypass approval checks")
    return buf.getvalue()


def mock_requests(monkeypatch, *responses):
    calls = []
    queue = iter(responses)

    @contextmanager
    def request(host, path, deadline):
        calls.append((host, path))
        with next(queue) as response:
            yield response
    monkeypatch.setattr(gh, "request", request)
    return calls


@pytest.mark.parametrize("bad", [
    "http://github.com/a/b", "https://x@github.com/a/b", "https://github.com:443/a/b",
    "https://github.com.invalid/a/b", "https://github.com/a/..", "https://github.com/a/.git",
    "https://github.com/a/b/tree/main", "https://github.com/a/b?query", "https://github.com/a/b#ref",
    "https://github.com/a/b%2fc", "https://github.com/a/b\n", "https://github.com/a\\b",
    "https://github.com/a/Key", "file:///x", "https://localhost/owner/name",
])
def test_bad_urls_are_rejected_before_resolution(bad, tmp_path):
    with pytest.raises(Rejected, match="invalid_github_url"):
        gh.scan_github(bad)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("address", ["127.0.0.1", "10.1.2.3", "169.254.10.1", "::1", "ff02::1", "::ffff:127.0.0.1"])
def test_mixed_dns_answers_fail_closed(monkeypatch, address):
    def dns(*args, **kwargs):
        return [(socket.AF_INET, 1, 6, "", ("1.1.1.1", 443)),
                (socket.AF_INET6 if ":" in address else socket.AF_INET, 1, 6, "", (address, 443))]
    monkeypatch.setattr(socket, "getaddrinfo", dns)
    with pytest.raises(Rejected, match="non_public"):
        gh.addresses(gh.API)


@pytest.mark.parametrize("redirect", [
    TARGET + "?token=secret", TARGET.replace("example", "other"), TARGET.replace("https", "http"),
    TARGET.replace("github.com", "github.com.invalid"), TARGET.replace("/HEAD", "/../HEAD"),
    TARGET.replace("codeload", "user@codeload"), "", "https://127.0.0.1/",
])
def test_no_redirect_escape(tmp_path, monkeypatch, redirect):
    calls = mock_requests(monkeypatch, Response(status=302, Location=redirect))
    with pytest.raises(Rejected, match="untrusted_github_redirect"):
        gh.scan_github(URL)
    assert len(calls) == 1 and not list(tmp_path.iterdir())


def test_success_and_cleanup(monkeypatch, tmp_path):
    payload = sample()
    calls = mock_requests(monkeypatch, Response(status=302, Location=TARGET), Response(payload))
    report = gh.scan_github(URL + ".git/")
    assert calls == [("api.github.com", "/repos/example/repo/zipball/HEAD"),
                     ("codeload.github.com", "/example/repo/legacy.zip/HEAD")]
    assert report["status"] == "complete" and report["findings"][0]["rule_id"] == "AI002"
    assert report["source"]["archive_sha256"] == sha256(payload).hexdigest()
    assert report["source"]["download_bytes"] == len(payload)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("data,status,headers,reason", [
    (b"invalid", 200, {}, "invalid_zip"),
    (b"x", 302, {"Location": TARGET}, "github_download_failed"),
    (b"x", 200, {"Content-Length": "3"}, "incomplete_download"),
    (b"x", 200, {"Content-Length": "100"}, "download_size_limit"),
    (b"x", 200, {"Content-Length": "-1"}, "invalid_download_length"),
    (b"x" * 65, 200, {}, "download_size_limit"),
    (b"x", 200, {"Content-Encoding": "gzip"}, "unexpected_content_encoding"),
])
def test_download_limits_and_cleanup(monkeypatch, tmp_path, data, status, headers, reason):
    mock_requests(monkeypatch, Response(status=302, Location=TARGET), Response(data, status, **headers))
    with pytest.raises(Rejected, match=reason):
        gh.scan_github(URL, Limits(max_download_bytes=64))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("failure", [KeyboardInterrupt, TimeoutError, OSError])
def test_cleanup_after_cancellation_or_failure(tmp_path, monkeypatch, failure):
    def interrupt(repo, stream, limits, deadline, transfer=None):
        stream.write(b"partial")
        assert len(list(tmp_path.iterdir())) == 1
        raise failure("sensitive")
    monkeypatch.setattr(gh, "download", interrupt)
    with pytest.raises(KeyboardInterrupt if failure is KeyboardInterrupt else Rejected) as exc:
        gh.scan_github(URL)
    if failure is not KeyboardInterrupt:
        assert "sensitive" not in str(exc.value)
    assert not list(tmp_path.iterdir())


def test_expired_deadline():
    with pytest.raises(Rejected, match="download_timeout"):
        gh.copy_zip(Response(b"hello"), BytesIO(), 20, monotonic() - 1)


def test_github_cli_and_offline_boundary(monkeypatch, capsys):
    calls = mock_requests(monkeypatch, Response(status=302, Location=TARGET), Response(sample()))
    assert main(["scan", URL, "--format", "json"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "error"
    assert not calls
    assert main(["github", URL, "--format", "json", "--osv-preview"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["osv_preview"] == []
    assert report["source"]["repository"] == "example/repo"
    assert len(calls) == 2


def test_failed_github_cli_omits_raw_input(capsys):
    assert main(["github", URL + "?secret", "--format", "json"]) == 2
    output = capsys.readouterr().out
    assert "secret" not in output and json.loads(output)["error"] == "invalid_github_url"


def test_file_limit_preserves_partial_github_report(monkeypatch, capsys, tmp_path):
    mock_requests(monkeypatch, Response(status=302, Location=TARGET), Response(sample()))
    assert main(["github", URL, "--max-files", "1", "--format", "json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "partial"
    assert report["coverage"]["stopped_reason"] == "file_limit"
    assert report["coverage"]["snapshot_files"] == 2
    assert report["coverage"]["files_found"] == 1
    assert not list(tmp_path.iterdir())


def test_download_profile_override(monkeypatch, capsys):
    for flags, expected in [([], 900), (["--max-download-seconds", "42"], 42)]:
        mock_requests(monkeypatch, Response(status=302, Location=TARGET), Response(sample()))
        assert main(["github", URL, "--profile", "large", "--format", "json", *flags]) == 0
        assert json.loads(capsys.readouterr().out)["limits"]["max_download_seconds"] == expected


def test_github_cli_budget(monkeypatch, capsys):
    mock_requests(monkeypatch, Response(status=302, Location=TARGET), Response(sample()))
    assert main(["github", URL, "--max-download-bytes", "1"]) == 2
    assert "download_size_limit" in capsys.readouterr().out


def test_tls_uses_validated_address_and_original_hostname(monkeypatch):
    events = []

    def resolve(name, port, **kwargs):
        events.append(("dns", name))
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", port))]

    class FakeSocket:
        def __init__(self, *args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def settimeout(self, seconds):
            assert 0 < seconds <= 8

        def connect(self, address):
            events.append(("connect", address))

    def handshake(sock, server_hostname):
        events.append(("tls", server_hostname))

    client = gh.PublicHTTPS(gh.CODELOAD, monotonic() + 10)
    assert client.tls.check_hostname and client.tls.verify_mode == gh.ssl.CERT_REQUIRED
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "socket", FakeSocket)
    monkeypatch.setattr(client.tls, "wrap_socket", handshake)
    client.connect()
    assert events == [("dns", gh.CODELOAD), ("connect", ("1.1.1.1", 443)), ("tls", gh.CODELOAD)]


@pytest.mark.parametrize("status,reason", [
    (404, "github_not_found_or_private"), (403, "github_access_or_rate_limit"),
    (429, "github_access_or_rate_limit"),
])
def test_anonymous_request_and_error_mapping(monkeypatch, status, reason, tmp_path):
    closed = []

    class FakeClient:
        def __init__(self, host, deadline):
            assert host == "api.github.com" and deadline > monotonic()

        def request(self, method, path, headers):
            assert (method, path) == ("GET", "/repos/example/repo/zipball/HEAD")
            assert set(headers) == {"Accept", "Accept-Encoding", "User-Agent"}

        def getresponse(self):
            return Response(b"private error message", status)

        def close(self):
            closed.append(True)

    monkeypatch.setattr(gh, "PublicHTTPS", FakeClient)
    with pytest.raises(Rejected) as error:
        gh.scan_github(URL)
    assert str(error.value) == reason
    assert closed == [True] and not list(tmp_path.iterdir())


def test_cancel_during_analysis_cleans_snapshot(tmp_path, monkeypatch):
    mock_requests(monkeypatch, Response(status=302, Location=TARGET), Response(sample()))

    def interrupt(stream, limits, start, progress=None, **kwargs):
        assert not stream.closed
        raise KeyboardInterrupt

    monkeypatch.setattr(gh, "scan_snapshot", interrupt)
    with pytest.raises(KeyboardInterrupt):
        gh.scan_github(URL)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("known", [True, False])
def test_progress_uses_real_bytes_without_paths(monkeypatch, capsys, known):
    data = sample()
    headers = {"Content-Length": str(len(data))} if known else {}
    mock_requests(monkeypatch, Response(status=302, Location=TARGET), Response(data, **headers))
    assert main(["github", URL, "--format", "json", "--progress",
                 "--max-download-seconds", "15"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out)["limits"]["max_download_seconds"] == 15
    events = [json.loads(line) for line in out.err.splitlines()]
    assert [e["stage"] for e in events] == [
        "contacting", "waiting", "downloading", "validating", "inspecting"]
    assert events[2]["received"] == len(data)
    assert events[2]["total"] == (len(data) if known else None)
    assert events[2]["elapsed_ms"] >= 0
    assert events[-1]["total"] == 2
    assert "example" not in out.err and "README" not in out.err


def test_byte_updates_are_throttled_and_final(monkeypatch):
    ticks = [0.0]
    monkeypatch.setattr(gh, "monotonic", lambda: ticks[0])

    class Trickle(Response):
        def read1(self, size):
            ticks[0] += .1
            return super().read1(1)

    events = []
    gh.copy_zip(Trickle(b"12345"), BytesIO(), 5, 10, lambda stage, **e: events.append(e))
    assert [e["received"] for e in events] == [1, 4, 5]
    with pytest.raises(Rejected, match="download_timeout"):
        gh.copy_zip(Trickle(b"12345"), BytesIO(), 5, ticks[0] + .2)


def test_stall_cleans_up_and_does_not_leak_errors(monkeypatch, tmp_path, capsys):
    class Stalled(Response):
        def read1(self, size):
            raise TimeoutError("private")
    mock_requests(monkeypatch, Response(status=302, Location=TARGET), Stalled())
    assert main(["github", URL, "--format", "json"]) == 2
    out = capsys.readouterr()
    assert json.loads(out.out)["error"] == "download_stalled"
    assert "private" not in out.out and not out.err and not list(tmp_path.iterdir())


def test_independent_deadlines_and_legacy_shared_budget(monkeypatch):
    ticks = [100.0]
    monkeypatch.setattr(gh, "monotonic", lambda: ticks[0])
    monkeypatch.setattr("sentry_inspector.scanner.monotonic", lambda: ticks[0])

    class Slow(Response):
        def read1(self, size):
            ticks[0] += 1
            return super().read1(size)

    for budget in (0, -1, 2**31):
        with pytest.raises(ValueError):
            gh.scan_github(URL, download_seconds=budget)
    mock_requests(monkeypatch, Response(status=302, Location=TARGET), Slow(sample()),
                  Response(status=302, Location=TARGET), Slow(sample()))
    with pytest.raises(Rejected, match="download_timeout"):
        gh.scan_github(URL, Limits(max_seconds=1))
    result = gh.scan_github(URL, Limits(max_seconds=1), download_seconds=5)
    assert result["status"] == "complete"
    assert result["source"]["download_ms"] == result["coverage"]["duration_ms"] == 2000
