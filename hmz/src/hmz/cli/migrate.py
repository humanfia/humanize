"""The terminal entry point for moving to the current storage layout."""

from __future__ import annotations

import argparse
import os
import sys

INTERRUPTED = 130


def migrate(argv: list[str]) -> int:
    """Report migration status and offer to migrate when run in a terminal."""
    parser = argparse.ArgumentParser(
        prog="hmz migrate",
        allow_abbrev=False,
        description="Show migration status, copy earlier Humanize data, and offer cleanup.",
    )
    parser.parse_args(argv)
    return offer(explicit=True)


def offer(*, explicit: bool = False, terminal: bool = True) -> int:
    """Offer migration before an interactive frontend takes over the terminal."""
    from hmz.runtime.migration import RETRY, migrate, notice

    def say(text: str) -> None:
        print(text, file=sys.stderr, flush=True)

    def ask(question: str) -> bool:
        print(question, end="", file=sys.stderr, flush=True)
        return sys.stdin.readline().strip().lower() in {"y", "yes"}

    if not (terminal and sys.stdin.isatty() and sys.stderr.isatty()) or os.environ.get(
        "CI"
    ):
        notice(say, status=explicit)
        return 0
    try:
        migrate(explicit=explicit, ask=ask, say=say)
    except BlockingIOError:
        say("Another Humanize migration is running.")
        return 1
    except KeyboardInterrupt:
        say(f"\nMigration interrupted. {RETRY}")
        return INTERRUPTED
    except (OSError, ValueError) as why:
        say(f"hmz migrate: {why}. {RETRY}")
        return 1
    return 0
