"""Bash and PowerShell command boundaries, arguments and pipeline relationships."""
import re

from .tree_helpers import BASE64, ROOT, field, raw, unquote

DOWNLOAD = {b"curl", b"wget", b"invoke-webrequest", b"iwr", b"irm", b"invoke-restmethod"}
POWERSHELL = {b"powershell", b"pwsh"}
EVALUATE = {b"iex", b"invoke-expression"}
ENCODED = re.compile(rb"[a-zA-Z0-9+/]{24,}={0,2}")


def command(node, ps):
    if node.type != "command":
        return b"", []
    if ps:
        name = raw(field(node, "command_name"))
        elements = field(node, "command_elements")
        parts = elements.named_children if elements else []
        parts = [x for x in parts if x.type not in ("command_argument_sep", "comment")]
    else:
        name = raw(field(node, "name"))
        parts = node.children_by_field_name("argument")
    name = unquote(name).replace(b"\\", b"/").rsplit(b"/", 1)[-1]
    if ps:
        name = name.lower()
    name = name.removesuffix(b".exe")
    args = [unquote(raw(x, 32768)) for x in parts]
    if not ps and name in (b"sudo", b"env", b"command") and args:
        name, args = args[0].rsplit(b"/", 1)[-1], args[1:]
    return name, args


def streams_download(name, args, ps):
    if name not in DOWNLOAD or not args:
        return False
    if name == b"curl" and any(x in (b"-o", b"--output", b"-O", b"--remote-name") for x in args):
        return False
    if name == b"wget" and not ps:
        return any(x.endswith(b"O-") or x == b"--output-document=-" for x in args) or (
            b"-O" in args and b"-" in args)
    return not any(x.lower() == b"-outfile" for x in args)


def evaluates_download(node):
    """Accept only a single nested command, optionally followed by .Content."""
    elements = field(node, "command_elements")
    if elements is None:
        return False
    inputs = [n for n in elements.named_children if n.type != "command_argument_sep"]
    if len(inputs) != 1:
        return False
    current = inputs[0]
    wrappers = {"array_literal_expression", "unary_expression", "parenthesized_expression",
                "pipeline", "pipeline_chain"}
    for _ in range(8):
        if current.type == "command":
            name, args = command(current, True)
            return streams_download(name, args, True)
        if current.type == "member_access" and current.named_child_count == 2:
            if raw(current.named_child(1)).lower() != b"content":
                return False
        elif current.type not in wrappers or current.named_child_count != 1:
            return False
        current = current.named_child(0)
    return False


def reads_script(name, args):
    if name in EVALUATE:
        return not args
    if name in (b"bash", b"sh", b"zsh", b"dash"):
        return not args or args[0] in (b"-", b"-s")
    if name in POWERSHELL:
        return not args or args[-1] == b"-"
    return False


def root_removal(name, args, ps):
    if not any(ROOT.fullmatch(x) for x in args):
        return False
    if ps:
        options = {x.lower() for x in args}
        return name in (b"remove-item", b"rm", b"ri") and {b"-recurse", b"-force"} <= options
    flags = b"".join(x[1:] for x in args if x.startswith(b"-") and not x.startswith(b"--"))
    return (name == b"rm" and (b"r" in flags or b"R" in flags or b"--recursive" in args)
            and (b"f" in flags or b"--force" in args))


def analyze(nodes, ps):
    for node in nodes:
        if node.type == ("pipeline_chain" if ps else "pipeline"):
            downloaded = False
            for stage in node.named_children:
                if stage.type == "comment":
                    continue
                name, args = command(stage, ps)
                if downloaded and reads_script(name, args):
                    yield "RUN001", node
                    break
                downloaded = streams_download(name, args, ps)
        elif node.type == "command":
            name, args = command(node, ps)
            if not args:
                continue
            if (ps and name in EVALUATE) or (not ps and name == b"eval"):
                yield ("RUN006" if ps and evaluates_download(node) else "RUN002"), node
            if root_removal(name, args, ps):
                yield ("FS002" if ps else "FS001"), node
            if name in POWERSHELL or (ps and name == b"start-process"):
                options = [x.lower() for x in args]
                for flag, value in zip(options, options[1:]):
                    if flag == b"-windowstyle" and value == b"hidden":
                        yield "RUN003", node
                    if name in POWERSHELL:
                        if flag in (b"-enc", b"-encodedcommand") and ENCODED.fullmatch(value):
                            yield "ENC001", node
                        if flag in (b"-ep", b"-executionpolicy") and value == b"bypass":
                            yield "PS001", node
        elif ps and node.type == "invokation_expression":
            # The PowerShell grammar spells this node type "invokation".
            if any(c.type == "member_name" and raw(c).lower() == b"frombase64string"
                   for c in node.named_children):
                for child in node.named_children:
                    if child.type == "argument_list" and BASE64.fullmatch(
                            unquote(raw(child, 32768)[1:-1].strip())):
                        yield "ENC002", node


def bash(nodes):
    return analyze(nodes, False)


def powershell(nodes):
    return analyze(nodes, True)
