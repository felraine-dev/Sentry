"""Incremental inventory output. The desktop consumes tagged lines over its private pipe."""
import json
import sys


class RowError(RuntimeError):
    pass


class Rows:
    def __init__(self, stack, desktop):
        self.desktop = desktop
        if not desktop:
            from tempfile import SpooledTemporaryFile
            self.streams = {tag: stack.enter_context(SpooledTemporaryFile(
                max_size=1024 * 1024, mode="w+t", encoding="ascii", newline="\n"))
                for tag in ("F", "S")}

    def append(self, tag, row):
        line = json.dumps(row, ensure_ascii=True, separators=(",", ":")) + "\n"
        try:
            if self.desktop:
                sys.stdout.write(tag + "\t" + line)
            else:
                self.streams[tag].write(line)
        except OSError as exc:
            # File traversal handles source IO errors separately.
            raise RowError from exc

    def lines(self, tag):
        stream = self.streams[tag]
        stream.seek(0)
        yield from stream

    def write_json(self, report):
        # Serialize small summary fields separately so a large list never
        # requires a second complete JSON string in memory.
        summary = {k: v for k, v in report.items() if k not in ("inventory", "skipped")}
        inventory = {k: v for k, v in report["inventory"].items() if k != "files"}
        write = sys.stdout.write
        write(json.dumps(summary)[:-1] + ',"inventory":' + json.dumps(inventory)[:-1])
        for tag, prefix in (("F", ',"files":['), ("S", ']},"skipped":[')):
            write(prefix)
            for index, line in enumerate(self.lines(tag)):
                if index:
                    write(",")
                write(line.rstrip("\n"))
        write("]}\n")
