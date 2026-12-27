"""All source samples are inert strings. Only Sentry's trusted worker is started."""
from time import monotonic

import pytest

from sentry_inspector.syntax import MAX_SOURCE, SyntaxWorker


@pytest.fixture
def worker():
    parser = SyntaxWorker(monotonic() + 20)
    try:
        yield parser
    finally:
        parser.close()


def test_grammars_and_partial_coverage(worker):
    examples = {"Python": "pass", "JavaScript": "void 0;", "TypeScript": "type T = string;",
                "TSX": "const a = <div/>;", "Bash": ":", "PowerShell": "$x = 0"}
    for language, text in examples.items():
        assert worker.parse(language, text, {}) == ([], None)
    assert worker.parse("Python", "def unfinished(", {}) == ([], "syntax_error")
    assert worker.parse("Python", "0\n" * 35000, {}) == ([], "syntax_node_limit")
    assert worker.parse("Python", "pass", {}) == ([], None)


def test_bounds_before_start(worker):
    assert worker.parse("Python", "a" * (MAX_SOURCE + 1), {}) == ([], "syntax_size_limit")
    worker.deadline = 0
    assert worker.parse("Python", "x", {}) == ([], "time_limit")
    assert worker.process is None


@pytest.mark.parametrize("reply", [
    [[["unknown", 1, 1]], None], [[["RUN002", 1, 5]], None], [[], "raw source"],
    [[["RUN002", True, 1]], None], None,
])
def test_bad_worker_reply_is_discarded(worker, monkeypatch, reply):
    monkeypatch.setattr(worker, "_request", lambda data: reply)
    assert worker.parse("Python", "pass", {"RUN002"}) == ([], "parser_failure")
