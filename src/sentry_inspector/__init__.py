"""Sentry repository inspector."""
__version__ = "0.2.0"
__all__ = ["Limits", "scan", "scan_github"]


def __getattr__(name):
    """Keep importing the syntax worker independent of the scanner and network stack."""
    if name == "Limits":
        from .limits import Limits
        return Limits
    if name == "scan":
        from .scanner import scan
        return scan
    if name == "scan_github":
        from .github import scan_github
        return scan_github
    raise AttributeError(name)
