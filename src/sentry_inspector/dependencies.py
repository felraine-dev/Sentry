"""Offline npm inventory. Never emit raw specs, registry URLs or integrity data."""
import re

NAME = re.compile(r"(?:@[a-z0-9._-]+/)?[a-z0-9._-]+", re.I | re.ASCII)
VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")


def npm_dependencies(filename, obj, record):
    if not isinstance(obj, dict):
        return "invalid_manifest"
    incomplete = None

    def add(name, spec, kind):
        nonlocal incomplete
        if (not isinstance(name, str) or not isinstance(spec, str) or len(name) > 214 or not NAME.fullmatch(name)
                or name in {".", ".."}):
            incomplete = "unsupported_dependency"
            return
        version = spec if len(spec) <= 64 and VERSION.fullmatch(spec) else None
        record(name, version, kind)

    if filename == "package.json":
        for group in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
            entries = obj.get(group, {})
            if not isinstance(entries, dict):
                return "invalid_manifest"
            for name, spec in entries.items():
                add(name, spec, group)
    else:
        packages = obj.get("packages")
        if obj.get("lockfileVersion") not in (2, 3) or not isinstance(packages, dict):
            return "unsupported_lockfile"
        for location, entry in packages.items():
            if not location:
                continue
            if not isinstance(entry, dict) or entry.get("link"):
                incomplete = "unsupported_dependency"
                continue
            prefix, marker, name = ("/" + location).rpartition("/node_modules/")
            if not marker:
                incomplete = "unsupported_dependency"
                continue
            add(entry.get("name", name),
                entry.get("version"), "locked")
    return incomplete
