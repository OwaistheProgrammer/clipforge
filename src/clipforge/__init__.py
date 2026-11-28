"""ClipForge: local AI clipping tool."""

__version__ = "0.0.1"


def safe_console() -> None:
    """Never crash on printing emoji or rare scripts when the output goes to a file or an old code page."""
    import sys

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
