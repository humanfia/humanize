"""What a daemon has of flows: what the catalogue lists, and a flow's set-up written down.

The answer of `catalog.list` as records, the one reading of it that `/flow` and the Flows page
share (:class:`Shelf`), and `flows.setup`. Nothing here fetches or runs a flow's code: the
catalogue's repository is fetched by the daemon, and what it lists is not.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from hmz.tui.pick.calls import LOCAL_DAEMON, _rpc

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any

__all__ = ["FAILS", "Listed", "Shelf", "Skipped", "_rows", "_text"]


@dataclass(frozen=True)
class Listed:
    """One flow the catalogue lists, as `catalog.list` answers it.

    Attributes:
      id: Its whole id, as `hmz run -f` takes it.
      description: The line the catalogue gives of it.
      versions: The tags of its repository, newest first.
    """

    id: str
    description: str = ""
    versions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Skipped:
    """One entry of the catalogue it could not read, and why.

    Attributes:
      at: Where it is in the catalogue.
      why: Why it was passed over.
    """

    at: str
    why: str


def _text(said: Mapping[str, Any], key: str) -> str:
    """One field of an answer as text, "" where it is not there."""
    value = said.get(key)
    return value if isinstance(value, str) else ""


def _rows(said: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    """One field of an answer that is a list of objects, anything else in it left out."""
    found = said.get(key)
    if not isinstance(found, list):
        return []
    return [
        cast("Mapping[str, Any]", one)
        for one in cast("list[object]", found)
        if isinstance(one, dict)
    ]


#: What a call of a daemon raises where it was not reached or refused what it was asked.
FAILS = (LookupError, OSError, RuntimeError, ValueError)


class Shelf:
    """What a daemon's catalogue lists, asked once and asked again once it is let go of.

    What `/flow` lists and what the Flows page lists are one reading: `catalog.list`, asked
    the first time it is wanted and held until :meth:`forgets`. A flow's set-up is written
    through the same daemon (:meth:`setup`).
    """

    def __init__(
        self, daemon: str = LOCAL_DAEMON, workspace: str | None = None
    ) -> None:
        """Holds nothing until it is asked.

        Args:
          daemon: The daemon asked, by name: this machine's unless another is named.
          workspace: The directory a flow is set up for, or None for the one the interface
            runs in.
        """
        self.daemon = daemon
        self._workspace = workspace
        self._listing: Mapping[str, Any] | None = None
        #: Why the daemon was not answered since anything was last read, or "".
        self.failed = ""

    @property
    def workspace(self) -> str:
        """The directory a call about one workspace names."""
        return self._workspace or str(Path.cwd())

    def asks(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        writes: bool = False,
    ) -> dict[str, Any]:
        """One call of the daemon, answered.

        Args:
          method: The method.
          params: What it takes.
          writes: Whether it is a write, which carries an `idem` of its own.

        Returns:
          The answer, or nothing for one that is no object.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused
            it, saying why.
        """
        said = _rpc(self.daemon, method, params, writes=writes)
        return cast("dict[str, Any]", said) if isinstance(said, dict) else {}

    def _listed(self) -> Mapping[str, Any]:
        """What `catalog.list` answered, asked once; nothing where it was not answered."""
        if self._listing is None:
            try:
                self._listing = self.asks("catalog.list")
            except FAILS as why:
                self.failed = str(why) or type(why).__name__
                self._listing = {}
        return self._listing

    def catalogue(self) -> list[Listed]:
        """Every flow the catalogue lists, in its order."""
        return [
            Listed(
                _text(one, "id"),
                _text(one, "description"),
                tuple(
                    str(each)
                    for each in cast("list[object]", one.get("versions") or [])
                ),
            )
            for one in _rows(self._listed(), "flows")
            if _text(one, "id")
        ]

    def skipped(self) -> list[Skipped]:
        """Every entry of the catalogue it could not read, and why."""
        return [
            Skipped(_text(one, "at"), _text(one, "why"))
            for one in _rows(self._listed(), "skipped")
        ]

    def forgets(self) -> None:
        """Lets go of what was read, for it to be asked again."""
        self._listing = None
        self.failed = ""

    def setup(self, flow: str, set_up: Mapping[str, Any]) -> None:
        """Writes what the workspace runs a flow with, starting nothing (`flows.setup`).

        Args:
          flow: The flow, by its path or its id.
          set_up: Its agents, envs, params, budget, profiling and backup, as `epic.start`
            takes them.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it was refused, saying why.
        """
        self.asks(
            "flows.setup",
            {**set_up, "flow": flow, "workspace": self.workspace},
            writes=True,
        )
