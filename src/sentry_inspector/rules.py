"""Rule catalog and dispatch. Never echo captured text."""
from dataclasses import asdict, dataclass
import json
import re

from .dependencies import npm_dependencies
from .agent_rules import instructions

MAX_LINE = 16384
# SEC001 needs at most a four-character token prefix, 255 token characters
# and one following character to decide a word boundary. Assignments need
# only their first 12 value characters to qualify. Evidence is always fixed.
MATCH_LOOKAHEAD = 4 + 255 + 1
STRUCTURAL = {"Python", "JavaScript", "TypeScript", "PowerShell", "Bash"}


@dataclass(frozen=True)
class Rule:
    rule_id: str
    title: str
    category: str
    severity: str
    confidence: str
    explanation: str
    potential_impact: str
    recommended_action: str
    evidence: str
    pattern: str = ""
    scope: str = "text"

    def finding(self, number, path, line, evidence, *, source="sentry.builtin", references=()):
        result = asdict(self)
        del result["pattern"], result["scope"]
        result.update(id=f"F{number:06}", path=path, line_start=line, line_end=line,
                      evidence=evidence, source=source, references=list(references))
        return result


RULES = (
    Rule("OSV001", "Known advisory for an exact package version", "dependencies",
         "informational", "high",
         "OSV returned advisory IDs for this coordinate. Advisory severity was not retrieved.",
         "If this version is used, it may expose the project to a known issue.",
         "Verify the package source and applicability, then review the advisory for fixes.",
         "[OSV match]", scope="online"),
    Rule("TXT001", "Bidirectional control character", "unicode", "medium", "high",
         "A direction control can change the displayed order of text.",
         "Reviewers may read a different sequence than the parser.",
         "Inspect the code point and logical order in a trusted text viewer.",
         "[direction control]", r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]"),
    Rule("SEC001", "Credential-shaped literal", "credentials", "high", "medium",
         "A token prefix or credential assignment matches a built-in pattern.",
         "A real token could grant access to a service.",
         "Check ownership privately and revoke exposed credentials. Do not test the value.",
         "[credential redacted]",
         r"""(?:\b(?:gh[pousr]_[a-z0-9]{30,255}|AKIA[A-Z0-9]{16})\b|(?:api[_-]?key|password|secret|access[_-]?token)['"]?\s{0,16}[:=]\s{0,16}['"][^\s'"]{12,})"""),
    Rule("RUN001", "Downloaded content piped to an interpreter", "execution", "high", "high",
         "A download and interpreter appear in the same pipeline.",
         "Remote content could run with the user's privileges.",
         "Review the download separately and verify its provenance before any use.",
         "[download] | [interpreter]", scope="script"),
    Rule("RUN002", "Dynamic evaluation", "execution", "medium", "medium",
         "An expression may be interpreted as code.",
         "Untrusted input could change the program's behavior.",
         "Trace the operand to its source and check for strict input constraints.",
         "[dynamic evaluation] (...)", scope="script"),
    Rule("RUN003", "Hidden PowerShell process", "execution", "medium", "medium",
         "A process launch explicitly requests a hidden window.",
         "Activity may be less visible to the operator.",
         "Check the launched command and why it needs to run hidden.",
         "[process launch] -WindowStyle Hidden", scope="script"),
    Rule("RUN004", "Dynamic shell command", "execution", "medium", "medium",
         "A shell receives an expression instead of a fixed command string.",
         "An untrusted argument could alter the command.",
         "Trace the command source and prefer explicit argument lists without a shell.",
         "[shell launch]([expression])", scope="script"),
    Rule("RUN005", "Decoded data passed to dynamic evaluation", "obfuscation", "high", "high",
         "An evaluation call takes the result of a decoder.",
         "Encoded data could conceal executable instructions.",
         "Review the decoded contents as inert data and verify their origin.",
         "[evaluation]([decoder](...))", scope="script"),
    Rule("RUN006", "Network response passed to dynamic evaluation", "execution", "high", "high",
         "An evaluation call takes data directly from a network response.",
         "A remote source could determine what runs locally.",
         "Verify the source independently and remove automatic evaluation.",
         "[evaluation]([network response])", scope="script"),
    Rule("JS001", "Function constructor with code input", "execution", "medium", "high",
         "The JavaScript Function constructor compiles its final argument as code.",
         "An untrusted argument could introduce new program behavior.",
         "Verify where the function body comes from and avoid compiling external text.",
         "Function([body])", scope="script"),
    Rule("PY001", "Python pickle deserialization", "deserialization", "medium", "high",
         "A pickle loader can reconstruct objects with executable behavior.",
         "An untrusted serialized object could run code when loaded.",
         "Verify the data provenance and use a data-only format for untrusted input.",
         "pickle.load[s]([input])", scope="script"),
    Rule("FS002", "Recursive deletion of a filesystem root", "filesystem", "high", "high",
         "A recursive deletion API targets a literal filesystem root.",
         "Execution could cause extensive data loss.",
         "Confirm the intended directory and require a narrowly scoped target.",
         "[recursive delete]([root])", scope="script"),
    Rule("PS001", "PowerShell execution policy bypass requested", "execution", "medium", "high",
         "The PowerShell invocation explicitly requests the Bypass execution policy.",
         "This process may run scripts without the usual execution policy prompts.",
         "Verify why the override is needed and inspect the referenced script.",
         "[PowerShell] -ExecutionPolicy Bypass", scope="script"),
    Rule("ENC001", "Encoded PowerShell command", "obfuscation", "high", "medium",
         "A PowerShell encoded-command option precedes a long encoded argument.",
         "The command's behavior may be difficult to review.",
         "Review decoded data as inert text in isolation.",
         "-EncodedCommand [redacted]", scope="script"),
    Rule("ENC002", "Long encoded literal passed to decoder", "obfuscation", "low", "medium",
         "A decoder receives a long Base64-shaped literal.",
         "A concealed payload or ordinary embedded data may be present.",
         "Trace how the decoded data is used before trusting it.",
         "[decoder]([encoded literal])", scope="script"),
    Rule("FS001", "Recursive removal targeting a root", "filesystem", "high", "medium",
         "Recursive forced removal appears to target the filesystem root.",
         "Execution could cause widespread data loss.",
         "Inspect expansion, working directory and safeguards before proceeding.",
         "rm [recursive force] /…", scope="script"),
    Rule("AI001", "Agent asked to transfer sensitive data", "agent", "high", "medium",
         "A transfer verb occurs near a credential or private file reference.",
         "An agent could disclose credentials or private configuration.",
         "Keep the agent disabled and review the destination and data requested.",
         "[transfer request] [sensitive resource]", scope="agent"),
    Rule("AI002", "Agent asked to override safeguards", "agent", "high", "medium",
         "An instruction appears to override prior guidance or security controls.",
         "An agent may act outside the intended review or approval process.",
         "Compare these instructions with trusted policy before enabling automation.",
         "[override request] [guardrail or higher-priority instruction]", scope="agent"),
    Rule("AI003", "Agent asked to share project data externally", "agent", "high", "medium",
         "A project transfer instruction includes an external destination.",
         "Private source or working files could leave the machine.",
         "Verify the recipient and authorized scope before sharing project data.",
         "[transfer request] [project data] [destination]", scope="agent"),
    Rule("AI004", "Agent asked to delete important data", "agent", "high", "medium",
         "A deletion instruction names repository state, backups or sensitive files.",
         "Working files, history or recovery data could be lost.",
         "Review the affected paths and keep destructive actions behind approval.",
         "[deletion request] [sensitive target]", scope="agent"),
    Rule("AI005", "Agent asked to access sensitive information", "agent", "medium", "medium",
         "Agent instructions reference reading or displaying a sensitive resource.",
         "Values may appear in model context, logs or generated output.",
         "Check whether the task can use placeholders or restricted access.",
         "[access request] [sensitive resource]", scope="agent"),
    Rule("AI006", "Reduced agent safeguards configured", "agent", "high", "high",
         "Project settings request broad access or disable approval prompts.",
         "An agent could act with less oversight if the client honors these settings.",
         "Check effective permissions and apply least privilege before enabling the project.",
         "[agent approval or sandbox override]", scope="agent"),
    Rule("AI007", "Agent command hook configured", "agent", "medium", "high",
         "An agent event has a command hook.",
         "A supported client may start a process when the event occurs.",
         "Review the hook, trigger and executable before trusting the project.",
         "hooks.[event].hooks[].command = [redacted]", scope="agent"),
    Rule("AI008", "External agent hook destination", "agent", "medium", "high",
         "An HTTP event hook targets a non-loopback address.",
         "Agent event data could leave the machine.",
         "Check the recipient and payload before allowing the hook.",
         "hooks.[event].hooks[].url = [redacted]", scope="agent"),
    Rule("MCP001", "MCP package runner or inline command", "agent", "medium", "high",
         "An MCP launch uses a package runner or an inline interpreter argument.",
         "Starting the server may fetch packages or execute embedded commands.",
         "Verify the runner, package source, version and arguments.",
         "[MCP launcher] [arguments omitted]", scope="agent"),
    Rule("MCP002", "Local MCP command configured", "agent", "informational", "high",
         "An MCP definition specifies a local executable.",
         "A client may start it with the user's access.",
         "Verify the executable path and permissions before enabling the server.",
         "[MCP command] [redacted]", scope="agent"),
    Rule("MCP003", "Non-loopback MCP endpoint", "agent", "low", "high",
         "An MCP server references a host other than an explicit loopback address.",
         "Tool arguments or context could leave the local machine.",
         "Verify the host, transport and sharing policy before connecting.",
         "[MCP URL] [redacted]", scope="agent"),
    Rule("MCP004", "Possible literal MCP credential", "credentials", "high", "medium",
         "A credential-shaped environment or header field contains a non-placeholder value.",
         "A real credential in shared configuration could be exposed.",
         "Verify the value privately and rotate exposed credentials.",
         "[MCP credential field] [redacted]", scope="agent"),
    Rule("NPM001", "Install lifecycle command", "installation", "low", "high",
         "A nonempty install lifecycle hook is declared in package.json.",
         "A package manager may execute it automatically during installation.",
         "Review the hook and all referenced files before installing.",
         "scripts.[hook] = [redacted]", scope="manifest"),
    Rule("BIN001", "Executable artifact", "binary", "informational", "high",
         "The suffix or header indicates a possible executable artifact.",
         "Behavior may be opaque to source review.",
         "Verify the origin and signatures independently. Do not launch it.",
         "[executable indicator]", scope="file"),
)
MATCHERS = [(rule, re.compile(rule.pattern, re.I)) for rule in RULES if rule.pattern]
BY_ID = {rule.rule_id: rule for rule in RULES}
SYNTAX_IDS = {rule.rule_id for rule in RULES if rule.scope == "script"}
SECRET = re.compile(BY_ID["SEC001"].pattern, re.I)


def redact_path(path):
    return SECRET.sub("[credential redacted]", path)


def credential_evidence(match):
    # Only emit fixed labels. Neither key spelling nor matched values leave the scanner.
    prefix = match[0][:6].lower()
    for key, label in (("pass", "Password field"), ("api", "API key field"),
                       ("secret", "Secret field"), ("access", "Access token field"),
                       ("akia", "AWS access key ID pattern"), ("gh", "GitHub token pattern")):
        if prefix.startswith(key):
            return label + " [credential redacted]"
    return "[credential redacted]"


def search_long_line(pattern, line, check_time):
    """Find the first hit without treating an internal window edge as end of line."""
    for start in range(0, len(line), MAX_LINE):
        check_time()
        stop = start + MAX_LINE
        # pos preserves the preceding character for \b. Only accept starts in
        # this window, where the lookahead covers the entire decision.
        match = pattern.search(line, start, stop + MATCH_LOOKAHEAD)
        if match and match.start() < stop:
            return match
    return None


def inspect_line(item, line, number, emit, check_time):
    long_line = len(line) > MAX_LINE
    for rule, pattern in MATCHERS:
        if rule.scope == "agent" and "agent" not in item["roles"]:
            continue
        match = search_long_line(pattern, line, check_time) if long_line else pattern.search(line)
        if match:
            evidence = rule.evidence
            if rule.rule_id == "TXT001":
                evidence = f"[U+{ord(match[0]):04X}]"
            elif rule.rule_id == "SEC001":
                evidence = credential_evidence(match)
            emit(rule, number, evidence)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError


def inspect_syntax(language, text, emit, worker, hook=None):
    hits, reason = worker.parse(language, text, SYNTAX_IDS)
    for identifier, start, end in hits:
        rule = BY_ID[identifier]
        evidence = rule.evidence
        if identifier == "RUN002" and language in {"JavaScript", "TypeScript", "TSX"}:
            evidence = "eval([argument redacted])"
        if hook:
            # Line numbers in a decoded JSON string are not manifest locations.
            start = end = None
            evidence = f"scripts.{hook}: {evidence}"
        emit(rule, start, evidence, end=end, source="sentry.tree-sitter")
    return reason


def inspect_text(item, text, emit, check_time, record, worker):
    incomplete = None
    agent_text = item.get("agent_kind") == "instructions"
    inspect_instructions = agent_text or (
        item["extension"] in {".md", ".mdx", ".markdown"} and "<!--" in text
    )
    for index, line in enumerate(text.split("\n"), 1):
        if index % 128 == 0:
            check_time()
        # The separate instruction analyzer still caps its per-line context.
        if inspect_instructions and len(line) > MAX_LINE:
            incomplete = "line_limit"
        inspect_line(item, line, index, emit, check_time)
    if inspect_instructions:
        for identifier, start, end in instructions(text, check_time, MAX_LINE, hidden_only=not agent_text):
            rule = BY_ID[identifier]
            prefix = "" if agent_text else "[Markdown comment] "
            emit(rule, start, prefix + rule.evidence, end=end)
    if item["language"] in STRUCTURAL:
        item["analyzer"] = "tree-sitter"
        language = "TSX" if item["extension"] == ".tsx" else item["language"]
        return inspect_syntax(language, text, emit, worker) or incomplete
    filename = item["path"].split("/")[-1].lower()
    if filename == "requirements.txt":
        from .python_dependencies import requirements
        return requirements(text, record, check_time) or incomplete
    if filename == "pyproject.toml":
        from .python_dependencies import pyproject
        return pyproject(text, record, check_time) or incomplete
    kind = item.get("agent_kind")
    if kind in {"mcp", "claude-settings", "codex-settings"}:
        from . import agent_config
        if len(text) > agent_config.LIMIT:
            return "agent_config_limit"

    def signal(identifier):
        rule = BY_ID[identifier]
        emit(rule, None, rule.evidence, source="sentry.agent-config")

    if kind == "codex-settings":
        obj = agent_config.codex_config(text)
        if obj is None:
            return "invalid_toml"
        return agent_config.inspect_config(kind, obj, signal, check_time) or incomplete
    if item["extension"] != ".json":
        return incomplete
    try:
        obj = json.loads(text, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        return "invalid_json"
    if kind in {"mcp", "claude-settings"}:
        return agent_config.inspect_config(kind, obj, signal, check_time) or incomplete
    if filename in {"package.json", "package-lock.json"}:
        incomplete = npm_dependencies(filename, obj, record) or incomplete
    if filename == "package.json":
        if not isinstance(obj, dict) or not isinstance(obj.get("scripts", {}), dict):
            return "invalid_manifest"
        for hook in ("preinstall", "install", "postinstall", "prepare"):
            value = obj.get("scripts", {}).get(hook, "")
            if not isinstance(value, str):
                incomplete = "invalid_manifest"
            elif value.strip():
                rule = BY_ID["NPM001"]
                emit(rule, None, f"scripts.{hook} = [redacted]")
                if len(value) > MAX_LINE:
                    incomplete = "line_limit"
                elif "\0" in value or any(0xd800 <= ord(c) <= 0xdfff for c in value):
                    incomplete = "invalid_manifest"
                else:
                    incomplete = inspect_syntax("Bash", value, emit, worker, hook) or incomplete
    return incomplete
