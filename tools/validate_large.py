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


def generate(stream, count):
    with ZipFile(stream, "w") as archive:
        for i in range(count):
            archive.writestr(f"sample/data/{i // 1000}/{i}.txt", b"test")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=("deep", "large"))
    args = parser.parse_args()
    limits = PROFILES[args.profile]
    count = limits.max_files
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as temp, ExitStack() as stack:
        tempfile.tempdir = temp
        stream = stack.enter_context(tempfile.TemporaryFile())
        generate(stream, count)
        print(f"Generated {count} files in {stream.tell()} bytes", flush=True)
        rows = Rows(stack, False)
        report = scan_snapshot(stream, limits, sink=rows.append)
        coverage = report["coverage"]
        size = sum(len(line) for line in rows.lines("F"))
        print(json.dumps({"coverage": coverage, "inventory_bytes": size}), flush=True)
        if (report["status"] != "complete" or coverage["files_found"] != count
                or coverage["text_files_analyzed"] != count or coverage["bytes_read"] != 4 * count
                or sum(1 for _ in rows.lines("F")) != count or report["inventory"]["files"]):
            raise RuntimeError("Incomplete synthetic scan")


if __name__ == "__main__":
    main()
