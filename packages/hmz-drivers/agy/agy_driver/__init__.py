"""The harness driver of Antigravity CLI, `agy`: what its `hmz.toml` names as its `object`.

What it is (:data:`~.agy_profile.PROFILE`), what drives it
(:class:`~.agy_agent.AntigravityCLIAgent`, held open on agy's stream-json protocol, and the
config it is built from), and the four things more than that Humanize does with it, each a
capability of :mod:`hmz.harnessdrivers`:

- :class:`~hmz.harnessdrivers.CanListModels`: `agy models`, read by :func:`~.agy_listing.listed`.
- :class:`~hmz.harnessdrivers.CanReadTraces`: its conversations, a database apiece, read by
  :func:`~.agy_traces.collect`.
- :class:`~hmz.harnessdrivers.CanAdopt`: the conversations a person had of it, listed as the
  rows of its summaries database (:func:`~.agy_sessions.summarised`). None is carried on in a
  chat: it cannot fork one.
- :class:`~hmz.harnessdrivers.CanMirror`: `~/.gemini`, its own state, kept on this machine
  when its work is on another.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from hmz.harnessdrivers import Adoption, Listing, Mirroring

from . import agy_listing, agy_traces
from .agy_profile import PROFILE
from .agy_sessions import SUMMARIES, summarised

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.harnessdrivers import Profile
    from hmz.harnessdrivers.engine import Session

    from .agy_agent import AntigravityCLIAgent, AntigravityCLIAgentConfig

__all__ = ["AgyDriver"]


class AgyDriver:
    """Antigravity CLI, driven by :class:`~.agy_agent.AntigravityCLIAgent`."""

    #: Whoever started this process starts every `agy`, in a home it builds for each.
    starts = "owner"

    profile: ClassVar[Profile] = PROFILE

    @property
    def agent(self) -> type[AntigravityCLIAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .agy_agent import AntigravityCLIAgent

        return AntigravityCLIAgent

    @property
    def config(self) -> type[AntigravityCLIAgentConfig]:
        """What that is built from."""
        from .agy_agent import AntigravityCLIAgentConfig

        return AntigravityCLIAgentConfig

    def listing(self) -> Listing:
        """`agy models`, its effort read off each name."""
        return Listing(read=agy_listing.listed)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Its conversations under `home`, as :func:`~.agy_traces.collect` reads them."""
        return agy_traces.collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """Its conversations, the rows of its summaries database; none carried on."""
        return Adoption(stored=(SUMMARIES, summarised))

    def mirroring(self) -> Mirroring:
        """`~/.gemini`, which its home is under, kept on this machine."""
        return Mirroring(state_paths=("~/.gemini",))
