"""Trusted, scan-scoped worker for parsing untrusted text outside the CLI."""
import json
from pathlib import Path
import subprocess
import sys
from threading import Timer
from time import monotonic

MAX_SOURCE = 256 * 1024
MAX_RESPONSE = 128 * 1024
WORKER = Path(__file__).resolve().with_name("syntax_worker.py")
PARTIAL = {"syntax_error", "syntax_node_limit", "syntax_match_limit", "parser_error"}


def worker_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--syntax-worker"], Path(sys.executable).parent
    return [sys.executable, "-I", "-B", str(WORKER)], WORKER.parent


class SyntaxWorker:
    """Use a fixed program and working directory. No target paths or shell commands."""

    def __init__(self, deadline):
        self.deadline = deadline
        self.process = None
        self.failures = 0

    def close(self):
        proc, self.process = self.process, None
        if proc is not None:
            with proc:
                if proc.poll() is None:
                    proc.kill()

    def _request(self, data):
        if self.process is None:
            command, directory = worker_command()
            self.process = subprocess.Popen(
                command, cwd=directory,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        proc = self.process
        timer = Timer(max(0, min(3.0, self.deadline - monotonic())), proc.kill)
        timer.start()
        try:
            proc.stdin.write(data)
            proc.stdin.flush()
            response = proc.stdout.readline(MAX_RESPONSE + 1)
            if not response.endswith(b"\n") or len(response) > MAX_RESPONSE:
                raise ValueError("invalid_response")
            return json.loads(response)
        finally:
            timer.cancel()
            timer.join()

    def parse(self, language, text, allowed):
        if len(text.encode("utf-8")) > MAX_SOURCE:
            return [], "syntax_size_limit"
        if self.failures >= 3:
            return [], "parser_unavailable"
        if monotonic() >= self.deadline:
            return [], "time_limit"
        data = json.dumps([language, text]).encode("ascii") + b"\n"
        try:
            hits, reason = self._request(data)
            if reason is not None and reason not in PARTIAL:
                raise ValueError
            if not isinstance(hits, list) or len(hits) > 2048:
                raise ValueError
            last = text.count("\n") + 1
            for rule, start, end in hits:
                if (rule not in allowed or type(start) is not int or type(end) is not int
                        or not 1 <= start <= end <= last):
                    raise ValueError
            return hits, reason
        except (OSError, TypeError, ValueError, RecursionError, subprocess.SubprocessError):
            self.failures += 1
            self.close()
            return [], "parser_failure"
