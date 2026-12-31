"""The terminal entry point for moving to the current storage layout."""

from __future__ import annotations

import os
import sys

from .parsing import Parser

INTERRUPTED = 130

#: What `offer` ends with where earlier settings are still to be put in place: no interface may
#: open, whose own settings would take that place for good.
HELD = -1

#: What is said where another migration holds the lock, which is a migration that cannot go on.
_BUSY = "Another Humanize migration is running."

#: What is said of going on with one where nobody can be asked.
_THERE = "Run `hmz migrate` in a terminal, and unset `CI` there."


def migrate(argv: list[str]) -> int:
    """Report migration status and offer to migrate when run in a terminal."""
    parser = Parser(
        prog="hmz migrate",
        allow_abbrev=False,
        description="Show migration status, copy earlier Humanize data, and offer cleanup.",
    )
    parser.parse_args(argv)
    ended = offer(explicit=True)
    return 1 if ended == HELD else ended


def offer(*, explicit: bool = False, terminal: bool = True) -> int:
    """Offer migration before an interactive frontend takes over the terminal."""
    from hmz.cli._internal.migration import (
        RETRY,
        SettingsAwaitedError,
        migrate,
        notice,
        refuse_awaited,
    )

    def say(text: str) -> None:
        print(text, file=sys.stderr, flush=True)

    def ask(question: str) -> bool:
        print(question, end="", file=sys.stderr, flush=True)
        return sys.stdin.readline().strip().lower() in {"y", "yes"}

    if not (terminal and sys.stdin.isatty() and sys.stderr.isatty()) or os.environ.get(
        "CI"
    ):
        if not explicit:
            try:
                refuse_awaited()
            except SettingsAwaitedError as why:
                say(f"hmz migrate: {why}. {_THERE}")
                return HELD
            except (OSError, ValueError):
                pass  # The notice says so where there is something to look for.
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
    except SettingsAwaitedError as why:
        say(f"hmz migrate: {why}. {RETRY}")
        return HELD
    except (OSError, ValueError) as why:
        say(f"hmz migrate: {why}. {RETRY}")
        return 1
    return 0
