"""Offline scale check with a disposable, single-volume synthetic ZIP64 file."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sentry_inspector.rows import Rows
from sentry_inspector.scanner import PROFILES, scan_snapshot


def generate(stream, count, folders=None):
    with ZipFile(stream, "w") as archive:
        if folders is not None:
            # Exactly one wrapper plus the combined entry budget. Include
            # explicit directory records so ZIP64 preflight sees them too.
            archive.writestr("sample/", b"")
            for i in range(folders):
                archive.writestr(f"sample/{i}/", b"")
        for i in range(count):
            parent = f"data/{i // 1000}" if folders is None else str(i % folders)
            archive.writestr(f"sample/{parent}/{i}.txt", b"test")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=("deep", "large"))
    parser.add_argument("--fill-folders", action="store_true",
                        help="fill the combined entry budget with explicit folders")
    args = parser.parse_args()
    limits = PROFILES[args.profile]
    count = limits.max_files
    folders = limits.max_entries - count if args.fill_folders else None
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as temp, ExitStack() as stack:
        tempfile.tempdir = temp
        stream = stack.enter_context(tempfile.TemporaryFile())
        generate(stream, count, folders)
        print(f"Generated {count} files in {stream.tell()} bytes", flush=True)
        rows = Rows(stack, False)
        report = scan_snapshot(stream, limits, sink=rows.append)
        coverage = report["coverage"]
        size = sum(len(line) for line in rows.lines("F"))
        print(json.dumps({"coverage": coverage, "inventory_bytes": size}), flush=True)
        if folders is not None and (coverage["directories_found"] != folders
                                    or coverage["entries_seen"] != limits.max_entries):
            raise RuntimeError("Incorrect folder or entry count at the profile limit")
        if (report["status"] != "complete" or coverage["files_found"] != count
                or coverage["text_files_analyzed"] != count or coverage["bytes_read"] != 4 * count
                or sum(1 for _ in rows.lines("F")) != count or report["inventory"]["files"]):
            raise RuntimeError("Incomplete synthetic scan")


if __name__ == "__main__":
    main()
