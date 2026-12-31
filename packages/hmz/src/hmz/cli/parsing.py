"""The parser every command of `hmz` reads its line with, and the options before its name."""

from __future__ import annotations

import argparse
import re
import sys
from typing import TYPE_CHECKING, Any, Final

from .output import colours

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["HELP", "SWITCHES", "Parser", "asks_help", "leading", "parted", "targets"]

#: What asks a command for its help.
HELP: Final = ("-h", "--help")

#: The options hmz(1) lists that take a value, and those that take none.
_VALUED: Final = ("-t", "--target", "-w", "--workspace")
SWITCHES: Final = (
    "--json",
    "-y",
    "--yes",
    "--no-color",
    "-q",
    "--quiet",
    "-v",
    "--verbose",
)

#: The length of an option of one letter, after which a word goes on with its value or the next.
_SHORT: Final = 2


def _value(word: str) -> bool:
    """Whether a word is the value of the option before it, as `argparse` tells."""
    return (
        not word.startswith("-")
        or word == "-"
        or " " in word
        or re.fullmatch(r"-\d+|-\d*\.\d+", word) is not None
    )


def leading(words: Sequence[str]) -> tuple[list[str], list[str]]:
    """The options every command takes that a line begins with, as typed, and what is left.

    Args:
      words: The words after `hmz`, or after the name of a command.

    Returns:
      The two parts. The second begins with the first word that is no such option, but for
      letters written as one word: each letter is a word of its own, up to a `-h`.

    Raises:
      ValueError: If one that takes a value has none.
    """
    given: list[str] = []
    left = list(words)
    while left:
        word = left[0]
        name = word.partition("=")[0] if word.startswith("--") else word[:_SHORT]
        if word in SWITCHES or (name in _VALUED and word != name):
            given.append(left.pop(0))
        elif name in _VALUED:
            if len(left) == 1 or not _value(left[1]):
                both = next(
                    f"{short}/{full}"
                    for short, full in zip(_VALUED[::2], _VALUED[1::2], strict=True)
                    if name in (short, full)
                )
                raise ValueError(f"argument {both}: expected one argument")
            given += [left.pop(0), left.pop(0)]
        elif name in SWITCHES and not word.startswith("--"):
            given.append(name)
            left[0] = f"-{word[_SHORT:]}"
        else:
            if name == "-h" and word != name:
                # Help is asked for, whatever the letters after it are.
                left[:1] = [name, f"-{word[_SHORT:]}"]
            break
    return given, left


def parted(words: Sequence[str]) -> list[str]:
    """The words after a command, where they ask for its help first, each option by itself.

    Returns:
      `-qh` as `-q -h`, so that who knows no `-q` finds the `-h`. Any other line is as it was.
    """
    try:
        given, left = leading(words)
    except ValueError:
        return list(words)
    return [*given, *left] if left and left[0] in HELP else list(words)


def asks_help(word: str) -> bool:
    """Whether a word asks for help, alone or among letters written as one word."""
    return any(one in HELP for one in parted([word]))


def targets(given: Sequence[str]) -> int:
    """How many targets are named by what :func:`leading` split off."""
    reads = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    reads.add_argument("-t", "--target", action="append", default=[])
    return len(reads.parse_known_args(list(given))[0].target)


class Parser(argparse.ArgumentParser):
    """A parser whose help and errors are coloured only where a run would be."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Read by the versions of argparse that colour what they write, and by no other.
        self.color = colours(sys.stdout) and colours(sys.stderr)
