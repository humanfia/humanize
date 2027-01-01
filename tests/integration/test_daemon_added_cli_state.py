"""A CLI somebody added whose state they declared to be in the directory of Humanize's settings.

Started for real, under each permission: what it keeps there is its own, and what Humanize keeps
there is not.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from hmz.sdk import Hmz
from tests.support import cogs
from tests.support.doubles_acp import PLAIN, install_plain
from tests.support.doubles_core import install, write_flow
from tests.support.homes import setting

pytestmark = pytest.mark.usefixtures("daemon")

FLOW = """
from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, Permission, flow


class One(Agent):
    permission = Permission(preset="PRESET")


class Agents(AgentCollection):
    agent: One


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def tries(task, *, agents, envs, params, ctx):
    agent = agents["agent"]
    return await agent.run(task, session=await agent.spawn())
"""

#: Answers a prompt of two paths with whether it wrote the first and read the second.
TRIES = """
        def tried(does):
            try:
                does()
            except OSError:
                return "no"
            return "yes"

        own, theirs = said.split("\\n")[-1].split()
        said = tried(lambda: pathlib.Path(own).write_text("x")) + " " + tried(
            lambda: pathlib.Path(theirs).read_text())
"""


@pytest.mark.parametrize("preset", ["danger-full-access", "workspace-write"])
def test_a_cli_is_started_whose_state_is_where_humanize_s_settings_are(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, preset: str
) -> None:
    project = install(tmp_path, monkeypatch)
    install_plain(tmp_path / "bin")
    program = tmp_path / "bin" / "plain"
    before = "        note(prompt=said)\n"
    text = program.read_text()
    assert before in text
    program.write_text(text.replace(before, before + TRIES))
    configs = Path(os.environ["XDG_CONFIG_HOME"])
    entry = {"command": [str(program), "--acp"], "state": [str(configs)]}
    setting("clis", "plain", value=entry)
    flow = write_flow(tmp_path / "flows", "tries", FLOW.replace("PRESET", preset))
    task = f"{configs / 'plain.json'} {configs / 'hmz/settings.toml'}"

    answer = (
        Hmz(project).run(flow, task, agents={"agent": PLAIN}, budget={"cost": 1}).run()
    )

    wrote, read = answer.removeprefix("heard ").split()
    is_held = preset != "danger-full-access"
    assert read == ("no" if is_held else "yes")
    # Landlock holds back what would let be written what holds one of Humanize's own.
    is_whole = sys.platform != "linux" or cogs.able("bwrap")["fs"]
    assert wrote == ("yes" if is_whole or not is_held else "no")
    assert (configs / "plain.json").exists() == (wrote == "yes")
