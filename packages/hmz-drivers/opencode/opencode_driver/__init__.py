"""Humanize's own opencode driver: the object its `hmz.toml` names.

opencode is driven one ``opencode run`` a turn, and is what its profile says
(:mod:`.opencode_profile`). Beyond those, it can be asked which models it runs (``opencode
models``, a model a line), its sessions are read into a trace and listed for a chat out of the
SQLite database it keeps them in, and it keeps state of its own in five directories a mirror
leaves on this machine. What runs a turn, reads that database and asks for the models is
:mod:`hmz.harnessdrivers._shared.opencode`, which the driver of its fork mimocode is written on
too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.harnessdrivers import Adoption, Listing, Mirroring
from hmz.harnessdrivers._shared.opencode import DATABASE, opencode_rows
from hmz.harnessdrivers._shared.opencode.opencode_listed import listed
from hmz.harnessdrivers._shared.opencode.opencode_models import read_models

from .opencode_profile import PROFILE

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.harnessdrivers._shared.opencode.opencode_agent import (
        OpencodeAgent,
        OpencodeAgentConfig,
    )
    from hmz.harnessdrivers.engine import Session

__all__ = ["DATABASE", "OpencodeDriver", "read_models"]

#: How opencode is asked which models it runs.
_LISTING = Listing(read=read_models)

#: Where its sessions are: rows of its database, none of them carried on in a chat.
_ADOPTION = Adoption(stored=(DATABASE, listed))

#: opencode and mimocode are one program under two names, and each keeps its install, its
#: settings, its cached model catalogue and the database its sessions are rows of in four
#: directories of its own -- and the locks it takes around refreshing that catalogue in a
#: fifth.
_MIRRORING = Mirroring(
    state_paths=(
        "~/.opencode",
        "~/.config/opencode",
        "~/.local/share/opencode",
        "~/.cache/opencode",
        "~/.local/state/opencode",
    )
)


class OpencodeDriver:
    """opencode: its profile, the agent driving it and its config, and what else it can do."""

    profile = PROFILE
    #: Its CLI is started by the owner of its process, and by nothing here.
    starts = "owner"

    @property
    def agent(self) -> type[OpencodeAgent]:
        """The class driving it, imported with the engine it is written on."""
        from hmz.harnessdrivers._shared.opencode.opencode_agent import OpencodeAgent

        return OpencodeAgent

    @property
    def config(self) -> type[OpencodeAgentConfig]:
        """What that is built from."""
        from hmz.harnessdrivers._shared.opencode.opencode_agent import (
            OpencodeAgentConfig,
        )

        return OpencodeAgentConfig

    def listing(self) -> Listing:
        """How it is asked which models it runs: ``opencode models``."""
        return _LISTING

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Collects the opencode sessions asked for, as :func:`opencode_rows.collect` does."""
        return opencode_rows.collect(
            home, workspace, sessions, window, backend="opencode", database=DATABASE
        )

    def adoption(self) -> Adoption:
        """Where its sessions are: rows of its database."""
        return _ADOPTION

    def mirroring(self) -> Mirroring:
        """What of it stays on this machine: its five directories."""
        return _MIRRORING
