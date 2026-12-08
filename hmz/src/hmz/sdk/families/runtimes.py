"""The runtimes environments are made on (`runtimes.*`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from . import Family

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = ["Backend", "Checked", "Discovered", "Host", "Listed", "Runtime", "Runtimes"]


@dataclass(frozen=True)
class Runtime:
    """One runtime a daemon has written down: the same record whatever its backend."""

    backend: str
    """The env backend it is of, by id: `ssh`, `docker`, or any backend found as a package."""
    name: str
    """What it is called, which with its backend is what an environment names."""
    config: dict[str, Any]
    """Its settings as its backend's `Config` reads them, but its name: what `set` takes back."""
    workdir: str = ""
    """Where an environment naming it with no workdir works, or ""."""
    fallback: tuple[str, ...] = ()
    """The runtimes it falls back to, in order, each `<backend>:<name>`."""

    @property
    def made(self) -> str:
        """How it came to be written down, where its config says: `typed` or `imported`."""
        said = self.config.get("made")
        return said if isinstance(said, str) else ""


@dataclass(frozen=True)
class Listed:
    """Every runtime of a daemon, and its own machine."""

    local: dict[str, Any]
    """The daemon's own machine: `host`, `system`, `machine`, `cpus` and `memory` in bytes."""
    runtimes: tuple[Runtime, ...]
    """The runtimes written down, in the daemon's order."""


@dataclass(frozen=True)
class Backend:
    """One env backend a runtime may be written down for, and what one of it is made of."""

    id: str
    """What `-e` names it by."""
    name: str
    """What it is shown as."""
    description: str
    """One line about it."""
    source: str
    """Where it was found: `builtin`, `local`, `user` or `flowverse`."""
    schema: dict[str, Any] | None
    """The JSON Schema of its `Config`, or None where its host could not say."""
    discovers: bool
    """Whether `discover` finds runtimes of it."""
    said: dict[str, Any]
    """Everything the daemon answered of it, the above included."""


@dataclass(frozen=True)
class Discovered:
    """One runtime a backend found set up on the daemon's machine, as it says to save it."""

    name: str
    """What it would be saved as."""
    config: dict[str, Any]
    """Its settings, as `set` takes a config."""
    saved: bool
    """Whether a runtime of that backend is saved under that name already."""


@dataclass(frozen=True)
class Checked:
    """What a runtime said when it was reached and asked what it has."""

    reached: bool
    """Whether it answered at all."""
    why: str
    """What its check said: why it is not usable, or what it found."""
    cpus: float
    """How many CPUs it has."""
    memory: int
    """How many bytes of memory."""
    gpus: tuple[str, ...]
    """Its GPUs, by device id."""
    short: tuple[str, ...]
    """What it was written down as handing out and has not got."""
    said: dict[str, Any]
    """Everything the daemon answered, the above included."""


@dataclass(frozen=True)
class Host:
    """One `Host` of the ssh configuration of a daemon's machine (`runtimes.hosts`)."""

    alias: str
    """The name the configuration gives it."""
    host: str
    """The machine it reaches."""
    user: str
    """Who it logs in as."""
    port: int
    """The port it dials."""
    saved: bool
    """Whether an ssh runtime of its name is written down."""
    said: dict[str, Any]
    """Everything the daemon answered of it, the above included."""


def runtime_of(said: Mapping[str, Any]) -> Runtime:
    """One runtime as the daemon answers it."""
    return Runtime(
        str(said["backend"]),
        str(said["name"]),
        dict(said.get("config") or {}),
        str(said.get("workdir") or ""),
        tuple(str(one) for one in said.get("fallback") or ()),
    )


def _listed(said: Mapping[str, Any]) -> Listed:
    return Listed(
        dict(said["local"]), tuple(runtime_of(one) for one in said["runtimes"])
    )


class Runtimes(Family):
    """The runtimes environments are made on."""

    METHODS: ClassVar = (
        "runtimes.list",
        "runtimes.backends",
        "runtimes.set",
        "runtimes.remove",
        "runtimes.check",
        "runtimes.discover",
        "runtimes.hosts",
        "runtimes.import",
    )

    def list(self) -> Listed:
        """Every runtime, and the daemon's own machine."""
        return _listed(self._call("runtimes.list"))

    def backends(self, workspace: str | None = None) -> tuple[Backend, ...]:
        """Every env backend a runtime may be written down for, and its `Config`'s schema.

        Args:
          workspace: The workspace whose own backends are found beside the machine's, as a
            whole path on the daemon's machine, or None for the machine's alone.
        """
        return tuple(
            Backend(
                str(one["id"]),
                str(one["name"]),
                str(one["description"]),
                str(one["source"]),
                dict(one["schema"]) if isinstance(one.get("schema"), dict) else None,
                bool(one["discovers"]),
                dict(one),
            )
            for one in self._call("runtimes.backends", workspace=workspace)["backends"]
        )

    def set(
        self,
        backend: str,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        workdir: str = "",
        fallback: Sequence[str] = (),
        replace: bool = False,
        workspace: str | None = None,
        idem: str | None = None,
    ) -> Listed:
        """Writes a runtime down.

        Args:
          backend: The env backend it is of, by id.
          name: What it is called.
          config: Its settings as its backend's `Config` reads them; one left out is as the
            `Config` defaults it.
          workdir: Where an environment naming it with no workdir works.
          fallback: The runtimes it falls back to, each `<backend>:<name>`.
          replace: Whether it takes the place of the runtime of that backend and name.
          workspace: The workspace whose own backends are found beside the machine's.
          idem: The key this is done once under.

        Returns:
          Every runtime afterwards.

        Raises:
          hmz.sdk.Refused: If it is not a runtime -- 400, saying why in its `Config`'s words
            -- or one is called that already and it is not to replace it (409).
        """
        return _listed(
            self._call(
                "runtimes.set",
                backend=backend,
                name=name,
                config=dict(config or {}),
                workdir=workdir or None,
                fallback=list(fallback) or None,
                replace=replace or None,
                workspace=workspace,
                idem=idem,
            )
        )

    def remove(self, backend: str, name: str, *, idem: str | None = None) -> Listed:
        """Removes a runtime.

        Returns:
          Every runtime afterwards.

        Raises:
          hmz.sdk.Refused: If there is no such runtime.
        """
        return _listed(
            self._call("runtimes.remove", backend=backend, name=name, idem=idem)
        )

    def check(
        self,
        backend: str,
        name: str,
        config: Mapping[str, Any] | None = None,
        *,
        workdir: str = "",
        fallback: Sequence[str] = (),
        workspace: str | None = None,
        wait: float | None = None,
    ) -> Checked:
        """Reaches a runtime and says what it has.

        Args:
          backend: What it is.
          name: What it is called.
          config: A runtime not written down, as `set` takes one, to be checked as it is and
            written nowhere; None for the one written down under that name.
          workdir: Its workdir, beside `config`.
          fallback: Its fallback list, beside `config`.
          workspace: The workspace whose own backends are found beside the machine's.
          wait: How many seconds an answer is waited for, None for as long as it takes.

        Raises:
          hmz.sdk.Refused: If there is no such runtime, or `config` is not one.
          TimeoutError: If no answer came within `wait`.
        """
        said = self._call(
            "runtimes.check",
            backend=backend,
            name=name,
            config=None if config is None else dict(config),
            workdir=(workdir or None) if config is not None else None,
            fallback=(list(fallback) or None) if config is not None else None,
            workspace=workspace,
            wait=wait,
        )
        return Checked(
            bool(said["reached"]),
            str(said["said"] or ""),
            float(said["cpus"] or 0),
            int(said["memory"] or 0),
            tuple(said["gpus"] or ()),
            tuple(said["short"] or ()),
            dict(said),
        )

    def discover(
        self, backend: str, source: str | None = None, workspace: str | None = None
    ) -> tuple[Discovered, ...]:
        """The runtimes a backend finds set up on the daemon's machine.

        Args:
          backend: The backend, by id.
          source: Where it is to look, as it reads it -- for ssh, an ssh config file on the
            daemon's machine -- or None for where it looks by default.
          workspace: The workspace whose own backends are found beside the machine's.

        Raises:
          hmz.sdk.Refused: If the backend cannot be found or started, or failed looking (503).
        """
        return tuple(
            Discovered(str(one["name"]), dict(one["config"]), bool(one["saved"]))
            for one in self._call(
                "runtimes.discover",
                backend=backend,
                source=source or None,
                workspace=workspace,
            )["found"]
        )

    def hosts(self) -> tuple[Host, ...]:
        """Every `Host` of the ssh configuration of the daemon's machine.

        Deprecated, as `runtimes.hosts` is: :meth:`discover` with `ssh` says the same.

        Raises:
          hmz.sdk.Refused: If the ssh configuration cannot be read.
        """
        return tuple(
            Host(
                str(one["alias"]),
                str(one["host"]),
                str(one["user"]),
                int(one["port"]),
                bool(one["saved"]),
                dict(one),
            )
            for one in self._call("runtimes.hosts")["hosts"]
        )

    def import_(
        self, names: Sequence[str], *, update: bool = False, idem: str | None = None
    ) -> Listed:
        """Saves an ssh runtime for each `Host` of the ssh configuration named.

        Deprecated, as `runtimes.import` is: :meth:`discover` with `ssh`, then :meth:`set`
        of each, comes to the same.

        Args:
          names: The hosts, each by its `Host`.
          update: Whether a runtime imported before is written again as the host stands now.
          idem: The key this is done once under.

        Returns:
          Every runtime afterwards.

        Raises:
          hmz.sdk.Refused: If none is named, or the ssh configuration has not got one.
        """
        return _listed(
            self._call(
                "runtimes.import", names=list(names), update=update or None, idem=idem
            )
        )
