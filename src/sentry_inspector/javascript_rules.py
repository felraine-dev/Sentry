"""JavaScript, JSX, TypeScript and TSX call and constructor analysis."""
from .tree_helpers import ROOT, arguments, encoded_literal, field, raw, unquote, unwrap

MODULES = {b"child_process", b"fs", b"fs/promises"}


def module_name(source):
    if source is not None and source.type == "string":
        module = unquote(raw(source)).removeprefix(b"node:")
        if module in MODULES:
            return module
    return None


def required(node):
    if node is not None and node.type == "call_expression" and raw(field(node, "function")) == b"require":
        args = arguments(node)
        if len(args) == 1:
            return module_name(args[0])
    return None


def bind(node, aliases):
    if node.type == "import_statement":
        module = module_name(field(node, "source"))
        clause = node.named_child(0)
        if not module or clause is None or clause.type != "import_clause":
            return
        for entry in clause.named_children:
            if entry.type == "identifier":
                aliases[raw(entry)] = module
            elif entry.type == "namespace_import":
                aliases[raw(entry.named_child(0))] = module
            elif entry.type == "named_imports":
                for child in entry.named_children:
                    if child.type == "import_specifier":
                        name = raw(field(child, "name"))
                        aliases[raw(field(child, "alias")) or name] = module + b"." + name
    elif node.type == "variable_declarator":
        module = required(field(node, "value"))
        target = field(node, "name")
        if not module or target is None:
            return
        if target.type == "identifier":
            aliases[raw(target)] = module
        elif target.type == "object_pattern":
            for child in target.named_children:
                if child.type == "shorthand_property_identifier_pattern":
                    aliases[raw(child)] = module + b"." + raw(child)
                elif child.type == "pair_pattern":
                    aliases[raw(field(child, "value"))] = module + b"." + raw(field(child, "key"))


def callee(node, aliases):
    if node is None or node.type not in ("call_expression", "new_expression"):
        return b""
    name = unwrap(field(node, "function") or field(node, "constructor"))
    if name is None:
        return b""
    if name.type == "identifier":
        key = raw(name)
        return aliases.get(key, key) if key else b""
    if name.type == "member_expression":
        obj = field(name, "object")
        key = raw(obj)
        owner = required(obj) or (aliases.get(key, key) if key else b"")
        return owner + b"." + raw(field(name, "property"))
    return b""


def decoder(node, aliases):
    name = callee(node, aliases)
    if name in (b"atob", b"window.atob", b"globalThis.atob"):
        return True
    if name == b"Buffer.from":
        args = arguments(node)
        return len(args) > 1 and unquote(raw(args[1])) == b"base64"
    return False


def dynamic(node):
    if node.type == "template_string":
        return any(c.type == "template_substitution" for c in node.named_children)
    return node.type != "string"


def option_is_true(options, key):
    return any(
        opt.type == "object" and any(
            pair.type == "pair" and unquote(raw(field(pair, "key"))) == key
            and raw(field(pair, "value")) == b"true" for pair in opt.named_children
        ) for opt in options
    )


def analyze(nodes):
    aliases = {}
    for node in nodes:
        if node.type in ("import_statement", "variable_declarator"):
            bind(node, aliases)
        if node.type not in ("call_expression", "new_expression"):
            continue
        name = callee(node, aliases)
        args = arguments(node)
        if not args:
            continue
        first = unwrap(args[0])
        if first is None:
            continue
        if name in (b"eval", b"window.eval", b"globalThis.eval"):
            inner = first
            if raw(field(field(inner, "function"), "property")) == b"toString":
                inner = field(field(inner, "function"), "object")
            yield ("RUN005" if decoder(inner, aliases) else "RUN002"), node
        elif name in (b"Function", b"window.Function", b"globalThis.Function"):
            yield "JS001", node
        elif decoder(node, aliases) and encoded_literal(first):
            yield "ENC002", node
        elif name in (b"child_process.exec", b"child_process.execSync") and dynamic(first):
            yield "RUN004", node
        elif name in (b"child_process.spawn", b"child_process.spawnSync"):
            if option_is_true(args[1:], b"shell") and dynamic(first):
                yield "RUN004", node
        elif name in (b"fs.rm", b"fs.rmSync", b"fs/promises.rm"):
            if ROOT.fullmatch(unquote(raw(first))) and option_is_true(args[1:], b"recursive"):
                yield "FS002", node
