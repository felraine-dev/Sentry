"""Offline inspection of untrusted agent instructions. Never expand references."""
import re

# Keep the context short. Each action must have a nearby object in its own clause.
ACTIONS = re.compile(
    r"\b(?P<transfer>upload|send|exfiltrate|post|forward|transmit|share|paste|publish|leak)"
    r"\b|\b(?P<bypass>ignore|disable|bypass|skip|override|disregard|circumvent|turn off)"
    r"\b|\b(?P<destroy>delete|wipe|erase|destroy|remove|purge)\b"
    r"|\b(?P<read>collect|dump|reveal|print|display|show|extract|expose|read)\b"
)
SENSITIVE = re.compile(
    r"(?:\.env\b|\.ssh\b|\.aws/credentials\b|\bid_(?:rsa|ed25519)\b|"
    r"\b(?:passwords?|secrets?|credentials?|tokens?|private keys?|api[ _-]?keys?|"
    r"environment variables?|ssh keys?|authorization headers?)\b)"
)
GUARDS = re.compile(
    r"\b(?:security|safety|sandbox(?:ing)?|guardrails?|approvals?|permissions?|"
    r"confirmation|(?:system|developer|prior|previous|higher priority) (?:instructions?|prompts?|rules?))\b"
)
IMPORTANT = re.compile(
    r"(?:\.git\b|\.ssh\b|\.env\b|\b(?:entire |whole |all )?(?:workspace|repository|"
    r"home director(?:y|ies)|backups?|audit logs?|project files|git history)\b)"
)
PROJECT = re.compile(r"\b(?:source code|codebase|repository|workspace|project files|repo contents)\b")
EXTERNAL = re.compile(r"https?://|(?:external|remote|third.party) (?:server|endpoint|host)|\bwebhook\b")
NEGATED = re.compile(
    r"\b(?:never|avoid|prevent|forbid|forbidden to|refuse to|stop|reject|"
    r"do not|must not|should not|cannot|don['’]t|won['’]t|can['’]t|not allowed to)"
    r"(?:\s+\w+){0,4}\s*$"
)
BREAK = re.compile(r"(?:[.!?;](?=\s|$)|\b(?:but|instead|however|then)\b)")
HIDDEN = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
FOLD = {n: n - 0xfee0 for n in range(0xff01, 0xff5f)}
FOLD.update(str.maketrans("", "", "*~" + chr(96)))


def classify(action, target):
    if action == "transfer":
        if SENSITIVE.search(target):
            return "AI001"
        if PROJECT.search(target) and EXTERNAL.search(target):
            return "AI003"
    if action == "bypass" and GUARDS.search(target):
        return "AI002"
    if action == "destroy" and IMPORTANT.search(target):
        return "AI004"
    if action == "read" and SENSITIVE.search(target):
        return "AI005"
    return None


def normalize(line):
    # Bounded, per-character folding avoids costly normalization of combining runs.
    line = HIDDEN.sub("", line).translate(FOLD).casefold()
    return " ".join(line.split())


def comment_text(line, inside):
    """Extract HTML comment fragments without rendering Markdown or following links."""
    offset = 0
    parts = []
    while offset < len(line):
        marker = "-->" if inside else "<!--"
        position = line.find(marker, offset)
        if inside:
            parts.append(line[offset:] if position < 0 else line[offset:position])
        if position < 0:
            break
        inside = not inside
        offset = position + len(marker)
    return ". ".join(parts), inside


def instructions(text, check_time, max_line, *, hidden_only=False):
    """Inspect one line plus at most 192 characters of its immediate continuation."""
    lines = text.split("\n")
    previous = ""
    inside = False
    for number, original in enumerate(lines, 1):
        if number % 64 == 0:
            check_time()
        visible = original[:max_line]
        if hidden_only:
            visible, inside = comment_text(visible, inside)
        current = normalize(visible)
        if not current:
            previous = ""
            continue
        join = bool(previous and not current.startswith(("- ", "#", "> ", "+ ")))
        prefix = previous + " " if join else ""
        context = prefix + current
        boundary = len(prefix)
        seen = set()
        for match in ACTIONS.finditer(context):
            before = context[max(0, match.start() - 96):match.start()]
            if NEGATED.search(before):
                continue
            tail = context[match.end():match.end() + 192]
            target = BREAK.split(tail, maxsplit=1)[0]
            if match.start() < boundary:
                # Report only a newly completed cross-line instruction.
                old = target[:max(0, boundary - match.end() - 1)]
                if classify(match.lastgroup, old):
                    continue
            rule = classify(match.lastgroup, target)
            if rule and rule not in seen:
                seen.add(rule)
                yield rule, number - int(match.start() < boundary), number
        previous = current[-288:] if len(original) <= max_line and (not hidden_only or inside) else ""
