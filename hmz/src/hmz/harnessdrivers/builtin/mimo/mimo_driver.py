"""Humanize's own MiMo Code driver: the object its `hmz.toml` names.

mimocode is opencode under another name (:mod:`.mimo_agent`), with a profile of its own
(:mod:`.mimo_profile`), and can do what opencode's driver can, each under its own name: be
asked which models it runs as opencode is, have its sessions read into a trace and listed for a
chat out of a database of its own name -- the same three tables, read by opencode's readers --
keep its state in five directories of its own, and be pointed at a local gateway with `/v1`
after it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.harnessdrivers import Accounting, Adoption, Listing, Mirroring
from hmz.harnessdrivers.builtin.mimo.mimo_agent import (
    MimoCodeAgent,
    MimoCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.mimo.mimo_profile import PROFILE
from hmz.harnessdrivers.builtin.opencode import opencode_rows
from hmz.harnessdrivers.builtin.opencode.opencode_driver import read_models
from hmz.harnessdrivers.builtin.opencode.opencode_listed import listed

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.harnessdrivers.engine import Session

__all__ = ["DATABASE", "MimoDriver"]

#: What the database is called under mimocode's share directory.
DATABASE = "mimocode.db"

#: How mimocode is asked which models it runs: as opencode is.
_LISTING = Listing(read=read_models)

#: Where its sessions are: rows of its database, none of them carried on in a chat.
_ADOPTION = Adoption(stored=(DATABASE, listed))

#: What opencode keeps, under mimocode's own name.
_MIRRORING = Mirroring(
    state_paths=(
        "~/.mimocode",
        "~/.config/mimocode",
        "~/.local/share/mimocode",
        "~/.cache/mimocode",
        "~/.local/state/mimocode",
    )
)

#: Its SDKs take a base URL with the API's version in it, and add only the operation.
_ACCOUNTING = Accounting(versioned=True)


class MimoDriver:
    """mimocode: its profile, the agent driving it and its config, and what else it can do."""

    profile = PROFILE
    agent = MimoCodeAgent
    config = MimoCodeAgentConfig

    def listing(self) -> Listing:
        """How it is asked which models it runs: ``mimo models``."""
        return _LISTING

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Collects the mimocode sessions asked for, as :func:`opencode_rows.collect` does.

        Two columns the original keeps on a conversation are not in mimocode's -- what it
        ran at, and which agent it ran as -- so what a mimocode session was answered by is
        read off its first answer instead.
        """
        return opencode_rows.collect(
            home, workspace, sessions, window, backend="mimo", database=DATABASE
        )

    def adoption(self) -> Adoption:
        """Where its sessions are: rows of its database."""
        return _ADOPTION

    def mirroring(self) -> Mirroring:
        """What of it stays on this machine: its five directories."""
        return _MIRRORING

    def accounting(self) -> Accounting:
        """How it is pointed at a local gateway: with `/v1` after it."""
        return _ACCOUNTING
