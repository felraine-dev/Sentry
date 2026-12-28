"""Structural Python signals. Resolve straightforward imports in source order."""
from .tree_helpers import arguments, encoded_literal, field, raw, unquote, unwrap

DECODERS = {b"base64.b64decode", b"base64.urlsafe_b64decode", b"b64decode",
            b"binascii.a2b_base64"}
PROCESS = {b"subprocess." + fn for fn in
           (b"run", b"Popen", b"call", b"check_call", b"check_output")}
HTTP = {b"requests.get", b"httpx.get", b"urllib.request.urlopen"}


def imports(node, aliases):
    module = field(node, "module_name")
    if module is not None and module.type != "dotted_name":
        return
    for entry in node.children_by_field_name("name"):
        if entry.type == "aliased_import":
            key, name = raw(field(entry, "alias")), raw(field(entry, "name"))
        else:
            key = name = raw(entry)
        if not key or not name:
            continue
        aliases[key] = raw(module) + b"." + name if module else name


def callee(node, aliases):
    if node is None or node.type != "call":
        return b""
    target = unwrap(field(node, "function"))
    parts = []
    while target is not None and target.type == "attribute" and len(parts) < 4:
        parts.append(raw(field(target, "attribute")))
        target = field(target, "object")
    if target is None or target.type != "identifier":
        return b""
    name = raw(target)
    return b".".join([aliases.get(name, name), *reversed(parts)])


def evaluated_input(arg, aliases):
    # Direct nesting only. Do not infer provenance across arbitrary expressions.
    if arg.type == "call" and raw(field(field(arg, "function"), "attribute")) in (b"decode", b"read"):
        arg = field(field(arg, "function"), "object")
    if arg is not None and arg.type == "attribute" and raw(field(arg, "attribute")) in (b"text", b"content"):
        arg = field(arg, "object")
    name = callee(arg, aliases)
    if name in DECODERS:
        return "RUN005"
    if name in HTTP:
        return "RUN006"
    return "RUN002"


def primary_input(args, name):
    """Use the actual operand even when options precede it in a keyword call."""
    if args[0].type != "keyword_argument":
        return unwrap(args[0])
    if name in PROCESS:
        key = b"args"
    elif name == b"shutil.rmtree":
        key = b"path"
    elif name in DECODERS:
        key = b"s"
    elif name == b"os.system":
        key = b"command"
    elif name in (b"pickle.load", b"pickle.loads", b"_pickle.loads"):
        key = b"file" if name == b"pickle.load" else b"data"
    else:
        return None
    for opt in args:
        if opt.type == "keyword_argument" and raw(field(opt, "name")) == key:
            return unwrap(field(opt, "value"))
    return None


def analyze(nodes):
    aliases = {}
    for node in nodes:
        if node.type in ("import_statement", "import_from_statement"):
            imports(node, aliases)
        if node.type != "call":
            continue
        name = callee(node, aliases)
        args = arguments(node)
        if not args:
            continue
        arg = primary_input(args, name)
        if arg is None:
            continue
        if name in (b"exec", b"eval", b"builtins.eval", b"builtins.exec"):
            yield evaluated_input(arg, aliases), node
        elif name in DECODERS and encoded_literal(arg):
            yield "ENC002", node
        elif name in (b"pickle.load", b"pickle.loads", b"_pickle.loads"):
            yield "PY001", node
        elif name == b"shutil.rmtree" and unquote(raw(arg)) == b"/":
            yield "FS002", node
        elif name in PROCESS or name == b"os.system":
            shell = name == b"os.system" or any(
                opt.type == "keyword_argument" and raw(field(opt, "name")) == b"shell"
                and raw(field(opt, "value")) == b"True" for opt in args)
            if shell and (arg.type != "string" or any(
                    part.type == "interpolation" for part in arg.named_children)):
                yield "RUN004", node
