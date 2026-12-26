"""Humanize's own MiMo Code driver: the object its `hmz.toml` names.

mimocode is opencode under another name (:mod:`.mimo_agent`), with a profile of its own
(:mod:`.mimo_profile`), and can do what opencode's driver can, each under its own name: be
asked which models it runs as opencode is, have its sessions read into a trace and listed for a
chat out of a database of its own name -- the same three tables, read by opencode's readers --
and keep its state in five directories of its own.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from hmz.harnessdrivers import Adoption, Listing, Mirroring
from hmz.harnessdrivers.builtin.mimo.mimo_profile import DATABASE, PROFILE
from hmz.harnessdrivers.builtin.opencode import opencode_rows
from hmz.harnessdrivers.builtin.opencode.opencode_driver import read_models
from hmz.harnessdrivers.builtin.opencode.opencode_listed import listed

if TYPE_CHECKING:
    from hmz.harnessdrivers.builtin.mimo.mimo_agent import (
        MimoCodeAgent,
        MimoCodeAgentConfig,
    )
    from hmz.harnessdrivers.engine import Session

__all__ = ["DATABASE", "MimoDriver", "vendored"]

#: How mimocode is asked which models it runs: as opencode is.
_LISTING = Listing(read=read_models)

#: Where its sessions are: rows of its database, none of them carried on in a chat.
_ADOPTION = Adoption(stored=(DATABASE, listed))


def vendored(program: str, shebang: tuple[str, ...]) -> list[str]:
    """The native binary an npm install of mimocode runs, beside the launcher it was started as.

    Since 0.1.16 the package's `mimo.js` is a Node launcher and nothing more: what it runs is
    the binary its install fetched into the package's own `vendor/` (0.1.18), and that binary
    is the agent -- so it stays on this machine with the launcher rather than being sent to
    wherever the work is. One installed natively is in `~/.mimocode/bin`, which is its state
    and stays here already.

    Args:
      program: The program started, its links followed: `mimo.js` for an npm install.
      shebang: The command its `#!` line names, which says nothing here.

    Returns:
      Where that binary is, under either name a platform gives it.
    """
    del shebang
    vendor = Path(program).parent / "vendor"
    return [str(vendor / "mimo"), str(vendor / "mimo.exe")]


#: What opencode keeps, under mimocode's own name, and the binary its launcher runs.
_MIRRORING = Mirroring(
    state_paths=(
        "~/.mimocode",
        "~/.config/mimocode",
        "~/.local/share/mimocode",
        "~/.cache/mimocode",
        "~/.local/state/mimocode",
    ),
    programs=vendored,
)


class MimoDriver:
    """mimocode: its profile, the agent driving it and its config, and what else it can do."""

    profile = PROFILE

    @property
    def agent(self) -> type[MimoCodeAgent]:
        """The class driving it, imported with the engine it is written on."""
        from hmz.harnessdrivers.builtin.mimo.mimo_agent import MimoCodeAgent

        return MimoCodeAgent

    @property
    def config(self) -> type[MimoCodeAgentConfig]:
        """What that is built from."""
        from hmz.harnessdrivers.builtin.mimo.mimo_agent import MimoCodeAgentConfig

        return MimoCodeAgentConfig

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
