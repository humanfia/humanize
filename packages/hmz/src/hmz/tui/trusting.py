r"""A session refused for the project settings of a folder, and the question whether to trust it.

The daemon refuses a session whose project holds settings its CLI would act on, in a folder not
trusted as they are now (`FolderUntrusted`), and ends what it says with the command that trusts
them, each word of it as a POSIX shell takes it. The interface asks once, in a box over whatever
is on the screen, whether to trust that folder, the focus on not doing so: yes trusts it
(`folders.trust`), after which the flow can be run or the message sent again; a folder answered
no is not asked about again while the interface is open. A character of control is shown by its
code, as `\x1b`, wherever a path is shown.
"""

from __future__ import annotations

import asyncio
import re
import sys
from typing import TYPE_CHECKING, Any, ClassVar, Final, NamedTuple

from rich.markup import escape

from hmz.tui.words import t

from .pick.calls import _rpc
from .pick.sheet import Popup, _popup

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.app import App

__all__ = ["FOLDER_UNTRUSTED", "Trusting", "Trusts", "Untrusted", "shown", "untrusted"]

#: The class of `hmz.flows` a session refused so ends its epic with.
FOLDER_UNTRUSTED: Final = "FolderUntrusted"

#: The command the daemon's message ends with: its words, the machine where it is another and the
#: folder.
_TRUST = re.compile(r"Trust them with `hmz env trust (.+)`\.?\s*$", re.DOTALL)

#: What a backslash stands for in `$'...'`, where it is not a code.
_ESCAPED: Final = {
    "\\": "\\",
    "'": "'",
    '"': '"',
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "e": "\x1b",
}

#: A character a terminal takes for an order rather than shows: of control (C0, DEL, C1), or
#: one that turns the direction of text or shows as nothing.
_CONTROL: Final = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]"
)

#: A code in `$'...'`: `\xHH`, `\uHHHH` or `\UHHHHHHHH`.
_CODE = re.compile(r"x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})")


#: The first code said with four digits rather than two.
_WIDE = 0x100


def _coded(found: re.Match[str]) -> str:
    """A character by its code."""
    code = ord(found[0])
    return f"\\x{code:02x}" if code < _WIDE else f"\\u{code:04x}"


def shown(text: str) -> str:
    r"""A text as it is shown: each character of control by its code, as `\x1b`.

    Args:
      text: A path, or a message that names some.

    Returns:
      It, with nothing in it that a terminal would take for an order.
    """
    return _CONTROL.sub(_coded, text)


def _quoted(said: str, at: int) -> tuple[str, int] | None:
    """What `$'...'` says from after its opening quote, and where it ends; None unended."""
    word: list[str] = []
    while at < len(said):
        one = said[at]
        if one == "'":
            return "".join(word), at + 1
        if one != "\\" or at + 1 == len(said):
            word.append(one)
            at += 1
            continue
        code = _CODE.match(said, at + 1)
        if code:
            point = int(next(filter(None, code.groups())), 16)
            if point > sys.maxunicode:
                return None
            word.append(chr(point))
            at = code.end()
        else:
            word.append(_ESCAPED.get(said[at + 1], "\\" + said[at + 1]))
            at += 2
    return None


def _words(said: str) -> list[str] | None:
    """The words of a command as a POSIX shell takes them, `$'...'` with them.

    None where it would take them for more than words, or where they do not end.
    """
    words: list[str] = []
    word: list[str] | None = None
    at = 0
    while at < len(said):
        one = said[at]
        if one in " \t":
            if word is not None:
                words.append("".join(word))
            word, at = None, at + 1
            continue
        word = word if word is not None else []
        if one == "'":
            end = said.find("'", at + 1)
            if end < 0:
                return None
            word.append(said[at + 1 : end])
            at = end + 1
        elif said.startswith("$'", at):
            found = _quoted(said, at + 2)
            if found is None:
                return None
            word.append(found[0])
            at = found[1]
        elif one == "\\" and at + 1 < len(said):
            word.append(said[at + 1])
            at += 2
        elif one in '"`$&|;<>()*?[]{}~#!\n':
            return None
        else:
            word.append(one)
            at += 1
    if word is not None:
        words.append("".join(word))
    return words


class Untrusted(NamedTuple):
    """A folder to trust: the machine it is on, None for the daemon's own, and its root."""

    env: str | None
    root: str


def untrusted(said: str) -> Untrusted | None:
    """The folder the daemon's message says to trust, read off the command it ends with.

    Args:
      said: What the daemon said, with the class it names before it or without.

    Returns:
      It, or None for a message that ends with no such command.
    """
    found = _TRUST.search(said)
    words = _words(found[1]) if found else None
    match words:
        case ["--env", env, root] if env and root:
            return Untrusted(env, root)
        case [root] if root and not root.startswith("-"):
            return Untrusted(None, root)
        case _:
            return None


class Trusts(Popup):
    """Whether to trust a folder whose project settings a session was refused for."""

    CSS = _popup("Trusts")

    ESC: ClassVar = t("Not now@@trust")

    PRIMARY: ClassVar = "yes"

    def __init__(self, said: str) -> None:
        """Initializes the question.

        Args:
          said: What the daemon refused the session with, which names each file.
        """
        super().__init__()
        self.asked = t("Trust this folder?")
        self.about = escape(shown(said))

    def rows(self) -> list[tuple[str, str, str]]:
        """Leaving it as it is, which is first and so what the focus starts on, or trusting it."""
        return [
            (
                "no",
                t("Not now@@trust"),
                t("asks no more about it while the interface is open"),
            ),
            (
                "yes",
                t("Trust this folder"),
                t("trusts its project settings as they are now"),
            ),
        ]


class Trusting:
    """Asks, once a folder, whether to trust a folder a session was refused for."""

    def __init__(
        self,
        app: App[Any],
        show: Callable[[str, str], object],
        *,
        calls: Callable[..., Any] = _rpc,
    ) -> None:
        """Holds what it asks over and says with.

        Args:
          app: The interface the question is put over.
          show: What says a line in the transcript, in a style.
          calls: What asks a daemon one thing, as :func:`hmz.tui.pick.calls._rpc` does.
        """
        self._app = app
        self._show = show
        self._calls = calls
        #: The folders asked about, as `(daemon, env, root)`: while asked, and once answered no.
        self._asked: set[tuple[str, str, str]] = set()

    def asks(self, daemon: str, said: str) -> None:
        """Asks whether to trust the folder a refusal names, unless it was asked about already.

        Args:
          daemon: The daemon that refused it, by name.
          said: What it refused with; one that names no folder to trust asks nothing.
        """
        folder = untrusted(said)
        if folder is None:
            return
        key = (daemon, folder.env or "", folder.root)
        if key in self._asked:
            return
        self._asked.add(key)
        self._app.run_worker(self._trusts(daemon, said, folder, key), group="trust")

    async def _trusts(
        self, daemon: str, said: str, folder: Untrusted, key: tuple[str, str, str]
    ) -> None:
        """Puts the question up, and trusts the folder on a yes."""
        if await self._app.push_screen_wait(Trusts(said)) != "yes":
            return  # not now, nor while the interface is open
        # Trusted as the files are now: changed, they are refused again, and asked about.
        self._asked.discard(key)
        params = {"path": folder.root} | ({"env": folder.env} if folder.env else {})
        try:
            await asyncio.to_thread(
                self._calls, daemon, "folders.trust", params, writes=True
            )
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._show(f"hmz: {why}", "red")
            return
        root = shown(folder.root)
        where = (
            t("{root} on {env}", root=root, env=shown(folder.env))
            if folder.env
            else root
        )
        self._show(t("Trusted {where}. Run it or send it again.", where=where), "green")
