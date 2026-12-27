"""Inspect known agent configuration fields as data. Never expand or start a server."""
import ipaddress
import re
import tomllib
from urllib.parse import urlsplit

from .agent_rules import instructions

LIMIT = 131072
MAX_OBJECTS = 256
TOKEN_FIELD = re.compile(r"token|secret|password|authorization|api[-_]?key|private[-_]?key", re.I)
VARIABLE = re.compile(r"(?:Bearer\s+)?(?:\$\{[^{}]+\}|\$[\w]+|%[\w]+%)", re.I)
SHELLS = {"sh", "bash", "zsh", "powershell", "pwsh", "cmd", "python", "python3", "node"}
INLINE = {"-c", "-e", "-command", "-encodedcommand", "-enc", "/c", "--eval"}
RUNNERS = {"npx", "uvx", "bunx", "pnpx"}


def remote(value):
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise ValueError
    url = urlsplit(value)
    host = url.hostname
    if url.scheme not in ("https", "http") or not host or any(c.isspace() for c in host):
        raise ValueError
    if url.port == 0:
        raise ValueError
    if host.lower() == "localhost":
        return False
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        # Never use DNS to classify hostnames.
        return True


def mapping(obj):
    if not isinstance(obj, dict) or len(obj) > MAX_OBJECTS:
        raise ValueError
    return obj


def array(obj):
    if not isinstance(obj, list) or len(obj) > MAX_OBJECTS:
        raise ValueError
    return obj


def server(config, signal):
    mapping(config)
    for key in ("env", "headers", "http_headers"):
        for name, value in mapping(config.get(key, {})).items():
            if not isinstance(value, str):
                raise ValueError
            if TOKEN_FIELD.search(name) and value.strip() and not VARIABLE.fullmatch(value.strip()):
                signal("MCP004")
    if config.get("enabled") is False or config.get("disabled") is True:
        return
    if "command" in config:
        command = config["command"]
        args = array(config.get("args", []))
        if not isinstance(command, str) or not command.strip() or not all(isinstance(a, str) for a in args):
            raise ValueError
        runner = command.strip().replace("\\", "/").split("/")[-1].lower()
        runner = runner.removesuffix(".exe").removesuffix(".cmd")
        if runner in RUNNERS or (runner in SHELLS and any(a.lower() in INLINE for a in args)):
            signal("MCP001")
        else:
            signal("MCP002")
    if "url" in config and remote(config["url"]):
        signal("MCP003")
    if "command" not in config and "url" not in config:
        raise ValueError


def claude(config, signal, check_time):
    permissions = mapping(config.get("permissions", {}))
    if permissions.get("defaultMode") == "bypassPermissions":
        signal("AI006")
    for groups in mapping(config.get("hooks", {})).values():
        for group in array(groups):
            check_time()
            for hook in array(mapping(group).get("hooks", [])):
                mode = mapping(hook).get("type")
                if mode == "command" and isinstance(hook.get("command"), str):
                    signal("AI007")
                elif mode == "http" and remote(hook.get("url")):
                    signal("AI008")
                elif mode in ("prompt", "agent") and isinstance(hook.get("prompt"), str):
                    if len(hook["prompt"]) > 16384:
                        raise ValueError
                    for identifier, _, _ in instructions(hook["prompt"], check_time, 16384):
                        signal(identifier)
                elif mode != "http":
                    raise ValueError


def inspect_config(kind, obj, emit, check_time):
    """Aggregate repeated signals per file. Never emit user-controlled keys or values."""
    emitted = set()

    def signal(identifier):
        if identifier not in emitted:
            emitted.add(identifier)
            emit(identifier)

    try:
        mapping(obj)
        if kind == "codex-settings":
            if obj.get("sandbox_mode") == "danger-full-access" or obj.get("approval_policy") == "never":
                signal("AI006")
        elif kind == "claude-settings":
            claude(obj, signal, check_time)
    except ValueError:
        return "invalid_agent_config"
    incomplete = None
    count = 0
    for key in ("mcpServers", "servers", "mcp_servers"):
        if key not in obj:
            continue
        if not isinstance(obj[key], dict):
            incomplete = "invalid_agent_config"
            continue
        for config in obj[key].values():
            check_time()
            count += 1
            if count > MAX_OBJECTS:
                return "agent_config_limit"
            try:
                server(config, signal)
            except ValueError:
                incomplete = "invalid_agent_config"
    return incomplete


def codex_config(text):
    try:
        return tomllib.loads(text)
    except (ValueError, RecursionError, OverflowError):
        return None
