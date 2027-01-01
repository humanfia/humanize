"""A harness driver's process driving a CLI, over the wire: stand-ins on PATH, started for real."""

from __future__ import annotations

import json
import sys
import time
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from tests.support import doubles_agents, doubles_core

from ..support.harness_owner import BUILTIN, ROOT, Owner
from ..support.harness_programs import TOOLS, fault, runs, standing_alone, starting
from ..support.harness_talk import Talk, agent, homed, opening, placement

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


def claude(**over: Any) -> dict[str, Any]:
    return agent(harness="claude", model=doubles_core.MODEL, effort="low", **over)


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = doubles_core.install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir()
    return project


@pytest.fixture
def owner(work: Path, tmp_path: Path) -> Iterator[Owner]:
    del work
    with starting(Owner(BUILTIN / "claude"), tmp_path) as one:
        yield one


@pytest.fixture
def itself(work: Path, tmp_path: Path) -> Iterator[Owner]:
    """One whose driver starts Claude Code itself."""
    del work
    with Owner(standing_alone("claude", tmp_path)) as one:
        yield one


def test_claude_takes_turn_after_turn_in_one_conversation(
    owner: Owner, work: Path, tmp_path: Path
) -> None:
    talk = Talk(owner, work, agent=claude())
    first = talk.turn(prompt="one")
    assert (first["text"], first["model"]) == ("did: one", doubles_core.MODEL)
    assert talk.turn(prompt="two")["text"] == "did: two"
    (start,) = doubles_core.started(tmp_path)
    (named,) = {one["conversation"] for one in owner.of("session.record")}
    assert named == start["session"]
    # Each turn is billed its own, of a CLI that says what the session came to.
    for turn in ("s1-t1", "s1-t2"):
        last = owner.of("turn.usage", turn_id=turn)[-1]
        kinds = last["models"][doubles_core.MODEL]["kinds"]
        assert (kinds["input"], kinds["output"]) == (10, doubles_core.TOKENS)
        assert (last["counting"], last["billing"]) == ("exact", "subscribed")


def test_a_failed_attempt_is_one_attempt_and_the_next_resumes(
    owner: Owner, work: Path, tmp_path: Path
) -> None:
    talk = Talk(owner, work, agent=claude())
    talk.turn(prompt="one")
    why = talk.start(prompt="fail: API Error: 529 overloaded").refused()
    assert (why.kind, why.data["fault"]) == ("HarnessThrottled", "throttled")
    assert len(doubles_core.started(tmp_path)) == 1
    assert talk.turn(prompt="two", onward=True)["text"] == "did: two"
    first, again = doubles_core.started(tmp_path)
    assert "--resume" in again["argv"]
    assert again["session"] == first["session"]


def test_the_work_of_a_first_turn_cut_down_is_gone_on_with(
    owner: Owner, work: Path, tmp_path: Path
) -> None:
    talk = Talk(owner, work, agent=claude())
    answered = {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "text", "text": "half"}]},
    }
    logs = f"{tmp_path}/claude/projects/*/*.jsonl"
    dies = (
        f"echo '{json.dumps(answered)}' >> $(ls -t {logs} | head -n 1); kill -9 $PPID"
    )
    ran = json.dumps([["/bin/sh", "-c", dies]])
    why = talk.start(prompt=f"run: {ran}").refused()
    assert (why.kind, why.data["fault"]) == ("HarnessKilled", "killed")
    assert talk.turn(prompt="go on")["text"] == "did: go on"
    first, again = doubles_core.started(tmp_path)
    assert again["session"] == first["session"]
    # The same prompt again is a retry, which holds what the agent has done about it.
    third = Talk(owner, work, "s3", agent=claude())
    third.start(prompt=f"run: {ran}").refused()
    said = third.turn(prompt=f"run: {ran}", onward=True)["text"]
    assert said.startswith("did: Your last reply was cut off")
    # And one that left nothing to go on with is started afresh.
    other = Talk(owner, work, "s2", agent=claude())
    other.start(prompt="fail: nothing done").refused()
    assert other.turn(prompt="again")["text"] == "did: again"
    *_, one, two = doubles_core.started(tmp_path)
    assert one["session"] != two["session"]


def _dies(tmp_path: Path, once: Path) -> str:
    """What kills Claude Code once it has answered in part, and the next time says `again`."""
    answered = {
        "type": "assistant",
        "uuid": "half-an-answer",
        "message": {"role": "assistant", "content": [{"type": "text", "text": "half"}]},
    }
    logs = f"{tmp_path}/claude/projects/*/*.jsonl"
    return (
        f"test -e {once} && exec echo again; touch {once};"
        f"echo '{json.dumps(answered)}' >> $(ls -t {logs} | head -n 1);"
        " kill -9 $PPID"
    )


def test_a_new_turn_says_its_prompt_whatever_the_one_before_it_said(
    owner: Owner, work: Path, tmp_path: Path
) -> None:
    talk = Talk(owner, work, agent=claude())
    dies = _dies(tmp_path, tmp_path / "once")
    prompt = f"run: {json.dumps([['/bin/sh', '-c', dies]])}"
    assert talk.start(prompt=prompt).refused().kind == "HarnessKilled"
    assert json.loads(talk.turn(prompt=prompt)["text"]) == [[0, "again\n", ""]]
    first, again = doubles_core.started(tmp_path)
    assert again["session"] == first["session"]


@pytest.mark.parametrize("fails", ["before it is asked", "as it is asked"])
def test_a_new_turn_not_said_yet_is_said_as_it_is_tried_again(
    work: Path, tmp_path: Path, fails: str
) -> None:
    once, gone = tmp_path / "once", tmp_path / "gone"
    before = (
        "import pathlib\n"
        "from hmz.drivers.harnessdriving import turn\n"
        "from hmz.drivers.harnessdriving.faults import told\n"
        "crossed = turn.crossed\n"
        "def reads(*asked):\n"
        f"    if pathlib.Path({str(gone)!r}).exists():\n"
        "        raise told('HarnessDropped', 'the machine is away')\n"
        "    crossed(*asked)\n"
        "turn.crossed = reads\n"
    )
    prompt = f"run: {json.dumps([['/bin/sh', '-c', _dies(tmp_path, once)]])}"
    with starting(Owner(BUILTIN / "claude", before=before), tmp_path) as owner:
        talk = Talk(owner, work, agent=claude())
        assert talk.start(prompt=prompt).refused().kind == "HarnessKilled"
        if fails == "before it is asked":
            gone.touch()
            assert talk.start(prompt=prompt).refused().kind == "HarnessDropped"
            gone.unlink()
        else:
            asked = talk.start(prompt=prompt, effort="no-such")
            assert asked.refused().kind == "HarnessMissing"
        said = talk.turn(prompt=prompt, onward=True)["text"]
        assert json.loads(said) == [[0, "again\n", ""]]


def test_a_new_turn_claude_never_wrote_down_is_said_again(
    owner: Owner, work: Path, tmp_path: Path
) -> None:
    talk = Talk(owner, work, agent=claude())
    once, twice = tmp_path / "once", tmp_path / "twice"
    # Killed as it had said who it is and written nothing down of what it was asked.
    lost = (
        f"if test -e {once} && ! test -e {twice}; then touch {twice};"
        f" sed -i '$d' $(ls -t {tmp_path}/claude/projects/*/*.jsonl | head -n 1);"
        " kill -9 $PPID; exit; fi;"
    )
    prompt = f"run: {json.dumps([['/bin/sh', '-c', lost + _dies(tmp_path, once)]])}"
    assert talk.start(prompt=prompt).refused().kind == "HarnessKilled"
    assert talk.start(prompt=prompt).refused().kind == "HarnessKilled"
    said = talk.turn(prompt=prompt, onward=True)["text"]
    assert json.loads(said) == [[0, "again\n", ""]]


def test_a_new_turn_claude_has_worked_on_is_not_said_again(
    owner: Owner, work: Path, tmp_path: Path
) -> None:
    talk = Talk(owner, work, agent=claude())
    ran = tmp_path / "ran"
    answered = {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "text", "text": "half"}]},
    }
    # Killed each time it is asked, with an answer of that time written down.
    said = json.dumps({"uuid": "answer-$n", **answered}).replace('"', '\\"')
    dies = (
        f"echo x >> {ran}; n=$(grep -c x {ran});"
        f' echo "{said}" >> $(ls -t {tmp_path}/claude/projects/*/*.jsonl | head -n 1);'
        " kill -9 $PPID"
    )
    prompt = f"run: {json.dumps([['/bin/sh', '-c', dies]])}"
    assert talk.start(prompt=prompt).refused().kind == "HarnessKilled"
    assert talk.start(prompt=prompt).refused().kind == "HarnessKilled"
    said = talk.turn(prompt=prompt, onward=True)["text"]
    assert said.startswith("did: Your last reply was cut off")
    assert ran.read_text() == "x\nx\n"
    assert len({one["session"] for one in doubles_core.started(tmp_path)}) == 1


@pytest.mark.parametrize("preset", ["danger-full-access", "workspace-write"])
def test_the_process_of_a_cli_the_controller_started_is_told(
    itself: Owner,
    work: Path,
    tmp_path: Path,
    request: pytest.FixtureRequest,
    preset: str,
) -> None:
    """Of each turn, before its answer, of a CLI held open over them too."""
    if preset == "danger-full-access":
        # Held to nothing, it is started by the controller only to be supervised, which keeps its
        # sessions in the run: where nothing can supervise it, it is the driver's own.
        request.getfixturevalue("supervised")
    owner, sessions = itself, tmp_path / "sessions"
    sessions.mkdir()
    grant = {"preset": preset, "network": True}
    talk = Talk(owner, work, agent=claude(), sessions=str(sessions), permission=grant)
    for turn in ("s1-t1", "s1-t2"):
        done = work / turn
        waits = f"until test -e {done}; do sleep 0.0625; done"
        going = talk.start(prompt=f"run: {json.dumps([['/bin/sh', '-c', waits]])}")
        try:
            owner.waits(lambda turn=turn: owner.of("turn.process", turn_id=turn))
            (told,) = owner.of("turn.process", turn_id=turn)
            assert told["session_id"] == "s1"
            cli = psutil.Process(told["pid"])
            # Whatever a fence puts between them, the agent's programs are under it.
            owner.waits(
                lambda cli=cli, done=done: any(
                    str(done) in " ".join(one.cmdline())
                    for one in cli.children(recursive=True)
                )
            )
            assert owner.process.pid not in {one.pid for one in cli.parents()}
        finally:
            done.touch()
        going.result()
        assert owner.of("turn.process", turn_id=turn) == [told]


@pytest.mark.parametrize("starts", ["owner", "itself"])
def test_the_process_of_a_cli_its_driver_started_is_not_told(
    work: Path, request: pytest.FixtureRequest, starts: str
) -> None:
    """Nor is one its owner started, who knows it."""
    owner: Owner = request.getfixturevalue(starts)
    talk = Talk(owner, work, agent=claude())
    assert talk.turn(prompt="one")["text"] == "did: one"
    assert owner.of("turn.process") == []


def test_a_session_moved_to_other_variables_is_fenced_for_them(
    itself: Owner, work: Path
) -> None:
    """Of a driver that starts its own CLI, by what a flow sets where that runs.

    One whose owner starts it is let through to the hosts of its account, or of this machine.
    """
    owner = itself

    def there(name: str) -> dict[str, Any]:
        said = {"ANTHROPIC_BASE_URL": f"https://{name}.example"}
        return placement(work, harness={"kind": "auto", "env_vars": said})

    closed = {"preset": "workspace-write", "network": False}
    asked = opening(work, agent=claude(), permission=closed, placement=there("one"))
    owner.call("session.open", **asked)

    def fence() -> str:
        return json.dumps(owner.call("session.fence", session_id="s1"))

    assert "one.example" in fence()
    moved = owner.call("session.move", session_id="s1", placement=there("two"))
    assert moved == {"renamed": False}
    assert "two.example" in fence()
    assert "one.example" not in fence()


def test_a_first_turn_interrupted_is_gone_on_with(
    owner: Owner, work: Path, tmp_path: Path
) -> None:
    talk = Talk(owner, work, agent=claude())
    going = talk.start(prompt='run: [["/bin/sleep", "60"]]')
    owner.waits(lambda: owner.of("session.record"))
    going.cancel()
    assert going.refused().kind == "Cancelled"
    assert talk.turn(prompt="go on", onward=True)["text"] == "did: go on"
    first, again = doubles_core.started(tmp_path)
    assert again["session"] == first["session"]


def test_a_tool_of_the_flow_s_is_called_by_claude(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-016: of the server its owner names, which asks that owner itself."""
    serves = [sys.executable, "-c", TOOLS, "count"]
    takes = {"type": "object", "properties": {"n": {"type": "integer"}}}
    talk = Talk(
        owner,
        work,
        agent=claude(),
        tools=[{"name": "count", "about": "Counts.", "takes": takes}],
        runs=runs(work.parent, cwd=str(work), tools=serves),
    )
    landed = talk.turn(prompt='tool: count {"n": 4}')
    assert landed["text"] == 'tools: count; said: {"n": 4}'
    assert not owner.of("tool.invoke")


def test_tools_and_commands_are_called_through_a_driver_that_starts_its_cli_itself(
    itself: Owner, work: Path
) -> None:
    """REQ-HRNDRV-016."""
    owner = itself
    owner.on["tool.invoke"] = lambda params: {
        "text": "n=" + str(params["call"]["arguments"]["n"]),
        "failed": False,
    }
    takes = {"type": "object", "properties": {"n": {"type": "integer"}}}
    talk = Talk(
        owner,
        work,
        agent=claude(),
        tools=[{"name": "count", "about": "Counts.", "takes": takes}],
        clis=["tix"],
    )
    landed = talk.turn(prompt='tool: count {"n": 4}')
    assert landed["text"] == "tools: count; said: n=4"
    owner.on["tool.invoke"] = lambda params: {
        "code": 2,
        "out": "|".join(params["call"]["argv"]),
        "err": "",
    }
    ran = talk.turn(prompt='run: [["tix", "a b", "c"]]')
    assert json.loads(ran["text"]) == [[2, "a b|c", ""]]


def test_a_conversation_kept_is_carried_on_in_a_later_run(
    work: Path, tmp_path: Path
) -> None:
    run = tmp_path / "run"
    with starting(Owner(BUILTIN / "claude"), tmp_path) as owner:
        talk = Talk(owner, work, agent=claude(), sessions=str(run))
        kept_early = owner.refused("session.keep", session_id="s1", sessions=str(run))
        assert kept_early.kind == "SessionError"
        talk.turn(prompt="one")
        kept = owner.call("session.keep", session_id="s1", sessions=str(run))
        assert kept["harness"] == "claude"
        assert talk.turn(prompt="two")["text"] == "did: two"
    with starting(Owner(BUILTIN / "claude"), tmp_path) as owner:
        later = Talk(owner, work, agent=claude(), carry_on=kept)
        assert later.turn(prompt="three")["text"] == "did: three"
        (named,) = {one["conversation"] for one in owner.of("session.record")}
        assert named != kept["id"]
        gone = {**kept, "at": str(tmp_path / "nowhere")}
        why = owner.refused(
            "session.open", **opening(work, "s2", agent=claude(), carry_on=gone)
        )
        assert why.kind == "SessionError"


def test_a_variable_changed_reaches_the_cli_the_next_turn_starts(
    owner: Owner, work: Path, tmp_path: Path
) -> None:
    talk = Talk(owner, work, agent=claude())
    shows = 'run: [["/bin/sh", "-c", "echo $HARNESS_SAYS"]]'
    assert json.loads(talk.turn(prompt=shows)["text"])[0][1] == "\n"
    harness = {"kind": "auto", "env_vars": {"HARNESS_SAYS": "hello"}}
    there = placement(work, harness=harness)
    moved = owner.call("session.move", session_id="s1", placement=there)
    assert moved == {"renamed": False}
    assert json.loads(talk.turn(prompt=shows, onward=True)["text"])[0][1] == "hello\n"
    first, again = doubles_core.started(tmp_path)
    assert first["session"] == again["session"]


def test_the_end_of_input_leaves_no_cli_running(itself: Owner, work: Path) -> None:
    """Of those the driver started; its owner's are its owner's to end."""
    owner = itself
    talk = Talk(owner, work, agent=claude())
    talk.start(prompt='run: [["/bin/sleep", "60"]]')
    host = psutil.Process(owner.process.pid)

    def sleeping() -> list[psutil.Process]:
        return [
            one
            for one in host.children(recursive=True)
            if one.name() == "sleep" and one.is_running()
        ]

    owner.waits(sleeping)
    (asleep,) = sleeping()
    started = [*host.children(recursive=True)]
    before = time.monotonic()
    assert owner.ends() == 0
    assert time.monotonic() - before < 40
    _, alive = psutil.wait_procs([asleep, *started], timeout=5)
    assert not alive
    assert not owner.wrong


# ----------------------------------------------------------------------- the other shapes


def test_codex_app_server_over_the_wire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = doubles_agents.standins(tmp_path, monkeypatch)
    held.install("codex", doubles_agents.CODEX)
    work = tmp_path / "project"
    work.mkdir()
    codex = agent(harness="codex", model="gpt-5.6-sol", effort="low")
    with starting(Owner(BUILTIN / "codex"), tmp_path) as owner:
        talk = Talk(owner, work, agent=codex)
        assert talk.turn(prompt="hello")["text"]
        assert owner.of("turn.usage", turn_id="s1-t1")[-1]["models"]
        failed = talk.start(prompt="unfinished").refused()
        assert "it could not finish" in failed.message
        going = talk.start(prompt="hang")
        with pytest.raises(TimeoutError):
            going.result(timeout=1)
        going.cancel()
        assert going.refused().kind == "Cancelled"
        crashed = talk.start(prompt="crash").refused()
        assert crashed.kind != "Cancelled"
        assert talk.turn(prompt="again", onward=True)["text"]


def test_grok_is_refused_elsewhere_where_its_memory_is_kept_out_only_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the words of a harness that cannot run where it was asked to."""
    doubles_agents.standins(tmp_path, monkeypatch)
    grok = agent(harness="grok", model="grok-4.6", effort="high", memory=False)
    on: dict[str, Any] = {"kind": "env", "on": None, "env_vars": {}}
    with starting(Owner(BUILTIN / "grok"), tmp_path) as owner:
        refused = owner.refused(
            "session.open",
            **opening(
                tmp_path,
                agent=grok,
                placement=placement(tmp_path, harness=on),
                runs=runs(tmp_path, where="there", given=None),
            ),
        )
    assert refused.kind == "UnsupportedOperation"
    assert refused.message == (
        "local: grok's harness cannot run where harness_env (env) says: grok keeps its own "
        "memory out of a turn only where this machine starts it; pass no harness_env, or a "
        "LocalEnv"
    )


@pytest.mark.parametrize(
    ("package", "harness", "model", "refused"),
    [
        ("acp", "my-agent", "default", "process.start"),
        ("agy", "agy", "gemini-3.8-pro-high", "process.start"),
        ("agy", "agy", "gemini-3.8-pro-high", "home.open"),
        ("cursor_agent", "cursor-agent", "composer-2.5", "process.start"),
        ("devin", "devin", "swe-2-1", "process.start"),
        ("grok", "grok", "grok-4.6", "process.start"),
    ],
)
def test_a_refusal_of_the_owner_reaches_the_flow_as_it_was_said(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    package: str,
    harness: str,
    model: str,
    refused: str,
) -> None:
    held = doubles_agents.standins(tmp_path, monkeypatch)
    held.install(harness, "sys.exit(9)")
    work = tmp_path / "project"
    work.mkdir()
    one = agent(harness=harness, model=model, effort="")
    if package == "acp":
        one["command"] = [harness]
    with starting(Owner(BUILTIN / package), tmp_path) as owner:
        talk = Talk(owner, work, agent=one)
        no = fault("HarnessSandboxed", f"no room, says {refused}", 403)
        owner.on[refused] = lambda _asked: no
        why = talk.start(prompt="hello").refused()
    assert (why.kind, why.message) == ("HarnessSandboxed", f"no room, says {refused}")
    assert owner.of(refused)
    assert not held.calls(harness)


def test_a_harness_that_starts_no_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = homed(tmp_path, monkeypatch)
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    asks = agent(harness="litellm", model="openai/stand-in", effort="")
    for held in doubles_agents.serving():
        gate = {
            "cli": "litellm",
            "name": "gate",
            "way": "openai-gateway",
            "env": {
                "LITELLM_GATEWAY_URL": held.url,
                "LITELLM_GATEWAY_KEY": "k",
                "LITELLM_GATEWAY_API": "openai",
            },
        }
        with starting(Owner(BUILTIN / "litellm"), tmp_path) as owner:
            talk = Talk(owner, work, agent={**asks, "account": gate})
            assert talk.turn(prompt="one")["text"] == "one"
            kinds = owner.of("turn.usage")[-1]["models"]["openai/stand-in"]["kinds"]
            assert kinds["output"] == 7
            fork = Talk(
                owner, work, "s2", agent={**asks, "account": gate}, fork_of="s1"
            )
            assert fork.turn(prompt="two")["text"] == "two"
            assert [one["content"] for one in held.asked[-1]["messages"]] == [
                "one",
                "one",
                "two",
            ]


def test_a_driver_written_for_format_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = doubles_agents.standins(tmp_path, monkeypatch)
    held.install(
        "echo-cli",
        """
args = sys.argv[1:]
said = sys.stdin.read()
note(said)
session = args[args.index("--resume") + 1] if "--resume" in args else "echo-0001"
out({"session": session, "answer": said.strip(), "tokens": 3})
""",
    )
    work = tmp_path / "project"
    work.mkdir()
    echo = ROOT / "tests" / "e2e" / "harnessdrivers" / "echo-cli"
    with Owner(echo) as owner:
        talk = Talk(owner, work, agent=agent(harness="echo-cli", model="echo-small"))
        assert talk.turn(prompt="one")["text"] == "one"
        assert talk.turn(prompt="two")["text"] == "two"
        (named,) = {one["conversation"] for one in owner.of("session.record")}
        assert named == "echo-0001"
        # What its manifest does not name it has not.
        goal = talk.start(prompt="goal", goal=True).refused()
        assert goal.kind == "UnsupportedOperation"
        steer = {"session_id": "s1", "turn_id": "s1-t2", "text": "x"}
        assert owner.refused("turn.steer", **steer).kind == "UnsupportedOperation"
        assert held.said("echo-cli") == ["one", "two"]


@pytest.mark.parametrize("harness", ["dsh", "litellm"])
def test_a_request_its_model_refuses_is_told_of_by_the_answer_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness: str
) -> None:
    """Its engine shows the failure as an event too, which is no kind of one."""
    work = homed(tmp_path, monkeypatch)
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "dsh"))
    monkeypatch.setenv("DSH_AGENTS_HOME", str(tmp_path / "agents"))
    model = "openai/stand-in" if harness == "litellm" else "deepseek-stand-in"
    effort = "" if harness == "litellm" else "high"
    for endpoint in doubles_agents.serving():
        monkeypatch.setenv("OPENAI_BASE_URL", endpoint.url)
        monkeypatch.setenv("OPENAI_API_BASE", endpoint.url)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-stand-in")
        monkeypatch.setenv("DEEPSEEK_BASE_URL", endpoint.url)
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-stand-in")
        with starting(Owner(BUILTIN / harness), tmp_path) as owner:
            asked = agent(harness=harness, model=model, effort=effort)
            talk = Talk(owner, work, agent=asked)
            why = talk.start(prompt="unfinished").refused()
            assert "it could not finish" in why.message
            # All of them are held to the document as they come.
            assert "failed" not in {kind for kind, _ in owner.events("s1-t1")}
            assert talk.turn(prompt="hello")["text"] == "hello"
            assert ("text", "hello") in owner.events("s1-t2")


def test_an_opencode_that_cannot_be_asked_fails_the_turn_and_not_the_chat(
    work: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Broken or gone once its session is open."""
    bare = tmp_path / "bare"
    bare.mkdir()
    monkeypatch.setenv("PATH", f"{bare}:/usr/bin:/bin")
    program = bare / "opencode"
    program.write_text("#!/bin/sh\necho disk full >&2\nexit 3\n")
    program.chmod(0o755)
    with starting(Owner(BUILTIN / "opencode"), tmp_path) as owner:
        talk = Talk(
            owner, work, agent=agent(harness="opencode", model="vendor/m", effort="")
        )

        # Refused, not answered with the built-ins alone: what the owner had listed then stands.
        asked = owner.refused("session.natives", session_id="s1")
        broken = talk.start(prompt="not sent").refused()
        program.unlink()
        owner.refused("session.natives", session_id="s1")
        gone = talk.start(prompt="not sent").refused()
    assert "disk full" in str(asked)
    assert broken.data["returncode"] == 3
    assert "disk full" in str(broken)
    assert (gone.kind, gone.data["fault"]) == ("HarnessNotInstalled", "missing")
    assert gone.data["returncode"] == 127
    # `final` is what keeps the owner from trying another agent.
    assert "final" not in broken.data
    assert "final" not in gone.data
