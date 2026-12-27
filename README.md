# Sentry

**Inspect before you execute.**

Sentry is a local-first repository inspector for developers deciding what to review before an install. Phase 1 is a Windows-tested Python prototype. It inventories a local folder and identifies patterns for human review without running repository code. It has no network client or runtime package dependencies. A report with zero findings does not establish safety.

## Run from PowerShell

Use the trusted project directory, outside the target. Choose a stationary, local, ordinary directory that you are authorized to inspect. Never activate a target's virtual environment. Do not point the CLI at a network share, a live adversarial tree or an archive. The isolated launcher requires Python 3.13 or later. This installation already contains a test environment.

~~~powershell
Set-Location -LiteralPath 'F:\Coding Projects\Sentry'
.\.venv\Scripts\python.exe -I sentry.py rules list
.\.venv\Scripts\python.exe -I sentry.py scan .\src
.\.venv\Scripts\python.exe -I sentry.py scan .\src --format json
.\.venv\Scripts\python.exe -I sentry.py scan --help
~~~

Replace .\src with a quoted absolute directory path to inspect a different local snapshot. Use only plain paths, never paste commands from a target README. To save JSON to a private location outside the target, pipe it to Set-Content -Encoding utf8 with a trusted, new output filename. Reports contain filenames and can be sensitive.

On a fresh trusted clone, use a trusted Python installation and create the environment once.

~~~powershell
py -3.14 -I -m venv .venv
.\.venv\Scripts\python.exe -I -m pip install --only-binary=:all: "pytest>=8.4,<10"
~~~

## Read a report

- Exit 0 indicates completed traversal. Exit 1 indicates partial coverage. Exit 2 indicates invalid input or a fatal root error. Findings do not set the exit code. Invalid CLI syntax goes to argparse's stderr.
- Read coverage and skipped entries first. Counts include observed regular files even if their content was skipped. Directory counts exclude the root. A skipped directory represents an uncounted subtree. Early stops omit unknown entries. Text coverage requires completion of the applicable checks. A partial file can still generate findings.
- JSON includes file paths, roles, extensions, language hints, sizes, findings, limits, skips and coverage. Language hints use suffixes. Each finding includes severity, confidence, redacted evidence, an explanation, possible impact and a review action. A null line identifies file-level or parsed manifest evidence.
- Partial coverage is expected in many repositories. Sentry skips .git directories, links, archives, binary files, invalid UTF-8 and oversized files. No .gitignore exclusions. JSON with duplicate keys is considered invalid. Lines over 16,384 characters get prefix-only matching and a skip record. Relative paths over 1,024 characters are skipped.
- Defaults are 20,000 regular files, 30,000 directory entries, 1 MiB per file, 64 MiB total, 32 directory levels below the root, 30 seconds and 2,000 findings. Use scan --help for overrides. Raising limits increases memory and time exposure. The deadline is cooperative.

## Test and measure

~~~powershell
.\.venv\Scripts\python.exe -I -m pytest -q -rs
.\.venv\Scripts\python.exe -I tests\measure.py
~~~

Only run these development commands from a trusted Sentry checkout. Tests generate disposable fixtures, including hard links and junctions. No target project is imported. See [validation](docs/validation.md) for results, methodology and limits.

## Further reading

[Competitive analysis](docs/competitive-analysis.md) · [Threat model](docs/threat-model.md) · [Architecture](docs/architecture.md) · [Branding](docs/branding.md)

There is no GitHub download, dependency lookup, persistent history, desktop UI or installer in this phase. Choose an open-source license before public distribution.

## Phase 2 preview
The JSON dependencies array lists npm declarations and package-lock v2/v3 entries separately. Only plain numeric major.minor.patch versions are recognized as exact. Other specifications are unresolved and omitted from output. Exact versions are unchecked. No package manager or network lookup runs. The default --max-dependencies limit is 10,000 entries.
