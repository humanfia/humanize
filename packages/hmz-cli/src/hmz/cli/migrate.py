"""The terminal entry point for moving to the current storage layout."""

from __future__ import annotations

import os
import sys

from .parsing import Parser

INTERRUPTED = 130

#: What is said where another migration holds the lock, which is a migration that cannot go on.
_BUSY = "Another Humanize migration is running."


def migrate(argv: list[str]) -> int:
    """Report migration status and offer to migrate when run in a terminal."""
    parser = Parser(
        prog="hmz migrate",
        allow_abbrev=False,
        description="Show migration status, copy earlier Humanize data, and offer cleanup.",
    )
    parser.parse_args(argv)
    return offer(explicit=True)


def offer(*, explicit: bool = False, terminal: bool = True) -> int:
    """Offer migration before an interactive frontend takes over the terminal."""
    from hmz.cli._internal.migration import RETRY, migrate, notice

    def say(text: str) -> None:
        print(text, file=sys.stderr, flush=True)

    def ask(question: str) -> bool:
        print(question, end="", file=sys.stderr, flush=True)
        return sys.stdin.readline().strip().lower() in {"y", "yes"}

    if not (terminal and sys.stdin.isatty() and sys.stderr.isatty()) or os.environ.get(
        "CI"
    ):
        try:
            notice(say, status=explicit)
        except BlockingIOError:
            say(f"hmz migrate: {_BUSY}")
            return 1
        except (OSError, ValueError) as why:
            say(f"hmz migrate: {why}. {RETRY}")
            return 1
        return 0
    try:
        migrate(explicit=explicit, ask=ask, say=say)
    except BlockingIOError:
        say(f"hmz migrate: {_BUSY}")
        return 1
    except KeyboardInterrupt:
        say(f"\nMigration interrupted. {RETRY}")
        return INTERRUPTED
    except (OSError, ValueError) as why:
        say(f"hmz migrate: {why}. {RETRY}")
        return 1
    return 0
