"""Humanize's own opencode driver: the object its `hmz.toml` names.

opencode is driven one ``opencode run`` a turn (:mod:`.opencode_agent`), and is what its
profile says (:mod:`.opencode_profile`). Beyond those, it can be asked which models it runs
(``opencode models``, a model a line), its sessions are read into a trace and listed for a chat
out of the SQLite database it keeps them in (:mod:`.opencode_rows`, :mod:`.opencode_listed`),
it keeps state of its own in five directories a mirror leaves on this machine, and it is
pointed at a local gateway with `/v1` after it. mimocode's driver is this one under another
name (:mod:`hmz.harnessdrivers.builtin.mimo.mimo_driver`), and takes the model listing from
here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.harnessdrivers import Accounting, Adoption, Listing, Mirroring
from hmz.harnessdrivers.builtin.opencode import opencode_rows
from hmz.harnessdrivers.builtin.opencode.opencode_agent import (
    OpencodeAgent,
    OpencodeAgentConfig,
)
from hmz.harnessdrivers.builtin.opencode.opencode_listed import listed
from hmz.harnessdrivers.builtin.opencode.opencode_profile import PROFILE
from hmz.model.accounts import Model

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.harnessdrivers import Profile
    from hmz.harnessdrivers.engine import Session

__all__ = ["DATABASE", "OpencodeDriver", "read_models"]

#: What the database is called under opencode's share directory.
DATABASE = "opencode.db"

#: What opencode and mimocode write after a model to say how much it holds.
_ABOUT = " — "


def read_models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What opencode and mimocode list, which is a model a line and its size after it.

    Args:
      profile: The backend's own.
      run: What puts the question.

    Returns:
      One per model, as `provider/id`, at the variants that backend takes -- which are the
      provider's rather than the model's, so it says them of itself.
    """
    found: list[Model] = []
    for line in run(["models"]).splitlines():
        name = line.split(_ABOUT)[0].strip()
        # Every model of these is a provider's, so a line with no provider in it is a line
        # about something else -- a banner, a warning, a blank.
        if "/" in name:
            found.append(Model(name, profile.efforts, profile.swarms))
    return found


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

#: Its SDKs take a base URL with the API's version in it, and add only the operation.
_ACCOUNTING = Accounting(versioned=True)


class OpencodeDriver:
    """opencode: its profile, the agent driving it and its config, and what else it can do."""

    profile = PROFILE
    agent = OpencodeAgent
    config = OpencodeAgentConfig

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

    def accounting(self) -> Accounting:
        """How it is pointed at a local gateway: with `/v1` after it."""
        return _ACCOUNTING
