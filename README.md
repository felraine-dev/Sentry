<p align="center">
  <img src="desktop/mark.svg" width="88" height="88" alt="Sentry shield">
</p>

<h1 align="center">Sentry</h1>

<p align="center"><strong>Inspect before you execute.</strong></p>

<p align="center">
  <a href="guides/desktop.md">Windows guide</a> ·
  <a href="guides/scanner.md">Command line</a> ·
  <a href="RELEASE_NOTES.md">Release notes</a> ·
  <a href="guides/development.md">Build and test</a>
</p>

Sentry is a Windows desktop app for developers who want to know what an unfamiliar repository might do before they run it. Point it at a local folder or paste a public GitHub URL. Sentry reads the files on your machine, highlights code and configuration worth reviewing, and explains what to check next.

It never runs the project's code, installs its dependencies or follows instructions it finds in the repository. You can inspect a local folder offline, without an account, API key or AI service.

> **Private beta · 0.2.0 · Windows x64**
>
> The current packages are unsigned and on a [security and distribution hold](RELEASING.md). There is no public download.

## What Sentry looks for

| Area | Examples | What to ask |
| --- | --- | --- |
| Installation | npm lifecycle hooks, downloads piped into interpreters | What runs automatically when I install this? |
| Source code | Dynamic evaluation, encoded commands, destructive file operations | Where does the input come from, and what can the code change? |
| Credentials and hidden text | Token patterns, invisible characters that change display order | Could this expose a secret or hide what the code says? |
| Dependencies | npm and Python manifests, lockfile versions, optional OSV matches | Which versions are known, and which still need checking? |
| AI coding tools | Agent instructions, automatic hooks and MCP server commands | What might my editor or agent be asked to run or share? |

Sentry uses language-aware checks for Python, JavaScript, TypeScript, Bash and PowerShell. It also inspects selected JSON, TOML and Markdown files. See the [scanner reference](guides/scanner.md#language-aware-inspection) for coverage and limits.

## Your first scan

1. Open **New scan**. Choose **Local folder** to browse your PC or **GitHub URL** to inspect a public repository without cloning it first.
2. Start with **Standard** and select **Start scan**. [Deep and Large repository](guides/desktop.md#scan-profiles) raise the limits for bigger projects.
3. Check the coverage and **Skipped** entries. Open **Findings** to review the evidence, potential impact and recommended action.
4. Use **Export report** to save a text summary or the full JSON report. Review filenames and package names before sharing either file.

## How to read a finding

Imagine a project declares a `postinstall` script in `package.json`. Sentry flags it as **NPM001 · Install lifecycle command** with **low severity** and **high confidence**.

The hook is clearly present. Its purpose still needs review. It might build a local asset or start another program. Read the script and the files it references before deciding whether to install the project.

The same distinction applies to a quiet report. **Zero findings cannot establish that a repository is safe.** Static checks can miss behavior that only appears at runtime, and skipped files can contain code you still need to read.

## What leaves your machine

- **Local scans** work offline. History is off by default. If enabled, it keeps the last 20 scan summaries on your PC.
- **GitHub scans** send the repository name and connection information to GitHub. Sentry downloads a temporary snapshot of the default branch and analyzes it locally.
- **Optional advisory checks** send only the package ecosystems, names and exact versions you select to OSV. The service can also see your IP address. Sentry keeps source files and reports on your machine.

## About the project

Sentry combines a Python scanner and Tree-sitter parsers with a Tauri desktop app built in Rust, React and TypeScript. The scanner can also run [independently from PowerShell](guides/scanner.md#run-from-powershell).

Sentry's original code and documentation are © 2026 felraine-dev and licensed under the [MIT License](LICENSE). Third-party components keep their [own licenses](release/README.md).
