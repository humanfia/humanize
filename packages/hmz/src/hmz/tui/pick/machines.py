"""The runtimes page of `/settings`: every saved machine a flow's environments may go on."""

from __future__ import annotations

import contextlib
import dataclasses
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import work
from textual.widgets import Label, OptionList
from textual.widgets.option_list import Option

from hmz.tui.dropdown import Dropdown, Value
from hmz.tui.words import t

from .accounts import _CORRECTS
from .calls import _UNREACHED, LOCAL_DAEMON, _rpc
from .envdrivers import EnvDrivers
from .marks import _DOT, _TAKES_AWAY, bad, iffy
from .pages import _MACHINES, Pages
from .runtimes import (
    _CHECKS,
    Discovering,
    Machine,
    Runtiming,
    _among,
    _answered,
    _checked,
    _drivers_of,
    _machine_line,
    _machines_of,
    _naming,
    _runtime_of,
    _sets_runtime,
    provided,
)
from .sheet import _ACT_ADD, _ACT_DRIVERS, _ACT_IMPORTS, Action, Key

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any

    from textual.app import App

    from hmz.sdk.frontend import MachineRecord

    from .runtimes import Found


class Machines(Pages):
    """The runtimes page of `/settings`: every saved machine a flow's environments may go on.

    What a role's machine is chosen out of on `/flow`: the runtimes of every env driver,
    each with what is set of it, under a heading per driver, over the buttons that bring one
    in -- adding one of any driver on the form its schema draws, importing what a driver
    that discovers finds, and the env drivers themselves. Enter on one opens what can be
    done to it: correcting it, checking it, taking it away.

    Nothing here is held until the menu is saved, so the page has no button to save from. What
    is added or corrected is asked what it has as it lands -- its driver reaching it -- and
    an import has its driver look: each is a command run, and something that has already
    run is not a draft. Taking one away goes with them, as a flowverse's does, on a page that
    holds nothing.
    """

    #: What the page says it is.
    MACHINES_ABOUT = t(
        "Machines flow environments run on, each a runtime of an env driver "
        "with what it may hand out, named as flow environments by -e and /flow. "
        "A change takes effect at once."
    )

    #: The daemon whose runtimes these are, by name: what every one is read from and written
    #: to, which the menu aims.
    _target: str

    def __init__(self) -> None:
        """Holds nothing until the page is first read."""
        super().__init__()
        self._saved_machines: list[MachineRecord] = []
        #: Every driver a runtime may be written for, by its id, as the daemon describes it.
        self._drivers: dict[str, dict[str, Any]] = {}
        #: The daemon those were read from, by name: another's are another's.
        self._drivers_of = ""
        #: The ones being asked what they have, as `driver/name`, which their rows say.
        self._checking: dict[str, object] = {}

    def _read_machines(self, *, drivers: bool = False) -> None:
        """Asks the daemon for every runtime, which the rows are drawn from.

        And for every driver a runtime may be written for, once a daemon: that loads each
        driver into the daemon, which what a runtime is saved as does not change.

        Args:
          drivers: Whether to ask for the drivers again, which installing one changes.
        """
        try:
            self._saved_machines = _machines_of(self._target)
        except _UNREACHED as why:
            self._saved_machines = []
            self._tell(_MACHINES, bad(escape(str(why))))
        if drivers or self._drivers_of != self._target:
            self._drivers_of = self._target
            self._reads_drivers(self._target)

    @work(group="drivers", exclusive=True)
    async def _reads_drivers(self, daemon: str) -> None:
        """Asks a daemon for every driver a runtime may be written for, off the loop.

        Off it because the daemon loads each driver to answer: a page drawn while
        that happens is a page that answers keys. The rows are drawn again once it is read;
        a daemon that cannot say leaves the runtimes listed, and says why.

        Args:
          daemon: The daemon, by name.
        """
        import asyncio

        try:
            found = await asyncio.to_thread(_drivers_of, daemon)
        except _UNREACHED as why:
            found = {}
            self._tell(_MACHINES, bad(escape(str(why))))
        if self._target != daemon:
            return  # aimed at another daemon meanwhile, whose drivers are being read
        self._drivers = found
        if self._tab == _MACHINES:
            self._fill()

    @staticmethod
    def _machine_key(one: MachineRecord) -> str:
        """One runtime as it is keyed here: by its driver and its name."""
        return f"{one.driver}/{one.name}"

    def _schema_of(self, driver: str) -> Mapping[str, Any] | None:
        """The JSON Schema of a driver's `Config`, or None where it is not known."""
        return cast(
            "Mapping[str, Any] | None", self._drivers.get(driver, {}).get("schema")
        )

    def _discovering(self) -> list[dict[str, Any]]:
        """The drivers that find runtimes set up on the daemon's machine."""
        return [one for one in self._drivers.values() if one.get("discovers")]

    def _machine_actions(self) -> list[Action]:
        """What is done about the machines: adding, importing, the drivers, and searching.

        One button adds every kind, dropping the drivers over it, as one `+` does in an
        editor's panel: a button per driver was a bar wider than a terminal, and three ways
        of saying add. No saving: nothing on this page is held.
        """
        return [
            Action(
                _ACT_ADD,
                t("Add runtime…"),
                t("adds a runtime of any env driver"),
                self._picks_kind,
            ),
            # There before the drivers have said whether one discovers, and unable until
            # then: joining the bar later, it would move the button after it from under the
            # pointer, and take its click.
            Action(
                _ACT_IMPORTS,
                t("Import"),
                t("imports the runtimes a driver finds set up on its machine"),
                self._imports_found,
                lambda: bool(self._discovering()),
            ),
            Action(
                _ACT_DRIVERS,
                t("Env drivers"),
                t("lists, installs and removes env drivers"),
                self._lists_drivers,
            ),
            self._searches(),
        ]

    def _fill_machines(self) -> None:
        """Puts the runtimes up under a heading per driver."""
        listing = self.query_one("#choices", OptionList)
        self._follows(listing)
        lined = [
            (one, _machine_line(one, self._schema_of(one.driver)))
            for one in self._saved_machines
        ]
        shown = [
            (one, line) for one, line in lined if self.fits(one.name, one.driver, line)
        ]
        landing = self._lands([self._machine_key(one) for one, _ in shown])
        rows: list[Option] = []
        group = ""
        for seen, (one, line) in enumerate(shown):
            keyed = self._machine_key(one)
            if one.driver != group:
                # A heading, with a blank line above it once there is a group above it.
                if group:
                    rows.append(Option("", disabled=True))
                group = one.driver
                rows.append(Option(f" [$primary]{escape(group)}[/]", disabled=True))
            about = line + _DOT + t("Asking…") if keyed in self._checking else line
            rows.append(
                Option(
                    self._row(
                        seen, one.name, about, here=keyed == landing, inforce=False
                    ),
                    id=f"={keyed}",
                )
            )
        self._put(listing, rows, landing)
        self._drawn = listing.highlighted
        said = self._said or (
            "" if self._saved_machines else t("No other runtime yet.")
        )
        self.query_one("#tuning", Label).update(
            f"[$text-muted]{said}[/]" if said else ""
        )
        self._footed(Key("enter", t("Open")), Key("esc", t("Close")))

    def _took_machine(self, named: str) -> None:
        """Opens what there is to do with the runtime chosen.

        Args:
          named: The row chosen, by its id.
        """
        one = next(
            (each for each in self._saved_machines if self._machine_key(each) == named),
            None,
        )
        if one is not None:
            self._doing_machine(one)

    @work
    async def _doing_machine(self, one: MachineRecord) -> None:
        """Asks what to do with one runtime, and does it.

        Args:
          one: The runtime.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            said = await showing.push_screen_wait(
                Machine(one, self._schema_of(one.driver))
            )
        finally:
            self.opened()
        if said == _CORRECTS:
            self._corrects_machine(one)
        elif said == _CHECKS:
            self._checks(one)
        elif said == _TAKES_AWAY:
            self._drops_machine(one)

    async def _dropped_over(self, key: str, title: str, values: list[Value]) -> str:
        """Drops a list over one of the buttons, and answers with what was picked, or "".

        Nothing is where the page was closed while what is on the list was read.
        """
        if not self._up():
            return ""
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        button = self.query_one(f"#act-{key}")
        return (
            await showing.push_screen_wait(
                Dropdown(title, values, "", at=button.region.offset)
            )
            or ""
        )

    @work
    async def _picks_kind(self) -> None:
        """Drops the drivers over the button that adds one, and adds one of the one picked.

        Esc, or a click off the list, adds nothing.
        """
        if self.opening():
            return
        try:
            if not self._drivers:
                # Pressed before the daemon said which there are: asked now, and waited on.
                import asyncio

                with contextlib.suppress(*_UNREACHED):
                    self._drivers = await asyncio.to_thread(_drivers_of, self._target)
                    # What the bar can do follows from them, whatever is picked here.
                    self._fill()
            picked = await self._dropped_over(
                _ACT_ADD,
                t("Add runtime"),
                [
                    Value(
                        key,
                        str(one.get("name") or key),
                        str(one.get("description") or ""),
                    )
                    for key, one in self._drivers.items()
                ],
            )
        finally:
            self.opened()
        if picked:
            self._adds_machine(picked)

    @work
    async def _adds_machine(self, driver: str) -> None:
        """Asks for a runtime on the form its driver draws, which saves it; then checks it.

        Args:
          driver: The driver's id.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            one = await provided(
                showing,
                self._target,
                self._drivers.get(driver) or {"id": driver},
                self._saved_machines,
            )
        finally:
            self.opened()
        if one is None:
            return
        named = escape(self._machine_key(one))
        self._told.append(
            "[dim]"
            + (
                t("{name} saved", name=named)
                if self._target == LOCAL_DAEMON
                else t("{name} saved to {path}", name=named, path=escape(self._target))
            )
            + "[/dim]"
        )
        self._read_machines()
        self._aim = self._machine_key(one)
        self._checks(one)

    @work
    async def _corrects_machine(self, one: MachineRecord) -> None:
        """Asks what one runtime is to say, starting from what it says, and saves it.

        Args:
          one: The runtime.
        """
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        fixed = await showing.push_screen_wait(
            Runtiming(
                self._drivers.get(one.driver) or {"id": one.driver},
                one,
                daemon=self._target,
                saved=self._saved_machines,
            )
        )
        if fixed is None:
            return  # walked out, or nothing changed
        self._told.append(
            "[dim]"
            + t("{name} updated", name=escape(self._machine_key(fixed)))
            + "[/dim]"
        )
        self._read_machines()
        self._aim = self._machine_key(fixed)
        self._checks(fixed)

    @work
    async def _drops_machine(self, one: MachineRecord) -> None:
        """Takes one runtime away, and says what that leaves reaching nothing.

        Args:
          one: The runtime.
        """
        import asyncio

        keyed = self._machine_key(one)
        try:
            await asyncio.to_thread(
                _rpc,
                self._target,
                "machines.remove",
                {"driver": one.driver, "name": one.name},
                writes=True,
            )
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._fill()
            return
        self._told.append("[dim]" + t("{name} removed", name=escape(keyed)) + "[/dim]")
        self._said = t("{name} removed", name=escape(keyed))
        # What named it in its config -- a docker daemon reached through the ssh host that
        # went, a swarm one of whose nodes was -- is reached through nothing now.
        stranded = [
            self._machine_key(each)
            for each in self._saved_machines
            if _naming(
                each,
                one,
                reached=self._drivers.get(one.driver, {}).get("addresses") is True,
            )
        ]
        if stranded:
            self._said += "\n" + iffy(
                escape(
                    t(
                        "{names} name this runtime in what they are saved as; edit them",
                        names=", ".join(stranded),
                    )
                )
            )
        self._was = ""
        self._read_machines()
        self._fill()

    @work
    async def _imports_found(self) -> None:
        """Asks which runtimes a driver finds to save, and saves them.

        Of the one driver that discovers, or of the one picked off the list dropped over the
        button where there are more.
        """
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            discovering = self._discovering()
            driver = (
                str(discovering[0].get("id"))
                if len(discovering) == 1
                else await self._dropped_over(
                    _ACT_IMPORTS,
                    t("Import"),
                    [
                        Value(
                            str(one.get("id")),
                            str(one.get("name") or one.get("id")),
                            str(one.get("description") or ""),
                        )
                        for one in discovering
                    ],
                )
            )
            chosen = (
                await showing.push_screen_wait(
                    Discovering(
                        self._target, self._drivers[driver], self._saved_machines
                    )
                )
                if driver in self._drivers
                else None
            )
        finally:
            self.opened()
        if chosen is None:
            return
        try:
            made = await self._imports(chosen)
        except _UNREACHED as why:
            self._said = bad(escape(str(why)))
            self._read_machines()
            self._fill()
            return
        names = ", ".join(one.name for one in made)
        whence = chosen.source or str(self._drivers[driver].get("name") or driver)
        if made:
            self._told.append(
                "[dim]"
                + t(
                    "{names} imported from {config}",
                    names=escape(names),
                    config=escape(whence),
                )
                + "[/dim]"
            )
        said = (
            t("{names} imported from {config}", names=names, config=whence)
            if made
            else t("nothing imported from {config}", config=whence)
        )
        if chosen.left:
            said += "; " + t("left {names}", names=", ".join(chosen.left))
        self._said = escape(said + _DOT + t("open one to check it"))
        self._read_machines()
        if made:
            self._aim = self._machine_key(made[0])
        self._fill()

    async def _imports(self, chosen: Found) -> list[MachineRecord]:
        """Saves the runtimes an import switched on, on the daemon, answering the ones saved.

        Each as the driver found it, over one an earlier import saved of its name, which keeps
        what is Humanize's own to say of it: its workdir, its fallback and its `auto`.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If one was refused, saying why.
        """
        import asyncio

        made: list[MachineRecord] = []
        for found, again in chosen.chosen:
            one = _runtime_of({"driver": chosen.driver, **found})
            if one is None:
                raise ValueError(
                    t("{name} is no runtime Humanize can save", name=found.get("name"))
                )
            there = _among(self._saved_machines, one.driver, one.name)
            if again and there is not None:
                one = dataclasses.replace(
                    one,
                    workdir=there.workdir,
                    fallback=there.fallback,
                    auto=there.auto,
                )
            await asyncio.to_thread(_sets_runtime, self._target, one, replace=again)
            made.append(one)
        return made

    @work
    async def _lists_drivers(self) -> None:
        """Opens the env drivers, and reads the drivers again once they are left."""
        if self.opening():
            return
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        listed = EnvDrivers(self._target)
        try:
            await showing.push_screen_wait(listed)
        finally:
            self.opened()
        self._told.extend(f"[dim]{one}[/dim]" for one in listed.done)
        self._read_machines(drivers=True)
        self._fill()

    @work
    async def _checks(self, one: MachineRecord) -> None:
        """Asks one runtime what it has, saying so while it does and after.

        In the background: it is `ssh` reaching a machine or `docker` reaching a daemon, and
        either may take the better part of a minute to give up -- a page that could not be
        read or left meanwhile would be a page that looked as though it had hung.

        Args:
          one: The runtime.
        """
        keyed = self._machine_key(one)
        # This one's own, so that the answer to one asked before it was corrected is not
        # taken for the answer to what it is now: the last asked is the one said.
        turn = self._checking[keyed] = object()
        self._tell(_MACHINES, t("checking {name}…", name=escape(keyed)))
        self._fill()
        said = await _checked(self._target, one, saved=True)
        if self._checking.get(keyed) is not turn:
            return
        del self._checking[keyed]
        self._tell(
            _MACHINES,
            bad(escape(said)) if isinstance(said, str) else _answered(one, said),
        )
        self._fill()
