"""Filename classification, independent of inspection rules."""
from pathlib import PurePosixPath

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
    if (name in {"agents.md", "claude.md", ".cursorrules", "mcp.json", ".mcp.json",
                 "copilot-instructions.md"} or name.endswith(".instructions.md")
            or "/.cursor/rules/" in "/" + str(path)):
        roles.append("agent")
    if ext in EXECUTABLES:
        roles.append("executable")
    if ext in ARCHIVES:
        roles.append("archive")
    return dict(path=relative, size_bytes=size, extension=ext,
                language=LANGUAGES.get(ext), roles=roles)
