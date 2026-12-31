"""The one script that finds, puts and removes the programs of Humanize on another machine.

`programs.sh`, beside :mod:`hmz.sdk.programs`, says what it does and how. `hmz-connector` and
Humanize Desktop have the very same text built in.
"""

from __future__ import annotations

import shlex
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.sdk._internal.reach.routes import Route

__all__ = ["SCRIPT", "asks", "over", "told"]

#: The script.
SCRIPT = Path(__file__).parents[2] / "programs.sh"

#: What is not the same in every shell, though quoted: csh expands `!` and takes no second line,
#: and fish reads `\\` where others do not. `printf %b` says each again.
_SAID = str.maketrans({"\\": r"\0134", "'": r"\0047", "\n": r"\n", "!": r"\0041"})

#: How much goes into one word: the csh of Debian and of BSD has room for no more than a few
#: thousand characters in each.
_WORD = 400


@cache
def _text(mode: str) -> str:
    """The script as it is sent for a mode, which its own first lines say the rule of."""
    kept: list[str] = []
    takes = True
    for line in SCRIPT.read_text(encoding="utf-8").splitlines():
        said = line.lstrip()
        if said.startswith("#@"):
            modes = said[2:].split()
            takes = not modes or mode in modes
        elif takes and said and not said.startswith("#"):
            kept.append(said)
    return "\n".join(kept)


def asks(mode: str, *arguments: str) -> list[str]:
    """The command that runs the script on the machine it is run on.

    Args:
      mode: What it is to do.
      arguments: What that takes, three at most.
    """
    return ["/bin/sh", "-c", 'eval "$1"', "sh", _text(mode), mode, *arguments]


def told(argv: Sequence[str]) -> str:
    """The one string `ssh` hands the login shell of the user there to have `argv` run.

    Every shell there is reads it alike, however long it is and whatever it holds.
    """
    line = shlex.join(["exec", *argv])
    words = [line[at : at + _WORD] for at in range(0, len(line), _WORD)]
    said = """'eval "$(printf %b "$@")"' sh"""
    return " ".join(
        ["exec /bin/sh -c", said, *(f"'{one.translate(_SAID)}'" for one in words)]
    )


def over(route: Route, argv: Sequence[str], connecting: float) -> list[str]:
    """The command of this machine's that runs `argv` on the one an `ssh` or `wsl` route leads to.

    Args:
      route: The route.
      argv: What to run there.
      connecting: How long, in seconds, `ssh` may take to connect.

    Raises:
      ValueError: For a route of another kind, or a destination `ssh` would read as an option.
    """
    if route.kind == "wsl":
        distro = ["-d", route.name] if route.name else []
        return ["wsl.exe", *distro, "--exec", *argv]
    if route.kind == "ssh":
        from hmz.sdk._internal.reach.dialing import ssh_prefix

        return [*ssh_prefix(route, connecting), told(argv)]
    raise ValueError(f"{route} is not run as a command.")
