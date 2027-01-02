"""`flows.*`: what a flow declares, and what one is set up with."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side


LOADED = '''\
"""A flow that is loaded, and never run."""

from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, LocalEnv, flow
from pydantic import Field


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    repo: LocalEnv


class Params(FlowParams):
    """What it takes."""

    rounds: int = Field(3, ge=1, description="how many rounds")
    title: str = "none"


@flow(agents=Agents, envs=Envs, params=Params)
async def main(task, *, agents, envs, params, ctx):
    """Has the worker do the task."""
    return task
'''


def writes(at: Path, text: str) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(text)


def package(at: Path, name: str, **entries: str) -> Path:
    """Puts a flow in a directory: each of its entry points, with its line."""
    said = 'format = "0"\ntype = "flow"\n'
    said += f'id = "{name}"\nname = "{name}"\ndescription = "all of {name}"\n'
    for key, about in entries.items():
        said += f'[entries.{key}]\nfunction = "__init__:{key}"\n'
        said += f'description = "{about}"\n'
    writes(at / "hmz.toml", said)
    writes(at / "__init__.py", "# never run here\n")
    return at


def shelved(on: Side) -> Path:
    """Flows in a directory of a workspace, some of which are none."""
    own = on.project / "flows"
    package(own / "goal", "goal", main="")
    package(own / "many", "many", plan="plans", do="does")
    package(own / "many/inner", "inner", main="")
    writes(own / "bad/hmz.toml", 'format = "0"\ntype = "flow"\nid = "Bad"\n')
    writes(
        own / "ref/hmz.toml",
        'format = "0"\ntype = "ref"\n\n[ref]\nof = "flow"\nid = "git.example/x/y"\n',
    )
    writes(own / "none/notes.txt", "no flow\n")
    writes(on.project / "packed.tar.gz", "")
    return own


@case()
def refusals(on: Side) -> None:
    shelved(on)
    client = on.start()
    names = [
        "./flows/none",
        "./flows/gone",
        "./flows/many:none",
        "./flows/bad",
        "./flows/ref",
        "./packed.tar.gz",
        "/none/here",
        ":main",
    ]
    # What an hmz before this one named a flow by.
    names += [
        "@local/goal",
        "@user/none",
        "@nobody/x",
        "x:y:z",
        "git+ftp://h/r",
        "local/goal",
        "many",
    ]
    for name in names:
        client.call("flows.get", workspace=str(on.project), flow=name)
        client.call("flows.params", workspace=str(on.project), flow=name, params={})
    client.call("flows.get", workspace=str(on.project))
    client.call("flows.setup", workspace=str(on.root / "gone"), flow="./flows/goal")
    client.call("flows.setup")
    client.call("flows.check", workspace=str(on.root / "gone"), flow="x", task="t")
    client.call("flows.check", workspace="not/absolute", flow="x", task="t")


@case()
def unloaded(on: Side) -> None:
    """What a flow's hmz.toml says of it, with nothing of it run."""
    shelved(on)
    client = on.start()
    there = {"workspace": str(on.project)}
    for name in (
        "./flows/goal",
        "./flows/many:do",
        "./flows/many:plan",
        "flows/many/inner",
    ):
        client.call("flows.get", **there, flow=name)
    client.call("flows.get", flow=str(on.project / "flows/goal"))


@case(drives=True)
def parsed(on: Side) -> None:
    on.settings(
        "[machines.ssh.lab]\n"
        'host = "lab.example"\nworkdir = "~/work"\nfallback = ["local"]\n'
        '[clis]\nmine = ["mine", "--acp"]\nbroken = "mine \'a b\'"\n'
    )
    client = on.start()

    def asks(**said: object) -> None:
        client.call("flows.parse", workspace=str(on.project), **said)

    asks()
    asks(agents=["worker=claude@work/opus:high", "claude"], envs=["repo=local/srv"])
    asks(agents=["a=claude/x,b=codex/y"], envs=["ssh@lab", "box=ssh@me@far.example/x"])
    for one in (
        "a=nobody",
        "a=broken/m",
        "a=mine/m",
        "9=claude",
        "a=claude,a=codex",
        "",
    ):
        asks(agents=[one])
    for one in (
        "a=nope",
        "a=ssh",
        "a=ssh@gone",
        "a=ssh@[x",
        "a=local@x",
        "9=local",
        "",
    ):
        asks(envs=[one])
    client.call("flows.parse", agents="claude")
    client.call("flows.parse", workspace=str(on.root / "gone"), agents=["claude"])


def loadable(on: Side) -> None:
    writes(package(on.project / "flows/one", "one", main="") / "__init__.py", LOADED)


@case(drives=True)
def loaded(on: Side) -> None:
    loadable(on)
    client = on.start()
    there = {"workspace": str(on.project)}
    package(on.project / "flows/hollow", "hollow", main="")
    client.call("flows.get", **there, flow="./flows/one", load=True)
    client.call("flows.get", **there, flow="./flows/hollow", load=True)
    client.call("flows.params", **there, flow="./flows/one", params={"rounds": 2})
    client.call("flows.params", **there, flow="./flows/one", params={"rounds": 0})
    client.call("flows.setup", **there, flow="./flows/one")


@case(drives=True)
def checked(on: Side) -> None:
    loadable(on)
    client = on.start()
    there = {"workspace": str(on.project)}
    worker = {"agents": {"worker": "dsh/deepseek-v4-pro:max"}}
    budget = {"budget": {"duration": 60}}
    for more in (
        {"task": "t"},
        {},
        worker,
        {**worker, **budget},
        {**worker, **budget, "params": {"rounds": 0}},
        {**worker, **budget, "params": {"rounds": 2}, "envs": {"repo": "local"}},
        {**worker, **budget, "resume": True},
        {"agents": {"worker": "claude/x"}, **budget},
        {"agents": {"nobody": "dsh/deepseek-v4-pro"}, **budget},
        {"agents": {"worker": "dsh@work/deepseek-v4-pro"}, **budget},
    ):
        client.call("flows.check", **there, flow="./flows/one", **more)


@case(drives=True)
def backends(on: Side) -> None:
    client = on.start()
    client.call("flows.backends")
    client.call("flows.backends", workspace=str(on.project))


@case(drives=True)
def hinted(on: Side) -> None:
    """A driver that is only a workspace's source names the command that installs it."""
    manifest = (
        'format = "0"\ntype = "env-driver"\nid = "toy"\nname = "Toy"\ndependencies = []\n'
        '[driver]\nobject = "toy_driver:Toy"\nenv-mixins = ["image"]\n'
        'pool = "compute"\nhere-default = true\n'
    )
    writes(on.project / ".hmz/envdrivers/toy one/hmz.toml", manifest)
    writes(
        on.project / ".hmz/envdrivers/toy one/toy_driver.py", "class Toy:\n    pass\n"
    )
    client = on.start()
    client.call("flows.parse", workspace=str(on.project), envs=["box=toy/srv"])
    client.call("flows.parse", envs=["box=toy/srv"])


@case(drives=True)
def set_up(on: Side) -> None:
    """Everything a workspace can run a flow with, written, read back and refused."""
    loadable(on)
    client = on.start()
    there = {"workspace": str(on.project), "flow": "./flows/one"}
    good = {"agents": {"worker": "dsh/deepseek-v4-pro:max"}, "budget": {"duration": 60}}
    for more in (
        good,
        {**good, "params": {"rounds": 5, "title": 'é "quoted"'}, "envs": {"repo": "local"}},
        {**good, "profile_flow": True, "profile_environment": True},
        {**good, "budget": {"cost": 2.5, "output_tokens": 1000, "duration": 90}},
        {**good, "budget": {"cost": "inf"}},
        {**good, "resume": True},
        {**good, "resume": "20260101T000000.000Z-a1b2c3"},
        {**good, "backup": []},
        {**good, "backup": ["nowhere"]},
        {**good, "params": {"rounds": "many"}},
        {**good, "params": {"nothing": 1}},
        {**good, "params": None},
        {**good, "envs": {"repo": "ssh@gone"}},
        {**good, "envs": {"nobody": "local"}},
        {**good, "budget": {}},
        {**good, "agents": {}},
        {**good, "agents": {"nobody": "claude/x"}},
        {},
    ):  # fmt: skip
        client.call("flows.setup", **there, **more)
        client.call(
            "flows.get", workspace=str(on.project), flow="./flows/one", load=True
        )
    client.call("settings.get")
    client.call("workspaces.list")


@case(drives=True)
def checked_whole(on: Side) -> None:
    """What a check says of everything a start may be given, right and wrong."""
    loadable(on)
    on.settings('[machines.ssh.lab]\nhost = "lab.example"\n')
    client = on.start()
    good = {
        "workspace": str(on.project), "flow": "./flows/one",
        "agents": {"worker": "dsh/deepseek-v4-pro:max"}, "budget": {"duration": 60},
    }  # fmt: skip
    for more in (
        {"flow_env": "ssh@lab"},
        {"flow_env": "nope"},
        {"params": {"title": "x"}, "profile_flow": True, "profile_environment": True},
        {"params": {"nothing": 1}},
        {"resume": False},
        {"resume": "nothing"},
        {"backup": []},
        {"backup": ["nowhere"]},
        {"budget": {"cost": 1}},
        {"budget": {"output_tokens": 0}},
        {"flow": "./flows/one:none"},
        {"flow": str(on.project / "flows/one")},
        # Last, as two of these are checked to the end, and each such names an agent.
        {"envs": {"repo": "local/usr"}, "flow_env": "local/usr"},
        {"envs": {"repo": "local"}, "flow_env": None},
        {"envs": {"repo": f"local{on.root}/gone"}},
        {"envs": {"repo": "ssh@lab/srv"}},
        {"envs": {"repo": "ssh@nowhere/srv"}},
    ):
        client.call("flows.check", **{**good, **more})
