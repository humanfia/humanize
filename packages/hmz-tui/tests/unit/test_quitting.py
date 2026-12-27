"""Quitting while a chat opens: the program ends, whatever has not been answered yet."""

from __future__ import annotations

import subprocess
import sys
import threading

import pytest

#: An interface that is one view, a request of which is never answered: quit once it is asked.
_QUITS = """
import asyncio, threading, time
from textual.app import App
from textual.widgets import Input, OptionList
from hmz.tui import humanfia
from hmz.tui.dropdown import Dropdown
from hmz.tui.views.chips import Chips, Desk
from hmz.tui.views.newchat import NewChat

view = {view!r}
asked = threading.Event()
CHAT = dict(id="c1", title="one", workspace="/w", agent="claude/fable", slot="")

def asks(method, **said):
    if method == "chat.start":
        asked.set()
        time.sleep(600)
    return dict(CHAT) if method == "chat.get" else {{"chat": "claude/fable"}}

class Stands(App):
    def get_css_variables(self):
        return {{**humanfia.FALLBACK, **super().get_css_variables()}}

    def compose(self):
        if view == "details":
            yield Chips(Desk(asks=asks, chat=lambda: "c1"))
        else:
            yield Input()

    def on_mount(self):
        if view != "details":
            self.push_screen(NewChat(Desk(asks=asks, workspace="/w"), folder="/w/other"))

async def drives(pilot):
    async def until(ready):
        for _ in range(3000):
            if ready():
                return
            await pilot.pause(0.01)
        raise SystemExit("never so")

    await pilot.pause(0.2)
    if view == "details":
        listing = pilot.app.query_one(Chips)
        await until(lambda: listing.option_count > 3)
        listing.focus()
        listing.highlighted = listing.get_option_index("permission")
        await pilot.press("enter")
        await until(lambda: isinstance(pilot.app.screen, Dropdown))
        pilot.app.screen.dismiss("read-only")
    else:
        await until(lambda: getattr(pilot.app.screen, "_agent", ""))
        pilot.app.screen.query_one("#message", Input).focus()
        await pilot.press("x", "enter")
    await until(asked.is_set)
    if view != "details":
        await pilot.press("escape")
    print("quits", flush=True)
    pilot.app.exit()

Stands().run(headless=True, auto_pilot=drives)
print("quit", flush=True)
"""


@pytest.mark.parametrize("view", ["details", "newchat"])
def test_the_program_ends_though_a_chat_is_opening_still(view: str) -> None:
    going = subprocess.Popen(
        [sys.executable, "-c", _QUITS.format(view=view)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    # Killed where it does not end, which is told from having ended by how it went.
    late = threading.Timer(40, going.kill)
    late.start()
    try:
        said, wrong = going.communicate()
    finally:
        late.cancel()
        going.kill()
        going.wait()
    assert said == "quits\nquit\n", wrong
    assert going.returncode == 0
