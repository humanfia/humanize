"""This terminal handed to a shell in an environment, until it ends or is left with `~.`."""

from __future__ import annotations

import contextlib
import os
import select
import signal
import sys
import threading
from typing import TYPE_CHECKING, cast

from hmz.tui._internal.words import t
from hmz.tui.pick.accounts import handed_over

from .model import _decoded, _encoded
from .reach import Credit, Escape, Inbox

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from typing import Any

    from textual.app import App

    from .reach import Desk

__all__ = ["_shell", "bridge"]


# -- The shell ----------------------------------------------------------------------------------


class _Failed(str):
    """How a shell ended, where it ended because the terminal or the host was lost."""

    __slots__ = ()


def bridge(
    ask: Callable[[str, Mapping[str, Any]], object],
    inbox: Inbox,
    *,
    stdin: int,
    stdout: int,
    size: Callable[[], tuple[int, int]] | None = None,
    replay: bytes = b"",
) -> str:
    """Bridges this terminal to one in an environment, until it ends or is left.

    What is typed goes to the terminal as it is typed, but for `~.` after a newline, which
    leaves it running; what it writes is written out, and acknowledged every
    :data:`hmz.tui.envs.reach.ACK_EVERY` bytes. The terminal is put in raw mode for as long,
    where it is one, and told of every change of size.

    Args:
      ask: What asks the host one method, and raises its refusal.
      inbox: Where the terminal's messages arrive.
      stdin: What is typed.
      stdout: What is written to.
      size: The terminal's size, as columns and rows, or None not to follow it.
      replay: What the terminal wrote before this frontend came to it.

    Returns:
      How it ended: its exit status, or that it was left running.
    """
    term = inbox.term
    escape_ = Escape()
    credit = Credit()
    resized = threading.Event()
    _written(stdout, replay)
    restore = _raw(stdin)
    previous: Any = None
    if size is not None and threading.current_thread() is threading.main_thread():

        def winched(_signal: int, _frame: object) -> None:
            resized.set()
            inbox.wake()

        previous = signal.signal(signal.SIGWINCH, winched)
    try:
        while True:
            ready, _, _ = select.select([stdin, inbox], [], [])
            if resized.is_set() and size is not None:
                resized.clear()
                cols, rows = size()
                ask("env.term.resize", {"term": term, "cols": cols, "rows": rows})
            if inbox in ready:
                for message in inbox.taken():
                    if message.get("term") != term:
                        continue  # another terminal's, told while this one was opening
                    kind = message.get("type")
                    if kind == "term_exit":
                        return t(
                            "Exited with status {status}.", status=message.get("status")
                        )
                    if kind != "term":
                        continue
                    data = _decoded(message.get("data"))
                    _written(stdout, data)
                    if acked := credit.took(len(data)):
                        ask("env.term.ack", {"term": term, "bytes": acked})
            if stdin in ready:
                typed = os.read(stdin, 4096)
                if not typed:
                    return t("Left; it keeps running.")
                sent, leaves = escape_.typed(typed)
                if sent:
                    ask("env.term.input", {"term": term, "data": _encoded(sent)})
                if leaves:
                    return t("Left; it keeps running.")
    except Exception as why:  # noqa: BLE001 -- the terminal or the host gone, said
        return _Failed(t("Failed: {why}", why=why))
    finally:
        restore()
        if previous is not None:
            signal.signal(signal.SIGWINCH, previous)
        # What was written and not yet acknowledged, so the host's count of it starts afresh.
        if rest := credit.rest():
            with contextlib.suppress(Exception):
                ask("env.term.ack", {"term": term, "bytes": rest})


def _written(fd: int, data: bytes) -> None:
    """Writes all of `data`, however much each write takes."""
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]


def _raw(fd: int) -> Callable[[], None]:
    """Puts a terminal in raw mode, answering what puts it back; nothing for one that is not."""
    if not os.isatty(fd):
        return lambda: None
    import termios
    import tty

    was = termios.tcgetattr(fd)
    tty.setraw(fd)
    return lambda: termios.tcsetattr(fd, termios.TCSADRAIN, was)


def _size() -> tuple[int, int]:
    """This terminal's size, as columns and rows."""
    try:
        size = os.get_terminal_size(sys.__stdout__.fileno() if sys.__stdout__ else 1)
    except (OSError, ValueError):
        return 80, 24
    return size.columns, size.lines


async def _shell(host: App[Any], desk: Desk, term: str = "") -> None:
    """Opens a shell in an environment, or comes back to one, and hands it this terminal.

    Args:
      host: The interface, which hands the terminal over.
      desk: The environment.
      term: The terminal to come back to, or "" for a new one.
    """
    say = desk.reach.say
    stdin, stdout = sys.__stdin__, sys.__stdout__
    if (
        host.is_headless
        or stdin is None
        or stdout is None
        or not (stdin.isatty() and stdout.isatty())
    ):
        say(
            "hmz: "
            + t(
                "A shell in {name} cannot be opened because hmz is not running in a "
                "terminal.",
                name=desk.named,
            ),
            "red",
        )
        return
    cols, rows = _size()
    # Taking whatever a terminal says from before it is open: a new shell's prompt is told
    # as soon as it starts, which may be before the answer saying which terminal it is.
    inbox = Inbox(term)
    desk.reach.bridging(inbox)
    try:
        opened = await desk.asks(
            "env.term.open", cols=cols, rows=rows, **({"term": term} if term else {})
        )
    except Exception as why:  # noqa: BLE001 -- refused, in the host's words
        desk.reach.bridging(None)
        inbox.close()
        say(f"hmz: {why}", "red")
        return
    inbox.term = str(opened.get("term") or term)
    try:
        with handed_over(cast("App[None]", host)):
            ended = bridge(
                desk.reach.ask,
                inbox,
                stdin=stdin.fileno(),
                stdout=stdout.fileno(),
                size=_size,
                replay=_decoded(opened.get("replay")),
            )
    finally:
        desk.reach.bridging(None)
        inbox.close()
    # A refusal of what was typed -- a paired device's, among them -- said as one.
    say(
        t("Shell in {name}: {ended}", name=desk.named, ended=ended),
        "red" if isinstance(ended, _Failed) else "dim",
    )
