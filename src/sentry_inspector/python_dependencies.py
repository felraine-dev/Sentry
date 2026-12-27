"""Extract Python declarations as data. Never resolve, include or install them."""
import re
import tomllib

from packaging.requirements import Requirement
from packaging.version import Version

MAX_REQUIREMENT = 2048
MAX_TOML_CHARS = 131072
COMMENT = re.compile(r"(?<!\S)#")
HASH = re.compile(r"--hash=(?:sha256|sha384|sha512):[a-fA-F0-9]+")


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
    continued = False
    # A trailing newline terminates the last physical line, not a continuation.
    for n, physical in enumerate(text.removesuffix("\n").split("\n"), 1):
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
                while "--hash=" in entry:
                    parts = entry.rsplit(None, 1)
                    if len(parts) != 2 or not HASH.fullmatch(parts[-1]):
                        break
                    entry = parts[0].rstrip()
                incomplete = declaration(entry, "requirements", record) or incomplete
        pending = ""
        discard = False
    return "unsupported_dependency" if continued or discard else incomplete


def pyproject(text, record, check_time):
    """Read standardized static tables only. Do not load build backends."""
    if len(text) > MAX_TOML_CHARS:
        return "toml_size_limit"
    try:
        document = tomllib.loads(text)
    except (ValueError, RecursionError, OverflowError):
        return "invalid_toml"
    check_time()
    project = document.get("project", {})
    build = document.get("build-system", {})
    groups = document.get("dependency-groups", {})
    if not all(isinstance(table, dict) for table in (project, build, groups)):
        return "invalid_manifest"
    optional = project.get("optional-dependencies", {})
    dynamic = project.get("dynamic", [])
    if not isinstance(optional, dict) or not isinstance(dynamic, list):
        return "invalid_manifest"

    incomplete = None
    if "dependencies" in dynamic or "optional-dependencies" in dynamic:
        incomplete = "dynamic_dependencies"
    tools = document.get("tool", {})
    if isinstance(tools, dict) and isinstance(tools.get("poetry"), dict):
        if tools["poetry"].keys() & {"dependencies", "dev-dependencies", "group"}:
            incomplete = "unsupported_dependency"
    sections = [
        ("project", project.get("dependencies", [])),
        ("build-system", build.get("requires", [])),
    ]
    sections.extend(("optional", values) for values in optional.values())
    sections.extend(("dependency-group", values) for values in groups.values())
    for kind, values in sections:
        if not isinstance(values, list):
            incomplete = "invalid_manifest"
            continue
        for value in values:
            check_time()
            if (kind == "dependency-group" and isinstance(value, dict)
                    and value.keys() == {"include-group"}
                    and isinstance(value["include-group"], str) and value["include-group"] in groups):
                # Each group is already inventoried once. Never expand a graph.
                continue
            incomplete = declaration(value, kind, record) or incomplete
    return incomplete
