"""`protocol/tui/keys.yaml` against the keys the terminal interface binds.

Every key a class of `hmz.tui` binds in its `BINDINGS` is listed in the file under a context of
that class, and every key the file lists is taken in code by a class of its context: bound by it
or by a base of it (Textual's own among them), or named in its source, which is where an `on_key`
handler and a list of hint keys name them.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import re
from functools import cache
from pathlib import Path
from typing import Any, cast

import yaml
from textual.binding import Binding
from textual.dom import DOMNode
from textual.widgets import Input, OptionList, Tree

import hmz.tui
from hmz.tui.app import Editor, Humanize
from hmz.tui.asking import Asks
from hmz.tui.dropdown import Dropdown
from hmz.tui.envs import (
    Changes,
    ChangesPane,
    Diff,
    Editing,
    Files,
    FilesPane,
    Pane,
    TerminalPane,
    Tty,
)
from hmz.tui.envs import _Page as EnvPage  # pyright: ignore[reportPrivateUsage]
from hmz.tui.exomyth import Exomyth
from hmz.tui.monitoring import Details as MonitorDetails
from hmz.tui.monitoring import Entry, Monitoring, Place
from hmz.tui.pick import Epics, Form, Pages, Popup, RemoteEpics, Sheet
from hmz.tui.selecting import Transcript
from hmz.tui.shell import Zone
from hmz.tui.views.aichan import Conversations
from hmz.tui.views.chips import Chips
from hmz.tui.views.epicside import Side
from hmz.tui.views.flowspage import FlowsPage
from hmz.tui.views.harness import Session
from hmz.tui.views.navigator import Navigator
from hmz.tui.views.newchat import Chip, NewChat
from hmz.tui.views.newepic import NewEpic
from hmz.tui.views.search import Search
from hmz.tui.views.transfers import Transfer

KEYS = Path(__file__).parents[2] / "protocol" / "tui" / "keys.yaml"

#: Which classes take the keys of each context of `keys.yaml`. A context is the place a person
#: is in (a screen, a view, the widget with the focus); the classes are the screen or widget that
#: is that place, and the Textual widgets it is made of where those take the keys for it (the
#: `OptionList` of a list, the `Input` of a search box, the `Tree` of the Files pane). A context
#: that holds while another screen is on top lists the class that binds the key over it: the
#: application for the log screen and the New epic page, whose keys are the application's.
CONTEXTS: dict[str, tuple[type[Any], ...]] = {
    "app": (Humanize,),
    "log": (Humanize,),
    "editor": (Editor,),
    "offers": (Editor,),
    "afar": (Editor,),
    "zone": (Zone,),
    "menu": (Sheet, Input),
    "form": (Form,),
    "dropdown": (Dropdown, OptionList),
    "box": (Popup,),
    "settings-page": (Pages,),
    "epics": (Epics,),
    "remote-epics": (RemoteEpics,),
    "monitor": (Monitoring,),
    "monitor-page": (Place, MonitorDetails),
    "board-entry": (Entry,),
    "exomyth": (Exomyth,),
    "transcript": (Transcript,),
    "question-sheet": (Asks,),
    "navigator": (Navigator, OptionList),
    "search": (Search,),
    "flows-page": (FlowsPage, OptionList),
    "transfer-page": (Transfer,),
    "page": (FlowsPage, Transfer, Search, NewChat, Session),
    "env-pane": (Pane,),
    "files-pane": (FilesPane, Tree),
    "changes-pane": (ChangesPane, OptionList),
    "terminal-pane": (TerminalPane,),
    "terminal": (Tty,),
    "new-chat": (NewChat, Chip, OptionList),
    "details": (Chips,),
    "harness-session": (Session,),
    "new-epic": (NewEpic, Humanize),
    "epic-view": (Side,),
    "aichan": (Conversations,),
    "env-sheet": (EnvPage,),
    "env-files": (Files,),
    "env-changes": (Changes,),
    "env-diff": (Diff,),
    "env-editor": (Editing,),
}


def _protocol() -> dict[str, Any]:
    with KEYS.open(encoding="utf-8") as kept:
        return yaml.safe_load(kept)


def _bound(cls: type[Any], *, own: bool = False) -> set[str]:
    """Every key `cls` binds, or, with `own`, only those its own `BINDINGS` name."""
    keys: set[str] = set()
    for each in (cls,) if own else cls.__mro__:
        for binding in vars(each).get("BINDINGS", ()):
            held = binding if isinstance(binding, Binding) else Binding(*binding)
            keys.update(key.strip() for key in held.key.split(","))
    return keys


@cache
def _named(cls: type[Any]) -> str:
    """The source of `cls` and its bases in `hmz`, with the module constants it names."""
    told: list[str] = []
    for each in cls.__mro__:
        if not each.__module__.startswith("hmz."):
            continue
        source = inspect.getsource(each)
        told.append(source)
        module = importlib.import_module(each.__module__)
        for name, value in vars(module).items():
            if re.search(rf"\b{re.escape(name)}\b", source) and isinstance(
                value, str | tuple
            ):
                told.append(repr(cast("object", value)))
    return "\n".join(told)


def _takes(cls: type[Any], key: str) -> bool:
    return key in _bound(cls) or f'"{key}"' in _named(cls) or f"'{key}'" in _named(cls)


def _classes() -> list[type[DOMNode]]:
    found: dict[type[DOMNode], None] = {}
    for info in pkgutil.walk_packages(hmz.tui.__path__, "hmz.tui."):
        module = importlib.import_module(info.name)
        for value in vars(module).values():
            if (
                inspect.isclass(value)
                and issubclass(value, DOMNode)
                and value.__module__ == module.__name__
                and "BINDINGS" in vars(value)
            ):
                found[value] = None
    return list(found)


def test_every_context_is_declared_and_mapped() -> None:
    protocol = _protocol()
    assert set(protocol["contexts"]) == set(CONTEXTS)
    pseudo = set(protocol["pseudo"])
    for entry in protocol["keys"]:
        assert set(entry) <= {"id", "context", "when", "keys", "action"}, entry
        assert entry["context"] in CONTEXTS, entry
        assert re.fullmatch(r"\d+(\.\d+)+", entry["id"]), entry
        assert entry["keys"], entry
        assert entry["action"], entry
    pairs = [(entry["id"], entry["context"]) for entry in protocol["keys"]]
    assert len(pairs) == len(set(pairs))
    assert pseudo.isdisjoint(_bound(Humanize))


def test_every_key_listed_is_taken_in_code() -> None:
    protocol = _protocol()
    pseudo = set(protocol["pseudo"])
    missing = [
        (entry["id"], entry["context"], key)
        for entry in protocol["keys"]
        for key in entry["keys"]
        if key not in pseudo
        and not any(_takes(cls, key) for cls in CONTEXTS[entry["context"]])
    ]
    assert not missing


def test_every_key_bound_in_code_is_listed() -> None:
    listed: dict[str, set[str]] = {}
    for entry in _protocol()["keys"]:
        listed.setdefault(entry["context"], set()).update(entry["keys"])
    unlisted: list[tuple[str, str]] = []
    for cls in _classes():
        contexts = [name for name, classes in CONTEXTS.items() if cls in classes]
        assert contexts, f"{cls.__module__}.{cls.__qualname__} binds keys in no context"
        keys: set[str] = set()
        for name in contexts:
            keys |= listed.get(name, set())
        unlisted += [
            (cls.__qualname__, key) for key in _bound(cls, own=True) if key not in keys
        ]
    assert not unlisted
