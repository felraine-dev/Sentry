"""Internal line protocol. Input is never evaluated, imported, or used as a path."""
from functools import lru_cache
import json
from pathlib import Path
import sys

from tree_sitter import Language, Parser
import tree_sitter_bash
import tree_sitter_javascript
import tree_sitter_powershell
import tree_sitter_python
import tree_sitter_typescript

GRAMMARS = {
    "Python": tree_sitter_python.language,
    "JavaScript": tree_sitter_javascript.language,
    "TypeScript": tree_sitter_typescript.language_typescript,
    "TSX": tree_sitter_typescript.language_tsx,
    "Bash": tree_sitter_bash.language,
    "PowerShell": tree_sitter_powershell.language,
}

# The isolated interpreter excludes the current and scanned directories.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import python_rules
import javascript_rules

ANALYZERS = {
    "Python": python_rules.analyze,
    "JavaScript": javascript_rules.analyze,
    "TypeScript": javascript_rules.analyze,
    "TSX": javascript_rules.analyze,
}


@lru_cache(maxsize=len(GRAMMARS))
def parser_for(language):
    return Parser(Language(GRAMMARS[language]()))


def nodes(root):
    """Walk iteratively without allocating a recursive Python node hierarchy."""
    cursor = root.walk()
    while True:
        if cursor.node.is_named:
            yield cursor.node
        if cursor.goto_first_child():
            continue
        while not cursor.goto_next_sibling():
            if not cursor.goto_parent():
                return


def inspect(language, text):
    tree = parser_for(language).parse(text.encode("utf-8"))
    root = tree.root_node
    reason = "syntax_error" if root.has_error else None
    if root.descendant_count > 60000:
        return [], "syntax_node_limit"
    hits = []
    analyze = ANALYZERS.get(language)
    if analyze:
        for identifier, node in analyze(nodes(root)):
            if len(hits) == 2048:
                return hits, "syntax_match_limit"
            hits.append((identifier, node.start_point.row + 1, node.end_point.row + 1))
    return hits, reason


if __name__ == "__main__":
    for request in sys.stdin.buffer:
        try:
            result = inspect(*json.loads(request))
        except (ValueError, RuntimeError, RecursionError, OverflowError):
            result = [], "parser_error"
        print(json.dumps(result, separators=(",", ":")), flush=True)
