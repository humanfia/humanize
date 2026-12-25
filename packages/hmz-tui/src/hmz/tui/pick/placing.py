"""Where one environment role works: the driver, the machine, and the directory there.

What the menu writes is what `-e` writes, and it is read back the way `-e` is read.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import work
from textual.widgets import Label, OptionList

from hmz.tui._internal.words import t

from .calls import _UNREACHED, LOCAL_DAEMON, _rpc
from .form import _OPENS_ONTO, _STEPS, _WRITES, Form, Question
from .marks import _worded
from .runtimes import _WORKDIR, Hosts, _among, _machine_line, read_machines

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Any

    from textual import events
    from textual.app import App

    from hmz.tui._internal.model.machines import Runtime


def placed(role: str, spec: str) -> str:
    """What is wrong with where an environment role was said to be, or "" for nothing.

    Read the way `-e` is read, so that what the menu takes is what a command line would.

    Args:
      role: The role.
      spec: Where it is, as `-e` spells one after `<role>=`.

    Returns:
      Why it is not one, in words, or "" for a spec that reads.
    """
    try:
        _rpc(
            LOCAL_DAEMON,
            "flows.parse",
            {"envs": [f"{role}={spec}"], "workspace": str(Path.cwd())},
        )
    except _UNREACHED as why:
        return str(why)
    return ""


# -------------------------------------------------------------------------------- runtimes

#: The driver no runtime is written down for: this machine, which `-e local/<path>` names.
_THIS_MACHINE = "local"


def _spelled(
    role: str, spec: str, daemon: str = LOCAL_DAEMON
) -> tuple[str, str, str] | None:
    """What an `-e` spec comes to -- its driver, its machine, its directory -- read as `-e` is.

    Args:
      role: The role it is for.
      spec: What follows `<role>=`.
      daemon: The daemon whose runtimes it is read against, by name.

    Returns:
      The three, or None for a spec that does not read.
    """
    params: dict[str, Any] = {"envs": [f"{role}={spec}"]}
    if daemon == LOCAL_DAEMON:
        params["workspace"] = str(Path.cwd())
    try:
        said = cast("dict[str, Any]", _rpc(daemon, "flows.parse", params) or {})
        (one,) = cast("list[dict[str, Any]]", said.get("envs") or [])
    except (*_UNREACHED, ValueError):
        return None
    # A directory the spec leaves out is its runtime's, followed rather than copied: `-e`
    # fills it in from the runtime, and a spec read back must not have it written in. It is
    # what follows the driver and the provider, neither of which holds a slash.
    kept = "/" in (spec.partition("@")[2] if "@" in spec else spec)
    return (
        str(one.get("driver") or ""),
        str(one.get("provider") or ""),
        str(one.get("workdir") or "") if kept else "",
    )


#: The rows of the form an environment role is placed on, besides its workdir.
_DRIVER, _PROVIDER, _SPELLED = "driver", "provider", "spelled"


class Placing(Form[str]):
    """Where one environment role works: the driver, the machine, and the directory there.

    In the order they depend on each other, which is the order `-e` spells them in: the
    driver -- this machine, or any a runtime may be written for, as `runtimes.drivers`
    lists them -- settles which machines there are to choose from, and a saved one brings
    where it works unless somebody says otherwise. What the rows come to is the last row,
    spelled as `-e` spells it; typing a whole one there sets the rows above, because a spec
    copied off a command line is a spec, and somebody holding one should not have to take it
    apart to say it here.
    """

    def __init__(
        self,
        role: str,
        spec: str = "",
        driver: str = "",
        *,
        daemon: str,
        saved: Sequence[Runtime] | None = (),
        described: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        """Initializes the form on where the role is now.

        Args:
          role: The environment role.
          spec: Where it is now, as `-e` spells it after `<role>=`, or "" for nowhere yet --
            which starts on the first driver anything is saved for.
          driver: The only driver the role may be filled by, typed as that driver's own,
            or "" for any.
          daemon: The daemon the role's flow runs on, by name, whose runtimes these are.
          saved: Every runtime that daemon has, read once as the form opens, or None where
            it could not be read -- which leaves every name the rows hold as it is written.
          described: Every driver a runtime may be written for on that daemon, by its id,
            as `runtimes.drivers` describes each -- or None for those any runtime saved
            there is of.
        """
        super().__init__()
        self._role = role
        self._daemon = daemon
        self._known = saved is not None
        self._saved = tuple(saved or ())
        self._described = dict(described or {})
        if not self._described:
            from hmz.tui._internal.model.kinds import EnvDriverKind

            # Where the daemon could not say: Humanize's own, as `-e` takes them, of which
            # ssh alone has no machine here and reaches one nobody saved.
            self._described = {
                kind.value: {
                    "id": kind.value,
                    "here_default": kind is not EnvDriverKind.SSH,
                    "addresses": kind is EnvDriverKind.SSH,
                }
                for kind in EnvDriverKind
                if kind is not EnvDriverKind.LOCAL
            }
        for one in self._saved:
            self._described.setdefault(one.driver, {"id": one.driver})
        self._kinds = [driver] if driver else [_THIS_MACHINE, *self._described]
        read = _spelled(role, spec, daemon) if spec else None
        if read is not None and read[0] not in self._kinds:
            read = None
        # One that does not read is kept as it was written, for somebody to correct.
        raw = spec if read is None else ""
        if read is None:
            driver = next(
                (
                    one
                    for one in self._kinds
                    if any(each.driver == one for each in self._saved)
                ),
                self._kinds[0],
            )
            read = (driver, "", "")
        self._reads_in(read)
        if raw:
            self._typed_in[_SPELLED] = raw
        else:
            self._spells()

    def _here_default(self, driver: str) -> bool:
        """Whether a driver names a machine of its own where no runtime is named: this one."""
        return self._described.get(driver, {}).get("here_default") is not False

    def _addresses(self, driver: str) -> bool:
        """Whether a driver reaches a machine nobody saved, as `-e` writes one in brackets."""
        return self._described.get(driver, {}).get("addresses") is True

    def _reads_in(self, read: tuple[str, str, str]) -> None:
        """Puts a driver, a machine and a directory in the rows, the runtime's own if none.

        Args:
          read: The three, the directory "" for the one the runtime is saved with.
        """
        self._typed_in |= dict(zip((_DRIVER, _PROVIDER, _WORKDIR), read, strict=True))
        self._fresh.discard(_WORKDIR)
        found = self._machine()
        if not read[2] and found is not None and found.workdir:
            self._typed_in[_WORKDIR] = found.workdir
            self._fresh.add(_WORKDIR)

    def _machine(self) -> Runtime | None:
        """The runtime the rows name, where one is saved under that name."""
        driver, name = (self._typed_in.get(one, "") for one in (_DRIVER, _PROVIDER))
        return _among(self._saved, driver, name) if name else None

    def _composed(self) -> str:
        """The rows, as `-e` spells them after `<role>=`, or "" where they say too little.

        Where the directory is still the one the runtime is saved with, it is left out, so
        that the role goes on working wherever that runtime is saved to. No machine is this
        one, for a driver that has one here as for `local`; and a machine nobody saved goes
        in the brackets `-e` takes one in, however it came to be in the row.
        """
        from hmz.tui._internal.model.kinds import where

        driver, provider, workdir = (
            self._typed_in.get(one, "").strip()
            for one in (_DRIVER, _PROVIDER, _WORKDIR)
        )
        found = None if driver == _THIS_MACHINE else self._machine()
        if driver == _THIS_MACHINE:
            provider = ""
        elif not provider and not self._here_default(driver):
            return ""
        elif (
            provider
            and self._addresses(driver)
            and not provider.startswith("[")
            and found is None
            and self._known
        ):
            # A name the daemon has no runtime under is a machine nobody saved, which `-e`
            # takes in brackets; where its runtimes could not be read, no name is taken for
            # one nobody saved.
            provider = f"[{provider}]"
        if _WORKDIR in self._fresh and found is not None and workdir == found.workdir:
            workdir = ""
        if not workdir:
            return where(driver, provider) if provider else ""
        return where(driver, provider, workdir)

    def _spells(self) -> None:
        """Spells the last row out of the rows above it, to be typed over."""
        self._typed_in[_SPELLED] = self._composed()
        self._fresh.add(_SPELLED)

    def _kind_about(self, driver: str) -> str:
        """What a driver is, said beside its row and on the list it is picked from."""
        if driver == _THIS_MACHINE:
            return t("this machine")
        return str(self._described.get(driver, {}).get("description") or "")

    def asked(self) -> list[Question]:
        """The driver, the machine where it has one, the directory, and all of it spelled."""
        typed = self._typed_in
        driver = typed.get(_DRIVER, "")
        rows = [
            Question(
                _DRIVER,
                t("Driver"),
                self._kind_about(driver) or t("where the environment runs"),
                _STEPS,
            )
        ]
        found = self._machine()
        saved = found.workdir if found is not None else ""
        if driver != _THIS_MACHINE:
            provider = typed.get(_PROVIDER, "").strip()
            needed = not self._here_default(driver)
            schema = cast(
                "Mapping[str, Any] | None",
                self._described.get(driver, {}).get("schema"),
            )
            rows.append(
                Question(
                    _PROVIDER,
                    t("Runtime"),
                    _machine_line(found, schema)
                    if found is not None
                    else t("a machine that is not saved: reached as it is written")
                    if provider and self._addresses(driver)
                    else t("Not saved")
                    if provider
                    else t("pick a saved runtime, or add one")
                    if needed
                    else t(
                        "none named: {driver} on this machine, or pick a saved one",
                        driver=driver,
                    ),
                    _OPENS_ONTO if driver in self._described else _WRITES,
                    needed=not provider and needed,
                )
            )
        rows.append(
            Question(
                _WORKDIR,
                t("Workdir"),
                t("Directory on this computer")
                if driver == _THIS_MACHINE
                else t(
                    "blank for the working directory saved with the runtime: {saved}",
                    saved=saved,
                )
                if saved
                else t("the working directory there: /path, or ~/path under home"),
                needed=not typed.get(_WORKDIR, "").strip() and not saved,
                # Finished only where it is a directory here: one on another machine is
                # one this machine's disk says nothing about.
                path=driver == _THIS_MACHINE,
            )
        )
        rows.append(
            Question(
                _SPELLED,
                t("As -e"),
                t("the whole of what -e takes; writing one sets the rows above"),
            )
        )
        return rows

    def choices(self, held: str) -> Sequence[str]:
        """Every driver `-e` may name here."""
        return self._kinds if held == _DRIVER else ()

    def means(self, held: str, value: str) -> str:
        """What each driver is, on the list it is picked from.

        Args:
          held: The row.
          value: The driver.

        Returns:
          A few words.
        """
        del held
        return _worded(self._kind_about(value))

    def stepped(self, held: str) -> None:
        """Lets go of the machine and the directory, which were the last driver's.

        Args:
          held: The row that moved.
        """
        del held
        self._typed_in[_PROVIDER] = self._typed_in[_WORKDIR] = ""
        self._fresh.discard(_WORKDIR)
        self._spells()

    def _takes(self, provider: str) -> None:
        """Puts the role on a machine, working where it is saved to unless somebody said.

        Args:
          provider: The machine, by the name it is saved under or as it was typed.
        """
        self._typed_in[_PROVIDER] = provider
        if not self._typed_in.get(_WORKDIR) or _WORKDIR in self._fresh:
            found = self._machine()
            saved = found.workdir if found is not None else ""
            self._typed_in[_WORKDIR] = saved
            if saved:
                self._fresh.add(_WORKDIR)
            else:
                self._fresh.discard(_WORKDIR)
        self._spells()

    def opens(self, held: str) -> None:
        """Opens the machines of the driver chosen.

        Args:
          held: The row, which is the machine's.
        """
        if held == _PROVIDER:
            self._chooses()

    @work
    async def _chooses(self) -> None:
        """Asks which machine, and moves on to what is still to be answered."""
        if self.opening():
            return
        driver = self._typed_in.get(_DRIVER, "")
        showing = cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )
        try:
            chosen = await showing.push_screen_wait(
                Hosts(
                    driver,
                    self._typed_in.get(_PROVIDER, ""),
                    daemon=self._daemon,
                    saved=self._saved,
                    described=self._described,
                )
            )
        finally:
            self.opened()
        if chosen is None:
            return
        if not chosen.startswith("[") and _among(self._saved, driver, chosen) is None:
            # Added on the way, and so saved on the daemon since its runtimes were read.
            again = await read_machines(self._daemon)
            self._known = again is not None
            self._saved = tuple(again or ())
        if chosen != self._typed_in.get(_PROVIDER):
            self._takes(chosen)
            self._wrong = ""
            self.changed()
        self.kept(_PROVIDER)
        self._fill()

    def writes(self, row: str, event: events.Key) -> bool:
        """Takes a letter, and spells the last row again out of what it changed.

        Args:
          row: The question, by id.
          event: The key.

        Returns:
          Whether it was taken.
        """
        taken = super().writes(row, event)
        if taken and row == _PROVIDER:
            self._takes(self._typed_in[_PROVIDER])
        elif taken and row == _WORKDIR:
            self._spells()
        return taken

    def edited(self) -> None:
        """Takes a spec typed whole into the last row as the rows above, where it reads."""
        super().edited()
        if _SPELLED in self._fresh:
            self._spells()  # something above it moved, pasted in or walked off
            return
        read = _spelled(
            self._role, self._typed_in.get(_SPELLED, "").strip(), self._daemon
        )
        if read is None:
            return  # kept as written, and said what is wrong with it once it is answered
        self._reads_in(read)
        self._spells()

    def done_about(self) -> str:
        """What answering it does: holds where the role is until the flow is saved."""
        spec = self._typed_in.get(_SPELLED, "").strip()
        if not spec:
            return t("leaves the role {role} with no environment", role=self._role)
        return t(
            "puts the role {role} on {spec} once the flow is saved",
            role=self._role,
            spec=spec,
        )

    def _ask(self) -> None:
        """Says which role this is, and lands on the first thing still to be answered."""
        self.query_one("#asked", Label).update(
            escape(t("Runtime for {role}", role=self._role))
        )
        self.query_one("#about", Label).update(
            t(
                "The machine and working directory of this "
                "environment role. A runtime saved on the Runtimes "
                "page of /settings, picked by its name, brings the "
                "working directory saved with it."
            )
        )
        self._fill()
        first = next((at for at, one in enumerate(self._now or []) if one.needed), None)
        if first is not None:
            self.query_one("#choices", OptionList).highlighted = first
            self._fill()

    def action_done(self) -> None:
        """Answers with where the role is, read as `-e` reads it, or with nowhere at all."""
        typed = self._typed_in
        spec = typed.get(_SPELLED, "").strip()
        workdir = typed.get(_WORKDIR, "").strip()
        if (
            typed.get(_DRIVER) == _THIS_MACHINE
            and _SPELLED in self._fresh
            and workdir
            and not workdir.startswith(("/", "~"))
        ):
            # `-e` reads what follows `local` from its slash, so a relative one would be
            # spelled as one under the root rather than refused.
            self._wrong = t(
                "{path} is not an absolute path on this machine.", path=repr(workdir)
            )
        elif not spec and any(
            typed.get(one, "").strip() for one in (_PROVIDER, _WORKDIR)
        ):
            missing = next((one for one in self.asked() if one.needed), None)
            self._wrong = (
                t("{what} still has to be filled in.", what=missing.named)
                if missing
                else t("No environment is written yet.")
            )
        elif spec and self._daemon == LOCAL_DAEMON:
            # Read as `-e` reads it against the runtimes saved here, which are another
            # machine's daemon's only where it is this one: that daemon reads it as a start
            # is checked (`flows.check`).
            self._wrong = placed(self._role, spec)
        if self._wrong:
            self._fill()
            return
        self.dismiss(spec)
