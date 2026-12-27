"""Extract Python declarations as data. Never resolve, include or install them."""
import re

from packaging.requirements import Requirement
from packaging.version import Version

MAX_REQUIREMENT = 2048
COMMENT = re.compile(r"(?<!\S)#")
HASH = re.compile(r"\s+--hash=(?:sha256|sha384|sha512):[a-fA-F0-9]+(?=\s|$)")


def exact_version(requirement):
    """Conservatively accept one exact public PEP 440 pin only."""
    if requirement.url or len(requirement.specifier) != 1:
        return None
    spec = next(iter(requirement.specifier))
    if spec.operator != "==" or "*" in spec.version or len(spec.version) > 64:
        return None
    version = Version(spec.version)
    return None if version.local else str(version)


def declaration(value, kind, record):
    if not isinstance(value, str) or len(value) > MAX_REQUIREMENT:
        return "unsupported_dependency"
    try:
        req = Requirement(value)
        if len(req.name) > 200:
            return "unsupported_dependency"
        version = exact_version(req)
    except (ValueError, RecursionError, OverflowError):
        return "unsupported_dependency"
    # Preserve the declared spelling for secret redaction before normalization.
    record(req.name, version, kind, ecosystem="PyPI", conditional=req.marker is not None)
    return None


def requirements(text, record, check_time):
    incomplete = None
    pending = ""
    discard = False
    for n, physical in enumerate(text.split("\n"), 1):
        if n % 128 == 0:
            check_time()
        line = physical.removesuffix("\r")
        continued = line.endswith("\\") and not line.lstrip().startswith("#")
        if len(pending) + len(line) > MAX_REQUIREMENT:
            discard = True
            incomplete = "unsupported_dependency"
        if not discard:
            pending += line[:-1] if continued else line
        if continued:
            continue
        if not discard:
            entry = COMMENT.split(pending, 1)[0].strip()
            if entry:
                # Includes, options, editable paths and bare URLs are never followed.
                value = HASH.sub("", entry)
                incomplete = declaration(value, "requirements", record) or incomplete
        pending = ""
        discard = False
    return "unsupported_dependency" if pending or discard else incomplete
