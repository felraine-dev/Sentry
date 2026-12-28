"""Trusted entry point. Invoke with python -I sentry.py."""
import sys
from pathlib import Path

def launch():
    if getattr(sys, "frozen", False):
        # The frozen executable embeds Python. Only this fixed worker invocation
        # is allowed, never a filename, module name or user-provided script.
        if sys.argv[1:] == ["--syntax-worker"]:
            from sentry_inspector.syntax_worker import serve
            return serve()
    else:
        if not sys.flags.isolated:
            sys.exit("Use python -I sentry.py from the trusted Sentry installation.")
        sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
    from sentry_inspector.cli import main
    return main()


if __name__ == "__main__":
    raise SystemExit(launch())
