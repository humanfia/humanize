"""The env drivers a daemon has (:class:`EnvDrivers`), and the form one is installed from."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import on, work
from textual.widgets import Label, OptionList

from hmz.tui._internal.words import t

from .calls import _READING, _UNREACHED, LOCAL_DAEMON, _rpc
from .form import Form, Question
from .marks import _DOT, _shortly, bad
from .runtimes import _drivers_of, _where
from .sheet import _ACT_REMOVE, Action, Acts, Picks, _always

if TYPE_CHECKING:
    from typing import Any

    from textual.app import App

__all__ = ["EnvDrivers", "Installing"]


# ------------------------------------------------------------------------ env drivers


def _driver_line(one: Mapping[str, Any]) -> str:
    """What a row says about an installed env driver: where it is from and what it fills."""
    verse = str(one.get("verse") or "")
    origin = str(one.get("origin") or "")
    mixins = [str(each) for each in one.get("env_mixins") or ()]
    installed = one.get("installed")
    version = (
        str(cast("Mapping[str, Any]", installed).get("version") or "")
        if isinstance(installed, Mapping)
        else ""
    )
    said = [
        f"@{verse}" if verse else origin,
        *((version,) if version else ()),
        *((str(one["name"]),) if one.get("name") else ()),
        *(
            (t("{what}: {value}", what=t("Mixins"), value=", ".join(mixins)),)
            if mixins
            else ()
        ),
        *(
            (t("{what}: {value}", what=t("Pool"), value=str(one["pool"])),)
            if one.get("pool")
            else ()
        ),
    ]
    return _DOT.join(said)


#: The rows of the form an env driver is installed on.
_FROM, _VERSION = "source", "version"

#: What the row of a package that was skipped is put up under, in front of where it is: no
#: driver's id holds a colon.
_SKIPPED = "skipped:"


class Installing(Form[str]):
    """Where an env driver is installed from, on one form, installed from its button.

    A directory or an archive on the daemon's machine, `git+<url>[@<ref>][#<dir>]`, an
    archive's `https://` URL, or `@<flowverse>/<id>` for one a flowverse lists -- the
    version then, blank for its default. Installed as the button is pressed, with what it
    depends on: what the daemon refuses is said here, with the form still up.
    """

    def __init__(self, daemon: str) -> None:
        """Initializes the form on nothing.

        Args:
          daemon: The daemon it is installed on, by name.
        """
        super().__init__()
        self._daemon = daemon
        self._typed_in = {_FROM: "", _VERSION: ""}
        self._busy = False
        self._noted = ""

    def asked(self) -> list[Question]:
        """Where it is from, and the version of one a flowverse lists."""
        return [
            Question(
                _FROM,
                t("Source"),
                t(
                    "a directory or archive, git+<url>, an https:// archive, "
                    "or @<flowverse>/<id>"
                ),
                needed=not self._typed_in.get(_FROM, "").strip(),
                path=True,
            ),
            Question(
                _VERSION,
                t("Version"),
                t("for one a flowverse lists; blank for its default"),
            ),
        ]

    def note(self) -> str:
        """That it is being installed."""
        return self._noted

    def done_about(self) -> str:
        """What answering it does."""
        return t("installs the env driver, and what it depends on")

    def _ask(self) -> None:
        """Says what installing one is."""
        self.query_one("#asked", Label).update(t("Install an env driver"))
        self.query_one("#about", Label).update(
            t(
                "An env driver is a package Humanize puts environments on "
                "machines with. Runtimes of it are added on the Runtimes page."
            )
            + "\n"
            + t(
                "A package may run a command of its own as it is installed or updated, "
                "with all your rights and outside the sandbox. Install only what you "
                "trust."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Installs it, once there is somewhere to install it from."""
        if self._busy:
            return
        source = self._typed_in.get(_FROM, "").strip()
        if not source:
            self._wrong = t("{what} still has to be filled in.", what=t("Source"))
            self._fill()
            return
        if (
            self._daemon == LOCAL_DAEMON
            and not source.startswith(("~", "@", "git+", "https://", "http://"))
            and os.path.exists(source)  # noqa: PTH110 -- `Path` raises on 3.13
        ):
            # Typed in this terminal, where a relative path is under its directory.
            source = str(Path(source).absolute())
        self._installs(source, self._typed_in.get(_VERSION, "").strip())

    @work(exclusive=True)
    async def _installs(self, source: str, version: str) -> None:
        """Installs it off the loop, and answers with what the daemon said of it.

        Args:
          source: Where from.
          version: Its version, or "" for the default.
        """
        import asyncio

        self._busy, self._wrong, self._noted = True, "", t("Installing…")
        self._fill()
        try:
            said = await asyncio.to_thread(
                _rpc,
                self._daemon,
                "envdrivers.install",
                {
                    "source": source,
                    **({"version": version} if version else {}),
                    **_where(self._daemon),
                },
                writes=True,
                seconds=_READING,
            )
        except _UNREACHED as why:
            self._wrong = str(why)
            return
        finally:
            self._busy, self._noted = False, ""
            if self._wrong:
                self._fill()
        self.dismiss(str(said.get("said") or source))


class EnvDrivers(Picks):
    """Every env driver the daemon has: where each is from, what it fills, what went wrong.

    User, flowverse and built-in drivers have a name, machine mixins and pool roles.
    Drivers whose hosts could not start and skipped packages show the reason in red.
    Project sources appear among the skipped packages. The button below the list
    opens the install form. Press enter on an installed driver to remove it.
    """

    def __init__(self, daemon: str) -> None:
        """Initializes the list, read as it is put up.

        Args:
          daemon: The daemon whose drivers these are, by name.
        """
        super().__init__()
        self._daemon = daemon
        self._said = ""
        #: What was installed or removed here, said once the list is left.
        self.done: list[str] = []
        self.adds = t("Install…")
        self.asked = t("Env drivers")
        self.about = t(
            "Packages Humanize puts environments on machines with. "
            "Enter on one installed removes it."
        )

    def crumb(self) -> str:
        """What a form opened from here was opened from."""
        return t("Env drivers")

    def rows(self) -> list[tuple[str, str, str]]:
        """Every driver, then every package skipped, each with what it is or why not."""
        try:
            listed = _rpc(self._daemon, "envdrivers.list", _where(self._daemon))
            errors = {
                key: str(one.get("error") or "")
                for key, one in _drivers_of(self._daemon).items()
            }
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            return []
        rows: list[tuple[str, str, str]] = []
        for one in listed.get("env_drivers") or ():
            key = str(one.get("id") or "")
            line = escape(_driver_line(one))
            if errors.get(key):
                line += _DOT + bad(escape(errors[key]))
            rows.append((key, key, line))
        for one in listed.get("skipped") or ():
            at = str(one.get("at") or "")
            rows.append(
                (
                    f"{_SKIPPED}{at}",
                    _shortly(at),
                    bad(escape(str(one.get("why") or ""))),
                )
            )
        return rows

    def nothing(self) -> str:
        """What came of the last thing done here."""
        return self._said

    def added(self) -> None:
        """Installs one, from its own form."""
        self._installs()

    @work
    async def _installs(self) -> None:
        """Asks where one is from, installs it, and lists it."""
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            said = await showing.push_screen_wait(Installing(self._daemon))
        finally:
            self.opened()
        if said:
            self._again(escape(said))

    def _again(self, said: str) -> None:
        """Reads the list again, says what was done, and goes back to the list from its button."""
        self._said = said
        self.done.append(said)
        self._rows = None
        self._fill()
        self.set_focus(self.query_one("#choices", OptionList))

    @on(OptionList.OptionSelected)
    def _took(self, event: OptionList.OptionSelected) -> None:
        """Asks what to do with the one chosen, rather than answering with it.

        Args:
          event: What was chosen.
        """
        event.prevent_default()
        event.stop()
        held = str(event.option.id or "").removeprefix("=")
        if held and not held.startswith(_SKIPPED):
            self._doing(held)

    @work
    async def _doing(self, driver: str) -> None:
        """Removes one installed, where it is not one of Humanize's own.

        Args:
          driver: Its id.
        """
        import asyncio

        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            listed = await asyncio.to_thread(
                _rpc,
                self._daemon,
                "envdrivers.get",
                {"id": driver, **_where(self._daemon)},
            )
        except _UNREACHED as why:
            self.opened()
            self._said = bad(escape(str(why)))
            self._fill()
            return
        builtin = listed.get("origin") == "builtin"
        verse = str(listed.get("verse") or "")
        try:
            chosen = await showing.push_screen_wait(
                Acts(
                    driver,
                    []
                    if builtin
                    else [
                        Action(
                            _ACT_REMOVE,
                            t("Remove"),
                            t("removes this env driver at once"),
                            _always,
                            variant="error",
                        )
                    ],
                )
            )
        finally:
            self.opened()
        if chosen != _ACT_REMOVE:
            return
        try:
            said = await asyncio.to_thread(
                _rpc,
                self._daemon,
                "envdrivers.remove",
                {
                    "id": f"@{verse}/{driver}" if verse else driver,
                    **_where(self._daemon),
                },
                writes=True,
            )
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        self._again(escape(str(said.get("said") or t("{name} removed", name=driver))))
