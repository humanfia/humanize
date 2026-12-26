"""Humanize's own Devin CLI driver: the object its `hmz.toml` names.

Devin CLI is driven over `devin acp --process-model in-process` (:mod:`.devin_agent`), and is
described by :data:`.devin_profile.PROFILE`. Beyond those, it lists its models via
`devin models list --format json` (:mod:`.devin_listing`), reads its SQLite and file-backed
session stores into traces (:mod:`.devin_traces`), lists sessions for chat adoption
(:mod:`.devin_listed`), and keeps its config, cache, and mutable data paths on this machine
when its work is mirrored elsewhere.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from hmz.harnessdrivers import Adoption, Listing, Mirroring
from hmz.harnessdrivers.builtin.devin import devin_traces
from hmz.harnessdrivers.builtin.devin.devin_listed import DATABASE, FILE_GLOB, listed
from hmz.harnessdrivers.builtin.devin.devin_listing import catalogue
from hmz.harnessdrivers.builtin.devin.devin_profile import PROFILE

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.harnessdrivers.builtin.devin.devin_agent import (
        DevinAgent,
        DevinAgentConfig,
    )
    from hmz.harnessdrivers.engine import Session

__all__ = ["PROFILE", "DevinDriver"]

#: How Devin CLI is asked which models it runs.
_LISTING = Listing(read=catalogue)

#: Where Devin CLI keeps sessions: `cli/sessions.db` and `cli/sessions/*/meta.json` (the latter
#: watched alongside the database so `DEVIN_SESSION_STORE=files` invalidates the cache too).
_ADOPTION = Adoption(stored=(DATABASE, listed), logs=(FILE_GLOB,))


def _installed(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Where its installer keeps every version of Devin CLI, and the link to the one that runs.

    Args:
      program: The program started, which is in one of those versions; or "" for a Devin CLI
        not installed here.
      shebang: The command its `#!` line names.

    Returns:
      Both, under the data directory its home is, where its installer made them, or, asked
      with no program, where it would.
    """
    del shebang
    cli = PROFILE.directory() / "cli"
    stores = (cli / "_versions", cli / "current")
    return [str(one) for one in stores if not program or os.path.lexists(one)]


#: What of Devin CLI stays on this machine when its work is mirrored elsewhere: its state, and
#: the versions of the CLI itself among it.
_MIRRORING = Mirroring(
    state_paths=(
        "~/.config/devin",
        "~/.local/share/devin",
        "~/.cache/devin",
    ),
    programs=_installed,
)


class DevinDriver:
    """Devin CLI: its profile, agent, config, and optional capabilities."""

    profile = PROFILE

    @property
    def agent(self) -> type[DevinAgent]:
        """The class driving it, imported with the engine it is written on."""
        from hmz.harnessdrivers.builtin.devin.devin_agent import DevinAgent

        return DevinAgent

    @property
    def config(self) -> type[DevinAgentConfig]:
        """What that is built from."""
        from hmz.harnessdrivers.builtin.devin.devin_agent import DevinAgentConfig

        return DevinAgentConfig

    def listing(self) -> Listing:
        """How Devin CLI is asked which models it runs: `devin models list --format json`."""
        return _LISTING

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Collects Devin CLI sessions into traces (:func:`.devin_traces.collect`)."""
        return devin_traces.collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """Lists Devin CLI sessions from its SQLite and file-backed stores."""
        return _ADOPTION

    def mirroring(self) -> Mirroring:
        """Devin CLI's config, data, and cache directories, kept on this machine."""
        return _MIRRORING
