"""`flows.*`: what flows a workspace has, what one declares, and what one is set up with."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import case, puts

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sides import Side

#: What stands where a side says nothing.
ABSENT = "<absent>"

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


#: What a harness wants that needs more of Python than there is where either side runs.
ADDING = {
    rf"/calls/\d+/result/adding/{one}": (
        (
            "nothing of it is missing (`missing` of install.check), where Python says so "
            "whether or not it is"
        ),
        f"install {one}, then reopen Humanize",
    )
    for one in ("dsh", "kimi", "litellm")
}


@case(drives=True, differs=ADDING)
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


@case(drives=True)
def set_up(on: Side) -> None:
    """Everything a workspace can run a flow with, written, read back and refused."""
    loadable(on)
    client = on.start()
    there = {"workspace": str(on.project), "flow": "@local/one"}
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
        client.call("flows.get", workspace=str(on.project), name="@local/one")
    client.call("settings.get")
    client.call("workspaces.list")


#: Why a role that is the workspace by default is not refused an environment.
ITS_ENV = (
    "REQ-DAEMON-013: a `LocalEnv` role may be given an environment, whose spec is held to "
    "what any other is"
)


def refused(why: str) -> Callable[[Any], object]:
    """What is said where Python refuses any environment for the workspace's own role."""
    no = "@local/one: 'repo' is the workspace the run started in and cannot be set with -e"
    return lambda said: why if said == no else None


def checked_out(worker: str, holder: str) -> Callable[[Any], object]:
    """What a check of `one` with nothing but an agent, a limit and where it works answers."""
    declared = {
        "agents": [
            {
                "auto": False, "clis": ["dsh", "litellm"], "harness": "", "multiple": False,
                "name": "worker", "required": True, "skills": [],
                "permission": {"granular": [], "network": True, "preset": "workspace-write"},
            }
        ],
        "description": "all of one",
        "envs": [
            {
                "auto": True, "cpu": 0, "driver": "", "gpu": 0, "gpu_memory": 0, "image": "",
                "memory": "<int>", "name": "repo", "pool": False, "required": True,
                "capabilities": [
                    "FilesEnvMixin", "ScratchDirEnvMixin", "ShellEnvMixin", "SubdirEnvMixin",
                    "TemporaryClonedDirEnvMixin",
                ],
            }
        ],
        "name": "@local/one",
        "params": {
            "additionalProperties": False,
            "description": "What it takes.",
            "properties": {
                "rounds": {
                    "default": 3, "description": "how many rounds", "minimum": 1,
                    "type": "integer",
                },
                "title": {"default": "none", "type": "string"},
            },
            "title": "Params",
            "type": "object",
        },
        "ref": "one:main",
        "remembered": {
            "agents": {}, "backup": None, "budget": {}, "envs": {}, "params": {},
            "profile_environment": False, "profile_flow": False,
        },
        "resumable": False,
        "resumed": "",
        "resumes": False,
    }  # fmt: skip
    route = "dsh/deepseek-v4-pro:max (via worker)"
    answer = {
        "backup": [],
        "budget": {"cost": None, "duration": "PT1M", "graceful": True, "output_tokens": None},
        "declared": declared,
        "flow": "@local/one",
        "holders": {"worker": [{"holder": holder, "route": route}]},
        "names": {"worker": worker},
        "ref": "one:main",
        "strict_cost_caps": {"accounted": False, "by": "default", "on": False},
        "unreadable": "",
    }  # fmt: skip
    return lambda said: answer if said == ABSENT else None


@case(
    drives=True,
    differs={
        r"/calls/4/error/message": (
            "REQ-FLOW-027: params refused are told by path and message, without the values",
            NO_VALUES,
        ),
        r"/calls/1[36]/error": (ITS_ENV, lambda _: ABSENT),
        r"/calls/13/result": (ITS_ENV, checked_out("<agent 7>", "start")),
        r"/calls/16/result": (ITS_ENV, checked_out("<agent 8>", "placement")),
        r"/calls/14/error/message": (
            ITS_ENV,
            refused(
                "-e 'repo=local': expected <role>=<driver>[@<provider>][/<workdir>]; "
                "/<workdir> may be left off only for a runtime saved with one"
            ),
        ),
        r"/calls/15/error/message": (
            ITS_ENV,
            refused("there is no directory <root>/gone on this machine"),
        ),
        r"/calls/17/error/message": (
            ITS_ENV,
            refused(
                "-e 'repo=ssh@nowhere/srv': no ssh runtime is saved as 'nowhere'; "
                "write repo=ssh@[nowhere]/srv for one not saved"
            ),
        ),
    },
)
def checked_whole(on: Side) -> None:
    """What a check says of everything a start may be given, right and wrong."""
    loadable(on)
    on.settings('[machines.ssh.lab]\nhost = "lab.example"\n')
    client = on.start()
    good = {
        "workspace": str(on.project), "flow": "@local/one",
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
        {"flow": "@local/one:none"},
        {"flow": str(on.project / ".hmz/flows/one")},
        # Last, as Rust checks two of these to the end, and each such names an agent.
        {"envs": {"repo": "local/usr"}, "flow_env": "local/usr"},
        {"envs": {"repo": "local"}, "flow_env": None},
        {"envs": {"repo": f"local{on.root}/gone"}},
        {"envs": {"repo": "ssh@lab/srv"}},
        {"envs": {"repo": "ssh@nowhere/srv"}},
    ):
        client.call("flows.check", **{**good, **more})
