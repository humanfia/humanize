"""The run's record of a conversation, written by the owner."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal.peer import LostError
from hmz.drivers._internal.wire import Fault

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from hmz.coganchor.agents import AgentBase
    from hmz.drivers._internal.peer import Peer

__all__ = ["Record"]


class Record:
    """What an agent writes the conversations of one session down in.

    One that cannot be written raises an `OSError`, which the engine tries again before its turn
    lands, which fails the turn.
    """

    def __init__(self, peer: Peer, session: str, sessions: Path | None) -> None:
        self._peer = peer
        self._session = session
        self._sessions = sessions

    @property
    def keeps(self) -> Path:
        """Where the run keeps its sessions; None where it keeps none, and each CLI its own."""
        return cast("Path", self._sessions)

    def opened(
        self,
        agent: AgentBase,
        session: str,
        parent: str = "",
        *,
        holder: Mapping[str, Any] | None = None,
    ) -> None:
        """Writes down what the CLI calls the conversation."""
        # What holds it, its owner knows, which started it.
        del agent, parent, holder
        try:
            self._peer.call(
                "session.record", session_id=self._session, conversation=session
            )
        except (Fault, LostError) as why:
            raise OSError(str(why)) from why

    def held(self, agent: AgentBase, session: str, holder: Mapping[str, Any]) -> None:
        """Writes nothing down: what holds it, its owner knows, which started it."""
        del agent, session, holder
