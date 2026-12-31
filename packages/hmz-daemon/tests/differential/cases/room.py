"""A person's work, where the disk is full or does not let it be written.

Settings, accounts, secrets, and the records of chats and epics, before, in the middle of and after
a turn. What was there is there still, whole; whoever asked is told; and the same goes on once
there is room again.
"""

from __future__ import annotations

import base64
import contextlib
import json
import shutil
from typing import TYPE_CHECKING, Any

from shutting import Shut, beside, ends

from . import Meant, case, puts
from .aichan import follows
from .broken import quietly, until
from .chat import AGENT, ended, talker, waits
from .epic import going, rests
from .runs import KEPT, ONE, fetched, written

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sides import Session, Side

FLOWS = '''
import asyncio
import contextlib
from pathlib import Path

from hmz.flows import AgentCollection, Agent, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    what: str = "artifact"


@flow(agents=Agents, envs=Envs, params=Params, resumable=True)
async def keeps(task, *, agents, envs, params, ctx):
    """Keeps something of each kind while there is no room, and once there is again."""
    said = []
    for name in ("before", "shut", "after"):
        Path(name).touch()
        while not Path(f"{name}.go").exists():
            await asyncio.sleep(0.02)
        try:
            if params.what == "many" and name == "shut":
                for _ in range(300):
                    with contextlib.suppress(Exception):
                        ctx.artifacts.add(name, name.encode())
            if params.what in ("artifact", "many"):
                ctx.artifacts.add(f"{name}.txt", name.encode() * 4096)
            elif params.what == "state":
                ctx.state[name] = name * 1024
            else:
                session = await agents.worker.spawn()
                await agents.worker.run(name, session=session)
            said.append(name)
        except Exception as why:
            said.append(f"{type(why).__name__}: {why}")
    return said
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "keeps"
name = "keeps"

[entries.keeps]
function = "__init__:keeps"
description = "Keeps something of each kind."
"""


#: Has the stand-in, once a file `go` is beside it, write nothing of its own: it is not what is
#: to be told of here.
IDLE = """
import builtins, io


def idles(opens=io.open):
    def does(at, mode="r", *given, **more):
        writes = set("wax") & set(mode) and pathlib.Path("go").exists()
        return opens(os.devnull if writes else at, mode, *given, **more)

    return does


builtins.open = io.open = idles()


def answer(said, answers=answer):
    if pathlib.Path("go").exists():
        flags["--disallowedTools"] = "Write"
    return answers(said)


"""


def idler() -> str:
    before, found, after = talker().partition("def waited(said):")
    assert found, "the stand-in answers in other words"
    return before + IDLE + found + after


def held(on: Side, *at: Path) -> None:
    for one in at:
        said = one.read_text() if one.exists() else None
        on.says(f"holds {one.name}", said)


def keeping(on: Side, client: Session, how: Callable[..., Any]) -> None:
    """Asks for each thing kept of a person's own while `how` lets nothing be written."""
    config, data = on.config / "hmz", on.data / "hmz"
    asked: list[tuple[str, dict[str, Any]]] = [
        ("settings.set", {"details": True, "idem": "one"}),
        ("settings.set", {"look": {"theme": "dark"}}),
        ("settings.set", {"chat": f"{AGENT}:high", "reports": True}),
        ("secrets.generate", {"name": "new", "idem": "two"}),
        ("secrets.rotate", {"name": "old"}),
        ("secrets.revoke", {"name": "old"}),
        ("accounts.create", {"cli": "claude", "name": "new", "way": "key",
                             "answers": {"ANTHROPIC_API_KEY": "sk-new"}, "idem": "three"}),
        ("accounts.correct", {"cli": "claude", "name": "old",
                              "answers": {"ANTHROPIC_API_KEY": "sk-newer"}}),
        ("accounts.remove", {"cli": "claude", "name": "old"}),
        ("nous.set", {"name": "many", "graph": [AGENT]}),
    ]  # fmt: skip
    files = sorted(
        one for base in (config, data) for one in base.rglob("*") if one.is_file()
    )
    was = {one: one.read_bytes() for one in files}
    with how():
        for method, params in asked:
            client.call(method, **params)
        for method in ("settings.get", "secrets.list", "accounts.list", "nous.list"):
            client.call(method)
    now = {one: one.read_bytes() for one in files if one.exists()}
    on.says("changed", [one.name for one in files if now.get(one) != was[one]])
    beside(on)
    # Asked anew: a repeat under the same idem is answered as it was.
    for method, params in asked:
        client.call(
            method, **{**params, **({"idem": "new"} if "idem" in params else {})}
        )
    held(on, config / "settings.toml")
    ends(on)


_NO = r"\[Errno (13\] Permission denied: '<root>/[^']+'|28\] No space left on device)"
_ABSENT = "<absent>"
_SETTINGS = (
    "openrpc.json, settings.set: it answers as settings.get does, which says that none "
    "of it is kept; and REQ-DAEMON-024, where the file cannot be read"
)
_SECRETS = (
    "openrpc.json, secrets.*: they fail with InternalError, and never with Unavailable"
)
#: Of the calls of `keeping`, those that keep a setting and those that keep a secret.
_REFUSED: dict[str, Meant] = {
    r"/calls/[46]/error": (
        _SETTINGS,
        (
            r'\{"code": -32603, "message": "Something went wrong here: '
            rf"({_NO}|<root>/config/hmz/settings\.toml cannot be read: correct or remove it)"
            r'"\}'
        ),
    ),
    r"/calls/[46]/result": ("the same", _ABSENT),
    r"/calls/[789]/error/code": (
        _SECRETS,
        "-32603",
    ),
    r"/calls/[789]/error/message": (
        "the same",
        puts(("^", "Something went wrong here: ")),
    ),
}


def _kept(on: Side) -> Session:
    client = on.start()
    client.call("settings.set", chat=AGENT)
    client.call("secrets.generate", name="old")
    client.call(
        "accounts.create", cli="claude", name="old", way="key",
        answers={"ANTHROPIC_API_KEY": "sk-old"},
    )  # fmt: skip
    return client


@case(drives=True, differs=_REFUSED)
def kept(on: Side) -> None:
    """The directories of settings, accounts and secrets cannot be written."""
    client, shut = _kept(on), Shut(on)
    places = [on.config / "hmz", on.data / "hmz"]
    places += [one for one in places[1].rglob("*") if one.is_dir()]
    keeping(on, client, lambda: shut.at(*places))


@case(drives=True, differs=_REFUSED)
def kept_full(on: Side) -> None:
    client, shut = _kept(on), Shut(on)
    keeping(on, client, shut.full)


_UNREAD = "REQ-DAEMON-076: secrets that cannot be read are never listed as none"


@case(
    drives=True,
    differs=_REFUSED
    | {
        r"/calls/15/error": (
            _UNREAD,
            (
                r'\{"code": -32603, "message": "Something went wrong here: '
                rf"The secrets could not be read: {_NO}"
                r'"\}'
            ),
        ),
        r"/calls/15/result": ("the same", _ABSENT),
    },
)
def kept_unread(on: Side) -> None:
    """The files of settings, accounts and secrets cannot be read, though replaced they could be."""
    client, shut = _kept(on), Shut(on)
    files = [on.config / "hmz/settings.toml"]
    files += [
        one
        for one in (on.data / "hmz").rglob("*")
        if one.is_file() and not one.is_relative_to(on.hosted)
    ]
    keeping(on, client, lambda: shut.at(*files, mode=0))


def settles(one: dict[str, Any]) -> bool:
    return one["type"] == "ended" or (
        one["type"] == "asked" and one["mode"] == "listen"
    )


_RENAMED: dict[str, Meant] = {
    r"/calls/\d+/error/code": ("openrpc.json, chat.rename: Unavailable", "503"),
    r"/calls/\d+/error/message": (
        "the same",
        (
            r"The record of chat <stamp \d> cannot be written: "
            r"(Permission denied|No space left on device)\."
        ),
    ),
}


def chatting(on: Side, how: Callable[[Shut, Path], Any]) -> None:
    """A chat whose record takes nothing from the middle of one turn to the end of the next."""
    on.program("claude", idler())
    client, shut = on.start(), Shut(on)
    at = {"workspace": str(on.project)}
    made = client.call("chat.start", **at, agent=AGENT, task="one")
    at["slot"] = made["slot"]
    sub = client.call("epic.attach", **at)["sub"]
    client.until(settles, sub)
    record = next(on.data.glob(f"hmz/chats/*/{made['chat']}/chat.jsonl"))
    client.call("chat.say", **at, text="hold")
    client.until(lambda one: one["type"] == "event" and one["text"] == "working", sub)
    go = on.project / "go"
    with how(shut, record):
        go.touch()
        client.until(settles, sub)
        client.call("chat.set", **at, prefer="flow")
        client.call("chat.rename", chat=made["chat"], title="Another")
        if "error" not in client.call("chat.say", **at, text="two"):
            client.until(settles, sub)
        client.call("chat.get", chat=made["chat"])
    if "error" not in client.call("chat.say", **at, text="three"):
        client.until(settles, sub)
        client.call("chat.say", **at, text="")
        client.until(lambda one: one["type"] == "ended", sub)
    client.call("chat.get", chat=made["chat"])
    client.call("chat.rename", chat=made["chat"], title="Another")
    ends(on)


@case(drives=True, differs=_RENAMED)
def chat(on: Side) -> None:
    chatting(on, lambda shut, record: shut.at(record, record.parent))


@case(drives=True, differs=_RENAMED)
def chat_full(on: Side) -> None:
    chatting(on, lambda shut, record: shut.full(record))


_WHY = "no class of an exception, nor a traceback, is said of a failure of the daemon's own"
_UNMADE: dict[str, Meant] = {
    r"/calls/\d+/error/message": (
        _WHY,
        puts((r"^(PermissionError|OSError): ", "The record cannot be made: ")),
    ),
    r"/(told/\d+/records/\d+|calls/\d+/result/ended)/why": (
        _WHY,
        puts((r"(?s)^.*\n(PermissionError|OSError): ", "The record cannot be made: ")),
    ),
}


@case(
    drives=True,
    differs={
        r"/calls/1/error": (
            _SETTINGS,
            r'\{"code": -32603, "message": "Something went wrong here: ' + _NO + r'"\}',
        ),
        r"/calls/1/result": ("the same", _ABSENT),
        r"/calls/2/error/code": (_SECRETS, "-32603"),
        r"/calls/2/error/message": (
            "the same",
            puts(("^", "Something went wrong here: ")),
        ),
        r"/calls/4/error/message": _UNMADE[r"/calls/\d+/error/message"],
    },
)
def bare(on: Side) -> None:
    """Nothing was kept yet, and no directory for it can be made: the one refused is named."""
    on.program("claude", talker())
    client, shut = on.start(), Shut(on)
    at = {"workspace": str(on.project)}

    def asks() -> str:
        client.call("settings.set", details=True)
        client.call("secrets.generate", name="new")
        client.call(
            "accounts.create", cli="claude", name="new", way="key",
            answers={"ANTHROPIC_API_KEY": "sk-new"},
        )  # fmt: skip
        return client.call("chat.start", **at, agent=AGENT, task="one").get("slot", "")

    for one in (on.config, on.data):
        (one / "hmz").mkdir(mode=0o700, exist_ok=True)
    # But for what drivers are hosted on, which is made as one is first asked anything.
    quietly(on, client, "accounts.list")
    with shut.at(on.config / "hmz", on.data / "hmz"):
        asks()
    beside(on)
    follows(on, client, asks(), on.project)
    ends(on)


def beginning(on: Side, how: Callable[[Shut], Any]) -> None:
    """Chats and epics that cannot have the first line of their record."""
    on.program("claude", talker())
    flow = put(on)
    client, shut = on.start(), Shut(on)
    at = {"workspace": str(on.project)}
    # What holds the records of the workspace is there already.
    slot = client.call("chat.start", **at, agent=AGENT, task="one")["slot"]
    follows(on, client, slot, on.project)
    waits(on, lambda: not going_on(on))
    with how(shut):
        client.call("chat.start", **at, agent=AGENT, task="two")
        sub = client.call("epic.attach", **at).get("sub")
        said = client.call(
            "epic.start", sub=sub, flow=flow, task="t", agents={"worker": AGENT},
            budget={"cost": 1},
        )  # fmt: skip
        if "error" not in said:
            client.until(ended, sub)
            rests(client, sub)
    beside(on)
    client.call("chat.list")
    client.call("runs.list")
    slot = client.call("chat.start", **at, agent=AGENT, task="two")["slot"]
    follows(on, client, slot, on.project, "Another2")
    renamed(on)
    ends(on)


def going_on(on: Side) -> list[Path]:
    """The records of the runners that have not written down that they ended."""
    left = []
    for one in (on.runtime / "hmz/hosts").glob("*.json"):
        with contextlib.suppress(FileNotFoundError):
            if json.loads(one.read_text())["state"] != "ended":
                left.append(one)
    return left


def renamed(on: Side) -> None:
    """Gives the worker a name of its own: drawn from a few dozen, it may be the chat's."""
    for at, one in enumerate(on.kept):
        name = one.get("told", {}).get("names", {}).get("worker")
        if name:
            told = json.dumps(one["told"]).replace(name, "Another3")
            on.kept[at] = {**one, "told": json.loads(told)}


def put(on: Side) -> str:
    at = on.project / "keeps"
    at.mkdir()
    (at / "__init__.py").write_text(FLOWS)
    (at / "hmz.toml").write_text(MANIFEST)
    return "./keeps:keeps"


@case(drives=True, differs=_UNMADE)
def first(on: Side) -> None:
    def shuts(shut: Shut) -> Any:
        kept = [on.data / "hmz/chats", on.data / "hmz/epics"]
        for one in kept:
            one.mkdir(exist_ok=True)
        within = [at for one in kept for at in one.iterdir()]
        return shut.at(*within, *kept)

    beginning(on, shuts)


@case(drives=True)
def first_full(on: Side) -> None:
    """No runner starts there, whose own record comes before any of theirs."""
    beginning(on, lambda shut: shut.full())


@case(drives=True)
def unhosted(on: Side) -> None:
    """A runner whose own record cannot be written holds nothing, and says why."""
    on.program("claude", talker())
    client, shut = on.start(), Shut(on)
    at = {"workspace": str(on.project)}
    hosts = on.runtime / "hmz/hosts"
    hosts.mkdir(mode=0o700, exist_ok=True)
    with shut.at(hosts):
        client.call("chat.start", **at, agent=AGENT, task="one")
        client.call("epic.attach", **at)
    client.call("chat.list")
    slot = client.call("chat.start", **at, agent=AGENT, task="one")["slot"]
    follows(on, client, slot, on.project)
    ends(on)


#: What a flow is told of what could not be kept for it.
def _told(of: str = "") -> dict[str, Meant]:
    return {
        r"/told/\d+/records/\d+/result/\d": (
            "a flow is another process, and is told by a kind of failure of its wire",
            puts(
                (
                    r"^(PermissionError|OSError): ",
                    f"FlowRuntimeError: keeps:keeps: {of}",
                )
            ),
        ),
    }


def running(on: Side, what: str, how: Callable[[Shut, Path], Any]) -> None:
    """An epic that keeps something before, while and after there is no room for it."""
    on.program("claude", talker())
    flow = put(on)
    client, shut = on.start(), Shut(on)
    where = str(on.project)
    sub = client.call("epic.attach", workspace=where)["sub"]
    client.call(
        "epic.start", sub=sub, flow=flow, task="t", params={"what": what},
        agents={"worker": AGENT}, budget={"cost": 1},
    )  # fmt: skip

    def passes(name: str) -> None:
        until((on.project / name).exists, f"it never came to {name}")

    def goes(name: str) -> None:
        (on.project / f"{name}.go").touch()

    going(on, client, sub, 1)
    passes("before")
    goes("before")
    passes("shut")
    epic = next(on.data.glob("hmz/epics/*/*/epic.jsonl")).parent
    if what == "state":
        saved = epic / "resume.jsonl"
        until(lambda: "beforebefore" in saved.read_text(), "nothing was saved")
    with how(shut, epic):
        goes("shut")
        passes("after")
        client.call("runs.artifacts", name=epic.name)
    goes("after")
    client.until(lambda one: one["type"] == "ended", sub)
    rests(client, sub)
    client.call("runs.get", name=epic.name)
    client.call("runs.artifacts", name=epic.name)
    ends(on)


_LOGGED: dict[str, Meant] = {
    r"/files/data/hmz/epics/<root>-project/<stamp 1>/host\.log": (
        "hmz-daemon(1): what a runner wrote is in the host.log of the run",
        r'\{"mode": "0o600", "text": "(hmz-daemon: what the run has spent could not .*)?"\}',
    )
}


def _within(epic: Path) -> list[Path]:
    return [epic, *(one for one in epic.rglob("*") if not one.is_symlink())]


@case(drives=True, differs=_told("shut.txt could not be kept: "))
def artifacts(on: Side) -> None:
    running(on, "artifact", lambda shut, epic: shut.at(*_within(epic)))


@case(drives=True, differs=_told())
def registrations(on: Side) -> None:
    """More of them than a run may have, of which none is written down."""
    running(on, "many", lambda shut, epic: shut.at(epic / "epic.jsonl"))


@case(drives=True, differs=_told("shut.txt could not be kept: "))
def artifacts_full(on: Side) -> None:
    running(on, "artifact", lambda shut, epic: shut.full(epic / "epic.jsonl"))


@case(drives=True)
def state(on: Side) -> None:
    running(on, "state", lambda shut, epic: shut.at(*_within(epic)))


@case(drives=True)
def state_full(on: Side) -> None:
    running(on, "state", lambda shut, epic: shut.full(epic / "epic.jsonl"))


@case(drives=True, differs=_LOGGED)
def turns(on: Side) -> None:
    running(on, "turn", lambda shut, epic: shut.at(epic / "epic.jsonl"))


@case(drives=True, differs=_LOGGED)
def turns_full(on: Side) -> None:
    running(on, "turn", lambda shut, epic: shut.full(epic / "epic.jsonl"))


def carrying(on: Side, how: Callable[[Shut], Any]) -> None:
    """An epic carried away and brought in where neither can be written."""
    written(on)
    client, shut = on.start(), Shut(on)

    def bundles(name: str) -> Any:
        # The bytes of an archive are nobody's twice.
        said = quietly(on, client, "runs.bundle", name=name, artifacts=True)
        on.says("bundled", said.get("error", sorted(said)))
        return said

    names = [one["name"] for one in quietly(on, client, "runs.list")["runs"]]
    name, other = [one for one in names if one != ONE][:2]
    away = on.root / "tmp/away.hmzepic"
    away.write_bytes(fetched(client, bundles(name)["handle"]))
    shutil.rmtree(next(on.data.glob(f"hmz/epics/*/{name}")))
    begun = client.call("files.create", name="x", size=8)["handle"]
    piece = {"handle": begun, "data": base64.b64encode(b"half").decode()}
    with how(shut):
        client.call("runs.import", path=str(away))
        bundles(other)
        client.call("files.create", name="x", size=4096)
        client.call("files.write", **piece, offset=0)
    beside(on)
    client.call("runs.import", path=str(away))
    bundles(name)
    client.call("files.write", **piece, offset=0)
    client.call("files.write", **piece, offset=4)
    ends(on)


@case(differs=KEPT)
def carried(on: Side) -> None:
    def shuts(shut: Shut) -> Any:
        files = on.root / "cache/hmz/files"
        files.mkdir(exist_ok=True)
        epics = on.data / "hmz/epics"
        return shut.at(epics, *epics.iterdir(), files)

    carrying(on, shuts)


@case(differs=KEPT)
def carried_full(on: Side) -> None:
    carrying(on, lambda shut: shut.full())


@case(differs=KEPT)
def carried_crowded(on: Side) -> None:
    """There is room for bytes, and none for a file or a directory more."""
    carrying(on, lambda shut: shut.crowded())
