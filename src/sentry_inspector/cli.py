"""Console adapter. Never print raw target text or exception messages."""
import argparse
from dataclasses import asdict
import json

from .filesystem import Rejected
from .rules import RULES
from .scanner import Limits, scan


def quoted(value):
    return json.dumps(value, ensure_ascii=True)


def print_report(report):
    c = report["coverage"]
    print(f"Sentry | {report['status']} | {c['duration_ms']} ms")
    print(f"{c['files_found']} files, {c['directories_found']} directories, "
          f"{c['text_files_analyzed']} text files analyzed, {c['bytes_read']} bytes read")
    print(f"{len(report['findings'])} findings, {c['skipped_entries']} skipped entries")
    if report["dependencies"]:
        unresolved = sum(d["version"] is None for d in report["dependencies"])
        print(f"{len(report['dependencies'])} dependencies, {unresolved} unresolved. "
              "No vulnerability lookups performed.")
    for f in report["findings"]:
        location = quoted(f["path"])
        if f["line_start"]:
            location += f":{f['line_start']}"
        print(f"{f['rule_id']} [{f['severity']}, {f['confidence']} confidence] "
              f"{location} {f['title']}")
        print("  Evidence:", ascii(f["evidence"]))
        print("  Review:", f["recommended_action"])
    for skip in report["skipped"]:
        print("Skipped", quoted(skip["path"]), skip["reason"])
    if c["stopped_reason"]:
        print("Traversal stopped early. Remaining entries are unknown.")
    print(report["warning"])


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sentry", description="Inspect before you execute.")
    commands = parser.add_subparsers(required=True, dest="action")
    commands.add_parser("rules").add_argument("operation", choices=["list"])
    inspect = commands.add_parser("scan")
    inspect.add_argument("path")
    inspect.add_argument("--format", choices=("text", "json"), default="text")
    for key, value in asdict(Limits()).items():
        inspect.add_argument("--" + key.replace("_", "-"), type=int,
                             default=value, help=f"default {value}")
    args = parser.parse_args(argv)
    if args.action == "rules":
        for rule in RULES:
            print(rule.rule_id, rule.severity, rule.title)
        return 0
    try:
        limits = Limits(**{key: getattr(args, key) for key in asdict(Limits())})
        if not args.path:
            raise Rejected("invalid_root")
        report = scan(args.path, limits)
    except (OSError, ValueError, OverflowError) as exc:
        reason = str(exc) if isinstance(exc, Rejected) else "invalid_limits_or_inaccessible_root"
        error = dict(schema_version="1.0", status="error", error=reason)
        print(quoted(error) if args.format == "json" else f"Sentry: {reason}")
        return 2
    if args.format == "json":
        print(quoted(report))
    else:
        print_report(report)
    return 1 if report["status"] == "partial" else 0
