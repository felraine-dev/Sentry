"""Console adapter. Never print raw target text or exception messages."""
import argparse
from contextlib import ExitStack
from dataclasses import asdict
import json
import sys

from . import __version__
from .limits import DOWNLOAD_SECONDS, PROFILES, Limits
from .rules import RULES


def quoted(value):
    return json.dumps(value, ensure_ascii=True)


def print_report(report):
    c = report["coverage"]
    print(f"Sentry | {report['status']} | {c['duration_ms']} ms")
    if "source" in report:
        source = report["source"]
        print(f"GitHub {source['repository']} ({source['ref']}) | {source['download_bytes']} bytes")
        print("Archive SHA-256:", source["archive_sha256"])
    print(f"{c['files_found']} files, {c['directories_found']} directories, "
          f"{c['text_files_analyzed']} text files analyzed, {c['bytes_read']} bytes read")
    print(f"{len(report['findings'])} findings, {c['skipped_entries']} skipped entries")
    if report["dependencies"]:
        rows = report["dependencies"]
        unresolved = sum(d["status"] == "unresolved" for d in rows)
        unchecked = sum(d["status"] == "unchecked" for d in rows)
        print(f"{len(rows)} dependency entries, {unresolved} unresolved, {unchecked} unchecked")
    if "osv_preview" in report:
        print("Offline preview. Use --osv with each trusted public coordinate to send it to api.osv.dev.")
        for label in report["osv_preview"]:
            print(" ", label)
    if "osv" in report:
        print("OSV results by exact version. No match does not rule out vulnerabilities.")
        for label, result in report["osv"]["results"].items():
            print(" ", label, result["status"], *result.get("ids", []))
        if report["osv"]["omitted_findings"]:
            print("Finding limit reached. Additional matches appear in OSV results.")
    elif report["dependencies"]:
        print("No vulnerability lookups performed.")
    for f in report["findings"]:
        location = quoted(f["path"])
        if f["line_start"]:
            location += f":{f['line_start']}"
            if f["line_end"] != f["line_start"]:
                location += f"-{f['line_end']}"
        print(f"{f['rule_id']} [{f['severity']}, {f['confidence']} confidence] "
              f"{location} {f['title']}")
        print("  Evidence:", ascii(f["evidence"]))
        print("  Review:", f["recommended_action"])
    for skip in report["skipped"]:
        print("Skipped", quoted(skip["path"]), skip["reason"])
    if c["stopped_reason"]:
        if "snapshot_files" in c:
            print(f"Stopped early. Inventoried {c['files_found']} of {c['snapshot_files']} snapshot files.")
        else:
            print("Traversal stopped early. Remaining entries are unknown.")
        if c["stopped_reason"] == "file_limit":
            print("File count limit reached. Increase --max-files within the entry budget or scan smaller folders.")
    print(report["warning"])


def scan_options(inspect):
    inspect.add_argument("--desktop-rows", action="store_true", help=argparse.SUPPRESS)
    inspect.add_argument("--exclude-generated", action="store_true",
                         help="skip common build and dependency directories and report exclusions")
    inspect.add_argument("--profile", choices=PROFILES, help="preset limits, overridden by explicit flags")
    inspect.add_argument("--progress", action="store_true", help="write JSON progress events to stderr")
    inspect.add_argument("--format", choices=("text", "json"), default="text")
    mode = inspect.add_mutually_exclusive_group()
    mode.add_argument("--osv-preview", action="store_true",
                      help="list exact coordinates locally without sending them")
    mode.add_argument("--osv", action="append", metavar="ECOSYSTEM:NAME@VERSION",
                      help="send this exact public coordinate to api.osv.dev (repeat up to 50)")
    for key, value in asdict(Limits()).items():
        inspect.add_argument("--" + key.replace("_", "-"), type=int,
                             help=f"standard {value}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sentry", description="Inspect before you execute.")
    parser.add_argument("--version", action="version", version=f"Sentry {__version__}")
    commands = parser.add_subparsers(required=True, dest="action")
    rules = commands.add_parser("rules")
    rules.add_argument("operation", choices=["list"])
    rules.add_argument("--format", choices=("text", "json"), default="text")
    local = commands.add_parser("scan", allow_abbrev=False, help="inspect a local directory")
    local.add_argument("path")
    scan_options(local)
    remote = commands.add_parser("github", allow_abbrev=False,
                                 help="download and inspect a public GitHub default branch")
    remote.add_argument("url", help="https://github.com/OWNER/REPOSITORY")
    remote.add_argument("--max-download-seconds", type=int,
                        help="separate GitHub download budget (default shares --max-seconds)")
    scan_options(remote)
    args = parser.parse_args(argv)
    if args.action == "rules":
        if args.format == "json":
            print(quoted([{k: v for k, v in asdict(rule).items() if k not in ("pattern", "scope")}
                          for rule in RULES]))
            return 0
        for rule in RULES:
            print(rule.rule_id, rule.severity, rule.title)
        return 0
    with ExitStack() as stack:
        return inspect_target(args, stack)


def inspect_target(args, stack):
    from .filesystem import Rejected
    from .rows import Rows, RowError
    from .scanner import SCHEMA_VERSION, scan

    snapshot_files = None

    def event(stage, files=0, **transfer):
        nonlocal snapshot_files
        if stage == "indexed":
            snapshot_files = files
            return
        if stage == "inspecting" and snapshot_files is not None:
            transfer["total"] = snapshot_files
        print(quoted(dict(stage=stage, files=files, **transfer)), file=sys.stderr, flush=True)

    progress = event if args.progress else None
    try:
        options = asdict(PROFILES[args.profile or "standard"])
        options.update({key: getattr(args, key) for key in options if getattr(args, key) is not None})
        limits = Limits(**options)
        rows = Rows(stack, args.desktop_rows)
        kwargs = dict(progress=progress, sink=rows.append, exclude_generated=args.exclude_generated)
        if args.action == "github":
            from .github import scan_github
            seconds = args.max_download_seconds
            if seconds is None and args.profile:
                seconds = DOWNLOAD_SECONDS[args.profile]
            report = scan_github(args.url, limits, transfer=progress, download_seconds=seconds, **kwargs)
        else:
            report = scan(args.path, limits, **kwargs)
        if args.profile:
            report["profile"] = args.profile
        if args.osv_preview:
            from .advisories import preview
            report["osv_preview"] = preview(report)
        elif args.osv:
            from .advisories import check_advisories
            if progress:
                progress("advisories", report["coverage"]["files_found"])
            check_advisories(report, args.osv)
    except (OSError, ValueError, OverflowError, RowError) as exc:
        reason = str(exc) if isinstance(exc, Rejected) else "invalid_limits_or_inaccessible_root"
        if isinstance(exc, RowError):
            reason = "report_storage_error"
        error = dict(schema_version=SCHEMA_VERSION, status="error", error=reason)
        print(quoted(error) if args.format == "json" else f"Sentry: {reason}")
        return 2
    if args.desktop_rows:
        print(quoted(report))
    elif args.format == "json":
        rows.write_json(report)
    else:
        report["skipped"] = (json.loads(line) for line in rows.lines("S"))
        print_report(report)
    return 1 if report["status"] == "partial" else 0
