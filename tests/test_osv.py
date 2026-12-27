"""Only synthetic requests. Block accidental live traffic in every test here."""
from email.message import Message
from http.client import HTTPException
from io import BytesIO
import json

import pytest

from sentry_inspector import osv
from sentry_inspector.osv import Coordinate, lookup

PY = Coordinate("PyPI", "sample-pkg", "1.2")
JS = Coordinate("npm", "@scope/demo", "1.0.0")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("live request attempted")
    monkeypatch.setattr(osv, "HTTPSConnection", blocked)


@pytest.mark.parametrize("ecosystem,name,version", [
    ("PyPI", "sample", ">=1"), ("PyPI", "a", "2.0+internal"),
    ("npm", "a/b", "1.0.0"), ("npm", "package", "1.*"),
    ("npm", "@scope/pkg", "git+ssh://private.invalid"),
    ("PyPI", "[credential redacted]", "1"), ("other", "a", "1"),
])
def test_reject_unqueryable(ecosystem, name, version):
    with pytest.raises(ValueError):
        Coordinate(ecosystem, name, version)


def test_empty_or_oversized():
    assert lookup([]) == {}
    with pytest.raises(ValueError):
        lookup([JS] * (osv.MAX_COORDINATES + 1))


def test_order_and_pagination(monkeypatch):
    calls = []
    responses = iter([
        {"results": [{"vulns": [{"id": "OSV-2"}], "next_page_token": "next"}, {}]},
        {"results": [{"vulns": [{"id": "OSV-1"}, {"id": "OSV-2"}]}]},
    ])

    def post(queries, deadline):
        calls.append(queries)
        return next(responses)

    monkeypatch.setattr(osv, "_post", post)
    assert lookup([PY, JS, PY]) == {PY: ("OSV-1", "OSV-2"), JS: ()}
    assert calls == [[PY.query(), JS.query()], [dict(PY.query(), page_token="next")]]


@pytest.mark.parametrize("payload", [
    None, {"results": []}, {"results": [{}], "error": "failure"},
    {"results": [None]}, {"results": [{"error": "failed"}]},
    {"results": [{"vulns": [{"id": "<unsafe>"}]}]},
    {"results": [{"vulns": None}]}, {"results": [{"vulns": ["id"]}]},
    {"results": [{"next_page_token": "infinite"}]},
    {"results": [{"next_page_token": 123}]},
])
def test_bad_response_never_means_no_match(monkeypatch, payload):
    calls = []
    monkeypatch.setattr(osv, "_post", lambda *args: calls.append(1) or payload)
    assert lookup([JS]) == {JS: None}
    assert len(calls) <= osv.MAX_PAGES


@pytest.mark.parametrize("failure", [TimeoutError, OSError, HTTPException])
def test_transport_failure(monkeypatch, failure):
    def fail(*args):
        raise failure("private")
    monkeypatch.setattr(osv, "_post", fail)
    assert lookup([JS, PY]) == {JS: None, PY: None}


def fake_transport(monkeypatch, body, *, status=200, content="application/json", remaining=0):
    class Response(BytesIO):
        headers = Message()
        length = remaining

        def getheader(self, key, default):
            return self.headers.get(key, default)

    class Connection:
        closed = False

        def __init__(self, host, timeout):
            assert host == "api.osv.dev" and 0 < timeout <= 5

        def request(self, method, path, *, body, headers):
            assert method == "POST" and path == "/v1/querybatch"
            assert json.loads(body) == {"queries": [
                {"package": {"name": "sample-pkg", "ecosystem": "PyPI"}, "version": "1.2"}]}
            assert headers["Accept-Encoding"] == "identity"

        def getresponse(self):
            response = Response(body)
            response.status = status
            response.headers["Content-Type"] = content
            return response

        def close(self):
            Connection.closed = True

    monkeypatch.setattr(osv, "HTTPSConnection", Connection)
    return Connection


def test_wire_contract(monkeypatch):
    connection = fake_transport(monkeypatch, b'{"results":[{}]}')
    assert lookup([PY]) == {PY: ()}
    assert connection.closed


@pytest.mark.parametrize("body,options", [
    (b'{"results":[{}]}', dict(status=302)),
    (b'{"results":[{}]}', dict(status=429)),
    (b'{"results":[{}]}', dict(content="text/html")),
    (b'{"results":[{}]}', dict(remaining=10)),
    (b'{"results":[{}],"results":[{}]}', {}),
    (b'{"results":[{}]}' + b" " * osv.MAX_RESPONSE, {}),
    (b'\xff', {}), (b'{"results":NaN}', {}),
])
def test_rejects_untrusted_response(monkeypatch, body, options):
    connection = fake_transport(monkeypatch, body, **options)
    assert lookup([PY]) == {PY: None}
    assert connection.closed
