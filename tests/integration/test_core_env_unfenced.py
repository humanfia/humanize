"""A runtime whose env driver says its machines cannot fence: a restricted agent there is refused.

The driver is a package the test writes into the project's `.hmz/envdrivers/`, whose runtimes
say what `unfenced` answers of them, and which marks it was opened: an agent held to the
default permission is refused before any machine of such a runtime is brought up for it.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
from typing import TYPE_CHECKING

import pytest

from hmz.daemon._internal import settings
from hmz.daemon._internal.model import Refused
from hmz.runtime.chatting import Chat, ChatSpec
from hmz.runtime.envdriving import install as install_driver
from hmz.runtime.envdriving import loaded
from hmz.runtime.envdriving.finding import named
from hmz.runtime.envdriving.hosting import hosted
from hmz.sdk import Hmz
from hmz.sdk import Refused as Rejected
from hmz.sdk.running import Predicted
from tests.support.doubles_core import AGENT, install, started, write_flow

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

#: Every epic here is held by a daemon of the test's own, in this process.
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


class Person:
    """Says nothing; shows nothing, asked nothing."""

    async def next(self, answered: str) -> str:
        del answered
        return ""

    async def ask(self, question: str, options: Sequence[str]) -> str | None:
        del question, options
        return None

    def shell(self, command: str, out: str, err: str, status: int) -> None:
        del command, out, err, status


@pytest.fixture
def opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The mark the driver leaves where it is asked for a machine; the driver installed.

    Its runtimes: `none` says its machines cannot fence and falls back to nothing; `back`
    says so too and falls back to `maybe`, which says nothing.
    """
    project = install(tmp_path, monkeypatch)
    package = project / ".hmz" / "envdrivers" / "bare"
    package.mkdir(parents=True)
    (package / "hmz.toml").write_text(MANIFEST)
    (package / "bare_driver.py").write_text(MODULE)
    installed = install_driver(str(package))
    mark = tmp_path / "opened"

    def change(kept: dict[str, object]) -> None:
        kept.setdefault("runtimes", {})["bare"] = {  # pyright: ignore[reportIndexIssue]
            "none": {"unfenced": True, "opened": str(mark)},
            "back": {"unfenced": True, "opened": str(mark), "fallback": ["bare:maybe"]},
            "maybe": {"opened": str(mark)},
        }

    settings.changes(change)
    yield mark
    found = named("bare")
    if found is not None:
        hosted(found).stop()
    loaded.forget()
    sys.modules.pop("bare_driver", None)
    with contextlib.suppress(ValueError):
        sys.path.remove(str(installed.root))


def test_a_chat_on_a_runtime_that_cannot_fence_is_refused_before_it_is_brought_up(
    tmp_path: Path, opened: Path
) -> None:
    project = tmp_path / "project"
    # Held to the default permission, whose fence there holds something; refused for the
    # runtime it names, whatever the one it falls back to would say, since a chat never
    # falls back.
    spec = ChatSpec(
        workspace=project, agent=AGENT, task="hello there", env=f"bare@back{project}"
    )

    with pytest.raises(
        Refused,
        match="bare@back: claude cannot be held to its permission there: that runtime "
        "says its machines cannot fence",
    ):
        asyncio.run(Chat(spec, person=Person()).run())

    assert not opened.exists()
    assert started(tmp_path) == []
    # A worktree is made there later, never at `/`: refused before the machine is brought
    # up, though the fence drawn at the workdir `/` itself would hold nothing.
    worktree = ChatSpec(
        workspace=project,
        agent=AGENT,
        task="hello there",
        env="bare@none/",
        worktree=True,
    )
    with pytest.raises(
        Refused, match="bare@none: claude cannot be held to its permission"
    ):
        asyncio.run(Chat(worktree, person=Person()).run())
    assert not opened.exists()
    # A permission whose fence there holds nothing is not refused for it: its machine is
    # asked for.
    full = ChatSpec(
        workspace=project,
        agent=AGENT,
        task="hello there",
        env=f"bare@back{project}",
        permission="danger-full-access",
    )
    with pytest.raises(Refused, match="no machine of this driver is brought up here"):
        asyncio.run(Chat(full, person=Person()).run())
    assert opened.read_text() == "back"


def test_a_run_nothing_here_holds_nor_any_place_elsewhere_is_refused_by_the_start(
    tmp_path: Path, opened: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def enforceable(*, net: bool) -> bool:
        del net
        return False

    # A machine that cannot fence: no Landlock, no bubblewrap.
    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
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
    with pytest.raises(Rejected) as refused:
        run.start()

    assert refused.value.code == 409
    assert "every runtime it may be put on says its machines cannot fence" in str(
        refused.value
    )
    assert not opened.exists()
    assert started(tmp_path) == []


def test_a_run_whose_place_elsewhere_falls_back_to_one_that_says_nothing_starts(
    tmp_path: Path, opened: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def enforceable(*, net: bool) -> bool:
        del net
        return False

    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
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
