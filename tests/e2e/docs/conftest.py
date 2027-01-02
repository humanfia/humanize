"""The world the docs' pictures are taken in: a made-up person, machine and project.

No real agent runs here: like `tests/e2e/web`, every agent is a stand-in and nothing is
fetched. In CI `full-check.yml` alone plays them. Run a file by naming it:
`uv run pytest tests/e2e/docs/test_docs_<page>.py`. `shots.py` beside this says how a
picture is taken -- every one twice, light and dark, from the one run of a scene -- and this
says what there is to take one of.

A scene asks for `world`, and has:

- a person `alex` on a machine `studio`, whose home holds a project `shop` -- a small git
  repository, which is the working directory and what the interfaces open on -- and Humanize's
  own directories where a person's are (`~/.config/hmz`, `~/.local/share/hmz`,
  `~/.local/state/hmz`, `~/.cache/hmz`), all under a temporary directory with no
  name of this machine's in it;
- this machine's daemon, a process of its own that is spoken to over its socket (the
  `daemon` fixture);
- a stand-in `claude` as the only coding agent, serving `claude-haiku-4-5` and
  `claude-opus-4-1`, which answers what `World.says` scripts for it;
- the stand-in loops published as `github.com/humanfia/basic-flows/<name>` (`goal`,
  `ralph_loop`, `rlar`, `stateful_ralph`, `flame_chase`, `continue_loop`), and
  `./flows/sign_off`, a flow of the project's own that asks its person to approve what its
  agent did.

and stages the rest by calling it:

==========================================  ===============================================
a chat with a transcript                    `world.says(...)`, then `world.chat(...)`
a flow's epic, running or finished          `world.epic(flow_id("rlar"), ...)`
a question waiting for the person           `world.asks(...)`
accounts, runtimes and other settings       `world.account(...)`, `world.call("machines.set")`
an environment with files and changes       `world.changed({...})`, a chat left going
a collected trace                           `world.epic(...)`, then `/epics/<name>/exomyth`
the web page, or the desktop app's window   `with world.page() as page:`
the terminal interface                      `async with world.tui() as (app, pilot):`
==========================================  ===============================================

Everything a picture shows is made up here: add only made-up names to it.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil
import pytest

import hmz.sdk._internal.places as _hmz_places
from hmz.sdk._internal.rpc import RpcError
from tests.e2e.docs import disguise, shots
from tests.e2e.web.doubles_browser import Wire, opened
from tests.support import cogs, daemons
from tests.support.doubles_core import AGENT, CLAUDE, MODEL
from tests.support.doubles_web import PATIENCE, Browser, served
from tests.support.homes import QUIET, hide_agents, off_github, own
from tests.support.integration import place_loop

if TYPE_CHECKING:
    from collections.abc import (
        AsyncGenerator,
        Callable,
        Generator,
        Iterator,
        Sequence,
    )

    from playwright.sync_api import Page
    from textual.pilot import Pilot

    from hmz.tui import Humanize
    from hmz.web.site import Site
    from tests.support.doubles_web import Session

__all__ = [
    "AGENT",
    "HOST",
    "MODEL",
    "PROJECT",
    "USER",
    "World",
    "finds_flows",
    "flow_files",
    "flow_id",
    "keeps_quiet",
    "manifest",
    "official",
    "printed",
    "pytested",
    "write_flow",
]

#: Who the pictures are of: the person, their machine and their project.
USER = "alex"
HOST = disguise.HOST
PROJECT = "shop"


def manifest(
    flow: str,
    source: str = "",
    *,
    name: str = "",
    description: str = "",
    about: Mapping[str, str] | None = None,
    **entries: str,
) -> str:
    """The `hmz.toml` of a flow of one module, `__init__.py`, as the pages write one.

    A flow of one entry point has it keyed `main`, which its path names without a key.

    Args:
      flow: Its name, which is its directory's on every page.
      source: The module, whose every top-level function decorated with `@flow` and not
        `hidden` is an entry point keyed by its own name.
      name: What it is shown as, its id where a page gives none.
      description: The line about it, where a page gives one.
      about: The line about each entry point, by key, where a page gives one.
      entries: The entry points instead, `key="function"`, where a page names them otherwise.
    """
    declared = entries or {one: one for one in _flows_in(source)}
    assert declared, f"{flow} declares no entry point"
    if not entries and len(declared) == 1:
        declared = {"main": next(iter(declared.values()))}
    lines = [
        'format = "0"',
        'type = "flow"',
        f'name = "{name or flow}"',
    ]
    if description:
        lines.append(f'description = "{description}"')
    for key, function in declared.items():
        lines += ["", f"[entries.{key}]", f'function = "__init__:{function}"']
        if (about or {}).get(key):
            lines.append(f'description = "{(about or {})[key]}"')
    return "\n".join(lines) + "\n"


def _flows_in(source: str) -> list[str]:
    """The top-level functions of a module decorated with `@flow`, but the `hidden` ones."""
    found: list[str] = []
    for node in ast.parse(source).body:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for decorator in node.decorator_list:
            call = decorator if isinstance(decorator, ast.Call) else None
            named = call.func if call is not None else decorator
            said = (
                named.id
                if isinstance(named, ast.Name)
                else named.attr
                if isinstance(named, ast.Attribute)
                else ""
            )
            if said != "flow":
                continue
            hidden = call is not None and any(
                one.arg == "hidden"
                and isinstance(one.value, ast.Constant)
                and one.value.value is True
                for one in call.keywords
            )
            if not hidden:
                found.append(node.name)
    return found


def flow_files(at: str, source: str, **said: Any) -> dict[str, str]:
    """A flow's two files, by their paths in the project: `<at>/__init__.py`, `<at>/hmz.toml`.

    For `World.changed` and `World.committed`. The rest as :func:`manifest` takes it.
    """
    return {
        f"{at}/__init__.py": source,
        f"{at}/hmz.toml": manifest(at.rstrip("/").rpartition("/")[2], source, **said),
    }


def write_flow(at: Path, source: str, **said: Any) -> None:
    """Writes a flow of one module where it is kept: `__init__.py` and its `hmz.toml`.

    The directory is made if it is not there; the flow is named by its path. The rest as
    :func:`manifest` takes it.
    """
    at.mkdir(parents=True, exist_ok=True)
    (at / "__init__.py").write_text(source)
    (at / "hmz.toml").write_text(manifest(at.name, source, **said))


#: The docs' pages, which a scene may read what it runs from.
_PAGES = Path(__file__).resolve().parents[3] / "docs"


def printed(page: str, name: str) -> str:
    """The code a page of the docs prints under a name: a file's, or its own first words.

    Args:
      page: The page, as `tutorials/review-loop`.
      name: What its block is labelled, as a path in `[...]`, or what its first line says.
    """
    blocks = re.findall(
        r"^```\w+(?: \[([^]\n]+)\])?\n(.*?)^```$",
        (_PAGES / f"{page}.md").read_text(),
        re.MULTILINE | re.DOTALL,
    )
    found = [
        said
        for label, said in blocks
        if name == label or name in said.partition("\n")[0]
    ]
    assert len(found) == 1, f"{page} prints {len(found)} blocks under {name!r}"
    return found[0]


def pytested(world: World, *argv: str) -> str:
    """What pytest says of tests in the project, run there as the page says to.

    Whether they pass is for the scene to read out of it.
    """
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--color=no",
            "-p",
            "no:cacheprovider",
            *argv,
        ],
        cwd=world.workspace,
        # Wide enough that its summary is not cut short.
        env={**os.environ, "COLUMNS": "140"},
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    ).stdout


def finds_flows(world: World) -> None:
    """Has pytest import the project's flows by name, as the pages that test one say to."""
    with (world.workspace / "pyproject.toml").open("a") as project:
        project.write('\n[tool.pytest.ini_options]\npythonpath = ["flows"]\n')


#: What the stand-in agent answers where nothing is scripted for what it was told.
_DONE = "Done."

#: The project: a small shop, as it is first committed.
_SHOP = {
    "README.md": "# shop\n\nA small storefront: a catalogue, a cart and a checkout.\n",
    "pyproject.toml": '[project]\nname = "shop"\nversion = "0.3.0"\n',
    "shop/__init__.py": '"""A small storefront."""\n',
    "shop/catalogue.py": (
        '"""What the shop sells."""\n\n'
        "PRICES = {\n"
        '    "mug": 1200,\n'
        '    "tote": 1800,\n'
        '    "poster": 900,\n'
        "}\n"
    ),
    "shop/cart.py": (
        '"""A cart: what somebody means to buy."""\n\n'
        "from shop.catalogue import PRICES\n\n\n"
        "def total(items: dict[str, int]) -> int:\n"
        '    """What a cart comes to, in cents."""\n'
        "    return sum(PRICES[name] * count for name, count in items.items())\n"
    ),
    "shop/checkout.py": (
        '"""Paying for a cart."""\n\n'
        "from shop.cart import total\n\n\n"
        "def charge(items: dict[str, int]) -> int:\n"
        '    """What is charged for a cart, in cents."""\n'
        "    return total(items)\n"
    ),
    "tests/test_cart.py": (
        "from shop.cart import total\n\n\n"
        "def test_total() -> None:\n"
        '    assert total({"mug": 2}) == 2400\n'
    ),
}

#: A flow of the project's own with a person in it: its agent does the task, and its person
#: is shown what changed and asked to sign it off, as one form.
_SIGN_OFF = '''
"""Sign-off -- an agent does the task, and a person approves what it did.

    hmz run -f ./flows/sign_off -a coder=claude/claude-opus-4-1 -p budget.cost=5 "the task"
"""

import enum

import pydantic

from hmz.flows import (
    Agent, AgentCollection, Diff, EnvCollection, FlowContext, FlowParams, LocalEnv,
    Markdown, Outworlder, ShellEnvMixin, flow,
)


class Verdict(enum.StrEnum):
    APPROVE = "approve"
    CHANGES = "request changes"
    REJECT = "reject"


class Review(pydantic.BaseModel):
    """What the person decides."""

    verdict: Verdict = pydantic.Field(description="What to do with the change.")
    notes: str = pydantic.Field("", description="What to change, if anything.")


class Agents(AgentCollection):
    """The agent that does the work, and the person who signs it off."""

    coder: Agent
    reviewer: Outworlder


class Workspace(LocalEnv, ShellEnvMixin):
    """The project, and a shell in it."""


class Envs(EnvCollection):
    """Where it works."""

    workspace: Workspace


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def sign_off(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> None:
    """An agent does the task, and a person approves what it did."""
    coder, reviewer = agents["coder"], agents["reviewer"]
    session, person = await coder.spawn(), await reviewer.spawn()
    said = await coder.run(task, session=session, env=envs["workspace"])
    while True:
        _, patch, _ = await envs["workspace"].exec(["git", "diff"])
        review = await reviewer.run(
            "Sign off this change?",
            session=person,
            output_schema=Review,
            context=(Markdown(title="What the agent says", text=said), Diff(patch=patch)),
        )
        if review.verdict is not Verdict.CHANGES:
            return
        said = await coder.run(review.notes, session=session, env=envs["workspace"])
'''

#: What a scripted line may say besides its `text`.
type Line = str | Sequence[str] | Mapping[str, Any]

# The stand-in `claude` of the core tests, taught to say what a scene scripts for it: found
# by what it was told, said after the tools the line names, at a believable length and cost.
_SCRIPTED = r"""
import time

LINES = pathlib.Path(sys.argv[0]).with_name("lines.json")


def record(kind, content):
    with transcript.open("a") as kept:
        kept.write(json.dumps({
            "type": kind, "sessionId": session, "cwd": os.getcwd(),
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "requestId": str(uuid.uuid4()),
            "message": {"id": str(uuid.uuid4()), "model": model, "role": kind,
                        "content": content,
                        "usage": {"input_tokens": 900, "output_tokens": 60}}}) + "\n")


def scripted(said):
    try:
        lines = json.loads(LINES.read_text())
    except OSError:
        lines = []
    line = next((line for key, line in lines if key in said), None)
    if line is None or (schema and "json" not in line):
        return answer(said)
    text = json.dumps(line["json"]) if schema else line.get("text", "")
    if isinstance(text, list):
        # Each time it is told this, the next of what it says, the last from then on.
        counts = own / "standin-said.json"
        try:
            told = json.loads(counts.read_text())
        except (OSError, ValueError):
            told = {}
        key = next(key for key, one in lines if one is line)
        at = told.get(key, 0)
        told[key] = at + 1
        counts.write_text(json.dumps(told))
        text = text[min(at, len(text) - 1)]
    for name, content in line.get("writes", {}).items():
        at = pathlib.Path(name)
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(content)
    for number, tool in enumerate(line.get("tools", [])):
        ident = f"toolu_{uuid.uuid4().hex[:12]}"
        used = [{"type": "tool_use", "id": ident, "name": tool["name"],
                 "input": tool.get("input", {})}]
        request = str(uuid.uuid4())
        streams = "--include-partial-messages" in flags
        if streams:
            out({"type": "stream_event", "event": {"type": "message_start", "message": {
                 "id": request, "model": model,
                 "usage": {"input_tokens": 900, "output_tokens": 1}}}})
        out({"type": "assistant", "message": {"id": request, "model": model,
             "content": used, "usage": {"input_tokens": 900, "output_tokens": 60}}})
        if streams:
            out({"type": "stream_event", "event": {"type": "message_delta",
                 "usage": {"output_tokens": 60}}})
        spent["in"] += 900
        spent["out"] += 60
        record("assistant", used)
        time.sleep(tool.get("takes", 0))
        result = [{"type": "tool_result", "tool_use_id": ident,
                   "content": tool.get("result", "")}]
        out({"type": "user", "message": {"role": "user", "content": result}})
        record("user", result)
    if marker := line.get("wait_for_file"):
        deadline = time.monotonic() + 120
        while not pathlib.Path(marker).is_file():
            if time.monotonic() >= deadline:
                raise TimeoutError(f"scene did not create {marker}")
            time.sleep(0.1)
    time.sleep(line.get("after", 0))
    if "fail" in line:
        out({"type": "result", "subtype": "error_during_execution", "is_error": True,
             "session_id": session, "result": line["fail"]})
        sys.exit(1)
    return text


"""


def _stand_in() -> str:
    """The stand-in `claude`: the core tests' own, scripted, believable in what it spends."""
    source = CLAUDE

    def patched(was: str, now: str, times: int = 1) -> None:
        nonlocal source
        assert source.count(was) == times, f"the stand-in claude no longer says {was!r}"
        source = source.replace(was, now)

    patched("\nfor line in sys.stdin:\n", f"\n{_SCRIPTED}for line in sys.stdin:\n")
    patched("    answered = answer(text)\n", "    answered = scripted(text)\n")
    patched(
        '    if "Write" not in flags.get("--disallowedTools", "").split(","):\n'
        "        # One at a time: two agents of a directory would lose a line of each other's, or\n"
        "        # find the file to rename gone. The directory itself is locked, so that no file\n"
        "        # of a lock is seen in it.\n"
        '        there = os.open(".", os.O_RDONLY)\n'
        "        fcntl.flock(there, fcntl.LOCK_EX)\n"
        "        # Renamed into place whole: a test may read it as soon as it is there.\n"
        '        landed = pathlib.Path("landed.txt")\n'
        '        kept = landed.read_text() if landed.exists() else ""\n'
        '        pathlib.Path("landed.txt.part").write_text(kept + said + "\\n")\n'
        '        pathlib.Path("landed.txt.part").replace(landed)\n'
        "        os.close(there)\n"
        '    return "did: " + said\n',
        f"    return {_DONE!r}\n",
    )
    # What a turn spends: by how much was said, not ten tokens in and seven out.
    patched('spent["in"] += 10', 'spent["in"] += 2400 + 3 * len(text)')
    patched('spent["out"] += 7', 'spent["out"] += 60 + len(answered or "") // 3')
    # The live reply assigns this mapping to usage; the transcript embeds it inline.
    patched(
        '{"input_tokens": 10, "output_tokens": 7}',
        '{"input_tokens": 2400 + 3 * len(text),'
        ' "output_tokens": 60 + len(answered or "") // 3}',
        2,
    )
    return source


@dataclasses.dataclass(frozen=True)
class _Stage:
    """Where the world stands: the person's home, and what is in it."""

    base: Path
    home: Path
    workspace: Path
    bin: Path


@pytest.fixture
def _stage(_temporary: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Stage]:
    """A home, a project and a `bin/` under a temporary directory with no name of ours in it.

    Not pytest's `tmp_path`, which is named after whoever runs the suite: a path a picture
    shows is `/private/tmp/hmz-<random>/alex/shop`, or `~/shop`. Off a Mac, where the scenes are
    checked and no picture is kept (`HMZ_SHOTS_TO`), it is among the session's directories,
    which a fence can be put round.
    """
    kept = Path("/private/tmp") if sys.platform == "darwin" else _temporary
    base = Path(tempfile.mkdtemp(prefix="hmz-", dir=kept))
    stage = _Stage(base, base / USER, base / USER / PROJECT, base / "bin")
    for one in (stage.workspace, stage.bin, base / "site"):
        one.mkdir(parents=True)
    # Every Python started from here -- `hmz`, a stand-in -- is told the made-up machine, as
    # this process is. The daemon asks the system, which nothing here answers for: what it
    # says of the machine is put right as a picture is drawn (`disguise.py`).
    (base / "site" / "sitecustomize.py").write_text(
        f"import os, socket\nsocket.gethostname = lambda: {HOST!r}\n"
        f"os.cpu_count = lambda: {disguise.CPUS}\n"
    )
    monkeypatch.setattr(socket, "gethostname", lambda: HOST)
    # And what the machine is made of, which an environment says of itself.
    memory = psutil.virtual_memory()
    monkeypatch.setattr(os, "cpu_count", lambda: disguise.CPUS)
    monkeypatch.setattr(
        psutil, "virtual_memory", lambda: memory._replace(total=disguise.MEMORY)
    )
    monkeypatch.setenv("PYTHONPATH", str(base / "site"))
    for name in ("USER", "LOGNAME"):
        monkeypatch.setenv(name, USER)
    try:
        yield stage
    finally:
        shutil.rmtree(base, ignore_errors=True)


@pytest.fixture(autouse=True)
def _no_real_agents(
    _temporary: Path, _stage: _Stage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Overrides `e2e`'s: the agents here are stand-ins, in the made-up home."""
    hide_agents(_temporary, monkeypatch)
    monkeypatch.setenv("HOME", str(_stage.home))


@pytest.fixture(autouse=True)
def _humanize_home(
    _humanize_home: None,
    _stage: _Stage,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The root's, moved to where the person's own would be: under `~`.

    No crash reports, so the terminal interface asks no first-start question, and nothing
    fetched.
    """
    for name, value in own(_stage.home).items():
        monkeypatch.setenv(name, value)
    # GitHub is one place of the test's, whether its git says so or a daemon's.
    (keeps_quiet(_stage.home) / "no-github").symlink_to(tmp_path / "no-github")


def keeps_quiet(home: Path) -> Path:
    """Has the daemon of a home reach nobody: neither GitHub, nor what `QUIET` turns off.

    Args:
      home: The person's home, whose own directories are under it (`homes.own`).

    Returns:
      Its `XDG_CONFIG_HOME`.
    """
    config = Path(own(home)["XDG_CONFIG_HOME"])
    (config / "hmz").mkdir(parents=True, exist_ok=True)
    (config / "hmz" / "settings.toml").write_text(QUIET)
    off_github(config)
    return config


@pytest.fixture(autouse=True)
def _priced() -> None:
    """Overrides `e2e`'s: no price list is fetched."""


#: The stand-in loops, published where the pages name the official flows:
#: `github.com/humanfia/basic-flows/<name>`.
OFFICIAL_FLOWS = (
    "continue_loop",
    "flame_chase",
    "goal",
    "ralph_loop",
    "rlar",
    "stateful_ralph",
)

#: Where the pages' official flows are published.
BASIC_FLOWS = "github.com/humanfia/basic-flows"


def flow_id(name: str) -> str:
    """The id of one of the official flows, as the pages name it."""
    return f"{BASIC_FLOWS}/{name}"


@pytest.fixture(autouse=True)
def _reaches_github(_humanize_home: None, tmp_path: Path) -> None:
    """Overrides `e2e`'s: the stand-in loops, published where the official flows are.

    Humanize ships no flow, and nothing is fetched from GitHub here: the suite tells git that
    `https://github.com/` is `<tmp_path>/no-github/`, where `humanfia/basic-flows` holds each
    stand-in loop in the directory of its name, as the official repository does, its one
    entry point keyed `main`.
    """
    _publish_loops(tmp_path, ("v1.0.0",))


def _publish_loops(tmp_path: Path, tags: Sequence[str]) -> Path:
    """Writes `humanfia/basic-flows` afresh, one commit, each loop tagged `<name>-<tag>`."""
    repo = tmp_path / "no-github" / "humanfia" / "basic-flows"
    shutil.rmtree(repo, ignore_errors=True)
    for name in OFFICIAL_FLOWS:
        place_loop(name, repo / name)
        written = repo / name / "hmz.toml"
        text = re.sub(r"(?m)^(id|url) = .*\n", "", written.read_text())
        written.write_text(
            re.sub(rf"(?m)^\[entries\.{name}\]$", "[entries.main]", text)
        )
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "The official flows")
    for name in OFFICIAL_FLOWS:
        for tag in tags:
            _git(repo, "tag", f"{name}-{tag}")
    return repo


def official(
    world: World,
    tmp_path: Path,
    *,
    listed: Sequence[str] = OFFICIAL_FLOWS,
    tags: Sequence[str] = ("v1.0.0",),
) -> None:
    """Stages the public catalogue as a reader has it, listing the official flows.

    `humanfia/basic-flows` is published again with every tag of `tags`, as `<name>-<tag>`;
    and `humanfia/flowverse` is the catalogue, listing each flow of `listed` by a ref
    with its id and its line. Nothing is fetched or installed until a page asks.
    """
    del world
    repo = _publish_loops(tmp_path, tags)
    listing = tmp_path / "no-github" / "humanfia" / "flowverse"
    shutil.rmtree(listing, ignore_errors=True)
    (listing / "verse").mkdir(parents=True)
    (listing / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "Official"\nflows = "verse"\n'
    )
    for name in listed:
        line = re.search(
            r'(?m)^description = (".*")$', (repo / name / "hmz.toml").read_text()
        )
        ref = listing / "verse" / name
        ref.mkdir()
        (ref / "hmz.toml").write_text(
            'format = "0"\ntype = "ref"\n[ref]\nof = "flow"\n'
            f'id = "{flow_id(name)}"\n'
            f"description = {line.group(1) if line else '""'}\n"
        )
    _git(listing, "init", "-q", "-b", "main")
    _git(listing, "add", "-A")
    _git(listing, "commit", "-q", "-m", "The official flows")


@pytest.fixture(autouse=True, scope="session")
def _studio(_suite_places: None) -> Iterator[None]:
    """Keeps the pictures' own browser open from the first scene to the last."""
    shots.opens()
    yield
    shots.shut()


def _git(at: Path, *argv: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Alex Kim",
            "-c",
            "user.email=alex@example.com",
            *argv,
        ],
        cwd=at,
        check=True,
        capture_output=True,
    )


def _record(sub: str, kind: str) -> Callable[[str, dict[str, Any]], bool]:
    """Whether a notification is a record of one kind, of one subscription."""

    def wanted(method: str, said: dict[str, Any]) -> bool:
        return (
            method == "epic.event"
            and said["sub"] == sub
            and said["message"].get("type") == kind
        )

    return wanted


@dataclasses.dataclass
class World:
    """The made-up world a scene is set in, and what stages the rest of it.

    Attributes:
      home: The person's home, `~`.
      workspace: Their project, `~/shop`: a git repository, and the working directory.
      site: The web interface, served for as long as the scene runs.
    """

    home: Path
    workspace: Path
    site: Site
    _bin: Path
    _lines: list[tuple[str, dict[str, Any]]] = dataclasses.field(
        default_factory=list[tuple[str, dict[str, Any]]]
    )

    @property
    def data(self) -> Path:
        """Where Humanize keeps the person's epics and chats: `~/.local/share/hmz`."""
        return _hmz_places.data()

    @property
    def state(self) -> Path:
        """Where it keeps what environments derive: `~/.local/state/hmz`."""
        return _hmz_places.state()

    # -- the interfaces -----------------------------------------------------------------

    @contextlib.contextmanager
    def page(
        self,
        *,
        desktop: bool = False,
        width: int = 1280,
        height: int | None = None,
        dark: bool = False,
        locale: str = "en-US",
        wire: Wire | None = None,
    ) -> Generator[Page]:
        """The web page, open in Chromium on the project, until the block ends.

        Go to a view of it with `go(page, "/new/chat")` (`e2e.web.doubles_browser`),
        drive it with Playwright as a person would, wait with `expect(...)`, and take
        pictures with `shots.web(page, ...)`. Find things as a person does -- by what they
        say and what they are (`page.get_by_role("button", name="Changes")`,
        `page.get_by_text("WELCOME10")`) -- before by a `data-hmz` name, which the page
        changes as it is worked on. Its views: `/new/chat`, `/new` (a new epic),
        `/chats/<id>`, `/epics/<name>`, `/epics/<name>/exomyth`, `/settings/<page>`
        (`general`, `themes`, `language`, `accounts`, `nous`, `runtimes`, `backup`,
        `workspace`, `usage`, `daemons`). A page that throws, or logs an error, fails the
        scene as the block ends.

        Args:
          desktop: Whether it is the page as Humanize Desktop's window draws it -- its top
            row keeping room for the traffic lights -- at the size that window opens. Take
            its pictures with `window="desktop"`.
          width: How wide the window is, in CSS pixels; under 860 the page is a phone's.
          height: How tall it is: 820 where not said, which is the app's.
          dark: Whether the system asks for dark colours while the scene drives the page.
            No scene needs it for its pictures: `shots` takes every one both light and dark,
            whichever the page is opened in.
          locale: The language the browser asks for.
          wire: A `Wire` (`e2e.web.doubles_browser`) to carry the page's calls of
            the daemon, where a scene must answer one itself: what no stand-in can stage.

        Yields:
          The page, drawn, its sidebar up.
        """
        with opened(
            self.site,
            width=shots.DESKTOP[0] if desktop else width,
            height=height or shots.DESKTOP[1],
            dark=dark,
            locale=locale,
            user_agent=shots.APP if desktop else None,
            # What says the made-up machine, and lets a picture's two sides be taken at once.
            init=shots.INIT,
            routed=wire.routes if wire else None,
        ) as page:
            # Its sidebar has read what the project holds: no picture is of it loading. On a
            # phone the sidebar is a drawer put away, so what it holds is there, not shown.
            page.get_by_text(PROJECT, exact=True).first.wait_for(state="attached")
            # Nor of its composer still asking which models there are, where it is told.
            with contextlib.suppress(Exception):
                page.get_by_text("Asking…", exact=True).first.wait_for(
                    state="hidden", timeout=3000
                )
            yield page

    @contextlib.asynccontextmanager
    async def tui(
        self, size: tuple[int, int] = (100, 30)
    ) -> AsyncGenerator[tuple[Humanize, Pilot[None]]]:
        """The terminal interface, running in a terminal of a size, until the block ends.

        The scene is an `async def` test. Drive it with the pilot's keys and wait for the
        screen with the helpers of `tests.integration.doubles_tui` (`shows(pilot, "text")`,
        `typed(pilot, "/flow")`, `until(...)`), then take pictures with `shots.tui(app,
        ...)` or `reel.tui(app, ...)`::

            async with world.tui() as (app, pilot):
                await shows(pilot, MODEL)        # set up on the stand-in's model
                shots.tui(app, "tui-home")

        Args:
          size: The terminal's columns and rows.

        Yields:
          The app and its pilot.
        """
        from hmz.tui import Humanize

        app = Humanize()
        async with app.run_test(size=size) as pilot:
            yield app, pilot

    @contextlib.contextmanager
    def session(self) -> Generator[Session]:
        """A JSON-RPC session with the daemon, as the page holds one, until the block ends."""
        browser = Browser(self.site)
        browser.signs_in()
        with browser.session() as session:
            yield session

    def call(self, method: str, **params: Any) -> Any:
        """Calls one method of the daemon, as the page would, and answers its result.

        Whatever a settings page writes is a call: `world.call(
        "machines.set", driver="ssh", name="gpu", config={"host": "gpu.example"})`,
        `world.call("nous.set", name="claude/claude-opus-4-1", then=[AGENT])`,
        `world.call("settings.set", workspace=str(world.workspace), chat=AGENT)`.
        """
        with self.session() as session:
            return session.call(method, **params)

    def imports(self, *names: str) -> Any:
        """Saves each host of the ssh config named as `machines.discover` finds it.

        What **Import** does on a settings page: answers what `machines.list` does after.
        """
        found = self.call("machines.discover", driver="ssh")["found"]
        for one in found:
            if one["name"] in names:
                self.call(
                    "machines.set",
                    driver="ssh",
                    name=one["name"],
                    config=one["config"],
                    replace=one["saved"],
                )
        return self.call("machines.list")

    # -- what the agent says ------------------------------------------------------------

    def says(self, lines: Mapping[str, Line]) -> None:
        """Scripts the stand-in agent: what it answers when told something.

        Each key is a piece of what it is told -- a chat's message, a flow's task -- and the
        first key found in a prompt answers it; a prompt no key is found in is answered
        `Done.` (and `/goal <task>`, which the `goal` flow says, `goal met: <task>`). An
        answer is Markdown, as an agent writes: say what a real one would. A value is:

        - a string: the answer;
        - a list of strings: the answer the first time, the next the second, and so on;
        - a mapping, for more than words: `text` (a string or such a list), and any of

          - `tools`: what it does first, each `{"name": "Bash", "input": {"command":
            "pytest -q"}, "result": "4 passed", "takes": 0.5}` -- drawn in the transcript as
            a tool call, and in a trace as a span `takes` seconds long;
          - `writes`: files it writes in the project, `{"shop/checkout.py": "<the whole
            file>"}`, so that the environment's Changes show a real diff;
          - `wait_for_file`: the absolute path of a file the scene creates when the
            agent can continue, before the delay in `after`;
          - `after`: seconds it thinks before answering, so that a scene can take a picture
            of a turn under way;
          - `fail`: the words its turn fails with, in place of an answer;
          - `json`: what it answers a turn that asks for a schema -- `rlar`'s reviewer is
            asked for `{"done": bool, "notes": str}` -- which no line without it answers:
            such a turn is answered `{"done": true, "notes": "reviewed"}` otherwise.

        Lines add up over calls; a key said again replaces what it said before.
        """
        for key, line in lines.items():
            said: dict[str, Any]
            if isinstance(line, str):
                said = {"text": line}
            elif isinstance(line, Mapping):
                said = dict(line)
            else:
                said = {"text": list(line)}
            self._lines = [one for one in self._lines if one[0] != key] + [(key, said)]
        (self._bin / "lines.json").write_text(json.dumps(self._lines))

    # -- chats --------------------------------------------------------------------------

    def chat(self, *messages: str, going: bool = False) -> str:
        """Holds a chat in the project: each message said, and answered, in turn.

        The agent answers what `says` scripted. The chat is then in the sidebar, and its
        transcript at `/chats/<id>`::

            world.says({"coupon": "Added `coupon` to `charge()`; the tests pass."})
            chat = world.chat("Add a coupon code to checkout")
            with world.page() as page:
                go(page, f"/chats/{chat}")

        Args:
          messages: What the person says, one turn each.
          going: Whether its host is left running, as a chat somebody has open is: its
            environment -- Files, Changes, a terminal -- is there only while it is. A chat
            not left going rests, as one closed does.

        Returns:
          The chat's id.
        """
        assert messages, "a chat starts with a message"
        here = str(self.workspace)
        with self.session() as session:
            started = session.call(
                "chat.start",
                workspace=here,
                slot="chat:",
                agent=AGENT,
                task=messages[0],
                idem=uuid.uuid4().hex,
            )
            slot = started["slot"]
            sub = session.call("epic.attach", workspace=here, slot=slot)["sub"]
            for turn, message in enumerate(messages, 1):
                if turn > 1:
                    session.call("chat.say", workspace=here, slot=slot, text=message)
                self._until(
                    session, lambda turn=turn: _heard(session, sub, "asked") >= turn
                )
            session.call("epic.detach", sub=sub)
            chat = str(started["chat"])
            if not going:
                session.call(
                    "hosts.stop", workspace=here, slot=slot, idem=uuid.uuid4().hex
                )
                self._until(
                    session, lambda: not session.call("chat.get", chat=chat)["slot"]
                )
        return chat

    # -- epics --------------------------------------------------------------------------

    def epic(
        self,
        flow: str,
        task: str,
        *,
        agents: Mapping[str, str] | None = None,
        budget: Mapping[str, float] | None = None,
        until: str | None = "ended",
        failing: bool = False,
    ) -> str:
        """Starts a flow on a task in the project, as the page's New epic does.

        The flows offered are the stand-in loops: `goal` (one agent, `worker`, one turn),
        `rlar` (an `actor` and a `reviewer` taking turns until the reviewer is satisfied),
        `ralph_loop` and `stateful_ralph` (an `agent`, round after round until the budget is
        spent), each by its id, `flow_id(name)`, and the project's own `./flows/sign_off`
        (`World.asks`). The epic is then in the sidebar, at `/epics/<name>`, and its trace --
        every turn and tool call on a
        timeline -- at `/epics/<name>/exomyth`::

            world.says({"coupon": {"text": "Added it.", "after": 1.5, "tools": [...]}})
            name = world.epic(flow_id("goal"), "Add a coupon code to checkout")

        Args:
          flow: The flow, as `-f` names it.
          task: What it is set to do.
          agents: What runs each of its roles, `{"worker": AGENT}`: the stand-in's
            `claude-haiku-4-5` for every role where not said.
          budget: What it may spend: five dollars where not said. `{"output_tokens": 600}`
            is what ends a loop that only its budget ends.
          until: What is waited for before answering: `"ended"`, the epic over; `"asked"`,
            a question put to its person, the epic waiting on it; or None, the epic just
            started and still running -- script its agent with an `after` to keep it so.
          failing: Whether the epic is meant to fail, as one whose agent is scripted to
            `fail` does: one that fails otherwise fails the scene, saying why.

        Returns:
          The epic's name.
        """
        here = str(self.workspace)
        with self.session() as session:
            sub = self._freed(session, here)
            roles = _roles(session, flow, here)
            session.call(
                "epic.start",
                sub=sub,
                flow=flow,
                task=task,
                budget=dict(budget or {"cost": 5}),
                agents=dict.fromkeys(roles, AGENT) | dict(agents or {}),
                idem=uuid.uuid4().hex,
            )
            self._until(session, lambda: _heard(session, sub, "started") >= 1)
            if until:
                # As long as its agents are scripted to take, however slow the machine.
                self._until(session, lambda: _heard(session, sub, until) >= 1, 4)
            failed = [
                said["message"].get("why")
                for method, said in session.told
                if _record(sub, "ended")(method, said)
                and said["message"].get("how") == "failed"
            ]
            assert not failed or failing, f"the epic failed: {failed}"
            # An epic that has only just started is not always listed yet: asked until it is.
            deadline = time.monotonic() + PATIENCE
            while True:
                listed = [
                    str(one["name"])
                    for one in session.call("runs.list", workspace=here)["runs"]
                    if one["task"] == task
                ]
                if listed:
                    name = listed[0]
                    break
                assert time.monotonic() < deadline, (
                    "the epic started and was never listed"
                )
                time.sleep(0.2)
            session.call("epic.detach", sub=sub)
        return name

    def asks(self, task: str, *, wrote: Mapping[str, str] | None = None) -> str:
        """Leaves a question waiting for the person: an epic of `sign_off`, at its form.

        The project's own flow `sign_off` has its agent do the task, then shows its person
        what the agent said and the diff of what it changed, and asks for a review -- a
        verdict of three, and notes -- as one form. Open it at `/epics/<name>`, where the
        question waits under the graph; the sidebar marks the epic as waiting too.

        Args:
          task: What the agent is set to do. Script what it answers with `says`.
          wrote: Files the agent is to have changed, `{"shop/checkout.py": "<the whole
            file>"}`, where `says` did not script it to write any: the diff the person is
            shown.

        Returns:
          The epic's name.
        """
        if wrote:
            self.changed(wrote)
        return self.epic("./flows/sign_off", task, until="asked")

    def stop(self, name: str) -> None:
        """Stops an epic left running or waiting, as its Stop button does, until it ended."""
        here = str(self.workspace)
        with self.session() as session:
            epic = session.call("runs.get", name=name)
            sub = session.call(
                "epic.attach", workspace=here, slot=epic.get("slot", ""), replay=False
            )["sub"]
            session.call("epic.stop", sub=sub, idem=uuid.uuid4().hex)
            self._until(session, lambda: _heard(session, sub, "ended") >= 1)

    # -- settings -----------------------------------------------------------------------

    def account(
        self, name: str, *, cli: str = "claude", key: str = "not-a-real-key"
    ) -> None:
        """Adds an account of a coding agent, as the Accounts settings do: by an API key.

        It is then listed at `/settings/accounts`. The key is never shown, and is made up:
        give it no real one.

        Args:
          name: What the account is called: `work`, `personal`.
          cli: The coding agent it is an account of.
          key: What every secret the way asks for is answered with.
        """
        backends = self.call("accounts.list")["backends"]
        backend = next(one for one in backends if one["cli"] == cli)
        way = next(
            one for one in backend["ways"] if not one["terminal"] and one["asks"]
        )
        answers = {one["env"]: key for one in way["asks"] if not one["fixed"]}
        self.call(
            "accounts.create", cli=cli, name=name, way=way["name"], answers=answers
        )

    # -- the project --------------------------------------------------------------------

    def changed(self, files: Mapping[str, str | None]) -> None:
        """Changes files of the project without committing them: what Changes then shows.

        Args:
          files: Each path under the project and the whole of what it now holds, or None
            for a file deleted.
        """
        for name, content in files.items():
            at = self.workspace / name
            if content is None:
                at.unlink()
            else:
                at.parent.mkdir(parents=True, exist_ok=True)
                at.write_text(content)

    def anew(self) -> None:
        """Ends this machine's daemon, for the next that reaches it to start another.

        One has the environment it was started with: what a scene sets in its own, or puts on
        `PATH`, is heard of by the next. Before anything of the scene's runs in it.
        """
        running = _hmz_places.machine() / "daemon.json"
        with contextlib.suppress(FileNotFoundError, psutil.NoSuchProcess):
            one = psutil.Process(json.loads(running.read_text())["pid"])
            one.terminate()
            one.wait(PATIENCE)

    def committed(self, message: str, files: Mapping[str, str | None]) -> None:
        """Changes files of the project and commits them, as its person would have."""
        self.changed(files)
        _git(self.workspace, "add", "-A")
        _git(self.workspace, "commit", "-q", "-m", message)

    def _freed(self, session: Session, here: str) -> str:
        """Attaches to the project once the epic before has been let go of; answers its `sub`.

        An epic is said to have ended a moment before its host lets go of it, and one started
        in that moment is refused as `a flow is already running`; the host closes a moment
        after its last frontend has left, and refuses who attaches in that one. What the epic
        before did is not told again, so that nothing of it is taken for this one's.
        """
        deadline = time.monotonic() + 60
        while any(
            one.get("held") for one in session.call("runs.list", workspace=here)["runs"]
        ):
            assert time.monotonic() < deadline, "the epic before was never let go of"
            time.sleep(0.2)
        while True:
            try:
                said = session.call("epic.attach", workspace=here, replay=False)
            except RpcError as why:
                if "has closed" not in str(why) or time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
            else:
                return str(said["sub"])

    def _until(
        self, session: Session, ready: Callable[[], object], times: int = 1
    ) -> None:
        deadline = time.monotonic() + PATIENCE * times
        while not ready():
            assert time.monotonic() < deadline, (
                f"the stand-in world never got there; the daemon said {session.told}"
            )
            with session.heard:
                session.heard.wait(0.1)


def _heard(session: Session, sub: str, kind: str) -> int:
    """How many records of a kind a subscription has been told."""
    wanted = _record(sub, kind)
    with session.heard:
        return sum(1 for method, said in session.told if wanted(method, said))


def _roles(session: Session, flow: str, workspace: str) -> list[str]:
    """The roles of a flow that an agent must be named for: every one but its people."""
    said = session.call("flows.get", flow=flow, workspace=workspace, load=True)
    return [str(role["name"]) for role in said["agents"] if not role["auto"]]


@pytest.fixture
def world(
    _stage: _Stage,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[World]:
    """The made-up world, staged: see this module's docstring, and `World`."""
    # Without it no agent is fenced, and every turn fails saying something else.
    assert cogs.found() is not None, (
        "no coganchor is built for this checkout: run `cargo build -p coganchor`,"
        " or name a build of another checkout in HUMANIZE_COGANCHOR"
    )
    claude = _stage.bin / "claude"
    claude.write_text(f"#!{sys.executable}\n{_stand_in()}")
    claude.chmod(0o755)
    monkeypatch.setenv(
        "PATH",
        daemons.path(_stage.bin, Path(sys.executable).parent, "/usr/bin", "/bin"),
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(_stage.home / ".claude"))
    for name, content in _SHOP.items():
        at = _stage.workspace / name
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(content)
    flow = _stage.workspace / "flows" / "sign_off"
    flow.mkdir(parents=True)
    write_flow(flow, _SIGN_OFF)
    _git(_stage.workspace, "init", "-q", "-b", "main")
    _git(_stage.workspace, "add", "-A")
    _git(_stage.workspace, "commit", "-q", "-m", "Start the shop")
    monkeypatch.chdir(_stage.workspace)
    with served() as site:
        yield World(_stage.home, _stage.workspace, site, _stage.bin)
