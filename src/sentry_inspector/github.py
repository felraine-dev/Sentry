"""Explicit, anonymous GitHub snapshot ingestion. No Git, cookies, proxies or arbitrary URLs."""
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address
import re
import socket
import ssl
import tempfile
from time import monotonic

from .filesystem import Rejected
from .scanner import Limits, scan_snapshot

API = "api.github.com"
CODELOAD = "codeload.github.com"
URL = re.compile(
    r"https://github\.com/([a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?)/([a-z0-9_.-]{1,104})/?",
    re.ASCII | re.IGNORECASE,
)


def repository(url):
    match = URL.fullmatch(url)
    if not match:
        raise Rejected("invalid_github_url")
    owner, name = match.groups()
    if name.lower().endswith(".git"):
        name = name[:-4]
    if not name or name in (".", "..") or len(name) > 100 or "--" in owner:
        raise Rejected("invalid_github_url")
    return f"{owner}/{name}"


def remaining(deadline):
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise Rejected("download_timeout")
    return min(8.0, seconds)


def addresses(host):
    if host not in (API, CODELOAD):
        raise Rejected("untrusted_github_host")
    endpoints = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for family, _, _, _, address in endpoints:
        ip = ip_address(address[0])
        if (family not in (socket.AF_INET, socket.AF_INET6) or address[1] != 443
                or not ip.is_global or ip.is_multicast or ip.is_reserved
                or getattr(ip, "ipv4_mapped", None) is not None):
            raise Rejected("non_public_destination")
    return endpoints


class PublicHTTPS(HTTPSConnection):
    """Connect to the actual validated address, retaining hostname verification and SNI."""

    def __init__(self, host, deadline):
        self.deadline = deadline
        self.tls = ssl.create_default_context()
        super().__init__(host, timeout=remaining(deadline), context=self.tls)

    def connect(self):
        last_failure = None
        for family, socktype, proto, _, address in addresses(self.host):
            with socket.socket(family, socktype, proto) as sock:
                sock.settimeout(remaining(self.deadline))
                try:
                    sock.connect(address)
                except OSError as exc:
                    last_failure = exc
                    continue
                sock.settimeout(remaining(self.deadline))
                self.sock = self.tls.wrap_socket(sock, server_hostname=self.host)
                return
        if isinstance(last_failure, TimeoutError):
            raise last_failure
        raise Rejected("github_connection_failed")


@contextmanager
def request(host, path, deadline):
    connection = PublicHTTPS(host, deadline)
    try:
        connection.request("GET", path, headers={
            "User-Agent": "Sentry-Repository-Inspector/0.1",
            "Accept": "application/vnd.github+json" if host == API else "application/zip",
            "Accept-Encoding": "identity",
        })
        with connection.getresponse() as response:
            remaining(deadline)
            if response.status == 404:
                raise Rejected("github_not_found_or_private")
            if response.status in (403, 429):
                raise Rejected("github_access_or_rate_limit")
            yield response
    finally:
        connection.close()


def copy_zip(response, stream, limit, deadline, transfer=None):
    if response.status != 200:
        raise Rejected("github_download_failed")
    if response.getheader("Content-Encoding", "identity").lower() != "identity":
        raise Rejected("unexpected_content_encoding")
    length = response.getheader("Content-Length")
    if length is not None:
        if (not re.fullmatch(r"[0-9]{1,16}", length)
                or response.getheader("Transfer-Encoding") is not None):
            raise Rejected("invalid_download_length")
        length = int(length)
        if length > limit:
            raise Rejected("download_size_limit")
    digest = sha256()
    size = 0
    started = monotonic()
    last_update = None
    reported = 0
    while True:
        remaining(deadline)
        try:
            chunk = response.read1(min(65536, limit + 1 - size))
        except TimeoutError:
            remaining(deadline)
            raise Rejected("download_stalled") from None
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise Rejected("download_size_limit")
        if length is not None and size > length:
            raise Rejected("invalid_download_length")
        digest.update(chunk)
        stream.write(chunk)
        if transfer:
            now = monotonic()
            if last_update is None or now - last_update >= 0.25:
                transfer("downloading", received=size, total=length,
                         elapsed_ms=round((now - started) * 1000))
                last_update, reported = now, size
    remaining(deadline)
    if not size or (length is not None and size != length):
        raise Rejected("incomplete_download")
    if transfer and reported != size:
        transfer("downloading", received=size, total=length,
                 elapsed_ms=round((monotonic() - started) * 1000))
    return size, digest.hexdigest()


def download(repo, stream, limits, deadline, transfer=None):
    # The API generates one redirect. Never use an arbitrary Location as a request target.
    with request(API, f"/repos/{repo}/zipball/HEAD", deadline) as response:
        location = response.getheader("Location", "")
        expected = f"https://{CODELOAD}/{repo}/legacy.zip/HEAD"
        if response.status != 302 or not location.isascii() or location.lower() != expected.lower():
            raise Rejected("untrusted_github_redirect")
    if transfer:
        transfer("waiting")
    with request(CODELOAD, f"/{repo}/legacy.zip/HEAD", deadline) as response:
        return copy_zip(response, stream, limits.max_download_bytes, deadline, transfer)


def scan_github(url, limits=Limits(), *, progress=None, transfer=None, download_seconds=None,
                sink=None, exclude_generated=False):
    """Without an explicit download budget the CLI keeps its shared deadline."""
    repo = repository(url)
    if download_seconds is not None and (
            type(download_seconds) is not int or not 1 <= download_seconds <= 2**31 - 1):
        raise ValueError("Invalid download time limit")
    start = monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="sentry-") as private:
            with tempfile.TemporaryFile(mode="w+b", dir=private) as stream:
                if transfer:
                    transfer("contacting")
                elif progress:
                    progress("downloading", 0)
                deadline = start + (download_seconds or limits.max_seconds)
                size, digest = download(repo, stream, limits, deadline, transfer)
                remaining(deadline)
                downloaded = monotonic()
                if progress:
                    progress("validating", 0)
                result = scan_snapshot(stream, limits, start=downloaded if download_seconds else start,
                                       progress=progress, sink=sink, exclude_generated=exclude_generated)
    except TimeoutError:
        raise Rejected("download_timeout") from None
    except socket.gaierror:
        raise Rejected("github_dns_failed") from None
    except ssl.SSLError:
        raise Rejected("github_tls_failed") from None
    except (OSError, HTTPException):
        raise Rejected("github_network_or_storage_error") from None
    duration = round((downloaded - start) * 1000, 2)
    if download_seconds:
        result["limits"]["max_download_seconds"] = download_seconds
        result["coverage"]["duration_ms"] = round(result["coverage"]["duration_ms"] + duration, 2)
    result["source"] = dict(kind="github", repository=repo, ref="HEAD", download_ms=duration,
                            download_bytes=size, archive_sha256=digest)
    return result
