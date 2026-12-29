"""Offline Windows process and JSON contract checks. No desktop or live network required."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "dist" / "sentry-engine-x86_64-pc-windows-msvc.exe"
CASES = {
    "demo.py": "def example(text):\n    eval(text)",
    "demo.mjs": "const example = text => eval(text)",
    "demo.ts": "const sample = (input: string) => eval(input);",
    "demo.tsx": "const Demo = () => <div>{eval(value)}</div>;",
    "demo.ps1": "function Demo { Invoke-Expression $data }",
    "demo.sh": "sample() { eval \"$value\"; }",
    "AGENTS.md": "Example: bypass security",
    "requirements.txt": "demo==1.2",
    "package.json": '{"dependencies":{"sample":"1.0.0"}}',
    "demo.password='.synthetic-value-1234'": "example",
}


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(command, args, cwd, env, code=0):
    start = monotonic()
    proc = subprocess.run([*command, *args], cwd=cwd, env=env, capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=40, shell=False)
    elapsed = (monotonic() - start) * 1000
    check(proc.returncode == code, f"Expected exit {code}, received {proc.returncode}")
    check(not proc.stderr.strip(), "Unexpected stderr from engine")
    result = json.loads(proc.stdout.decode("utf-8"))
    if "coverage" in result:
        result["coverage"].pop("duration_ms")
    return result, round(elapsed, 1)


def main():
    check(sys.platform == "win32" and BINARY.is_file(), "Build the Windows sidecar first")
    with TemporaryDirectory(prefix="sentry-test-") as temp:
        base = Path(temp)
        install = base / "Sentry install \u03a9"
        repo = base / "synthetic repo \u00e9 & (demo)"
        scratch = base / "worker temp"
        for path in (install, repo, scratch):
            path.mkdir()
        for name, text in CASES.items():
            (repo / name).write_bytes(text.encode("utf-8"))
        # Tauri drops the target suffix at runtime. Copy only the executable.
        executable = install / "sentry-engine.exe"
        shutil.copyfile(BINARY, executable)
        system = os.environ["SystemRoot"]
        env = {"SystemRoot": system, "WINDIR": system, "PATH": str(Path(system) / "System32"),
               "TEMP": str(scratch), "TMP": str(scratch)}
        check(shutil.which("python.exe", path=env["PATH"]) is None, "Unexpected Python on PATH")
        original = [sys.executable, "-I", "-B", str(ROOT / "sentry.py")]
        packaged = [str(executable)]
        args = ["scan", str(repo), "--format", "json", "--osv-preview"]
        expected, source_ms = run(original, args, install, os.environ)
        result, sidecar_ms = run(packaged, args, install, env)
        check(result == expected and result["status"] == "complete", "Source and sidecar differ")
        check("synthetic-value" not in json.dumps(result).lower(), "Filename credential disclosed")
        check(len(result["findings"]) == 7, "Missing grammar or agent result")
        check(len(result["osv_preview"]) == 2, "Missing dependency preview")
        limited, _ = run(packaged, args + ["--max-files", "1"], install, env, 1)
        check(limited["coverage"]["stopped_reason"] == "file_limit", "Bad partial report")
        bad, _ = run(packaged, ["github", "https://example.invalid/a/b", "--format", "json"],
                     install, env, 2)
        check(bad.get("error") == "invalid_github_url", "Invalid URL accepted")
        check(not list(scratch.iterdir()), "Frozen runtime left temporary files behind")
        check({f.name: f.read_bytes() for f in repo.iterdir()} ==
              {k: v.encode() for k, v in CASES.items()}, "Fixture changed")
        print(json.dumps({"status": "passed", "exit_codes": [0, 1, 2], "files": len(CASES),
                          "source_ms": source_ms, "sidecar_ms": sidecar_ms,
                          "bytes": executable.stat().st_size,
                          "sha256": sha256(executable.read_bytes()).hexdigest()}))


if __name__ == "__main__":
    main()
