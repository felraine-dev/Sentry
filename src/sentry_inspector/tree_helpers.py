"""Small bounded helpers shared by trusted Tree-sitter analyzers."""
import re

BASE64 = re.compile(rb"[A-Za-z0-9+/]{128,}={0,2}")
ROOT = re.compile(rb"(?:/|[a-zA-Z]:[\\/])\*?")


def raw(node, limit=256):
    if node is None or node.end_byte - node.start_byte > limit:
        return b""
    return node.text


def unquote(value):
    if len(value) >= 2 and value[:1] in (b"'", b'"') and value[-1:] == value[:1]:
        return value[1:-1]
    return value


def field(node, key):
    return node.child_by_field_name(key) if node is not None else None


def arguments(call):
    args = field(call, "arguments")
    if args is None:
        return []
    return [child for child in args.named_children if child.type != "comment"]


def unwrap(node):
    for _ in range(12):
        if node is None or node.type != "parenthesized_expression":
            break
        node = node.named_child(0)
    return node


def encoded_literal(node):
    value = raw(node, 32768)
    if value[:1] in (b"b", b"B"):
        value = value[1:]
    return bool(BASE64.fullmatch(unquote(value))) and value[:1] in (b"'", b'"')
