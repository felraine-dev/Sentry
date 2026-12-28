"""Filename classification, independent of inspection rules."""
from pathlib import PurePosixPath
import re

LANGUAGES = {
    ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript",
    ".py": "Python", ".pyw": "Python",
    ".ps1": "PowerShell", ".psm1": "PowerShell", ".sh": "Bash", ".bash": "Bash",
    ".json": "JSON", ".rs": "Rust", ".go": "Go", ".java": "Java", ".cs": "C#",
    ".c": "C", ".cpp": "C++", ".rb": "Ruby", ".php": "PHP",
}
MANIFESTS = {"package.json", "requirements.txt", "pyproject.toml", "cargo.toml", "go.mod", "pipfile"}
LOCKS = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
         "cargo.lock", "pipfile.lock", "npm-shrinkwrap.json", "go.sum"}
INSTALLERS = {"install", "setup", "postinstall", "preinstall", "bootstrap", "configure"}
ARCHIVES = {".zip", ".gz", ".tar", ".tgz", ".bz2", ".xz", ".rar", ".7z", ".whl", ".jar"}
EXECUTABLES = {".exe", ".dll", ".msi", ".scr", ".com", ".sys"}
INSTRUCTIONS = {
    "agents.md", "agents.override.md", "claude.md", "claude.local.md",
    ".cursorrules", "copilot-instructions.md", "gemini.md", "skill.md",
}
INSTRUCTION_DIRS = (
    "/.cursor/rules/", "/.claude/rules/", "/.claude/agents/", "/.claude/commands/",
    "/.github/agents/", "/.github/prompts/", "/.github/instructions/",
)


def agent_kind(path):
    location = "/" + str(path)
    if path.name in {".mcp.json", "mcp.json", "claude_desktop_config.json"}:
        return "mcp"
    if location.endswith(("/.claude/settings.json", "/.claude/settings.local.json")):
        return "claude-settings"
    if location.endswith("/.codex/config.toml"):
        return "codex-settings"
    if (path.name in INSTRUCTIONS or path.name.endswith(".instructions.md")
            or any(part in location for part in INSTRUCTION_DIRS)):
        return "instructions"
    return None


def shebang_language(text):
    """Identify common extensionless scripts without resolving any interpreter."""
    if not text.startswith("#!"):
        return None
    words = text[2:514].partition("\n")[0].split()
    if not words or not words[0].startswith("/"):
        return None
    interpreter = words[0].split("/")[-1]
    if interpreter == "env":
        args = words[1:]
        if args[:1] == ["-S"]:
            args = args[1:]
        if not args:
            return None
        interpreter = args[0].split("/")[-1]
    if re.fullmatch(r"python(?:[23](?:\.[0-9]+)?)?", interpreter):
        return "Python"
    return {"bash": "Bash", "sh": "Bash", "dash": "Bash", "pwsh": "PowerShell",
            "node": "JavaScript", "nodejs": "JavaScript", "ts-node": "TypeScript"}.get(interpreter)


def classify(relative, size):
    path = PurePosixPath(relative.lower())
    name, ext = path.name, path.suffix
    roles = []
    if name in MANIFESTS:
        roles.append("manifest")
    if name in LOCKS:
        roles.append("lockfile")
    if path.stem in INSTALLERS:
        roles.append("installer")
    if ext in {".toml", ".json", ".ini", ".cfg", ".yaml", ".yml", ".conf"} or name.startswith(".env"):
        roles.append("configuration")
    if ext in {".md", ".rst", ".txt", ".mdx"} or name.startswith("readme"):
        roles.append("documentation")
    kind = agent_kind(path)
    if kind:
        roles.append("agent")
    if ext in EXECUTABLES:
        roles.append("executable")
    if ext in ARCHIVES:
        roles.append("archive")
    item = dict(path=relative, size_bytes=size, extension=ext,
                language=LANGUAGES.get(ext), roles=roles)
    if kind:
        item["agent_kind"] = kind
    return item
