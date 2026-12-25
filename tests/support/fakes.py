"""Internal test helper for running flows on fake drivers through a private daemon.

Replaces the removed `hmz.sdk.fakes` and driver-object `Hmz.run(...)` support for internal
repository integration tests.
"""

from __future__ import annotations

import contextlib
import inspect
import json
import math
import os
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pydantic

from hmz.daemon._internal import where
from hmz.daemon._internal.model import Refused
from hmz.daemon._internal.model.kinds import AgentSpec, EnvSpec
from hmz.daemon.faking import Fakes
from hmz.flows import Budget
from hmz.runtime.doing import faking as _doing_faking
from hmz.runtime.doing.faking import (
    Answer,
    Command,
    FakeAgentDriver,
    FakeEnvDriver,
    FakeOutworlder,
    FakeSession,
    Handler,
    Reply,
)
from hmz.sdk.client import Client
from hmz.sdk.running import Run, Runner, located

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Iterable
    from types import ModuleType

    from hmz.flows import Flow, FlowParams
    from hmz.sdk._internal.model.asks import OutworlderDriver

__all__ = [
    "Answer",
    "Command",
    "FakeAgentDriver",
    "FakeEnvDriver",
    "FakeHmz",
    "FakeOutworlder",
    "FakeSession",
    "Handler",
    "Reply",
    "run_fake",
]


class _FakeRunner(Runner):
    """A `Runner` backed by a private in-process `Fakes` daemon."""

    def __init__(
        self,
        workspace: str,
        started: dict[str, Any],
        checked: dict[str, Any],
        fakes: Fakes,
    ) -> None:
        super().__init__(workspace, started, checked)
        self.fakes = fakes

    def client(self) -> Client:
        return Client.over(self.fakes.paired())


class _FakeRun(Run):
    """A `Run` backed by a `_FakeRunner` that preserves in-process objects and closes its daemon."""

    _runner: _FakeRunner

    def __init__(
        self,
        runner: _FakeRunner,
        task: str,
        *,
        outworlder: OutworlderDriver | None = None,
    ) -> None:
        super().__init__(runner, task, outworlder=outworlder)

    def start(self) -> None:
        try:
            super().start()
        except BaseException:
            self._runner.fakes.close()
            raise

    def _follows(self) -> None:
        while not self._ended.wait(0.5):
            with self._lock:
                client = self._client
            if client is None:
                continue
            if client.wait(0):
                self._ends(RuntimeError("the daemon went away"), None)
                return

    def _ended_as(self, message: dict[str, Any]) -> None:
        with self._lock:
            if self._over:
                return
            self._over = True
        try:
            try:
                ended = self._runner.fakes.ended()
                if ended is not None:
                    raised, result = ended
                else:
                    how = str(message.get("how") or "")
                    why = str(message.get("why") or "")
                    raised = None if how == "done" else RuntimeError(why)
                    result = message.get("result") if how == "done" else None
            except BaseException as unread:  # noqa: BLE001
                raised, result = unread, None
            with self._lock:
                self._raised, self._result = raised, result
                client, named = self._client, self._epic
            if client is not None and not named:
                with contextlib.suppress(Refused, TimeoutError):
                    said = self._asks(client).status(wait=30.0)
                    with self._lock:
                        self._epic = str(said.get("epic") or "")
        finally:
            self._over_with()

    def _over_with(self) -> None:
        try:
            self._lets_go()
            self._runner.fakes.close()
        finally:
            self._ended.set()


def _spoken(
    given: Mapping[str, Any] | Iterable[Any],
    kind: str,
    flow: str,
    keep: Callable[[object], str],
) -> dict[str, str]:
    pairs: list[tuple[str, Any]] = (
        list(cast("Mapping[str, Any]", given).items())
        if isinstance(given, Mapping)
        else [(one.role, one) for one in given]
    )
    said: dict[str, str] = {}
    for role, one in pairs:
        if role in said:
            raise Refused(f"{flow}: duplicate {kind} role {role!r}")
        if isinstance(one, str):
            said[role] = one
        elif isinstance(one, (AgentSpec, EnvSpec)):
            said[role] = str(one).partition("=")[2]
        else:
            said[role] = keep(one)
    return said


def _budget(budget: Budget | Mapping[str, Any] | None) -> Any:
    if budget is None:
        return None
    if not isinstance(budget, Budget):
        try:
            budget = Budget.model_validate(budget)
        except pydantic.ValidationError as why:
            raise Refused(f"the budget is invalid: {why}") from why
    return json.loads(budget.model_dump_json())


def _params(params: Mapping[str, Any] | FlowParams | None) -> Any:
    if params is None:
        return None
    if hasattr(params, "model_dump_json"):
        return json.loads(params.model_dump_json())  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType, reportUnknownArgumentType]
    return dict(params)


def _checked_fake(
    workspace: str,
    flow: object,
    *,
    agents: Mapping[str, Any] | Iterable[Any],
    envs: Mapping[str, Any] | Iterable[Any],
    params: Any,
    budget: Any,
    profile_flow: bool = False,
    profile_environment: bool = False,
    resume: bool | str | os.PathLike[str] = False,
    backup: Iterable[str] | None = None,
    fakes: Fakes | None = None,
) -> _FakeRunner:
    held = fakes if fakes is not None else Fakes()
    loaded = not isinstance(flow, (str, os.PathLike))
    named = str(getattr(flow, "ref", flow))
    started: dict[str, Any] = {
        "flow": held.keep(flow) if loaded else os.fspath(flow),
        "agents": _spoken(agents, "agent", named, held.keep),
        "envs": _spoken(envs, "environment", named, held.keep),
        "params": _params(params),
        "budget": _budget(budget),
        "profile_flow": profile_flow,
        "profile_environment": profile_environment,
        "resume": resume if isinstance(resume, bool) else str(resume),
        "backup": None if backup is None else list(backup),
    }
    runner = _FakeRunner(where.workspace(workspace), started, {}, held)
    try:
        if not started["flow"].startswith("git+"):
            with runner.client() as client:
                runner.checked = client.call(
                    "flows.check", {"workspace": runner.workspace, **started}
                )
    finally:
        held.close()
    return runner


class FakeHmz:
    """Test helper running flows with driver objects through a private in-process daemon."""

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        self._workspace = workspace

    @property
    def workspace(self) -> Path:
        return Path(self._workspace) if self._workspace is not None else Path.cwd()

    def run(
        self,
        flow: str | os.PathLike[str] | Flow | ModuleType,
        task: str,
        *,
        agents: Mapping[str, Any] | Iterable[Any] = (),
        envs: Mapping[str, Any] | Iterable[Any] = (),
        params: Mapping[str, Any] | FlowParams | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        outworlder: OutworlderDriver | None = None,
        backup: Iterable[str] | None = None,
    ) -> _FakeRun:
        runner = _checked_fake(
            str(self.workspace),
            located(flow),
            agents=agents,
            envs=envs,
            params=params,
            budget=budget,
            profile_flow=profile_flow,
            profile_environment=profile_environment,
            resume=resume,
            backup=backup,
        )
        return _FakeRun(runner, task, outworlder=outworlder)


def run_fake(
    flow: Flow | ModuleType | str,
    task: str = "",
    *,
    agents: Mapping[str, object] | None = None,
    envs: Mapping[str, object] | None = None,
    params: FlowParams | Mapping[str, Any] | None = None,
    budget: Budget | None = None,
    outworlder: OutworlderDriver | None = None,
    local: object = None,
    journal: Path | None = None,
    resume: bool = False,
    pools: Mapping[str, Callable[[Any], Awaitable[object]]] | None = None,
) -> Coroutine[Any, Any, Any]:
    """Runs a flow on fakes through a private daemon, with a fake for every omitted role."""
    caller: dict[str, Any] = {}
    if isinstance(flow, str):
        frame = inspect.currentframe()
        asking = frame.f_back if frame is not None else None
        caller = asking.f_globals if asking else {}
        del frame, asking

    def make_run(
        loaded: object,
        drivers: Mapping[str, object],
        environments: Mapping[str, object],
        sources: Mapping[str, object],
        held: OutworlderDriver | None,
        here: object,
    ) -> _FakeRun:
        fakes = Fakes()
        fakes.local = cast("Any", here)
        fakes.journal = None if journal is None else (journal, resume)
        runner = _checked_fake(
            str(Path.cwd()),
            loaded,
            agents=drivers,
            envs={**environments, **sources},
            params=params,
            budget=Budget(cost=math.inf) if budget is None else budget,
            profile_flow=False,
            profile_environment=False,
            resume=False,
            backup=[],
            fakes=fakes,
        )
        return _FakeRun(runner, task, outworlder=held)

    return _doing_faking.run_fake(
        make_run,
        flow,
        caller=caller,
        agents=agents,  # pyright: ignore[reportArgumentType]
        envs=envs,  # pyright: ignore[reportArgumentType]
        params=params,
        outworlder=outworlder,
        local=local,  # pyright: ignore[reportArgumentType]
        pools=pools,  # pyright: ignore[reportArgumentType]
    )


inspect.markcoroutinefunction(run_fake)
