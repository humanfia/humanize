"""A runtime whose env driver says its machines cannot fence: a restricted agent there is refused.

The driver is a package the test writes into the project's `.hmz/envdrivers/`, whose runtimes
say what `unfenced` answers of them, and which marks it was opened: an agent held to the
default permission is refused before any machine of such a runtime is brought up for it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.sdk import Hmz, Refused
from hmz.sdk._internal import settings
from hmz.sdk.client import Client
from hmz.sdk.running import Predicted
from tests.support.chatting import had
from tests.support.doubles_core import AGENT, install, started, write_flow
from tests.support.unfenced import cannot_fence

if TYPE_CHECKING:
    from pathlib import Path

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")

MANIFEST = """\
format = "0"
type = "env-driver"
id = "bare"
name = "Bare"
[driver]
object = "bare_driver:BareDriver"
"""

#: A driver whose runtimes say what `unfenced` answers, and which marks every machine it is
#: asked to bring up -- none is, here.
MODULE = """
from pathlib import Path

from hmz.envdrivers import Check, Config


class BareConfig(Config):
    unfenced: bool | None = None
    opened: str = ""


class BareDriver:
    config = BareConfig

    async def open(self, config, req):
        Path(config.opened).write_text(config.name)
        raise RuntimeError("no machine of this driver is brought up here")

    async def close(self, sandbox):
        return None

    async def check(self, config):
        return Check(ok=True)

    def unfenced(self, config):
        return config.unfenced
"""

#: A flow whose one agent works in the environment `there`, which `-e` names.
ELSEWHERE = """
from typing import NotRequired

from hmz.flows import Agent, AgentCollection, Env, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv
    there: NotRequired[Env]


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def elsewhere(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    return await worker.run(task, session=await worker.spawn(), env=envs["there"])
"""

#: A flow whose one agent works where the flow itself runs.
BESIDE = """
from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def beside(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    return await worker.run(task, session=await worker.spawn(), env=envs["workspace"])
"""


@pytest.fixture
def opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The mark the driver leaves where it is asked for a machine; the driver installed.

    Its runtimes: `none` says its machines cannot fence and falls back to nothing; `back`
    says so too and falls back to `maybe`, which says nothing.
    """
    project = install(tmp_path, monkeypatch)
    package = project / ".hmz" / "envdrivers" / "bare"
    package.mkdir(parents=True)
    (package / "hmz.toml").write_text(MANIFEST)
    (package / "bare_driver.py").write_text(MODULE)
    with Client.local() as hmz:
        hmz.envdrivers.install(str(package))
    mark = tmp_path / "opened"

    def change(kept: dict[str, object]) -> None:
        kept.setdefault("machines", {})["bare"] = {  # pyright: ignore[reportIndexIssue]
            "none": {"unfenced": True, "opened": str(mark)},
            "back": {"unfenced": True, "opened": str(mark), "fallback": ["bare:maybe"]},
            "maybe": {"opened": str(mark)},
        }

    settings.changes(change)
    return mark


def test_a_chat_on_a_runtime_that_cannot_fence_is_refused_before_it_is_brought_up(
    tmp_path: Path, opened: Path
) -> None:
    project = tmp_path / "project"
    # Held to the default permission, whose fence there holds something; refused for the
    # runtime it names, whatever the one it falls back to would say, since a chat never
    # falls back.
    with pytest.raises(
        Refused,
        match="bare@back: claude cannot be held to its permission there: that runtime "
        "says its machines cannot fence",
    ):
        had(project, "hello there", env=f"bare@back{project}")

    assert not opened.exists()
    assert started(tmp_path) == []
    # A worktree is made there later, never at `/`: refused before the machine is brought
    # up, though the fence drawn at the workdir `/` itself would hold nothing.
    with pytest.raises(
        Refused, match="bare@none: claude cannot be held to its permission"
    ):
        had(project, "hello there", env="bare@none/", worktree=True)
    assert not opened.exists()
    # A permission whose fence there holds nothing is not refused for it: its machine is
    # asked for.
    with pytest.raises(Refused, match="no machine of this driver is brought up here"):
        had(
            project,
            "hello there",
            env=f"bare@back{project}",
            permission="danger-full-access",
        )
    assert opened.read_text() == "back"


def test_a_run_nothing_here_holds_nor_any_place_elsewhere_is_refused_by_the_start(
    tmp_path: Path, opened: Path
) -> None:
    # A machine that cannot fence: no Landlock, no bubblewrap.
    cannot_fence()
    project = tmp_path / "project"
    flow = write_flow(tmp_path / "flows", "elsewhere", ELSEWHERE)
    run = Hmz(project).run(
        flow,
        "work",
        agents={"worker": AGENT},
        envs={"there": f"bare@none{project}"},
        budget={"cost": 1},
    )

    # No place elsewhere can hold it, so this machine decides, which the check leaves to
    # the start.
    assert run.holders == {"worker": (Predicted(f"{AGENT} (via worker)", "start"),)}
    with pytest.raises(Refused) as refused:
        run.start()

    assert refused.value.code == 409
    assert "every runtime it may be put on says its machines cannot fence" in str(
        refused.value
    )
    assert not opened.exists()
    assert started(tmp_path) == []


def test_a_run_whose_place_elsewhere_falls_back_to_one_that_says_nothing_starts(
    tmp_path: Path, opened: Path
) -> None:
    # A machine that cannot fence: no Landlock, no bubblewrap.
    cannot_fence()
    project = tmp_path / "project"
    flow = write_flow(tmp_path / "flows", "elsewhere", ELSEWHERE)
    # Its runtime cannot fence, but the one it falls back to says nothing: a place elsewhere
    # may still hold it, which its placement decides.
    run = Hmz(project).run(
        flow,
        "work",
        agents={"worker": AGENT},
        envs={"there": f"bare@back{project}"},
        budget={"cost": 1},
    )

    assert run.holders == {"worker": (Predicted(f"{AGENT} (via worker)", "placement"),)}
    # Started, and its environment asked for: nothing refused it before.
    run.start()
    try:
        assert run.wait(60)
    finally:
        run.close()
    assert opened.exists()


def test_a_run_whose_flow_env_may_hold_it_starts(tmp_path: Path, opened: Path) -> None:
    """A session may work in the `flow_env`, which this machine does not decide."""
    # A machine that cannot fence: no Landlock, no bubblewrap.
    cannot_fence()
    project = tmp_path / "project"
    flow = write_flow(tmp_path / "flows", "beside", BESIDE)
    run = Hmz(project).run(
        flow,
        "work",
        agents={"worker": AGENT},
        flow_env=f"bare@back{project}",
        budget={"cost": 1},
    )

    # Its driver makes what it opens: nothing of the flow is told before the start.
    assert run.holders == {}
    # Started, and its environment asked for: nothing refused it before.
    run.start()
    try:
        assert run.wait(60)
    finally:
        run.close()
    assert opened.exists()


def test_a_run_neither_here_nor_its_flow_env_holds_is_refused(
    tmp_path: Path, opened: Path
) -> None:
    """A `flow_env` that says it cannot fence is counted as what it says."""
    cannot_fence()
    project = tmp_path / "project"
    flow = write_flow(tmp_path / "flows", "beside", BESIDE)
    run = Hmz(project).run(
        flow,
        "work",
        agents={"worker": AGENT},
        flow_env=f"bare@none{project}",
        budget={"cost": 1},
    )

    # Its driver makes what it opens: nothing of the flow is told before the start, which
    # refuses it.
    assert run.holders == {}
    with pytest.raises(Refused) as refused:
        run.start()

    assert refused.value.code == 409
    assert "every runtime it may be put on says its machines cannot fence" in str(
        refused.value
    )
    assert not opened.exists()
    assert started(tmp_path) == []
