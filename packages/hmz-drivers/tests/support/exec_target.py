"""The command line an `exec://` target says every command of its machine is put behind."""

from __future__ import annotations

from urllib.parse import parse_qsl


def behind(target: str, argv: list[str]) -> list[str]:
    """What runs `argv` on the machine `target` names, as whoever reaches it runs it.

    Args:
      target: An `exec://NAME?argv=WORD&...` target a driver's sandbox was answered with.
      argv: The command to run there.
    """
    way, _, query = target.partition("?")
    assert way.startswith("exec://"), target
    return [word for name, word in parse_qsl(query) if name == "argv"] + argv
