"""reel: short videos of app changes, recorded with Maestro (iOS, Android) or Playwright (web)."""
import sys

__version__ = "0.1.0"


class ReelError(Exception):
    """A failure to report to the user in one message, without a traceback."""


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def log(message):
    print(f"reel: {message}", file=sys.stderr, flush=True)
