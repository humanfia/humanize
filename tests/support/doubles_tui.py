"""What the interface's integration tests drive it with: a stand-in `claude`, and a pilot's keys.

The stand-in speaks Claude Code's stream-json closely enough for Humanize's own `claude`
driver to take turns through it, so a test drives the whole chain -- the interface, the runs
it holds, the driver, a process -- with nothing real behind it:

- asked what it runs (the `list_models` control request), it names :data:`MODEL`;
- told something, it answers `heard <its last line>` at once;
- told something starting with `wait`, it says `still on it` and holds the answer until it is
  told something more, then answers with both -- which is what makes steering a turn and
  cutting one off observable;
- told something starting with `ask`, it stops to ask `Which colour?`, offering `red` and
  `blue`, and answers `picked <the answer>`;
- told something starting with `tools`, it starts an agent of its own to `look around` and
  runs `foo bar` in Bash with a backslash before the space, before it answers -- a backslash
  being what a row of markup is likeliest to trip over;
- a word put into a turn under way is acknowledged as Claude acknowledges one;
- every turn costs 1,000 input tokens and 200 output tokens;
- what it is told is kept as a conversation where Claude Code keeps one, under
  `$CLAUDE_CONFIG_DIR/projects/`, and one resumed with `--fork-session` is copied to a new one --
  which is what lets a chat be kept as it stopped and carried on.

Every time it starts it writes its arguments down, and everything it is told, under `.stand-in/`
in the directory it was started in (:func:`started`, :func:`heard`), so that a test can say
what reached the agent.

Everything a test does to the interface is a key or a click; what it reads back is the
screen (:func:`screen`) or a file the interface wrote.
"""

from __future__ import annotations

import asyncio
import datetime
import inspect
import json
import os
import re
import sys
import tempfile
import time
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.cells import cell_len
from textual._compositor import LayoutUpdate
from textual.widgets import OptionList

from hmz.tui import Humanize
from hmz.tui.dropdown import Dropdown
from hmz.tui.flows.menu import Flows
from hmz.tui.pick.flowsetup import Configures
from hmz.tui.pick.form import Confirms
from tests.support import daemons

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable

    import pytest
    from textual.app import App
    from textual.pilot import Pilot

    from hmz.tui.pick.sheet import Sheet

#: The model the stand-in says it runs.
MODEL = "claude-stand-in"

#: What an interface opened on the stand-in is set up to run, as its status line says it.
RUNS = f"claude/{MODEL}:high"


#: A flow that is a conversation: one agent, and every line said back is its next turn, as a
#: chat's are -- but a flow, which the interface reads as any flow: a monitor, views to step
#: round, a run to stop, a budget to be given.
TALK = """
import contextlib

from hmz.flows import (
    Agent, AgentCollection, AskUserHookAgentMixin, AskUserHookResult, CapabilityNotGranted,
    EnvCollection, FlowContext, FlowParams, LocalEnv, Outworlder, flow,
)


class Assistant(Agent, AskUserHookAgentMixin):
    pass


class Agents(AgentCollection):
    assistant: Assistant
    human: Outworlder


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    pass


@flow(agents=Agents, envs=Envs, params=Params, resumable=True)
async def talk(task, *, agents, envs, params, ctx: FlowContext) -> None:
    assistant, human = agents["assistant"], agents["human"]
    conversation = await assistant.spawn()
    person = await human.spawn()

    async def asked(params):
        offered = f" ({' / '.join(params.options)})" if params.options else ""
        said = await human.run(f"{params.question}{offered}", session=person)
        return AskUserHookResult(answer=said or None)

    with contextlib.suppress(CapabilityNotGranted):
        assistant.on_ask_user(asked)
    said = task
    while said:
        answered = await assistant.run(said, session=conversation, env=envs["workspace"])
        said = await human.run(answered, session=person)
"""


def _talks() -> str:
    """:data:`TALK`, written where a path names it: `talk`, a flow of its own directory."""
    at = Path(tempfile.mkdtemp(prefix="hmz-talk-")) / "talk"
    at.mkdir()
    (at / "__init__.py").write_text(TALK)
    from tests.support.doubles_core import declare

    declare(at, TALK)
    return str(at)


#: :data:`TALK`, named by its path.
TALKS = _talks()


def talks_set_up(workspace: Path) -> None:
    """Remembers :data:`TALKS` set up in the workspace: the stand-in, and a budget to spend."""
    from hmz.sdk._internal.model.agents import read_back
    from tests.support.kept import Settings

    runs = read_back(RUNS)
    assert runs is not None
    Settings(workspace).remember(TALKS, {"assistant": runs}, budget={"cost": 100.0})


#: The terminal every pilot runs in.
SIZE = (100, 40)

#: How long anything here waits for the interface before failing the test. A ceiling only:
#: on a loaded machine the stand-in CLI the interface first asks can take 20s to answer.
PATIENCE = 60.0

_STAND_IN = """
import json, os, re, shutil, sys, time, uuid

if sys.argv[-3:] == ["auth", "status", "--json"]:
    # What Claude Code's `auth status` says: a sign-in to a plan that includes its use.
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
                      "subscriptionType": "max"}), flush=True)
    sys.exit(0)

def log(name, said):
    try:
        os.makedirs(".stand-in", exist_ok=True)
        with open(os.path.join(".stand-in", name), "a") as kept:
            kept.write(json.dumps(said) + "\\n")
    except OSError:
        pass  # somewhere a turn may not write, which is anywhere but its workspace

def say(**said):
    print(json.dumps(said), flush=True)

def answering(text):
    # What a turn's one request came to, as Claude Code streams it where asked to: opened,
    # written, and closed with what it came to -- each turn's rise of the totals below.
    request, streams = str(uuid.uuid4()), "--include-partial-messages" in sys.argv
    if streams:
        say(type="stream_event", event={"type": "message_start", "message": {
            "id": request, "model": "MODEL",
            "usage": {"input_tokens": 1000, "output_tokens": 1}}})
    say(type="assistant", message={"id": request, "model": "MODEL",
        "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": 1000, "output_tokens": 200}})
    if streams:
        say(type="stream_event", event={"type": "message_delta",
            "usage": {"output_tokens": 200}})

log("started.jsonl", sys.argv[1:])
flags = dict(zip(sys.argv, sys.argv[1:]))
said = flags.get("--session-id") or flags.get("--resume") or "stand-in"
home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
projects = os.path.join(home, "projects", re.sub(r"[^a-zA-Z0-9]", "-", os.getcwd()))
if "--resume" in flags and "--fork-session" in sys.argv:
    said = str(uuid.uuid4())
    shutil.copy(os.path.join(projects, flags["--resume"] + ".jsonl"),
                os.path.join(projects, said + ".jsonl"))
say(type="system", subtype="init", served_by_anthropic=True, apiKeySource="none",
    session_id=said, model=flags.get("--model", ""),
    slash_commands=["compact", "review"], skills=["review"])

def ended(answer):
    global turns
    turns += 1
    say(type="result", subtype="success", result=answer, modelUsage={
        "MODEL": {"inputTokens": 1000 * turns, "outputTokens": 200 * turns},
    })

held, turns, ending = [], 0, ""
for line in sys.stdin:
    message = json.loads(line)
    if message.get("type") == "control_request":
        answer = {"subtype": "success", "request_id": message["request_id"], "response": {}}
        if message["request"].get("subtype") == "list_models":
            # Held back for as long as a test keeps `models-held` beside this, and refused
            # while it keeps `models-refused`.
            beside = os.path.dirname(os.path.abspath(sys.argv[0]))
            while os.path.exists(os.path.join(beside, "models-held")):
                time.sleep(0.02)
            if os.path.exists(os.path.join(beside, "models-refused")):
                sys.exit("not answering yet")
            answer["response"] = {"models": [{
                "value": "stand-in", "resolvedModel": "MODEL",
                "supportedEffortLevels": ["low", "high"],
            }]}
        say(type="control_response", response=answer)
        continue
    if message.get("type") == "control_response":
        given = message["response"]["response"].get("updatedInput") or {}
        answer = "picked " + " ".join((given.get("answers") or {}).values())
        answering(answer)
        ended(answer)
        held = []
        continue
    if message.get("type") != "user":
        continue
    if ending:
        ended(ending)
        ending = ""
    text = message["message"]["content"][0]["text"]
    log("heard.jsonl", text)
    os.makedirs(projects, exist_ok=True)
    with open(os.path.join(projects, said + ".jsonl"), "a") as kept:
        kept.write(json.dumps({"type": "user", "sessionId": said,
                               "message": {"role": "user", "content": text}}) + "\\n")
    if message.get("uuid"):
        say(type="command_lifecycle", state="started", command_uuid=message["uuid"])
    lines = [one.strip() for one in text.splitlines() if one.strip()]
    held.append(next((one for one in reversed(lines) if not one.startswith("<")), ""))
    if held[0].startswith("ask") and len(held) == 1:
        say(type="control_request", request_id="asks", request={
            "subtype": "can_use_tool", "tool_name": "AskUserQuestion", "input": {
                "questions": [{"question": "Which colour?",
                               "options": [{"label": "red"}, {"label": "blue"}]}],
            },
        })
        continue
    if held[0].startswith("wait") and len(held) == 1:
        say(type="assistant", message={"content": [{"type": "text", "text": "still on it"}]})
        continue
    if held[0].startswith("tools"):
        say(type="assistant", message={"content": [
            {"type": "tool_use", "id": "a1", "name": "Agent",
             "input": {"description": "look around"}},
            {"type": "tool_use", "id": "b1", "name": "Bash",
             "input": {"command": "foo\\\\ bar"}},
        ]})
    answer = "heard " + " then ".join(held)
    answering(answer)
    if held[0].startswith("finish"):
        # Its answer said and its turn not over until the next line is put to it, which it no
        # longer takes.
        ending = answer
    else:
        ended(answer)
    held = []
""".replace("MODEL", MODEL)


#: A flow of one agent role, `coder`, which can be picked up where it left off: one turn on the
#: task, and a line saying what it answered -- and whether the run was resumed -- added to
#: `said.txt`.
WRITES = """
from pathlib import Path

from hmz.flows import Agent, AgentCollection, EnvCollection, FlowContext, FlowParams
from hmz.flows import LocalEnv, flow


class Agents(AgentCollection):
    coder: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams, resumable=True)
async def writes(task: str, *, agents: Agents, envs: Envs, params: FlowParams,
                 ctx: FlowContext) -> None:
    \"\"\"Takes one turn on the task, and writes down what came of it.\"\"\"
    coder = agents["coder"]
    session = await coder.spawn()
    said = await coder.run(task, session=session, env=envs["workspace"])
    with Path("said.txt").open("a") as kept:
        kept.write(f"{'resumed' if ctx.resumed else 'started'}: {said}\\n")
"""

#: :data:`WRITES`, as `/flow` names it: by its path in the workspace.
OWN = "./flows/writes"


def claude_logged(home: Path, workspace: Path, ident: str, began: float) -> None:
    """Writes one session as Claude Code logs one: a prompt, a thought, a tool, an answer.

    Args:
      home: Claude Code's home, which the stand-in is given as `CLAUDE_CONFIG_DIR`.
      workspace: Where the session worked.
      ident: The session's id.
      began: When it began, in seconds since the epoch.
    """

    def at(offset: float) -> str:
        return datetime.datetime.fromtimestamp(began + offset, datetime.UTC).isoformat()

    def assistant(
        offset: float, request: str, *blocks: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "type": "assistant",
            "timestamp": at(offset),
            "requestId": request,
            "message": {
                "model": "claude-x",
                "usage": {"input_tokens": 1000, "output_tokens": 200},
                "content": list(blocks),
            },
        }

    folder = "".join(one if one.isalnum() else "-" for one in str(workspace))
    rows = [
        {
            "type": "user",
            "timestamp": at(0),
            "promptId": "p1",
            "cwd": str(workspace),
            "sessionId": ident,
            "message": {"content": "fix the bug"},
        },
        assistant(2, "r1", {"type": "thinking", "thinking": "hmm"}),
        assistant(
            3,
            "r1",
            {
                "type": "tool_use",
                "id": "t1",
                "name": "Bash",
                "input": {"command": "pytest"},
            },
        ),
        {
            "type": "user",
            "timestamp": at(6),
            "promptId": "p1",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}
                ]
            },
        },
        assistant(8, "r2", {"type": "text", "text": "fixed"}),
    ]
    log = home / "projects" / folder / f"{ident}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("".join(json.dumps(one) + "\n" for one in rows))


def install_claude(binaries: Path) -> None:
    """Put the stand-in `claude` in the given machine's bin directory."""
    program = binaries / "claude"
    program.write_text(f"#!{sys.executable}\n{_STAND_IN}")
    program.chmod(0o755)


#: What `codex` is before it serves: the version it says, the models it lists, and the lines
#: the server of :mod:`tests.support.doubles_agents` is written with.
_CODEX_HEAD = """
import json, os, pathlib, sys

if "--version" in sys.argv:
    print("codex-cli 0.166.0")
    sys.exit(0)
if sys.argv[1:3] == ["debug", "models"]:
    print(json.dumps({"models": [{"slug": "MODEL", "visibility": "list",
                                  "supported_reasoning_levels": [{"effort": "high"}]}]}))
    sys.exit(0)

def note(said=""):
    try:
        os.makedirs(".stand-in", exist_ok=True)
        with open(os.path.join(".stand-in", "heard.jsonl"), "a") as kept:
            kept.write(json.dumps(said) + "\\n")
    except OSError:
        pass  # somewhere a turn may not write, which is anywhere but its workspace

def out(said):
    print(json.dumps(said), flush=True)
""".replace("MODEL", MODEL)

#: What an interface set up to run the stand-in `codex` runs.
CODEX_RUNS = f"codex/{MODEL}:high"


def install_codex(binaries: Path) -> None:
    """Puts a stand-in `codex` beside, whose skills, `review` and `rlar`, are named by a `$`."""
    from tests.support.doubles_agents import CODEX

    listed = [
        {"name": name, "path": f"/skills/{name}/SKILL.md", "description": about}
        | {"enabled": True, "scope": "user"}
        for name, about in (
            ("review", "Review the change"),
            ("rlar", "A skill of the flow's name"),
        )
    ]
    serves = re.sub(
        r'"skills": \[.*?\]\}\]\}', f'"skills": {listed!r}}}]}}', CODEX, flags=re.DOTALL
    )
    assert serves != CODEX
    shaped = 'if asked.get("outputSchema") else '
    serves = serves.replace(f"{shaped}said", f'{shaped}"heard " + said')
    program = binaries / "codex"
    program.write_text(f"#!{sys.executable}\n{_CODEX_HEAD}\n{serves}\n")
    program.chmod(0o755)


def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Puts the stand-in `claude` alone on `PATH`, and works in a directory of the test's own.

    Args:
      tmp_path: The test's own directory.
      monkeypatch: What puts everything back afterwards.

    Returns:
      The workspace, which is the working directory from here on.
    """
    from tests.support.doubles_core import unbilled

    binaries = tmp_path / "bin"
    binaries.mkdir()
    install_claude(binaries)
    monkeypatch.setenv("PATH", daemons.path(binaries, os.defpath))
    unbilled(monkeypatch)
    return _workspace(tmp_path, monkeypatch)


def own_flow(workspace: Path, source: str = WRITES) -> None:
    """Puts :data:`WRITES`, or another flow under its name, among the workspace's own flows."""
    flow = workspace / "flows" / "writes"
    flow.mkdir(parents=True)
    (flow / "__init__.py").write_text(source)
    from tests.support.doubles_core import declare

    declare(flow, source)


async def set_up_own_flow(pilot: Pilot[None]) -> None:
    """Names :data:`OWN` on `/flow`, loads it, gives it a dollar to spend, and saves it."""
    await opened(pilot)
    await typed(pilot, f"/flow {OWN}")
    await on(pilot, Flows)
    # Shown from its hmz.toml, with what loading it does said beside the key.
    await wrapped(pilot, trail("/flow", OWN), "outside the sandbox")
    await pilot.press("enter")
    await shows(pilot, trail("/flow", OWN), "an epic needs one")
    await gives_a_budget(pilot)
    await leaves(pilot)
    await shows(pilot, f"Flow set up; `/flow {OWN} <task>` starts it.")


async def gives_a_budget(pilot: Pilot[None]) -> None:
    """Gives the flow open in `/flow` a dollar to spend, every flow needing a budget."""
    await opens(pilot, "\x1ebudget")
    await on(pilot, Configures)
    await opens(pilot, "cost")
    await pilot.press(
        "1", "enter", "tab", "enter"
    )  # a dollar, then the button that sets it
    await on(pilot, Flows)


def nothing_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A `PATH` with no coding agent on it, and a directory of the test's own to work in.

    Args:
      tmp_path: The test's own directory.
      monkeypatch: What puts everything back afterwards.

    Returns:
      The workspace, which is the working directory from here on.
    """
    monkeypatch.setenv("PATH", daemons.path(os.defpath))
    Chats().install(monkeypatch)
    return _workspace(tmp_path, monkeypatch)


def _workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-home"))
    monkeypatch.chdir(workspace)
    return workspace


def _logged(workspace: Path, name: str) -> list[Any]:
    kept = workspace / ".stand-in" / name
    if not kept.exists():
        return []
    return [json.loads(line) for line in kept.read_text().splitlines()]


def started(workspace: Path) -> list[list[str]]:
    """The arguments of every stand-in started for a turn, oldest first.

    Not those started to be asked what they run, which is a question rather than a turn.
    """
    return [
        [str(one) for one in argv]
        for argv in _logged(workspace, "started.jsonl")
        if "--model" in argv
    ]


def heard(workspace: Path) -> list[str]:
    """Everything the stand-ins were told, oldest first."""
    return [str(one) for one in _logged(workspace, "heard.jsonl")]


def trail(*steps: str) -> str:
    """Where a sheet says it is, as the line across the top of it spells that."""
    return " \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} ".join(steps)


def screen(app: App[Any]) -> str:
    """Everything on the screen now, as plain text, one terminal row per line.

    What `App.export_screenshot` draws, its title under the first row, without a picture made of it:
    a test looks here every few hundredths of a second, and would have a core busy with drawing.
    """
    drawn: list[str] = []
    # Both as export_screenshot does, which has no other way either.
    shown: Any = app
    compositor = shown.screen._compositor  # noqa: SLF001
    behind = shown._background_screens  # noqa: SLF001
    update = compositor.render_update(full=True, screen_stack=behind)
    assert isinstance(update, LayoutUpdate)
    for row, strips in enumerate(update.strips):
        line, column = "", 0
        for text, _, control in chain.from_iterable(strips):
            if control:
                continue
            if text.strip(" "):
                line = line.ljust(column) + text
            column += cell_len(text)
        drawn.append(line.replace("\xa0", " ").rstrip())
        if row == 0:
            drawn.append(" " * (app.size.width // 2 + 1) + app.title)
    return "\n".join(one for one in drawn if one)


def status(drawn: str) -> str:
    """The status line of a screen read by :func:`screen`: the row under the prompt's lower rule.

    Under it are the keys, on as many rows as they take, so it is found from the rule and not
    counted from the bottom.
    """
    lines = drawn.splitlines()
    ruled = [at for at, line in enumerate(lines) if line.strip().startswith("────")]
    return lines[ruled[-1] + 1]


async def until(pilot: Pilot[None], ready: Callable[[], bool], what: str) -> None:
    """Pumps the interface until `ready` holds, and fails the test if it never does.

    Args:
      pilot: What drives the interface.
      ready: What is being waited for.
      what: What it is, for the failure.
    """
    deadline = time.monotonic() + PATIENCE
    while not ready():
        if time.monotonic() > deadline:
            raise AssertionError(f"gave up waiting for {what}")
        await pilot.pause()
        await asyncio.sleep(0.02)


async def ended(pilot: Pilot[None], turns: int) -> None:
    """Waits until so many turns of the conversation on the screen have ended.

    By the line each closes with. What the agent said is drawn before that, and the status
    line, drawn anew every half a second, may not have left the `◉ Done` of the turn before:
    it says that a turn is over only of the first one of a conversation.

    Args:
      pilot: What drives the interface.
      turns: How many, all of them on the screen.
    """
    app = _app(pilot)
    await until(
        pilot,
        lambda: screen(app).count(" Worked for ") >= turns,
        f"{turns} turns to end",
    )


async def worked(pilot: Pilot[None], group: str) -> None:
    """Pumps the interface until no worker of one group is left going: what it reads, read.

    Args:
      pilot: What drives the interface.
      group: The group, as the workers are started in it.
    """
    app = _app(pilot)
    await until(
        pilot,
        lambda: (
            not any(one.group == group and not one.is_finished for one in app.workers)
        ),
        f"the {group} workers",
    )
    await pilot.pause()


def busy_as_it_opens(
    monkeypatch: pytest.MonkeyPatch, sheet: type[Sheet[Any]], group: str
) -> None:
    """Has the interface take nothing up from when a sheet is mounted until it has been read.

    As a slow machine does: keys, and a focus asked for with `focus()`, wait in the
    interface's own queue, while the sheet and what it reads go on.

    Args:
      monkeypatch: What puts it back.
      sheet: The sheet, which has no `on_mount` of its own.
      group: The group of the workers it reads with.
    """
    assert "on_mount" not in vars(sheet)

    def mounted(one: Sheet[Any]) -> None:
        app = one.app  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
        assert isinstance(app, Humanize)

        def reading() -> bool:
            return any(w.group == group and not w.is_finished for w in app.workers)

        async def busy() -> None:
            deadline = time.monotonic() + PATIENCE
            for begun in (True, False):
                while reading() is not begun:
                    assert time.monotonic() < deadline, f"the {group} workers"
                    await asyncio.sleep(0)

        app.call_later(busy)

    # Beside the one every sheet has, which Textual calls after it.
    monkeypatch.setattr(sheet, "on_mount", mounted, raising=False)


async def shows(pilot: Pilot[None], *texts: str) -> str:
    """Waits until the screen shows every one of `texts`, and answers what it shows.

    Args:
      pilot: What drives the interface.
      texts: What has to be on the screen.

    Returns:
      The screen, as :func:`screen` reads it.
    """
    app = _app(pilot)
    try:
        await until(pilot, lambda: all(one in screen(app) for one in texts), "it")
    except AssertionError:
        raise AssertionError(
            f"gave up waiting for {texts!r} on a screen showing:\n{screen(app)}"
        ) from None
    return screen(app)


def contains_wrapped(drawn: str, *texts: str) -> bool:
    """Whether every text is present across the screen's row boundaries."""
    rows = "\n".join(line.strip(" │┃") for line in drawn.splitlines())
    for text in texts:
        pattern = "".join(
            r"\s+" if part.isspace() else r"\n?".join(map(re.escape, part))
            for part in re.split(r"(\s+)", text)
        )
        if re.search(pattern, rows) is None:
            return False
    return True


async def wrapped(pilot: Pilot[None], *texts: str) -> None:
    """Waits for visible text that can wrap between words or within a long word.

    Args:
      pilot: What drives the interface.
      texts: The text to match, with whitespace between words and folds within words.
    """
    app = _app(pilot)
    try:
        await until(pilot, lambda: contains_wrapped(screen(app), *texts), "it")
    except AssertionError:
        raise AssertionError(
            f"gave up waiting for {texts!r} on a screen showing:\n{screen(app)}"
        ) from None


async def opened(pilot: Pilot[None], runs: str = RUNS) -> None:
    """Waits until the interface has asked the stand-in what it runs, and is set up on it.

    It never asks whether crash reports may be sent: a test's settings say so already. Where it
    does, the daemon has not read them, and nothing after is worth waiting for.
    """
    app, asks = _app(pilot), "Send error reports"
    await until(pilot, lambda: any(one in screen(app) for one in (runs, asks)), runs)
    assert asks not in screen(app), "the daemon has not read this home's settings"
    await shows(pilot, runs)


async def typed(pilot: Pilot[None], line: str) -> None:
    """Types one line at whatever has the focus, and presses enter.

    Args:
      pilot: What drives the interface.
      line: What to type.
    """
    await pilot.press(*line, "enter")
    await pilot.pause()


async def on[T](pilot: Pilot[None], sheet: type[T]) -> T:
    """Waits until the screen on top is a `sheet`, and answers it."""
    app = _app(pilot)
    await until(pilot, lambda: isinstance(app.screen, sheet), sheet.__name__)
    await pilot.pause()
    held = app.screen
    assert isinstance(held, sheet)
    return held


def rows(app: Humanize, listing: str = "#choices") -> list[str]:
    """The ids of the rows a list on the screen on top holds, in order.

    Args:
      app: The interface.
      listing: The list, as a selector: the rows of a sheet -- the flows, the pages, the
        fields -- unless it says otherwise.
    """
    held = app.screen.query_one(listing, OptionList)
    return [str(one.id).removeprefix("=") for one in held.options]


async def onto(pilot: Pilot[None], row: str, listing: str = "#choices") -> None:
    """Walks the cursor of a list on the screen on top on to one row, with the arrow keys.

    Once the list holds the row: a page a worker draws, as a flow's own page is drawn after
    enter on the flow, lists its rows a moment after the key that asked for it.

    Args:
      pilot: What drives the interface.
      row: The row, by its id.
      listing: The list, as a selector: the rows of a sheet unless it says otherwise.
    """
    app = _app(pilot)
    await until(pilot, lambda: row in rows(app, listing), f"the row {row!r}")
    listed = app.screen.query_one(listing, OptionList)
    ids = rows(app, listing)
    at = ids.index(row)
    for _ in range(len(ids) + 1):
        if listed.highlighted == at:
            return
        await pilot.press("down" if (listed.highlighted or 0) < at else "up")
    assert listed.highlighted == at, f"the cursor never reached {row!r}"


async def opens(pilot: Pilot[None], row: str) -> None:
    """Walks on to one row of the sheet on top, and presses enter on it."""
    await onto(pilot, row)
    await pilot.press("enter")
    await pilot.pause()


async def picks(pilot: Pilot[None], row: str, value: str) -> None:
    """Drops the values of one row under it, and picks one of them with the keys.

    Args:
      pilot: What drives the interface.
      row: The row, by its id.
      value: The value, by what picking it answers with.
    """
    app = _app(pilot)
    await opens(pilot, row)
    dropped = await on(pilot, Dropdown)
    listing = dropped.query_one(OptionList)
    at = [str(one.id) for one in listing.options].index(f"={value}")
    for _ in range(len(listing.options) + 1):
        if listing.highlighted == at:
            break
        await pilot.press("down" if (listing.highlighted or 0) < at else "up")
    assert listing.highlighted == at, f"the cursor never reached {value!r}"
    await pilot.press("enter")
    await until(pilot, lambda: app.screen is not dropped, "the list to close")


async def leaves(pilot: Pilot[None], *, saving: bool = True) -> None:
    """Presses esc until every sheet is closed, saving or dropping what they hold when asked.

    For as long as anything here waits, not a number of times: a sheet that saves what it
    holds closes only once the save has finished, which a busy machine takes its time over.

    Args:
      pilot: What drives the interface.
      saving: Whether to answer the question about unsaved changes with save.
    """
    app = _app(pilot)
    deadline = time.monotonic() + PATIENCE
    while len(app.screen_stack) > 1:
        if time.monotonic() > deadline:
            raise AssertionError(f"could not leave a screen showing:\n{screen(app)}")
        if isinstance(app.screen, Confirms):
            await pilot.press(*(("enter",) if saving else ("down", "enter")))
        else:
            await pilot.press("escape")
        await pilot.pause()


def _app(pilot: Pilot[None]) -> Humanize:
    app = pilot.app
    assert isinstance(app, Humanize)
    return app


#: What a `!` command run for a stand-in chat prints.
PRINTED = "file.txt"


class Chats:
    """The daemon's chats (`chat.*`), as the interface asks them.

    Every call goes on to the daemon of the test, as it would have; this keeps what was asked,
    and can hold a `chat.start` back (and refuse it once let go).

    Attributes:
      asked: Every call made, as `(method, params)`, oldest first.
      starting: What holds a `chat.start` until it is set, where it is not None: however long
        that is, so that a slow machine sees it held as long as the test does.
      only: The first message of the one start that is held, or "" for every one.
      refusing: Whether a held start is refused once let go.
    """

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.starting: threading.Event | None = None
        self.refusing = False
        self.only = ""

    def install(self, monkeypatch: pytest.MonkeyPatch) -> Chats:
        """Watches every `chat.*` the interface asks from here on."""
        # The interface's one way to the daemon's chats, named rather than reached into.
        real = inspect.getattr_static(Humanize, "_chat_asked")

        # A function rather than this bound method, so that the interface is handed to it.
        def asked(
            app: Humanize,
            request: dict[str, Any],
            afar: tuple[str, str] | None = None,
        ) -> dict[str, Any]:
            said = dict(request)
            method = str(said.pop("do"))
            self.asked.append((method, said))
            if (
                method == "chat.start"
                and self.starting is not None
                and self.only in ("", said["task"])
            ):
                self.starting.wait()
                if self.refusing:
                    raise RuntimeError("no room to start")
            return real(app, request, afar)

        monkeypatch.setattr(Humanize, "_chat_asked", asked)
        return self

    def started(self) -> list[dict[str, Any]]:
        """What each `chat.start` was asked with, oldest first."""
        return [said for method, said in self.asked if method == "chat.start"]


def tell(app: Humanize, message: dict[str, Any]) -> None:
    """Tells the interface one record of the runs, as its link would have handed it over.

    For a record the host of this checkout does not say yet, or a moment a test needs exactly:
    a question asked as a form, pending, answered.
    """
    # The interface's one way in for what the runs say, named rather than reached into.
    inspect.getattr_static(Humanize, "_told")(app, message)


class Answers:
    """The answers the interface sends (`epic.answer`), kept, and refused where a test says.

    Every other call goes on to the daemon of the test as it would have.

    Attributes:
      sent: What each answer was sent with -- `question`, and `value` or `text` -- oldest
        first.
      refusing: What the host refuses an answer with: `{path, message}` apiece, or none to
        take it.
    """

    def __init__(
        self, refusing: Callable[[dict[str, Any]], list[dict[str, Any]]]
    ) -> None:
        self.sent: list[dict[str, Any]] = []
        self.refusing = refusing

    def install(self, monkeypatch: pytest.MonkeyPatch) -> Answers:
        """Watches every answer the interface sends from here on."""
        from hmz.sdk import Refused
        from hmz.sdk.frontend import Link

        real = Link.asked

        def asked(
            link: Link, said: dict[str, Any], *, seconds: float | None = None
        ) -> dict[str, Any]:
            if said.get("do") != "answer":
                return real(link, said, seconds=seconds)
            sent = {key: value for key, value in said.items() if key != "do"}
            self.sent.append(sent)
            if errors := self.refusing(sent):
                raise Refused(
                    f"the answer does not fit: {errors[0]['message']}",
                    code=400,
                    data={"errors": errors},
                )
            return {"ok": True}

        monkeypatch.setattr(Link, "asked", asked)
        return self
