"""What a machine is: the setting that names one, and the machine that setting brings up."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.coganchor import AnchorConfig


@dataclass(frozen=True, kw_only=True)
class MachineConfig(ABC):
    """Which machine an agent's turns land on, as a setting rather than as a machine.

    Frozen for the reason :class:`~hmz.coganchor.agents.config.AgentConfig` is: the machine is
    brought up once and every session of the agent lands on it, so a setting changed
    afterwards would describe something that is not running. It is also why the setting and
    the machine are two things: one config drives as many agents as it is given to, and each
    of them gets a machine of its own.
    """

    @property
    def capabilities(self) -> frozenset[str]:
        """What a machine of these settings comes to, before one has been brought up.

        Answered by the setting rather than by the machine, and so without starting
        anything: a flow written for work that has to happen somewhere isolated must be able
        to refuse a place that is not, and refusing it after an image has been pulled and a
        container started is refusing it a turn too late.

        The names are one shared vocabulary. Of a place: `remote` for work that lands through
        an anchor rather than as an ordinary process here -- which a `local:` target answers
        to as much as an `ssh://` one does, that being what standing in for a machine means;
        `isolated` for a place whose tools are the image's rather than this machine's;
        `managed` for one that was started for the agent and goes down with it; and `linux`
        or `darwin` for a platform the settings already settle. What a setting cannot promise
        it does not name here, the platform of a machine that was already running among it.

        Returns:
          The names this place answers to. Empty here, so that a machine says what it comes
          to rather than being read as coming to everything it never denied.
        """
        return frozenset()

    @abstractmethod
    def create(self) -> MachineBase:
        """Builds the machine these settings describe, without bringing it up yet.

        Returns:
          A machine that has yet to be started.
        """


class MachineBase(ABC):
    """One machine, from the turn that needs it until the agent holding it is gone."""

    def __init__(self, config: MachineConfig) -> None:
        """Initializes a machine that has started nothing.

        Args:
          config: What the machine is built from.
        """
        self._config = config

    @property
    def capabilities(self) -> frozenset[str]:
        """What this machine comes to, which is what its settings say."""
        return self._config.capabilities

    @abstractmethod
    def start(self) -> AnchorConfig:
        """Brings the machine up, ready for turns to be run against it.

        Returns:
          The anchor that reaches it, which is what an agent's turns run under.
        """

    def stop(self) -> str | None:
        """Takes down whatever :meth:`start` brought up, leaving the workspace behind.

        Does nothing by default: a machine that was already running when it was named is one
        nobody here is entitled to take down. Called once per machine that was started, and
        never for one that was not, so it answers for whatever `start` had got as far as
        creating.

        Returns:
          None where nothing of it is up, or why it may still be. It may be asked again then.
        """
        return None
