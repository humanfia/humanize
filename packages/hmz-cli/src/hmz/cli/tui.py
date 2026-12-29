"""``hmz tui`` -- open the interactive terminal interface."""

from __future__ import annotations

import importlib
import sys
from typing import TYPE_CHECKING

from .parsing import Parser
from .tree import DONE, MISSING, REFUSED, missing_plugin

if TYPE_CHECKING:
    from types import ModuleType

__all__ = ["tui"]

#: The TUI package, loaded lazily so `hmz` runs without it installed.
_TUI = "hmz.tui"


def _load_tui() -> ModuleType | None:
    try:
        return importlib.import_module(_TUI)
    except ModuleNotFoundError as missing:
        from hmz.sdk.running import absent

        if not absent(missing, _TUI):
            raise
        return None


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

    mod = _load_tui()
    if mod is None:
        return missing_plugin("tui", "hmz-tui", "tui")

    from . import opens, prepare_textual_terminal
    from .migrate import HELD, INTERRUPTED, offer

    prepare_textual_terminal()
    ended = offer()
    if ended == INTERRUPTED:
        return INTERRUPTED
    if ended == HELD:
        return REFUSED
    try:
        if hasattr(mod, "Humanize"):
            return opens(
                mod.Humanize,
                target=given.target,
                workspace=given.workspace,
                no_color=given.no_color,
                quiet=given.quiet,
            )
        if hasattr(mod, "main"):
            result = mod.main()
            return int(result) if isinstance(result, int) else DONE
    except KeyboardInterrupt:
        return INTERRUPTED
    except OSError as why:
        print(f"hmz tui: {why}", file=sys.stderr)
        return REFUSED
    return MISSING
