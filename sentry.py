"""Trusted entry point. Invoke with python -I sentry.py."""
import sys
from pathlib import Path

if __name__ == "__main__":
    if not sys.flags.isolated:
        sys.exit("Use python -I sentry.py from the trusted Sentry installation.")
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
    from sentry_inspector.cli import main

    raise SystemExit(main())
