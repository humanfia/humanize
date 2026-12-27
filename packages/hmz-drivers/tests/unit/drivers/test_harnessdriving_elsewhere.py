"""Where a session's harness is put, and what refuses it, for work on another machine.

No machine is reached and no CLI is started: whatever a machine would be asked is answered by a
turn of the controller's stood in for, and the harness is `tests/support/harnessdrivers/scripted`.
"""

from __future__ import annotations

import json
import signal
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor import backends, controller, crossing, harnessed
from hmz.coganchor import fence as coganchor_fence
from hmz.drivers._internal.hello import Plugin
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers.harnessdriving import params, placing
from hmz.drivers.harnessdriving.asking import Machines
from hmz.drivers.harnessdriving.served import Served
from hmz.drivers.harnessdriving.turn import Turn
from hmz.flows.wire import Fault
from tests.support.harness_here import (
    AFAR,
    AUTO,
    BOX,
    ENV,
    GPU,
    HERE,
    IN_MIRROR,
    NATIVE,
    SHADOW,
    Answer,
    Asking,
    Host,
    lacking,
    moves,
    refusal,
    runs,
    scripted,
    serving,
    there,
)
from tests.support.harness_owner import BUILTIN
from tests.support.harness_talk import homed, opening

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from hmz.drivers.harnessdriving.session import Session

FENCED = {"preset": "workspace-write", "network": True}


def always(said: object) -> Callable[..., object]:
    """What answers the same whatever it is asked."""

    def answers(*_: object, **__: object) -> object:
        return said

    return answers


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return scripted(tmp_path, monkeypatch)


@pytest.fixture
def grok(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Host]:
    homed(tmp_path, monkeypatch, "grok")
    with serving(BUILTIN / "grok", "grok") as one:
        yield one


@pytest.fixture
def host(package: Path) -> Iterator[Host]:
    with serving(package) as one:
        yield one


@pytest.fixture
def asking(monkeypatch: pytest.MonkeyPatch) -> Asking:
    ask = Asking()
    monkeypatch.setattr(controller.shared(), "start_turn", ask)
    return ask


# -------------------------------------------------------------------- asked for nothing


def test_the_cli_a_machine_has_is_driven_there_and_the_machine_asked_once(
    host: Host, asking: Asking
) -> None:
    """REQ-FLOW-004."""
    tool: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    one, two = host.opens(SHADOW), host.opens(SHADOW, tools=[tool])

    assert runs(one) == runs(two) == NATIVE
    assert len(asking.asked) == 1


def test_a_harness_is_here_where_the_machine_has_none(
    host: Host, asking: Asking
) -> None:
    """REQ-FLOW-004."""
    asking.returncode = 69

    assert runs(host.opens(SHADOW)) == IN_MIRROR


def test_a_harness_is_here_where_the_machine_cannot_fence(
    host: Host, asking: Asking, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-FLOW-004: a session held to nothing is driven there all the same."""
    # The machine this is on can, which a Mac cannot.
    monkeypatch.setattr("hmz.coganchor.fence.landlocked", always(said=True))
    monkeypatch.setattr("hmz.coganchor.check", always({}))
    monkeypatch.setattr("hmz.coganchor.paths.hello_fences", always(said=False))

    assert runs(host.opens(SHADOW, permission=FENCED)) == IN_MIRROR
    assert runs(host.opens(SHADOW)) == NATIVE


@pytest.mark.parametrize("hook", ["permission_request", "pre_tool_use"])
def test_a_harness_is_here_for_a_hook_that_gates_tools(
    host: Host, asking: Asking, hook: str
) -> None:
    """REQ-FLOW-004."""
    assert runs(host.opens(SHADOW, hooks=[hook])) == IN_MIRROR
    assert not asking.asked


@pytest.mark.parametrize(
    ("memory", "asked", "landed"),
    [
        (False, AUTO, IN_MIRROR),
        (True, AUTO, NATIVE),
        (False, ENV, None),
        (False, GPU, None),
    ],
)
def test_a_memory_kept_out_only_here_keeps_the_harness_here(
    host: Host, asking: Asking, memory: bool, asked: dict[str, Any], landed: Any
) -> None:
    kind: Any = host.served.driver().agent
    kind.forgets_afar = False
    try:
        agent = {**opening("/")["agent"], "memory": memory}
        if landed is not None:
            assert runs(host.opens(SHADOW, asked, agent=agent)) == landed
            return
        said = refusal(
            lambda: host.opens(SHADOW, asked, agent=agent), "UnsupportedOperation"
        )
        assert "keeps its own memory out" in said
    finally:
        del kind.forgets_afar


def test_a_session_held_to_a_fence_is_refused_where_its_runtime_cannot_fence(
    host: Host, asking: Asking
) -> None:
    unfenced = {"unfenced": True}

    said = refusal(
        lambda: host.opens(SHADOW, permission=FENCED, where=unfenced),
        "HarnessSandboxed",
    )

    assert said == (
        "ssh@[box]: scripted cannot be held to its permission there: that runtime says its "
        "machines cannot fence"
    )
    assert not asking.asked
    assert runs(host.opens(SHADOW, where=unfenced)) == NATIVE


# ----------------------------------------------------------------- asked for somewhere


@pytest.mark.parametrize(
    ("hook", "blocking", "remedy"),
    [
        (
            "pre_tool_use",
            True,
            "run the role in a LocalEnv or a local/PATH environment",
        ),
        ("permission_request", True, "pass harness_env=<a LocalEnv>"),
        ("pre_tool_use", False, "pass harness_env=<a LocalEnv>"),
    ],
)
def test_a_hook_that_gates_tools_refuses_a_harness_asked_to_run_on_its_env(
    host: Host, package: Path, hook: str, blocking: bool, remedy: str
) -> None:
    if not blocking:
        lacking(package, "blocking-pre-tool-use-hook")

    said = refusal(lambda: host.opens(BOX, ENV, hooks=[hook]), "UnsupportedOperation")

    assert "harness cannot run where harness_env (env) says" in said
    assert said.endswith(remedy)


def test_a_machine_without_the_cli_is_refused_where_it_was_asked_for(
    host: Host, asking: Asking
) -> None:
    """REQ-FLOW-005."""
    asking.returncode = 69

    said = refusal(lambda: host.opens(SHADOW, ENV), "HarnessNotInstalled")

    assert said.startswith(
        "ssh@[box]: scripted's harness cannot run where harness_env (env) says: "
    )
    assert "scripted is not installed on ssh@[box]" in said


@pytest.mark.parametrize(
    ("online", "needs"),
    [
        (
            True,
            "it needs Landlock ABI 3 and seccomp, or a bubblewrap that starts there;",
        ),
        (
            False,
            (
                "it needs Landlock ABI 4 and seccomp, or a bubblewrap that starts there "
                "with a network namespace of its own;"
            ),
        ),
    ],
)
def test_a_machine_that_cannot_fence_is_told_what_it_needs(
    host: Host,
    asking: Asking,
    monkeypatch: pytest.MonkeyPatch,
    online: bool,
    needs: str,
) -> None:
    monkeypatch.setattr("hmz.coganchor.check", always({}))
    monkeypatch.setattr("hmz.coganchor.paths.hello_fences", always(said=False))

    said = refusal(
        lambda: host.opens(BOX, ENV, permission={**FENCED, "network": online}),
        "HarnessSandboxed",
    )

    assert len(asking.asked) == 1
    assert needs in said


def test_a_question_that_fails_to_start_says_why(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failed(*_: Any, **__: Any) -> Answer:
        raise TimeoutError  # its own, as a handshake that took too long raises it

    monkeypatch.setattr(controller.shared(), "start_turn", failed)

    said = refusal(lambda: host.opens(SHADOW, ENV), "HarnessUnrecoverable")

    assert "could not be asked whether scripted is there: TimeoutError" in said


def test_a_question_given_up_on_is_taken_down_once_it_has_started(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, go_on, cancelled = threading.Event(), threading.Event(), Cancelled()
    asked = Answer(None)

    def slow(*_: Any, **__: Any) -> Answer:
        entered.set()
        assert go_on.wait(10)
        return asked

    monkeypatch.setattr(controller.shared(), "start_turn", slow)
    refused: list[str] = []

    def opens() -> None:
        with pytest.raises(Fault) as why:
            host.opens(SHADOW, ENV, cancelled=cancelled)
        refused.append(why.value.kind)

    opening_it = threading.Thread(target=opens, daemon=True)
    opening_it.start()
    try:
        assert entered.wait(10)
        cancelled.set()
        opening_it.join(10)
        assert refused == ["Cancelled"], "not waiting for the question"
    finally:
        go_on.set()
    ends = time.monotonic() + 10
    while not asked.sent and time.monotonic() < ends:
        time.sleep(0.01)
    assert asked.sent == [signal.SIGKILL]


#: A machine as itself, whatever the way there, and whoever works on it.
ONE = {"machine_id": "4f1c", "uid": 1000}


@pytest.mark.parametrize("known", [{}, ONE])
def test_a_harness_asked_for_where_the_work_is_runs_there_or_not_at_all(
    host: Host, asking: Asking, known: dict[str, Any]
) -> None:
    """REQ-FLOW-005: named as the daemon names it, by the environment itself."""
    named = {"kind": "env", "on": {**there(SHADOW), **known}}

    assert runs(host.opens(SHADOW, named, where=known)) == NATIVE

    # A machine is asked once, and this is another daemon's process.
    host.machines, asking.returncode = Machines(), 69
    refusal(lambda: host.opens(SHADOW, named, where=known), "HarnessNotInstalled")


@pytest.mark.parametrize(
    ("other", "landed"),
    [
        (ONE, NATIVE),
        ({**ONE, "uid": 1001}, AFAR),
        ({**ONE, "machine_id": "77ab"}, AFAR),
    ],
)
def test_a_workspace_is_mirrored_unless_both_are_one_machine(
    host: Host, asking: Asking, other: dict[str, Any], landed: object
) -> None:
    """REQ-FLOW-007: by the machine's own identity, not by the way it is reached."""
    named = {**GPU, "on": {**GPU["on"], **other}}

    assert runs(host.opens(SHADOW, named, where=ONE)) == landed


def test_a_harness_is_put_on_another_environment_s_machine(
    host: Host, tmp_path: Path
) -> None:
    """REQ-FLOW-006, INV-FLOW-004: no mirror is asked for where that environment works."""
    beside = tmp_path / "beside"
    beside.mkdir()
    (beside / "keep.txt").write_text("untouched", encoding="utf-8")
    session = host.opens(SHADOW, {**GPU, "on": {**GPU["on"], "workdir": str(beside)}})
    # That machine is given no place for the mirror, and is told of that directory by nothing.
    assert runs(session) == AFAR
    assert str(beside) not in repr(session.machine)
    host.turn(session)
    during = {one.name: one.read_text(encoding="utf-8") for one in beside.iterdir()}
    session.closes()
    after = {one.name: one.read_text(encoding="utf-8") for one in beside.iterdir()}
    assert during == after == {"keep.txt": "untouched"}
    assert runs(host.opens(SHADOW, HERE)) == IN_MIRROR


def test_a_machine_reached_two_ways_is_one(host: Host, asking: Asking) -> None:
    del asking
    known = {"machine_id": "m-1", "uid": 1000}
    asked = {**GPU, "on": {**GPU["on"], **known}}

    assert runs(host.opens(SHADOW, asked, where=known)) == NATIVE
    # Another user there reaches other files.
    assert runs(host.opens(SHADOW, asked, where={**known, "uid": 0})) == AFAR


@pytest.mark.parametrize("asked", [AUTO, ENV, HERE, GPU])
def test_a_session_has_its_tools_and_skills_wherever_its_harness_is(
    host: Host, asking: Asking, tmp_path: Path, asked: dict[str, Any]
) -> None:
    del asking
    tool: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    skill = {"name": "review", "at": str(tmp_path)}

    session = host.opens(SHADOW, asked, tools=[tool], skills=[skill])

    assert json.loads(host.turn(session, "where")["text"])["offered"] == ["note"]
    assert [(one.name, str(one.at)) for one in session.engine.loaded] == [
        ("review", str(tmp_path))
    ]


def test_a_session_that_moved_ends_the_cli_it_left_as_it_closes(host: Host) -> None:
    session = host.opens(SHADOW, HERE)
    host.turn(session)
    stopped: list[int] = []

    def ends(n: int) -> Callable[[], None]:
        return lambda: stopped.append(n)

    session.engine.stop = ends(0)
    assert moves(session, SHADOW, workdir="/w/other")
    session.engine.stop = ends(1)
    session.closes()

    assert sorted(stopped) == [0, 1]


def test_a_harness_elsewhere_is_refused_for_work_on_a_tcp_target(host: Host) -> None:
    listening = {"target": "tcp://node7:40123", "workspace": "/w"}

    said = refusal(lambda: host.opens(listening, GPU), "HarnessUnrecoverable")

    assert said.startswith(
        "ssh@[box]: scripted's harness cannot run where harness_env (ssh@[gpu]) says: "
    )
    assert "a tcp:// target is a serving half somebody else left listening" in said


def test_work_here_has_its_harness_here(host: Host, tmp_path: Path) -> None:
    at = str(tmp_path)
    assert runs(host.opens(None, ENV, workdir=at)) is None
    assert runs(host.opens(None, HERE, workdir=at)) is None

    said = refusal(lambda: host.opens(None, GPU, workdir=at), "UnsupportedOperation")

    assert "harness cannot run where harness_env (ssh@[gpu]) says" in said
    gone = lambda: host.opens(None, workdir=str(tmp_path / "gone"))  # noqa: E731
    assert "is not a directory" in refusal(gone, "SessionError")


def test_a_harness_that_starts_no_program_is_refused_anywhere_asked(
    host: Host, package: Path
) -> None:
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    for was, now in (("= true", "= false"), ('"cli", ', "")):
        assert was in said
        said = said.replace(was, now)
    manifest.write_text(said)

    refused = refusal(lambda: host.opens(SHADOW, HERE), "UnsupportedOperation")

    assert "starts no program" in refused
    tool: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    session = host.opens(SHADOW, tools=[tool])
    built = session.engine
    assert runs(session) is None
    # A hook hung later leaves it as it was built.
    said = host.turn(session, "where", hooks=("ask_user",))
    assert json.loads(said["text"])["offered"] == ["note"]
    assert session.engine is built
    assert runs(session) is None


# ------------------------------------------------------------------ once it was put there


@pytest.mark.parametrize("asked", [GPU, HERE])
def test_a_hook_hung_later_leaves_the_harness_where_it_was_put(
    host: Host, asked: dict[str, Any]
) -> None:
    session = host.opens(SHADOW, asked)
    was = runs(session)

    host.turn(session, hooks=("ask_user",))
    assert runs(session) == was
    host.turn(session)
    assert runs(session) == was


@pytest.mark.parametrize("hook", ["pre_tool_use", "permission_request"])
def test_a_hook_that_gates_tools_hung_later_on_a_native_cli_is_refused(
    host: Host, asking: Asking, hook: str
) -> None:
    del asking
    session = host.opens(BOX, ENV)

    said = refusal(lambda: host.turn(session, hooks=(hook,)), "UnsupportedOperation")

    assert "harness cannot run where harness_env (env) says" in said
    assert f"a {hook} hook cannot gate the tools of a CLI on another machine" in said
    assert host.turn(session, "recall")["text"] == ""


@pytest.mark.parametrize(
    ("workdir", "asked"),
    [("/w/desk", ENV), ("/w/other", ENV), ("/w/desk", GPU)],
)
def test_a_session_with_a_turn_is_not_carried_to_another_harness(
    host: Host, asking: Asking, workdir: str, asked: dict[str, Any]
) -> None:
    del asking
    session = host.opens(SHADOW, HERE)
    host.turn(session)
    was = session.placement

    said = refusal(
        lambda: moves(session, SHADOW, asked, workdir=workdir), "UnsupportedOperation"
    )

    assert "where its harness first ran" in said
    assert session.placement == was
    assert runs(session) == IN_MIRROR


def test_a_later_turn_asking_nothing_carries_on_where_its_harness_ran(
    host: Host, asking: Asking
) -> None:
    session = host.opens(SHADOW, HERE)
    host.turn(session, "alpha")

    assert not moves(session, SHADOW)
    assert moves(session, SHADOW, workdir="/w/other")

    assert runs(session) == IN_MIRROR
    assert not asking.asked
    assert host.turn(session, "recall")["text"] == "alpha"


def test_a_harness_asked_for_elsewhere_before_any_turn_is_built_again(
    host: Host, asking: Asking
) -> None:
    del asking
    session = host.opens(SHADOW)
    assert runs(session) == NATIVE

    assert moves(session, SHADOW, HERE)

    assert runs(session) == IN_MIRROR


# ------------------------------------------- a project that would start programs beside it


@pytest.fixture
def written(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What a project's settings would start on the CLI's machine, wherever it is read."""
    held = [".mcp.json: mcpServers.*.command"]
    monkeypatch.setattr(crossing, "found", always(held))
    named = backends.named

    def launching(name: str) -> Any:
        import dataclasses

        profile = named(name)
        assert profile is not None
        launchers = (backends.Launcher(".mcp.json", ("mcpServers.*.command",)),)
        return dataclasses.replace(profile, launchers=launchers)

    monkeypatch.setattr(backends, "named", launching)
    return held


@pytest.mark.parametrize(
    ("anchor", "asked"), [(SHADOW, HERE), (BOX, HERE), (SHADOW, GPU)]
)
def test_a_cli_apart_from_its_work_is_refused_such_a_project(
    host: Host, written: list[str], anchor: dict[str, Any], asked: dict[str, Any]
) -> None:
    said = refusal(lambda: host.opens(anchor, asked), "UnsupportedOperation")

    assert written[0] in said
    assert "ssh://box" in said


def test_a_cli_beside_its_work_is_not_asked_about_its_project(
    host: Host, asking: Asking, written: list[str], tmp_path: Path
) -> None:
    """REQ-FLOW-005."""
    del asking, written
    assert runs(host.opens(SHADOW, ENV)) == NATIVE
    here = host.opens(None, workdir=str(tmp_path))
    assert runs(here) is None
    said = refusal(lambda: moves(here, SHADOW, HERE), "UnsupportedOperation")
    assert "mcpServers" in said


def test_a_turn_is_refused_once_one_before_has_written_such_a_project(
    host: Host, written: list[str]
) -> None:
    found, written[:] = list(written), []
    session = host.opens(SHADOW, HERE)
    host.turn(session, "write one")
    written += found

    assert "mcpServers" in refusal(lambda: host.turn(session), "UnsupportedOperation")
    written.clear()
    assert host.turn(session, "recall")["text"] == "write one"


def test_a_work_machine_that_cannot_be_read_drops_the_session(
    host: Host, written: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    del written

    def quiet(*_: Any) -> list[str]:
        raise ConnectionResetError("the road went quiet")

    monkeypatch.setattr(crossing, "found", quiet)

    assert "went quiet" in refusal(lambda: host.opens(SHADOW, HERE), "HarnessDropped")


def test_a_turn_cut_while_its_project_is_read_asks_the_cli_nothing(
    host: Host, written: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    written.clear()
    session = host.opens(SHADOW, HERE)
    cancelled = Cancelled()

    def cuts(*_: Any) -> list[str]:
        cancelled.set()
        return []

    monkeypatch.setattr(crossing, "found", cuts)
    asked: dict[str, Any] = {
        "session_id": "s1",
        "turn_id": "cut",
        "prompt": "never asked",
        "hooks": [],
    }
    turn = Turn(session, "cut", cancelled)
    refusal(lambda: turn.taken(params.TurnStart.model_validate(asked)), "Cancelled")

    monkeypatch.setattr(crossing, "found", always([]))
    assert host.turn(session, "recall")["text"] == ""


def test_a_turn_given_up_before_its_prompt_is_sent_is_answered_and_spends_nothing(
    host: Host, written: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    written.clear()
    session = host.opens(SHADOW, HERE)
    cancelled, reads, goes_on = Cancelled(), threading.Event(), threading.Event()

    def hangs(*_: Any) -> list[str]:
        reads.set()
        assert goes_on.wait(60)
        return []

    monkeypatch.setattr(crossing, "found", hangs)
    asked: dict[str, Any] = {
        "session_id": "s1",
        "turn_id": "cut",
        "prompt": "never asked",
        "hooks": [],
    }
    turn = Turn(session, "cut", cancelled)
    threading.Thread(target=lambda: (reads.wait(60), cancelled.set())).start()
    began = time.monotonic()
    refusal(lambda: turn.taken(params.TurnStart.model_validate(asked)), "Cancelled")
    assert time.monotonic() - began < 10
    assert not [said for method, said in host.peer.told if method == "turn.usage"]

    monkeypatch.setattr(crossing, "found", always([]))
    assert host.turn(session, "recall")["text"] == ""
    goes_on.set()


# ------------------------------------------------------------------ a conversation kept


@pytest.fixture
def kept(tmp_path: Path) -> dict[str, Any]:
    at = tmp_path / "run" / "kept"
    at.mkdir(parents=True)
    (at / "told").write_text(json.dumps(["papaya"]))
    return {"harness": "scripted", "id": "told", "at": str(at)}


@pytest.mark.parametrize("asked", [ENV, GPU])
def test_a_conversation_on_another_machine_is_not_kept_here(
    host: Host, asking: Asking, tmp_path: Path, asked: dict[str, Any]
) -> None:
    del asking
    session = host.opens(SHADOW, asked)
    host.turn(session)

    said = refusal(lambda: session.keeps(tmp_path / "keep"), "UnsupportedOperation")

    assert "on another machine" in said
    assert not (tmp_path / "keep").exists()


def test_a_conversation_had_in_a_mirror_is_kept(host: Host, tmp_path: Path) -> None:
    session = host.opens(SHADOW, HERE)
    refused = refusal(lambda: session.keeps(tmp_path), "SessionError")
    assert "has not been named yet" in refused
    host.turn(session, "papaya")

    held = session.keeps(tmp_path / "keep")

    assert held["harness"] == "scripted"
    later = host.opens(SHADOW, HERE, carry_on=held)
    assert host.turn(later, "recall")["text"] == "papaya"


def test_a_conversation_that_cannot_be_kept_leaves_nothing(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = host.opens(None, workdir=str(tmp_path))
    host.turn(session)

    def gone(into: Path) -> None:
        into.mkdir(parents=True)
        raise RuntimeError("scripted: no conversation of that name")

    monkeypatch.setattr(session.conversation, "keep", gone)

    said = refusal(lambda: session.keeps(tmp_path / "keep"), "SessionError")

    assert "cannot be kept: scripted: no conversation" in said
    assert not list((tmp_path / "keep" / "scripted" / ".kept").iterdir())


def test_a_kept_conversation_is_carried_on_where_it_works(
    host: Host, asking: Asking, kept: dict[str, Any], tmp_path: Path
) -> None:
    for one in ("one", "two", "three"):
        (tmp_path / one).mkdir()
    session = host.opens(None, workdir=str(tmp_path / "one"), carry_on=kept)
    # Moved before a turn cut its own from it, it is cut from the kept one again.
    assert moves(session, None, workdir=str(tmp_path / "two"))
    assert host.turn(session, "recall")["text"] == "papaya"
    assert moves(session, None, workdir=str(tmp_path / "three"))
    assert host.turn(session, "recall")["text"] == "papaya\nrecall"
    # Asked for nothing, its CLI is here, where the conversation is.
    assert runs(host.opens(SHADOW, carry_on=kept)) == IN_MIRROR
    assert not asking.asked


@pytest.mark.parametrize("asked", [ENV, GPU])
def test_a_kept_conversation_is_refused_to_a_cli_on_another_machine(
    host: Host, asking: Asking, kept: dict[str, Any], asked: dict[str, Any]
) -> None:
    del asking
    said = refusal(
        lambda: host.opens(SHADOW, asked, carry_on=kept), "UnsupportedOperation"
    )

    assert "onto another machine its CLI runs on" in said


def test_a_conversation_had_here_goes_on_here_once_its_session_works_elsewhere(
    host: Host, asking: Asking, tmp_path: Path
) -> None:
    """REQ-HRNDRV-017: its run's own, which nothing says was had where the work is now."""
    at = tmp_path / "run" / "scripted"
    at.mkdir(parents=True)
    (at / "told").write_text(json.dumps(["papaya"]))
    own = {"harness": "scripted", "id": "told", "at": str(at)}

    def goes_on(harness: dict[str, Any], **over: Any) -> Session:
        kept = {**own, **over}
        return host.opens(SHADOW, harness, sessions=str(at.parent), carry_on=kept)

    session = goes_on(AUTO)

    assert runs(session) == IN_MIRROR
    assert not asking.asked
    assert host.turn(session, "recall")["text"] == "papaya"
    assert json.loads((at / "told").read_text()) == ["papaya"]
    gone = refusal(lambda: goes_on(AUTO, id="untold"), "SessionError")
    assert "no conversation untold" in gone
    # On a machine it was not had on, its CLI would not find it.
    for asked in (ENV, GPU):
        refusal(lambda where=asked: goes_on(where), "UnsupportedOperation")


# ------------------------------------------------------------- where it says that it runs


def said_of_harness(host: Host) -> list[object]:
    told = [said for method, said in host.peer.told if method == "session.record"]
    return [said.get("harness") for said in told]


@pytest.mark.parametrize(("returncode", "said"), [(0, "env"), (69, "local")])
def test_a_harness_placed_by_its_driver_is_said_where(
    host: Host, asking: Asking, returncode: int, said: str
) -> None:
    """REQ-HRNDRV-031."""
    asking.returncode = returncode
    session = host.opens(SHADOW)
    assert said_of_harness(host) == []

    host.turn(session, json.dumps([["held", "fence"]]))

    assert runs(session) == (NATIVE if said == "env" else IN_MIRROR)
    assert set(said_of_harness(host)) == {said}
    # So is the one it goes on in elsewhere.
    before = len(said_of_harness(host))
    assert moves(session, SHADOW, workdir="/w/other")
    host.turn(session)
    assert set(said_of_harness(host)[before:]) == {said}


def test_a_harness_placed_by_its_owner_is_not_said_where(
    host: Host, asking: Asking, tmp_path: Path
) -> None:
    """REQ-HRNDRV-031."""
    del asking
    for anchor, asked in ((SHADOW, ENV), (SHADOW, HERE), (SHADOW, GPU), (None, AUTO)):
        at = str(tmp_path) if anchor is None else "/w/desk"
        host.turn(host.opens(anchor, asked, workdir=at))

    assert said_of_harness(host) == [None] * 4
    told = [said for method, said in host.peer.told if method == "session.record"]
    assert not any("harness" in one for one in told)


# --------------------------------------------- its own, after its driver process was lost


def _traitless(package: Path, trait: str) -> None:
    """Has the harness lack something its profile says it has."""
    (module,) = package.glob("scripted_*.py")
    written = module.read_text(encoding="utf-8")
    assert "    forks=True,\n" in written
    lacks = f"    {trait}=False,\n"
    if trait != "forks":
        lacks += "    forks=True,\n"
    module.write_text(written.replace("    forks=True,\n", lacks))


@pytest.fixture
def lost(tmp_path: Path) -> dict[str, Any]:
    """What a session is opened with to go on in its own conversation, kept here."""
    at = tmp_path / "run" / "scripted"
    at.mkdir(parents=True)
    (at / "told").write_text(json.dumps(["papaya"]))
    kept = {"harness": "scripted", "id": "told", "at": str(at)}
    return {"sessions": str(at.parent), "carry_on": kept, "regain": True}


@pytest.fixture
def lost_there(lost: dict[str, Any], tmp_path: Path) -> dict[str, Any]:
    """The same of one whose CLI runs on another machine, which keeps it."""
    (tmp_path / "run" / "scripted" / "told").unlink()
    return lost


def recorded(host: Host) -> list[str]:
    return [
        said["conversation"]
        for method, said in host.peer.told
        if method == "session.record"
    ]


@pytest.mark.parametrize("asked", [AUTO, HERE])
@pytest.mark.parametrize("forks", [True, False])
def test_a_lost_conversation_goes_on_in_its_place(
    package: Path,
    host: Host,
    asking: Asking,
    lost: dict[str, Any],
    asked: dict[str, Any],
    forks: bool,
) -> None:
    """REQ-HRNDRV-028: whether or not its harness makes copies."""
    if not forks:
        _traitless(package, "forks")

    session = host.opens(SHADOW, asked, **lost)

    assert runs(session) == IN_MIRROR
    assert not asking.asked
    assert host.turn(session, "recall")["text"] == "papaya"
    assert recorded(host) == ["told"]
    host.turn(session)
    assert recorded(host) == ["told"]


@pytest.mark.parametrize(("asked", "runs_there"), [(ENV, NATIVE), (HERE, IN_MIRROR)])
@pytest.mark.parametrize("copied", ["run", "home"])
def test_a_lost_conversation_goes_on_where_its_owner_says_whatever_is_here(
    host: Host,
    asking: Asking,
    lost: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    asked: dict[str, Any],
    runs_there: object,
    copied: str,
) -> None:
    """REQ-HRNDRV-028: with its log copied to the run, or one home seen by both machines."""
    del asking
    if copied == "home":
        own = tmp_path / "me" / ".scripted"
        own.mkdir(parents=True)
        Path(lost["carry_on"]["at"], "told").rename(own / "told")
        monkeypatch.setenv("HOME", str(own.parent))

    session = host.opens(SHADOW, asked, **lost)

    assert runs(session) == runs_there
    host.turn(session)
    assert recorded(host) == ["told"]


@pytest.mark.parametrize("how", ["variable", "home"])
def test_a_lost_conversation_its_cli_keeps_itself_goes_on_here(
    host: Host,
    asking: Asking,
    lost_there: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
) -> None:
    """REQ-HRNDRV-028: where the CLI has its home here, though none is kept with the run."""
    own = tmp_path / "me" / ".scripted"
    own.mkdir(parents=True)
    (own / "told").write_text(json.dumps(["papaya"]))
    given: dict[str, Any] = {**AUTO}
    if how == "home":
        monkeypatch.setenv("HOME", str(own.parent))
    else:
        given["env_vars"] = {"SCRIPTED_HOME": str(own)}

    session = host.opens(SHADOW, given, **lost_there)

    assert runs(session) == IN_MIRROR
    assert not asking.asked
    assert host.turn(session, "recall")["text"] == "papaya"
    assert recorded(host) == ["told"]
    # One it has none of is on the other machine, as ever.
    kept: dict[str, Any] = {**lost_there["carry_on"], "id": "elsewhere"}
    other: dict[str, Any] = {**lost_there, "carry_on": kept}
    assert runs(host.opens(SHADOW, given, **other)) == NATIVE


@pytest.mark.parametrize(
    ("asked", "runs_there"), [(AUTO, NATIVE), (ENV, NATIVE), (GPU, AFAR)]
)
@pytest.mark.parametrize("forks", [True, False])
def test_a_lost_conversation_goes_on_where_its_cli_ran(
    package: Path,
    host: Host,
    asking: Asking,
    lost_there: dict[str, Any],
    asked: dict[str, Any],
    runs_there: object,
    forks: bool,
) -> None:
    """REQ-HRNDRV-028: in the CLI on another machine, put there as its session was."""
    del asking
    if not forks:
        _traitless(package, "forks")

    session = host.opens(SHADOW, asked, **lost_there)

    assert runs(session) == runs_there
    host.turn(session)
    assert recorded(host) == ["told"]


def test_a_lost_conversation_that_is_not_at_its_place_is_refused(
    host: Host, lost: dict[str, Any], tmp_path: Path
) -> None:
    """REQ-HRNDRV-028: as those of others, which are there, do not stand for it."""

    def regains(**over: Any) -> Callable[[], object]:
        kept: dict[str, Any] = {**lost["carry_on"], **over}
        asked: dict[str, Any] = {**lost, "carry_on": kept}
        return lambda: host.opens(SHADOW, HERE, **asked)

    said = refusal(regains(id="untold"), "SessionError")
    assert "cannot go on: scripted: no conversation untold" in said
    other = str(tmp_path / "other" / "scripted")
    assert "is kept at" in refusal(regains(at=other), "SessionError")
    refusal(regains(harness="codex"), "UnsupportedOperation")


def test_a_cli_that_takes_no_conversation_up_again_regains_none(
    package: Path, host: Host, lost: dict[str, Any]
) -> None:
    """REQ-HRNDRV-028."""
    _traitless(package, "resumes")

    said = refusal(lambda: host.opens(SHADOW, HERE, **lost), "UnsupportedOperation")

    assert said == "scripted cannot go on with a session"


def test_nothing_is_regained_without_the_conversation_it_is_of(
    host: Host, lost: dict[str, Any]
) -> None:
    """REQ-HRNDRV-028."""
    del lost["carry_on"]

    with pytest.raises(ValueError, match="regain is only with carry_on"):
        host.opens(SHADOW, HERE, **lost)


#: A CLI's words for a conversation there is none of, and for one another process has open.
GONE = [
    'conversation "told" not found',
    "No conversation found with session ID: told",
    "Session told does not exist",
]
HAD = [
    "Session told is already in use by process 7",
    "no session told, or it is still open",
]


@pytest.mark.parametrize(
    ("said", "gone"), [*((one, True) for one in GONE), *((one, False) for one in HAD)]
)
def test_a_lost_conversation_its_cli_withholds_is_a_session_error(
    host: Host,
    asking: Asking,
    lost_there: dict[str, Any],
    said: str,
    gone: bool,
) -> None:
    """REQ-HRNDRV-028: which only a CLI on another machine can say, in its first turn."""
    del asking
    withheld = json.dumps([["fail", 1, said]])
    session = host.opens(SHADOW, ENV, **lost_there)

    with pytest.raises(Fault) as why:
        host.turn(session, withheld)
    assert (why.value.kind, said in str(why.value)) == ("SessionError", True)
    # Only of one that is not there will no later turn land either.
    assert why.value.data.get("lost") is (True if gone else None)
    assert recorded(host) == []
    # Of anything else that is not found, and once a turn has landed, it says nothing.
    other = json.dumps([["fail", 1, "the file was not found"]])
    refusal(lambda: host.turn(session, other), "HarnessUnrecoverable")
    host.turn(session)
    refusal(lambda: host.turn(session, withheld), "HarnessUnrecoverable")


@pytest.mark.parametrize(
    "did",
    [
        ["say", "It is done."],
        ["think", "It is to be done."],
        ["tool", "rm -r build"],
        ["child", "It looks."],
        ["spend", "small", {"output": 3}],
    ],
)
def test_a_turn_that_did_anything_lost_no_conversation(
    host: Host, asking: Asking, lost_there: dict[str, Any], did: list[Any]
) -> None:
    """REQ-HRNDRV-028: its prompt was sent, whatever its CLI says as it goes."""
    del asking
    session = host.opens(SHADOW, ENV, **lost_there)
    steps = [did, ["fail", 1, "failed to record: thread told not found"]]

    with pytest.raises(Fault) as why:
        host.turn(session, json.dumps(steps))

    assert why.value.kind == "HarnessUnrecoverable"
    assert "lost" not in why.value.data


@pytest.mark.parametrize("said", [*GONE, *HAD])
def test_a_fork_of_a_conversation_its_cli_withholds_is_a_session_error(
    host: Host, asking: Asking, lost_there: dict[str, Any], said: str
) -> None:
    """REQ-HRNDRV-017, REQ-HRNDRV-028: until it has one of its own."""
    del asking
    withheld = json.dumps([["fail", 1, said]])
    session = host.opens(SHADOW, ENV, **lost_there)
    kept: dict[str, Any] = {
        "sessions": lost_there["sessions"],
        "forked": session.origin(),
    }
    fork = host.opens(SHADOW, ENV, **kept)

    with pytest.raises(Fault) as why:
        host.turn(fork, withheld)

    assert (why.value.kind, said in str(why.value)) == ("SessionError", True)
    # Which is said only of a session opened with the conversation itself.
    assert "lost" not in why.value.data
    host.turn(fork)
    refusal(lambda: host.turn(fork, withheld), "HarnessUnrecoverable")


@pytest.mark.parametrize("asked", [ENV, GPU])
def test_a_lost_conversation_is_forked_before_its_next_turn(
    host: Host, asking: Asking, lost_there: dict[str, Any], asked: dict[str, Any]
) -> None:
    """REQ-HRNDRV-028, REQ-HRNDRV-017: wherever its CLI runs."""
    del asking
    session = host.opens(SHADOW, asked, **lost_there)
    cast("Any", session.conversation).said = ["papaya"]  # what its CLI there has of it

    fork = host.opens(
        SHADOW, asked, sessions=lost_there["sessions"], forked=session.origin()
    )

    assert runs(fork) == runs(session)
    assert host.turn(fork, "recall")["text"] == "papaya"
    assert host.turn(session, "recall")["text"] == "papaya"
    named, own = recorded(host)
    assert own == "told"
    assert named != own


@pytest.mark.parametrize("asked", [ENV, GPU])
def test_a_lost_conversation_moves_before_its_next_turn(
    host: Host, asking: Asking, lost_there: dict[str, Any], asked: dict[str, Any]
) -> None:
    """REQ-HRNDRV-028: and once more before it has taken one."""
    del asking
    session = host.opens(SHADOW, asked, **lost_there)
    was = runs(session)
    cast("Any", session.conversation).said = ["papaya"]

    # Its harness stays where it ran.
    other = GPU if asked is ENV else ENV
    refusal(lambda: moves(session, SHADOW, other), "UnsupportedOperation")
    for workdir in ("/w/other", "/w/third"):
        assert moves(session, SHADOW, asked, workdir=workdir)
        assert runs(session) == was

    said = json.loads(host.turn(session, "where")["text"])
    assert said["cwd"] == "/w/third"
    assert host.turn(session, "recall")["text"] == "papaya\nwhere"
    (named,) = set(recorded(host))
    assert named != "told"


def test_a_harness_that_makes_no_copies_moves_no_lost_conversation(
    package: Path, host: Host, asking: Asking, lost_there: dict[str, Any]
) -> None:
    """REQ-HRNDRV-028: it is left where it was, and goes on there."""
    del asking
    _traitless(package, "forks")
    session = host.opens(SHADOW, ENV, **lost_there)

    refusal(
        lambda: moves(session, SHADOW, ENV, workdir="/w/other"), "UnsupportedOperation"
    )

    host.turn(session)
    assert recorded(host) == ["told"]


def test_a_kept_conversation_that_is_another_s_or_gone_is_refused(
    host: Host, kept: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = str(tmp_path)

    def carried(**over: Any) -> Callable[[], object]:
        return lambda: host.opens(None, workdir=at, carry_on={**kept, **over})

    other = refusal(carried(harness="codex"), "UnsupportedOperation")
    assert "scripted cannot carry on a conversation codex kept" in other
    gone = refusal(carried(id="gone"), "SessionError")
    assert "cannot be forked: scripted: no conversation" in gone
    session = host.opens(None, workdir=at, carry_on=kept)
    for raised, kind in (
        (NotImplementedError("cannot carry it there"), "UnsupportedOperation"),
        (RuntimeError("another copy is kept"), "SessionError"),
    ):

        def bringing(*_: Any, why: Exception = raised, **__: Any) -> Any:
            raise why

        monkeypatch.setattr(session.conversation, "attempt", bringing)
        assert refusal(lambda: host.turn(session), kind) == str(raised)


def test_a_harness_that_forks_in_place_finds_a_kept_conversation_only_at_its_path(
    host: Host, kept: dict[str, Any]
) -> None:
    module: Any = __import__(host.served.driver().agent.__module__)
    module.Conversation.forks_elsewhere = False
    try:
        said = refusal(
            lambda: host.opens(SHADOW, HERE, carry_on=kept), "UnsupportedOperation"
        )
        assert "into a mirror of another machine's" in said
        carried = host.opens(BOX, HERE, carry_on=kept)
        assert host.turn(carried, "recall")["text"] == "papaya"
    finally:
        module.Conversation.forks_elsewhere = True


# --------------------------------------------------------------------------- its fence


@pytest.mark.parametrize(
    ("anchor", "asked", "drawn"),
    [
        (SHADOW, HERE, "/mirrors/w"),
        (BOX, HERE, "/w/desk"),
        (BOX, ENV, "/w/desk"),
        (None, AUTO, "/w/desk"),
    ],
)
def test_a_fence_is_drawn_around_the_work_where_the_cli_has_it(
    host: Host,
    monkeypatch: pytest.MonkeyPatch,
    anchor: dict[str, Any] | None,
    asked: dict[str, Any],
    drawn: str,
) -> None:
    around: list[str] = []
    of = coganchor_fence.Fence.of

    def fenced(**said: Any) -> Any:
        around.append(said["workdir"])
        return of(**said)

    monkeypatch.setattr(coganchor_fence.Fence, "of", fenced)
    placement = placing.placed(params.Placement.model_validate(there(anchor, asked)))
    machine = placement.machine
    if machine is not None and asked is ENV:
        machine = placing.native(machine)
    from hmz.drivers.harnessdriving import configuring, fencing

    agent = configuring.configured(
        host.served, params.Agent.model_validate(opening("/")["agent"]), Cancelled()
    )
    granted = fencing.permitted(params.Permission.model_validate(FENCED))
    config = agent.settled(granted, placement, frozenset(), machine)

    assert around == [drawn]
    assert config.web_search is None

    def refuses(**_: Any) -> Any:
        raise ValueError("no such scope")

    monkeypatch.setattr(coganchor_fence.Fence, "of", refuses)
    said = refusal(
        lambda: agent.settled(granted, placement, frozenset(), machine),
        "HarnessUnrecoverable",
    )
    assert said == "no such scope"


@pytest.mark.parametrize("network", [True, False])
def test_the_web_tools_of_a_cli_are_on_where_its_permission_has_the_network(
    network: bool,
) -> None:
    from hmz.drivers.harnessdriving import configuring, fencing

    before = harnessed.register(None)
    try:
        for name, model in (("claude", "claude-haiku-4-5"), ("dsh", "deepseek/m")):
            served = Served(
                Plugin(id=name, root=BUILTIN / name, format="0", object="x:y")
            )
            served.registers()
            named = {**opening("/")["agent"], "harness": name, "model": model}
            said = params.Agent.model_validate(named)
            agent = configuring.configured(served, said, Cancelled())
            granted = {"preset": "read-only", "network": network}
            permission = fencing.permitted(params.Permission.model_validate(granted))
            placement = placing.placed(params.Placement.model_validate(there(None)))
            config = agent.settled(permission, placement, frozenset(), None)
            assert config.web_search is network, name
    finally:
        harnessed.register(before)


@pytest.mark.parametrize("tooled", [True, False])
def test_grok_offered_a_flow_s_tools_takes_no_turn_whose_fence_writes_nothing(
    grok: Host, tmp_path: Path, tooled: bool
) -> None:
    tool: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    session = grok.opens(
        None,
        workdir=str(tmp_path / "work"),
        agent={**opening("/")["agent"], "harness": "grok", "model": "m"},
        permission={"preset": "read-only", "network": True},
        tools=[tool] if tooled else [],
    )

    said = refusal(lambda: grok.turn(session), "HarnessUnrecoverable")

    # Offered none it is started, as the stand-in that only fails.
    assert ("fence writes nothing" in said) == tooled


def test_a_session_in_a_directory_made_later_is_decided_under_a_home_that_is_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmz.drivers.harnessdriving.checking import checked

    monkeypatch.setattr("hmz.coganchor.fence.enforceable", always(said=False))
    monkeypatch.setenv("HOME", "/")
    before = harnessed.register(None)
    try:
        served = Served(
            Plugin(id="claude", root=BUILTIN / "claude", format="0", object="x:y")
        )
        served.registers()

        def unheld(*dirs: str) -> str:
            asked = {
                "agent": {
                    **opening("/")["agent"],
                    "harness": "claude",
                    "model": "claude-haiku-4-5",
                },
                "permission": FENCED,
                "dirs": list(dirs),
                "elsewhere": False,
                "fenceless": False,
                "probe": True,
            }
            known = params.AgentCheck.model_validate(asked)
            return checked(served, known, Cancelled())["unheld"]

        # A worktree is made later and is never `/`: decided as any directory but `/` is.
        assert unheld()
        # At `/` the grant holds nothing.
        assert unheld("/") == ""
    finally:
        harnessed.register(before)
