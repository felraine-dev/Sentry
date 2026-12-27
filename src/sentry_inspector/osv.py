"""Opt-in OSV client. The transport only accepts validated, exact coordinates."""
from dataclasses import dataclass
from http.client import HTTPSConnection, HTTPException
import json
import re
from time import monotonic

from packaging.version import Version

from .dependencies import VERSION as NPM_VERSION
from .rules import invalid_constant, unique_object

HOST = "api.osv.dev"
ENDPOINT = "/v1/querybatch"
MAX_COORDINATES = 50
MAX_PAGES = 3
MAX_RESPONSE = 1024 * 1024
MAX_IDS = 500
TIMEOUT = 5
BUDGET = 15
ADVISORY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}")
PYPI_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
NPM_NAME = re.compile(r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*")


@dataclass(frozen=True, order=True)
class Coordinate:
    ecosystem: str
    name: str
    version: str

    def __post_init__(self):
        if (not isinstance(self.name, str) or not isinstance(self.version, str)
                or len(self.name) > 214 or len(self.version) > 64):
            raise ValueError("invalid_coordinate")
        if self.ecosystem == "npm":
            if NPM_NAME.fullmatch(self.name) and NPM_VERSION.fullmatch(self.version):
                return
        if self.ecosystem == "PyPI" and PYPI_NAME.fullmatch(self.name):
            parsed = Version(self.version)
            if not parsed.local and str(parsed) == self.version:
                return
        raise ValueError("invalid_coordinate")

    def label(self):
        return f"{self.ecosystem}:{self.name}@{self.version}"

    def query(self):
        return {"package": {"ecosystem": self.ecosystem, "name": self.name},
                "version": self.version}


def _post(queries, deadline):
    """One direct TLS request. No redirects, proxy discovery, retries or cookies."""
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    connection = HTTPSConnection(HOST, timeout=min(TIMEOUT, remaining))
    try:
        body = json.dumps({"queries": queries}, allow_nan=False).encode("ascii")
        connection.request("POST", ENDPOINT, body=body, headers={
            "Content-Type": "application/json", "Accept": "application/json",
            "Accept-Encoding": "identity",
        })
        with connection.getresponse() as response:
            if (response.status != 200 or response.headers.get_content_type() != "application/json"
                    or response.getheader("Content-Encoding", "identity").lower() != "identity"):
                raise ValueError("unexpected_response")
            payload = bytearray()
            while True:
                if monotonic() >= deadline:
                    raise TimeoutError
                chunk = response.read1(min(65536, MAX_RESPONSE + 1 - len(payload)))
                if not chunk:
                    break
                payload.extend(chunk)
                if len(payload) > MAX_RESPONSE:
                    raise ValueError("response_too_large")
            if response.length or monotonic() >= deadline:
                raise ValueError("incomplete_response")
        return json.loads(payload.decode("utf-8"), object_pairs_hook=unique_object,
                          parse_constant=invalid_constant)
    finally:
        connection.close()


def _page(result):
    if not isinstance(result, dict) or result.keys() - {"vulns", "next_page_token"}:
        raise ValueError("invalid_result")
    entries = result.get("vulns", [])
    token = result.get("next_page_token", "")
    if (not isinstance(entries, list) or len(entries) > MAX_IDS
            or not isinstance(token, str) or len(token) > 2048
            or not token.isascii() or not token.isprintable()):
        raise ValueError("invalid_page")
    ids = set()
    for item in entries:
        identifier = item.get("id") if isinstance(item, dict) else None
        if not isinstance(identifier, str) or not ADVISORY_ID.fullmatch(identifier):
            raise ValueError("invalid_advisory")
        ids.add(identifier)
    return ids, token


def lookup(approved):
    """Map each approved coordinate to sorted OSV IDs, () for no match, None on failure."""
    if len(approved) > MAX_COORDINATES or any(type(c) is not Coordinate for c in approved):
        raise ValueError("invalid_selection")
    deadline = monotonic() + BUDGET
    results = dict.fromkeys(approved)
    pending = {coord: coord.query() for coord in results}
    collected = {coord: set() for coord in results}
    for _ in range(MAX_PAGES):
        if not pending:
            break
        try:
            body = _post(list(pending.values()), deadline)
        except (OSError, HTTPException, ValueError, RecursionError, OverflowError):
            break
        if not isinstance(body, dict) or body.keys() != {"results"}:
            break
        rows = body["results"]
        if not isinstance(rows, list) or len(rows) != len(pending):
            break
        following = {}
        # OSV guarantees response order. Never guess a mapping for a short batch.
        for coord, result in zip(pending, rows, strict=True):
            try:
                ids, token = _page(result)
            except ValueError:
                continue
            collected[coord].update(ids)
            if len(collected[coord]) > MAX_IDS:
                continue
            if token:
                following[coord] = dict(coord.query(), page_token=token)
            else:
                results[coord] = tuple(sorted(collected[coord]))
        pending = following
    return results
