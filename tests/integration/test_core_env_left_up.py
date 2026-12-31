"""A machine that can be neither looked at nor taken down as it comes up is taken down later.

The driver is a package the test installs, one of whose machines is reached by a program that ends
at once, and which cannot take one down for as long as the test keeps it from that.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.sdk import Hmz
from hmz.sdk.client import Client
from tests.support.doubles_core import install, write_flow
from tests.support.doubles_daemon import until
from tests.support.homes import setting

if TYPE_CHECKING:
    from pathlib import Path

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")

MANIFEST = """\
format = "0"
type = "env-driver"
id = "lost"
name = "Lost"
[driver]
object = "lost_driver:LostDriver"
"""

#: Writes down what it is asked, a line each, in the directory its runtimes name.
MODULE = """
from pathlib import Path

from hmz.envdrivers import Check, Config, EnvConnectionError, Sandbox


class LostConfig(Config):
    said: str
    target: str = "local"


class LostDriver:
    config = LostConfig

    async def open(self, config, req):
        self.said = Path(config.said)
        self.says("open", req.machine)
        return Sandbox(handle=req.machine, target=config.target, workdir=req.workdir)

    async def close(self, sandbox):
        self.says("close", sandbox.handle)
        if self.said.with_name("held").exists():
            raise EnvConnectionError("the wire is cut")
        self.says("closed", sandbox.handle)

    async def check(self, config):
        return Check(ok=True)

    def says(self, *what):
        with self.said.open("a") as held:
            held.write(" ".join(what) + "\\n")
"""

#: Goes on in the environment `there` until the test puts a file in its workdir.
WAITS = """
import asyncio

from hmz.flows import AgentCollection, Env, EnvCollection, FlowParams, LocalEnv, ShellEnvMixin, flow


class Shell(ShellEnvMixin, Env):
    pass


class Envs(EnvCollection):
    workspace: LocalEnv
    there: Shell


@flow(agents=AgentCollection, envs=Envs, params=FlowParams)
async def waits(task, *, agents, envs, params, ctx):
    while (await envs["there"].exec(["test", "-e", "go"])).returncode:
        await asyncio.sleep(0.05)
"""


def test_a_machine_neither_looked_at_nor_taken_down_at_once_does_not_stay_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run it was brought up for goes on elsewhere meanwhile, and asks no second time."""
    project = install(tmp_path, monkeypatch)
    package = tmp_path / "lost"
    package.mkdir()
    (package / "hmz.toml").write_text(MANIFEST)
    (package / "lost_driver.py").write_text(MODULE)
    with Client.local() as hmz:
        hmz.envdrivers.install(str(package))
    said, held = tmp_path / "said", tmp_path / "held"
    one = {"target": "exec://lost?argv=/bin/false", "fallback": ["lost:two"]}
    setting(
        "machines",
        "lost",
        value={"one": {"said": str(said), **one}, "two": {"said": str(said)}},
    )
    held.touch()
    run = Hmz(project).run(
        write_flow(tmp_path / "flows", "waits", WAITS),
        "work",
        envs={"there": f"lost@one{project}"},
        budget={"cost": 1},
    )

    def lines() -> list[str]:
        return said.read_text().splitlines() if said.exists() else []

    run.start()
    try:
        assert until(lambda: "open two" in lines()), lines()
        assert lines()[:3] == ["open one", "close one", "open two"]
        held.unlink()
        assert until(lambda: "closed one" in lines()), lines()
        assert not run.wait(0), run.raised
        assert "close two" not in lines()
        (project / "go").touch()
        assert run.wait(60)
    finally:
        run.close()
    assert until(lambda: "closed two" in lines()), lines()
    assert lines().count("closed one") == 1
