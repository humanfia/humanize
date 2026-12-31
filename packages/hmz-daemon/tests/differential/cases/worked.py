"""What a flow does in the environments of this machine, and what a fence holds its agents to."""

from __future__ import annotations

import base64
import json
import re
import subprocess
from typing import TYPE_CHECKING, Any

from . import Meant, case
from .chat import AGENT, standin
from .epic import attached, rests

if TYPE_CHECKING:
    from sides import Session, Side

WORKED = '''
import asyncio
import os
from pathlib import Path

from hmz.flows import (
    Agent,
    AgentCollection,
    BashEnvMixin,
    Env,
    EnvCollection,
    FilesEnvMixin,
    FlowParams,
    GitWorktreeEnvMixin,
    LocalEnv,
    Permission,
    ScratchDirEnvMixin,
    TemporaryClonedDirEnvMixin,
    allow,
    deny,
    flow,
)


class Workspace(
    LocalEnv,
    BashEnvMixin,
    FilesEnvMixin,
    GitWorktreeEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
):
    pass


class Beside(Env, BashEnvMixin, FilesEnvMixin):
    pass


class Envs(EnvCollection):
    workspace: Workspace
    beside: Beside | None = None


class Writer(Agent):
    pass


class Reader(Agent):
    permission = Permission("read-only")


class Offline(Agent):
    permission = Permission("workspace-write", network=False)


class Ruled(Agent):
    permission = Permission("workspace-write", granular=(allow("~/given"), deny("~/kept")))


class Agents(AgentCollection):
    writer: Writer
    reader: Reader | None = None
    offline: Offline | None = None
    ruled: Ruled | None = None


class Params(FlowParams):
    does: str = "derives"


async def tried(does):
    """What it comes to, or what it is refused with."""
    try:
        said = await does
    except Exception as why:
        return [type(why).__name__, str(why)]
    if isinstance(said, bytes):
        return said.decode()
    return list(said) if isinstance(said, tuple) else said


async def derives(env, beside, agents):
    said = []

    async def tells(what, does):
        said.append([what, await tried(does)])

    await tells("exec", env.exec(["sh", "-c", "pwd; echo err >&2; exit 3"]))
    await tells("checked", env.exec(["sh", "-c", "echo out; exit 3"], check=True))
    await tells("script", env.exec("echo $0; [[ a == a ]] && echo bash"))
    await tells("late", env.exec("echo began; sleep 30", timeout=0.3))
    await tells("nothing", env.exec(["no-such-program", "x"]))
    await tells("stdin", env.exec(["cat"]))
    await tells("signal", env.exec(["sh", "-c", "kill -9 $$"]))
    await env.setenv("SAID", "so")
    await env.setenv("LANG", None)
    await tells("set", env.exec("echo ${SAID-none} ${LANG-none}"))
    await tells("got", env.getenv("SAID"))
    await tells("wrote", env.write("made/deep/file", b"one\\n"))
    await tells("read", env.read("made/deep/file"))
    await tells("missing", env.read("nowhere"))
    await tells("directory", env.read("made"))
    await tells("out", env.read("../home"))
    await tells("link", env.exec(["ln", "-s", "/etc", "led"]))
    await tells("led", env.read("led/hostname"))
    await tells("led to write", env.write("led/x", b""))

    await tells("kept", env.snapshot("first"))
    kept = said[-1][1]
    await tells("rewrote", env.write("a.txt", b"changed\\n"))
    await tells("removed", env.exec(["rm", "-r", "made"]))
    await tells("rewound", env.rewind(kept))
    await tells("is as it was", env.exec("cat a.txt made/deep/file; git status --short"))
    await tells("snapshots", env.snapshots())
    await tells("no ref", env.rewind("nope"))
    await tells("bad name", env.snapshot("a..b"))

    tree = await env.derive_worktree()
    said.append(["worktree", str(tree.workdir), tree.available])
    looks = "pwd; git rev-parse --abbrev-ref HEAD; cat a.txt; ls; echo $SAID"
    await tells("in it", tree.exec(looks))
    await tells("its own", tree.write("a.txt", b"theirs\\n"))
    await tells("not here", env.read("a.txt"))
    await tells("kept there", tree.snapshot("second"))
    await tells("shared", env.snapshots())
    await tells("rewound there", tree.rewind("HEAD"))
    await tells("after", tree.exec("git status --short; cat a.txt"))
    named = await env.derive_worktree(ref="main", dir="../named")
    said.append(["named", str(named.workdir)])
    await tells("taken", env.derive_worktree(dir="../named"))
    await tells("unknown", env.derive_worktree(ref="nope"))
    await tells("listed", env.exec("git worktree list --porcelain | grep -v ^HEAD"))
    under = await tree.derive_subdir(subdir="x/y")
    await tells("under", under.exec(["pwd"]))
    await tells("up", under.read("../../a.txt"))
    await tells("further up", under.read("../../../a.txt"))
    try:
        await tree.derive_subdir(subdir="../z")
    except Exception as why:
        said.append(["no subdir", type(why).__name__, str(why)])

    async with env.derive_temp_clone("copy") as copy:
        said.append(["copy", str(copy.workdir)])
        await tells("copied", copy.exec("pwd; ls -A; git status --short; readlink led"))
        await tells("changed", copy.write("a.txt", b"copy\\n"))
        kept = str(copy.workdir)
    said.append(["copy gone", Path(kept).exists()])
    of_tree = await tree.derive_temp_clone("of-tree")
    looks = "git status --short; git worktree list | wc -l"
    await tells("a copy of a worktree", of_tree.exec(looks))
    scratch = await env.derive_scratch("notes")
    said.append(["scratch", str(scratch.workdir)])
    await tells("noted", scratch.write("n", b"n"))
    await tells("notes", scratch.exec("pwd; ls -A"))
    at = str(scratch.workdir)
    await scratch.release()
    said.append(["scratch gone", Path(at).exists()])
    await tells("released", scratch.exec(["true"]))
    await tree.release()
    said.append(["a worktree stays", Path(str(tree.workdir)).exists()])
    if beside is not None:
        said.append(["beside", str(beside.workdir), beside.available])
        await tells("exec beside", beside.exec("pwd; ls"))
        await tells("wrote beside", beside.write("b", b"b"))
        await tells("reads beside", beside.read("~/given/x"))
    return said


async def gives_up(env, beside, agents):
    said = []
    tree = await env.derive_worktree()
    script = "echo $$ >pid; trap '' TERM; echo a >>log; sleep 60 & wait; echo b >>log"
    for one in (env, tree):
        doing = asyncio.create_task(one.exec(script))
        at = Path(str(one.workdir)) / "pid"
        while not (at.exists() and at.read_text().strip()):
            await asyncio.sleep(0.01)
        pid = at.read_text().strip()
        doing.cancel()
        try:
            await doing
        except asyncio.CancelledError:
            said.append("given up")
        out = await one.exec(f"kill -0 {pid} 2>/dev/null && echo goes on; cat log")
        said.append(list(out))
        at.unlink()
    before = len(await env.snapshots())
    said.append([before, await env.snapshot("after"), len(await env.snapshots())])
    return said


async def fenced(env, beside, agents):
    said = []
    for role in ("writer", "reader", "offline", "ruled"):
        agent = getattr(agents, role)
        session = await agent.spawn()
        said.append([role, await tried(agent.run("run: " + FENCED, session=session))])
    tree = await env.derive_worktree()
    with tree:
        session = await agents.writer.spawn()
        does = agents.writer.run("run: " + FENCED, session=session)
        said.append(["in a worktree", await tried(does)])
    said.append(["left there", await tried(tree.exec("git status --short; cat within"))])
    return said


async def waits(env, beside, agents):
    Path("up").touch()
    tree = await env.derive_worktree(dir="../tree")
    under = await env.derive_subdir(subdir="sub")
    while not Path("go").exists():
        await asyncio.sleep(0.02)
    return [str(tree.workdir), str(under.workdir)]


@flow(agents=Agents, envs=Envs, params=Params)
async def worked(task, *, agents, envs, params, ctx):
    """Does what it is told to in its environments."""
    does = {"derives": derives, "gives up": gives_up, "fenced": fenced, "waits": waits}
    said = await does[params.does](envs.workspace, envs.beside, agents)
    # What a run holds is told of now and then: this is what is told of last.
    await asyncio.sleep(1.2)
    return said
'''


def held(on: Side) -> list[list[str]]:
    """What a turn tries that a fence is to hold or let through."""
    asked = (
        "pwd; git rev-parse --show-toplevel",
        "echo x >within",
        f"echo x >{on.home}/beyond",
        f"echo x >{on.home}/given/more",
        f"cat {on.home}/given/x",
        f"cat {on.home}/kept/x",
        f"echo x >{on.home}/kept/y",
        f"ls {on.data}/hmz >/dev/null",
        f"cat {on.config}/hmz/settings.toml >/dev/null",
        f"ls {on.runtime}/hmz >/dev/null",
        "cat /etc/passwd >/dev/null",
        "git add within && git status --short",
        "echo x >$TMPDIR/x && echo temporary",
        # Nothing git would complain of, in the words of its version.
        "echo >>.git/config",
        "exec 3<>/dev/tcp/127.0.0.1/9",
    )
    # Which program says so, and where in it, is neither side's.
    said = "2>&1 | sed -E 's/^.*: ([A-Z][^:]*)$/\\1/'; echo ${PIPESTATUS[0]}"
    return [["bash", "-c", f"({one}) {said}"] for one in asked]


MANIFEST = """\
format = "0"
type = "flow"
id = "worked"
name = "worked"

[entries.worked]
function = "__init__:worked"
description = "Does what it is told to in its environments."
"""


def ready(on: Side) -> dict[str, Any]:
    """Puts the flow in a repository of the project, and says what every run of it is given."""
    on.program("claude", standin())
    at = on.root / "flows/worked"
    at.mkdir(parents=True)
    source = f"FENCED = {json.dumps(held(on))!r}\n"
    (at / "__init__.py").write_text(source + WORKED)
    (at / "hmz.toml").write_text(MANIFEST)
    (on.project / "a.txt").write_text("one\n")
    (on.project / ".gitignore").write_text("ignored\n")
    for args in (
        ["init", "-q", "-b", "main"],
        ["config", "user.name", "Ada"],
        ["config", "user.email", "ada@example.com"],
        ["add", "."],
        ["commit", "-qm", "first"],
    ):
        subprocess.run(["git", *args], cwd=on.project, env=on.env, check=True)
    for one in ("given", "kept", "beside"):
        (on.home / one).mkdir()
        (on.home / one / "x").write_text(f"{one}\n")
    return {
        "flow": f"{at}:worked", "task": "it", "agents": {"writer": AGENT},
        "budget": {"duration": 600},
    }  # fmt: skip


def over(on: Side, client: Session, sub: str) -> None:
    """Waits until a run has ended, for as long again after whatever a turn of it says."""
    while (
        client.until(lambda one: one["type"] in ("ended", "event"))["type"] != "ended"
    ):
        pass
    rests(client, sub)
    # Whether the calls are told of once more as it ends is a matter of time.
    on.kept[:] = [one for one in on.kept if one.get("told", {}).get("type") != "calls"]


def _of_its_line(said: Any) -> object:
    """What names what a flow keeps, with the first epic of its line in it."""
    if not isinstance(said, str):
        return None
    for name, put in (
        (r"(refs/hmz/snapshots/)", r"\1<stamp 1>/"),
        (r"(clones/copy-|scratch/notes-)", r"\1<stamp 1>-"),
        (r": (a\.\.b is not a name)", r": <stamp 1>/\1"),
    ):
        said = re.sub(name, put, said)
    return said


#: Python kept what epics called alike in one directory as one, each over the other's.
LINES: dict[str, Meant] = {
    r"/told/0/records/2/result/.*": (
        "each line of epics has its own (REQ-DAEMON-134, REQ-DAEMON-135)",
        _of_its_line,
    )
}


@case(drives=True, differs=LINES)
def derives(on: Side) -> None:
    given = ready(on)
    client = on.start()
    sub = attached(client, str(on.project))
    beside = {"envs": {"beside": "local/~/beside"}}
    client.call(
        "epic.start", sub=sub, params={"does": "derives"}, **{**given, **beside}
    )
    over(on, client, sub)
    gone = {"envs": {"beside": f"local{on.home}/gone"}}
    client.call("epic.start", sub=sub, params={"does": "derives"}, **{**given, **gone})
    client.call("runs.list", workspace=str(on.project))


@case(drives=True, differs=LINES)
def gives_up(on: Side) -> None:
    given = ready(on)
    client = on.start()
    sub = attached(client, str(on.project))
    client.call("epic.start", sub=sub, params={"does": "gives up"}, **given)
    over(on, client, sub)


@case(drives=True)
def fenced(on: Side) -> None:
    """What each kind of role may do, held by a fence of Landlock."""
    given = ready(on)
    client = on.start()
    sub = attached(client, str(on.project))
    agents = dict.fromkeys(("writer", "reader", "offline", "ruled"), AGENT)
    given["agents"] = agents
    client.call("epic.start", sub=sub, params={"does": "fenced"}, **given)
    over(on, client, sub)


@case(drives=True)
def terminals(on: Side) -> None:
    given = ready(on)
    client = on.start()
    where = str(on.project)
    sub = attached(client, where)
    client.call("epic.start", sub=sub, params={"does": "waits"}, **given)
    envs: list[dict[str, Any]] = []

    def up(one: dict[str, Any]) -> bool:
        if one["type"] == "envs":
            envs[:] = one["envs"]
        return len(envs) == 3

    client.until(up)
    screens = []
    for one in envs:
        at = {"sub": sub, "env": one["id"]}
        for listed in client.call("env.list", **at, path=".")["entries"]:
            if listed["kind"] == "dir":
                # Whatever its file system says of it.
                listed["size"] = "int"
        client.call("env.git.status", **at)
        term = client.call("env.term.open", **at, cols=90, rows=25)["term"]
        said = 'echo "<$(pwd)|$(stty size)|$TERM|$(tty | cut -c1-8)>"; exit 7\r'
        data = base64.b64encode(said.encode()).decode()
        client.call("env.term.input", sub=sub, term=term, data=data)
        wrote: list[str] = []

        def exits(one: dict[str, Any], wrote: list[str] = wrote) -> bool:
            wrote += [one["data"]] if one["type"] == "term" else ()
            return one["type"] == "term_exit"

        client.until(exits)
        screen = b"".join(base64.b64decode(one) for one in wrote).decode()
        screens.append(re.findall(r"^<(/.*)>\r?$", screen, re.MULTILINE))
        client.call("env.term.list", **at)
    held = {"sub": sub, "env": envs[0]["id"]}
    term = client.call("env.term.open", **held, cols=80, rows=24)["term"]
    client.call("env.term.resize", sub=sub, term=term, cols=100, rows=30)
    client.call("env.term.list", **held)
    client.call("env.term.close", sub=sub, term=term)
    client.until(lambda one: one["type"] == "term_exit")
    # In how many pieces a screen comes is a matter of time, and what a shell says besides its own.
    on.kept[:] = [one for one in on.kept if one.get("told", {}).get("type") != "term"]
    on.says("screens", screens)
    client.call("hosts.env.list", workspace=where)
    (on.project / "go").touch()
    over(on, client, sub)
    client.call("env.term.open", **held, cols=80, rows=24)
