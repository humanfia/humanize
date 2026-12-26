"""What the settings file says of this machine and its workspaces, staged and read back.

The file as `protocol/daemon/schemas/settings.schema.json` has it, changed under the lock every
client changes it under, and by no daemon.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.sdk._internal import settings
from hmz.tui._internal.model.agents import Runs, read_back, written

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

__all__ = ["Runs", "Settings", "read_back"]


class Settings:
    """What is kept of one workspace, this directory's where none is named, and of the machine.

    Read from the file each time it is asked, whoever wrote it.
    """

    def __init__(self, workspace: Path | None = None) -> None:
        self._where = str(Path(workspace or Path.cwd()).resolve())

    def _mine(self, held: dict[str, Any]) -> dict[str, Any]:
        return held.setdefault("workspaces", {}).setdefault(self._where, {})

    def _flow(self, flow: str) -> dict[str, Any]:
        return self._mine(settings.read()).get("flows", {}).get(flow, {})

    def sets(self, **said: Any) -> None:
        """Sets whole settings of this machine."""
        settings.changes(lambda held: held.update(said))

    @property
    def details(self) -> bool:
        """Whether a transcript shows the working of each turn."""
        return settings.read().get("details") is True

    @property
    def harness_sessions(self) -> bool:
        """Whether each harness's own sessions are listed."""
        return settings.read().get("harness_sessions") is True

    @harness_sessions.setter
    def harness_sessions(self, on: bool) -> None:
        self.sets(harness_sessions=on)

    @property
    def ai_chan(self) -> str:
        """The nous the last Ai-chan conversation was made with, or ""."""
        return settings.read().get("ai_chan", "")

    @ai_chan.setter
    def ai_chan(self, nous: str) -> None:
        self.sets(ai_chan=nous)

    @property
    def enable_sentry(self) -> bool | None:
        """Whether errors are reported, None where nobody has answered."""
        return settings.read().get("enable_sentry")

    @enable_sentry.setter
    def enable_sentry(self, on: bool) -> None:
        self.sets(enable_sentry=on)

    @property
    def flow(self) -> str:
        """The flow the workspace was last run with, or ""."""
        return self._mine(settings.read()).get("flow", "")

    @property
    def chat_agent(self) -> Runs | None:
        """The agent a new chat here talks to, or None."""
        return read_back(self._mine(settings.read()).get("chat", {}).get("agent"))

    @chat_agent.setter
    def chat_agent(self, runs: Runs) -> None:
        def change(held: dict[str, Any]) -> None:
            self._mine(held).setdefault("chat", {})["agent"] = written(runs)

        settings.changes(change)

    def agents(self, flow: str) -> dict[str, Runs | None]:
        """What each role of a flow was last given here."""
        kept = self._flow(flow).get("agents", {})
        return {role: read_back(one) for role, one in kept.items()}

    def envs(self, flow: str) -> dict[str, str]:
        """What each environment of a flow was last given here."""
        return self._flow(flow).get("envs", {})

    def params(self, flow: str) -> dict[str, Any]:
        """How a flow was last set up here."""
        return self._flow(flow).get("params", {})

    def budget(self, flow: str) -> dict[str, Any]:
        """What a run of a flow was last allowed to spend here."""
        return self._flow(flow).get("budget", {})

    def profile_environment(self, flow: str) -> bool:
        """Whether a run of a flow here has its agents' programs profiled."""
        return self._flow(flow).get("profile_environment") is True

    def backup(self, flow: str) -> tuple[str, ...] | None:
        """Where a run of a flow here is backed up, or None for the defaults."""
        said = self._flow(flow).get("backup")
        return None if said is None else tuple(said)

    def back_up_to(
        self, targets: Iterable[Mapping[str, Any]], defaults: Iterable[str] = ()
    ) -> None:
        """Writes down the git repositories epics are backed up to."""
        whole: list[dict[str, Any]] = [
            {"branch": "main", "policies": [], "every": 30, **one} for one in targets
        ]
        self.sets(backup={"targets": whole, "defaults": list(defaults)})

    def remember(
        self,
        flow: str,
        agents: Mapping[str, Runs | Sequence[Runs]],
        envs: Mapping[str, str] | None = None,
        params: Mapping[str, Any] | None = None,
        budget: Mapping[str, Any] | None = None,
        *,
        profile_environment: bool | None = None,
        backup: Sequence[str] | None = None,
    ) -> None:
        """Writes down what the workspace is set up to run; what is not said is as it was."""
        given = {
            "envs": envs,
            "params": params,
            "budget": budget,
            "profile_environment": profile_environment,
            "backup": backup,
        }

        def change(held: dict[str, Any]) -> None:
            mine = self._mine(held)
            mine["flow"] = flow
            kept = cast("dict[str, Any]", mine.setdefault("flows", {})).setdefault(
                flow, {}
            )
            kept["agents"] = {
                role: written(runs)
                if isinstance(runs, Runs)
                else [written(one) for one in runs]
                for role, runs in agents.items()
            }
            kept.update({key: one for key, one in given.items() if one is not None})

        settings.changes(change)
