"""`flows.*`: what flows a workspace has, what one declares, and what one is set up with."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case, puts

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side

#: What is said of params refused, without what pydantic adds to it.
NO_VALUES = puts(
    (r" \[type=\w+, input_value=\S+, input_type=\w+\]", ""),
    (r"\n +For further information visit \S+", ""),
)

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
    """Flows in a workspace and the user's own, some of which cannot be offered."""
    own, mine = on.project / ".hmz/flows", on.data / "hmz/flows"
    package(own / "goal", "goal", main="")
    package(own / "many", "many", plan="plans", do="does")
    package(own / "many/inner", "inner", main="")
    package(own / "_hidden", "hidden", main="")
    package(own / "zz/again", "goal", main="")
    package(mine / "deep/er/goal", "goal", main="the user's")
    writes(own / "bad/hmz.toml", 'format = "0"\ntype = "flow"\nid = "Bad"\n')
    writes(own / "none/notes.txt", "no flow\n")
    return own


@case()
def listed(on: Side) -> None:
    shelved(on)
    on.settings(f'[workspaces."{on.project}"]\nflow = "@local/many:do"\n')
    client = on.start()
    client.call("flows.list", workspace=str(on.project))
    client.call("flows.list")
    client.call("flows.list", workspace=str(on.root / "gone"))
    client.call("flows.list", workspace="not/absolute")
    client.call("flows.list", workspace=str(on.project), own=True)


@case()
def refusals(on: Side) -> None:
    shelved(on)
    client = on.start()
    names = [
        "@local/none",
        "@local/many",
        "@local/many:none",
        "@nobody/x",
        "x:y:z",
    ]
    names += [
        "@user/none",
        "./none",
        "/none/here",
        "git+ftp://h/r",
        "local/goal",
        "many",
    ]
    for name in names:
        client.call("flows.get", workspace=str(on.project), name=name)
        client.call("flows.params", workspace=str(on.project), flow=name, params={})
    client.call("flows.setup", workspace=str(on.root / "gone"), flow="@local/goal")
    client.call("flows.setup")
    client.call("flows.check", workspace=str(on.root / "gone"), flow="x", task="t")
    client.call("flows.check", workspace="not/absolute", flow="x", task="t")


@case()
def forked(on: Side) -> None:
    own = shelved(on)
    (own / "goal/run.sh").write_text("#!/bin/sh\n")
    (own / "goal/run.sh").chmod(0o755)
    (own / "goal/linked").symlink_to("run.sh")
    client = on.start()
    for name in ("@local/goal", "@local/many", "many", "@user/goal", "@local/none", ""):
        client.call("flows.fork", workspace=str(on.project), flow=name)
    client.call("flows.fork", workspace=str(on.project), flow=str(own / "many"))
    client.call("flows.fork", workspace=str(on.root / "gone"), flow="@local/many")
    client.call("flows.list", workspace=str(on.project))


#: Why a link out of a flow is not followed.
FOLLOWS = (
    "a fork follows a link within the flow and into the workspace alone ({flow:dir}/** and "
    "{workspace}/** of effects.yaml), where Python copies whatever one leads to"
)


@case(
    differs={
        "/calls/1/result": (FOLLOWS, "<absent>"),
        "/calls/1/error": (
            FOLLOWS,
            (
                r'\{"code": 400, "message": '
                r'"<root>/data/hmz/flows/links/linked is a link out of the flow"\}'
            ),
        ),
    }
)
def forked_link_out(on: Side) -> None:
    writes(on.root / "beside.txt", "beside it\n")
    mine = package(on.data / "hmz/flows/links", "links", main="")
    (mine / "linked").symlink_to(on.root / "beside.txt")
    client = on.start()
    client.call("flows.fork", workspace=str(on.project), flow="links")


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
    writes(
        package(on.project / ".hmz/flows/one", "one", main="") / "__init__.py", LOADED
    )


@case(drives=True)
def loaded(on: Side) -> None:
    loadable(on)
    client = on.start()
    there = {"workspace": str(on.project)}
    package(on.project / ".hmz/flows/hollow", "hollow", main="")
    client.call("flows.get", **there, name="@local/one")
    client.call("flows.get", **there, name="@local/hollow")
    client.call("flows.params", **there, flow="@local/one", params={"rounds": 2})
    client.call("flows.params", **there, flow="@local/one", params={"rounds": 0})
    client.call("flows.setup", **there, flow="@local/one")


@case(
    drives=True,
    differs={
        r"/calls/5/error/message": (
            (
                "REQ-FLOW-027: params refused are told by path and message, without the values, "
                "which may be secrets"
            ),
            NO_VALUES,
        ),
        r"/calls/6/error/message": (
            (
                "REQ-DAEMON-013: a `LocalEnv` role may be given an environment, whose spec is "
                "held to what any other is"
            ),
            puts(
                (
                    "^.*$",
                    (
                        "-e 'repo=local': expected <role>=<driver>[@<provider>][/<workdir>]; "
                        "/<workdir> may be left off only for a runtime saved with one"
                    ),
                )
            ),
        ),
    },
)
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
        client.call("flows.check", **there, flow="@local/one", **more)


@case(
    drives=True,
    differs={
        rf"/calls/\d+/result/adding/{one}": (
            (
                "nothing of it is missing (`missing` of install.check), where Python says so "
                "whether or not it is"
            ),
            f"install {one}, then reopen Humanize",
        )
        for one in ("dsh", "kimi", "litellm")
    },
)
def backends(on: Side) -> None:
    client = on.start()
    client.call("flows.backends")
    client.call("flows.backends", workspace=str(on.project))


@case()
def not_installed(on: Side) -> None:
    """A flow a flowverse offers and nobody installed, or that is named without its place."""
    own = shelved(on)
    catalog = on.root / "catalog"
    package(catalog / "flows/sized", "sized", main="of the team")
    writes(
        catalog / "hmz.toml",
        'format = "0"\ntype = "flowverse"\nname = "Team"\nflows = "flows"\n',
    )
    writes(
        own / "team/hmz.toml",
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "{catalog}"\n',
    )
    package(own / "sized", "sized", main="here")
    package(on.data / "hmz/flowverses/theirs/installed/review", "review", main="")
    client = on.start()
    there = {"workspace": str(on.project)}
    for name in ("sized", "many", "theirs/review", "@team/sized", "@team/no"):
        client.call("flows.get", **there, name=name)
        client.call("flows.setup", **there, flow=name)
        client.call("flows.fork", **there, flow=name)
    client.call("flows.list", **there)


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
