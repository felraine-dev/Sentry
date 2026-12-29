"""Inventory and report orchestration. The public API is scan(path, limits)."""
from collections import Counter
from contextlib import closing
from dataclasses import asdict, dataclass
import stat
from time import monotonic

from packaging.utils import canonicalize_name

from . import filesystem as fs
from .archive import MAX_ENTRIES, MAX_INDEX, index_archive, read_member
from .classify import classify, shebang_language
from .rules import BY_ID, inspect_text, redact_path
from .syntax import SyntaxWorker

WARNING = "Findings are review signals. Zero findings cannot establish repository safety."
SCHEMA_VERSION = "1.1"


@dataclass(frozen=True)
class Limits:
    max_files: int = 20000
    max_entries: int = 30000
    max_file_bytes: int = 1048576
    max_total_bytes: int = 67108864
    max_download_bytes: int = 32 * 1024 * 1024
    max_extracted_bytes: int = 64 * 1024 * 1024
    max_zip_ratio: int = 200
    max_depth: int = 32
    max_seconds: int = 60
    max_dependencies: int = 10000
    max_findings: int = 2000
    max_index_bytes: int = 8 * 1024 * 1024

    def __post_init__(self):
        for value in asdict(self).values():
            if type(value) is not int or not 1 <= value <= 2**31 - 1:
                raise ValueError("Limits must be positive 32-bit integers.")


MIB = 1024 * 1024
PROFILES = {
    "standard": Limits(),
    "deep": Limits(max_files=100_000, max_entries=150_000, max_seconds=600,
                   max_download_bytes=256 * MIB, max_total_bytes=512 * MIB,
                   max_extracted_bytes=512 * MIB, max_index_bytes=32 * MIB,
                   max_file_bytes=4 * MIB),
    "large": Limits(max_files=500_000, max_entries=MAX_ENTRIES, max_seconds=1800,
                    max_download_bytes=1024 * MIB, max_total_bytes=1536 * MIB,
                    max_extracted_bytes=1536 * MIB, max_index_bytes=MAX_INDEX,
                    max_file_bytes=8 * MIB),
}
DOWNLOAD_SECONDS = {"standard": 60, "deep": 300, "large": 900}
EXCLUDED = frozenset({"node_modules", ".venv", "__pycache__", "dist", "build", "target", "vendor"})


class StopScan(Exception):
    pass


class _Scan:
    def __init__(self, limits, *, start=None, progress=None, sink=None, exclude_generated=False):
        self.limits = limits
        self.progress = progress
        self.sink = sink
        self.exclude_generated = exclude_generated
        self.file_count = 0
        self.skip_counts = Counter()
        self.extensions = Counter()
        self.languages = Counter()
        self.start = monotonic() if start is None else start
        self.syntax = SyntaxWorker(self.start + limits.max_seconds)
        self.files = []
        self.dependencies = []
        self.findings = []
        self.skipped = []
        self.directories = self.entries = self.analyzed = self.bytes_read = 0
        self.snapshot_files = None
        self.current = "."

    def check_time(self):
        if monotonic() - self.start >= self.limits.max_seconds:
            raise StopScan("time_limit")

    def skip(self, reason, path=None):
        self.skip_counts[reason] += 1
        row = dict(path=redact_path(path or self.current), reason=reason)
        if self.sink:
            self.sink("S", row)
        else:
            self.skipped.append(row)

    def emit(self, rule, line, evidence, *, end=None, source="sentry.builtin"):
        if len(self.findings) >= self.limits.max_findings:
            raise StopScan("finding_limit")
        finding = rule.finding(len(self.findings) + 1, self.current, line, evidence, source=source)
        if end is not None:
            finding["line_end"] = end
        self.findings.append(finding)

    def record(self, name, version, kind, *, ecosystem="npm", conditional=False):
        self.check_time()
        if len(self.dependencies) >= self.limits.max_dependencies:
            raise StopScan("dependency_limit")
        display_name = redact_path(name)
        if ecosystem == "PyPI" and display_name == name:
            display_name = canonicalize_name(name)
        row = dict(
            ecosystem=ecosystem, name=display_name, version=version, kind=kind,
            path=redact_path(self.current), status="unchecked" if version else "unresolved",
        )
        if conditional:
            row["conditional"] = True
        self.dependencies.append(row)

    def account(self, count):
        # Even discarded reads consume budget if an entry changes mid-scan.
        self.bytes_read += count
        self.check_time()

    def inspect(self, size, read, *, hard_link=False):
        if self.file_count >= self.limits.max_files:
            raise StopScan("file_limit")
        item = classify(self.current, size)
        self.file_count += 1
        interval = 250 if self.file_count > 1000 else 25
        if self.progress and (self.file_count == 1 or self.file_count % interval == 0):
            self.progress("inspecting", self.file_count)
        try:
            self.inspect_content(item, size, read, hard_link)
        finally:
            item["path"] = redact_path(self.current)
            # A dotted credential can become a suffix without its matching
            # assignment prefix. Only display a suffix still present after redaction.
            ext = item["extension"]
            if item["path"] != self.current and not item["path"].lower().endswith(ext):
                ext = "[credential redacted]"
            ext = item["extension"] = redact_path(ext)
            # Keep adversarial unique suffixes from dominating the summary.
            if len(self.extensions) >= 10_000 and ext not in self.extensions:
                ext = "[other]"
            self.extensions[ext] += 1
            if item["language"]:
                self.languages[item["language"]] += 1
            if self.sink:
                self.sink("F", item)
            else:
                self.files.append(item)

    def inspect_content(self, item, size, read, hard_link):
        if "executable" in item["roles"]:
            rule = BY_ID["BIN001"]
            self.emit(rule, None, rule.evidence)
        if hard_link:
            return self.skip("hard_link")
        if "archive" in item["roles"]:
            return self.skip("archive")
        if size > self.limits.max_file_bytes:
            return self.skip("file_size_limit")
        if size > self.limits.max_total_bytes - self.bytes_read:
            return self.skip("total_size_limit")
        data = read()
        self.check_time()
        if data.startswith((b"MZ", b"\x7fELF")):
            if "executable" not in item["roles"]:
                rule = BY_ID["BIN001"]
                self.emit(rule, None, rule.evidence)
            return self.skip("binary")
        if b"\0" in data or "executable" in item["roles"]:
            return self.skip("binary")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return self.skip("non_utf8")
        if not item["extension"] and not item["language"]:
            item["language"] = shebang_language(text)
        reason = inspect_text(item, text, self.emit, self.check_time, self.record, self.syntax)
        if reason:
            self.skip(reason)
        else:
            self.analyzed += 1

    def inspect_entry(self, parent, parts, entry, device, visited):
        name, identity, attributes = entry
        self.current = "/".join((*parts, name))
        if len(self.current) > 1024:
            raise fs.Rejected("path_length_limit")
        info = fs.metadata(parent, name, identity, attributes)
        if info.st_dev != device:
            raise fs.Rejected("different_device")
        if stat.S_ISREG(info.st_mode):
            def read():
                return fs.read_file(parent, name, info, self.limits.max_file_bytes, self.account)
            return self.inspect(info.st_size, read, hard_link=info.st_nlink != 1)
        if not stat.S_ISDIR(info.st_mode):
            raise fs.Rejected("special_file")

        self.directories += 1
        if name.lower() == ".git":
            raise fs.Rejected("git_metadata")
        if self.exclude_generated and name.lower() in EXCLUDED:
            raise fs.Rejected("excluded_directory")
        if len(parts) >= self.limits.max_depth:
            raise fs.Rejected("depth_limit")
        if info.st_ino in visited:
            raise fs.Rejected("repeated_directory")
        visited.add(info.st_ino)
        return (*parts, name), info

    def walk(self, root, root_info):
        pending = [((), root_info)]
        visited = {root_info.st_ino}
        while pending:
            parts, expected = pending.pop()
            relative = "/".join(parts) or "."
            self.current = relative
            self.check_time()
            try:
                with (fs.directory(root, parts, expected) as (directory, _),
                      closing(fs.entries(directory)) as entries):
                    for entry in entries:
                        self.current = relative
                        self.check_time()
                        if self.entries >= self.limits.max_entries:
                            raise StopScan("entry_limit")
                        self.entries += 1
                        try:
                            child = self.inspect_entry(directory, parts, entry, root_info.st_dev, visited)
                            if child is not None:
                                pending.append(child)
                        except fs.Rejected as exc:
                            self.skip(str(exc))
                        except OSError:
                            self.skip("entry_io_error")
            except fs.Rejected as exc:
                self.skip(str(exc), relative)
            except OSError:
                self.skip("directory_io_error", relative)
        self.current = "."
        self.check_time()

    def local(self, root):
        with fs.open_root(root) as (directory, info):
            self.walk(directory, info)

    def snapshot(self, stream):
        members, self.directories = index_archive(stream, self.limits, self.check_time, self.progress)
        self.snapshot_files = len(members)
        self.entries = self.directories + len(members)
        if self.progress and not self.exclude_generated:
            self.progress("indexed", self.snapshot_files)
        excluded = set()
        for member in members:
            self.current = member.path
            self.check_time()
            if self.exclude_generated:
                parts = member.path.split("/")
                index = next((i for i, name in enumerate(parts[:-1]) if name.lower() in EXCLUDED), None)
                if index is not None:
                    directory = "/".join(parts[:index + 1])
                    if directory not in excluded:
                        self.skip("excluded_directory", directory)
                        excluded.add(directory)
                    continue

            def read(entry=member):
                data = read_member(stream, entry, self.check_time)
                self.account(len(data))
                return data

            self.inspect(member.info.file_size, read)
        self.check_time()

    def run(self, inspect_input, value):
        stopped = None
        try:
            inspect_input(value)
        except StopScan as exc:
            stopped = str(exc)
            self.skip(stopped)
        finally:
            self.syntax.close()
        for row in self.findings:
            row["path"] = redact_path(row["path"])
        inventory = dict(
            files=self.files,
            extensions=dict(self.extensions),
            languages=dict(self.languages),
        )
        coverage = dict(
            entries_seen=self.entries, files_found=self.file_count,
            directories_found=self.directories, text_files_analyzed=self.analyzed,
            bytes_read=self.bytes_read, skipped_entries=self.skip_counts.total(),
            skip_counts=dict(self.skip_counts), exclude_generated=self.exclude_generated,
            stopped_reason=stopped, duration_ms=round((monotonic() - self.start) * 1000, 2),
        )
        if self.snapshot_files is not None:
            coverage["snapshot_files"] = self.snapshot_files
        return dict(schema_version=SCHEMA_VERSION, status="partial" if self.skip_counts else "complete",
                    warning=WARNING, limits=asdict(self.limits), coverage=coverage,
                    dependencies=self.dependencies, inventory=inventory, skipped=self.skipped, findings=self.findings)


def scan(path, limits=Limits(), *, progress=None, sink=None, exclude_generated=False):
    scanner = _Scan(limits, progress=progress, sink=sink, exclude_generated=exclude_generated)
    return scanner.run(scanner.local, path)


def scan_snapshot(stream, limits, *, start=None, progress=None, sink=None, exclude_generated=False):
    scanner = _Scan(limits, start=start, progress=progress, sink=sink, exclude_generated=exclude_generated)
    return scanner.run(scanner.snapshot, stream)
