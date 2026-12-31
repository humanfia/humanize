"""``hmz tui`` -- open the interactive terminal interface."""

from __future__ import annotations

import sys

from .parsing import Parser
from .tree import REFUSED

__all__ = ["tui"]


def tui(argv: list[str]) -> int:
    """Runs ``hmz tui``."""
    parser = Parser(
        prog="hmz tui",
        allow_abbrev=False,
        description="Open the interactive Textual terminal interface.",
    )
    parser.add_argument(
        "-t",
        "--target",
        default="",
        metavar="NAME",
        help="controller target to connect to (`local` by default)",
    )
    parser.add_argument(
        "-w",
        "--workspace",
        default=None,
        metavar="DIR",
        help="workspace directory to open (the current directory by default)",
    )
    parser.add_argument(
        "--no-color", action="store_true", help="print without terminal colours"
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="suppress non-essential diagnostic messages",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="write additional diagnostic messages",
    )
    given = parser.parse_args(argv)

    from . import opens, prepare_textual_terminal
    from .migrate import HELD, INTERRUPTED, offer

    prepare_textual_terminal()
    ended = offer()
    if ended == INTERRUPTED:
        return INTERRUPTED
    if ended == HELD:
        return REFUSED
    from hmz.tui import Humanize

    try:
        return opens(
            Humanize,
            target=given.target,
            workspace=given.workspace,
            no_color=given.no_color,
            quiet=given.quiet,
        )
    except KeyboardInterrupt:
        return INTERRUPTED
    except OSError as why:
        print(f"hmz tui: {why}", file=sys.stderr)
        return REFUSED
