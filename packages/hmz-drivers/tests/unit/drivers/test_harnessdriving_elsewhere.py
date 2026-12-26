"""Where a session's harness is put, and what refuses it, for work on another machine.

No machine is reached and no CLI is started: whatever a machine would be asked is answered by a
turn of the controller's stood in for, and the harness is `tests/support/harnessdrivers/scripted`.
"""

from __future__ import annotations

import io
import json
import shutil
import signal
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import backends, controller, crossing, harnessed
from hmz.coganchor import fence as coganchor_fence
from hmz.coganchor.providers import lent
from hmz.drivers._internal.hello import Plugin
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers.harnessdriving import params, placing
from hmz.drivers.harnessdriving.asking import Machines
from hmz.drivers.harnessdriving.opening import opened
from hmz.drivers.harnessdriving.served import Served
from hmz.drivers.harnessdriving.turn import Turn
from hmz.flows.wire import Fault
from tests.support.harness_owner import BUILTIN, SCRIPTED, unchanged
from tests.support.harness_talk import homed, opening

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from pathlib import Path

    from hmz.drivers.harnessdriving.session import Session

BOX = {"target": "ssh://box", "workspace": "/w"}
#: Work on another machine, whose mirror here is at a path of its own.
SHADOW = {**BOX, "shadow": "/mirrors/w"}
ENV = {"kind": "env"}
#: On this machine, wherever the work is.
HERE = {
    "kind": "env",
    "on": {"driver": "local", "provider": "", "workdir": "/", "anchor": None},
}
#: On the machine another environment of the run is open on.
GPU = {
    "kind": "env",
    "on": {
        "driver": "ssh",
        "provider": "gpu",
        "workdir": "/",
        "anchor": {"target": "ssh://gpu", "workspace": "/"},
    },
}
AUTO = {"kind": "auto"}
FENCED = {"preset": "workspace-write", "network": True}


class _Peer:
    """The owner, which records all and hangs nothing that decides."""

    def __init__(self) -> None:
        self.told: list[tuple[str, dict[str, Any]]] = []

    def notify(self, method: str, **said: Any) -> None:
        self.told.append((method, said))

    def call(self, method: str, *_cancelled: Any, **said: Any) -> dict[str, Any]:
        self.told.append((method, said))
        return unchanged(said["moment"]) if method == "hook.invoke" else {}


class _Answer:
    """A machine asked something as a turn of the controller's, which exits as told."""

    def __init__(self, returncode: int | None = 0) -> None:
        self.pid = None
        self.returncode = returncode
        self.sent: list[int] = []
        self.stdin, self.stdout, self.stderr = io.BytesIO(), io.BytesIO(), io.BytesIO()

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int | None:
        del timeout
        return self.returncode

    def send_signal(self, sig: int) -> None:
        self.sent.append(sig)


@dataclass
class _Asking:
    """Every machine asked whether it has the CLI, counted: it has, unless told otherwise."""

    returncode: int = 0
    asked: list[Any] = field(default_factory=list[Any])

    def __call__(self, *argv: Any, **_: Any) -> _Answer:
        self.asked.append(argv)
        return _Answer(self.returncode)


class _Host:
    """One package served in this process, with sessions opened on it."""

    def __init__(self, root: Path, id_: str = "scripted") -> None:
        # The manifest says which object it is, which only a driver of another format reads here.
        self.served = Served(Plugin(id=id_, root=root, format="0", object="x:y"))
        self.served.registers()
        self.machines = Machines()
        self.peer = _Peer()
        self.n = 0

    def opens(
        self,
        anchor: Mapping[str, Any] | None,
        harness: Mapping[str, Any] = AUTO,
        *,
        workdir: str = "/w/desk",
        cancelled: Cancelled | None = None,
        **over: Any,
    ) -> Session:
        self.n += 1
        self.placement = there(anchor, harness, workdir=workdir)
        self.placement.update(over.pop("where", {}))
        asked = opening(workdir, f"s{self.n}", placement=self.placement, **over)
        peer: Any = self.peer
        return opened(
            self.served,
            params.SessionOpen.model_validate(asked),
            peer,
            self.machines,
            Cancelled() if cancelled is None else cancelled,
            None,
        )

    def turn(
        self, session: Session, prompt: str = "go", hooks: tuple[str, ...] = ()
    ) -> dict[str, Any]:
        self.n += 1
        asked = {
            "session_id": session.id,
            "turn_id": f"t{self.n}",
            "prompt": prompt,
            "hooks": list(hooks),
        }
        turn = Turn(session, f"t{self.n}", Cancelled())
        return turn.taken(params.TurnStart.model_validate(asked))


def always(said: object) -> Callable[..., object]:
    """What answers the same whatever it is asked."""

    def answers(*_: object, **__: object) -> object:
        return said

    return answers


def there(
    anchor: Mapping[str, Any] | None,
    harness: Mapping[str, Any] = AUTO,
    *,
    workdir: str = "/w/desk",
) -> dict[str, Any]:
    return {
        "driver": "local" if anchor is None else "ssh",
        "provider": "" if anchor is None else "box",
        "workdir": workdir,
        "anchor": anchor,
        "harness": harness,
    }


def moves(
    session: Session,
    anchor: Mapping[str, Any] | None,
    harness: Mapping[str, Any] = AUTO,
    *,
    workdir: str = "/w/desk",
) -> bool:
    said = params.Placement.model_validate(there(anchor, harness, workdir=workdir))
    return session.moves(placing.placed(said), Cancelled())


def runs(session: Session) -> tuple[str, bool, str, str | None] | None:
    """Where a session's CLI runs: the work's target, natively, elsewhere, or in what mirror."""
    machine: Any = session.machine
    if machine is None:
        return None
    anchor = machine.anchor
    return anchor.target, anchor.native, anchor.harness, anchor.shadow


IN_MIRROR = ("ssh://box", False, "local", "/mirrors/w")
NATIVE = ("ssh://box", True, "local", None)
AFAR = ("ssh://box", False, "ssh://gpu", None)


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the scripted harness's package, whose modules are this test's own."""
    root = tmp_path / "package"
    shutil.copytree(SCRIPTED, root)
    # Its modules are kept by its root for as long as this process runs.
    named = f"scripted_{abs(hash(tmp_path)):x}"
    (root / "scripted.py").rename(root / f"{named}.py")
    manifest = (root / "hmz.toml").read_text(encoding="utf-8")
    (root / "hmz.toml").write_text(
        manifest.replace("scripted:Scripted", f"{named}:Scripted")
    )
    binaries = tmp_path / "bin"
    binaries.mkdir()
    (binaries / "scripted").write_text("#!/bin/sh\nexit 1\n")
    (binaries / "scripted").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binaries}:/usr/bin:/bin")
    return root


@pytest.fixture
def grok(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Host]:
    homed(tmp_path, monkeypatch, "grok")
    before = harnessed.register(None)
    try:
        yield _Host(BUILTIN / "grok", "grok")
    finally:
        lent.lends(on=False)
        harnessed.register(before)


@pytest.fixture
def host(package: Path) -> Iterator[_Host]:
    before = harnessed.register(None)
    lent.lends(on=True)
    try:
        yield _Host(package)
    finally:
        lent.lends(on=False)
        harnessed.register(before)


@pytest.fixture
def asking(monkeypatch: pytest.MonkeyPatch) -> _Asking:
    ask = _Asking()
    monkeypatch.setattr(controller.shared(), "start_turn", ask)
    return ask


def refusal(does: Callable[[], object], kind: str) -> str:
    with pytest.raises(Fault) as refused:
        does()
    assert refused.value.kind == kind, str(refused.value)
    return str(refused.value)


def _without(package: Path, *mixins: str) -> None:
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    for one in mixins:
        assert f'"{one}"' in said
        said = said.replace(f'    "{one}",\n', "")
    manifest.write_text(said, encoding="utf-8")


# -------------------------------------------------------------------- asked for nothing


def test_the_cli_a_machine_has_is_driven_there_and_the_machine_asked_once(
    host: _Host, asking: _Asking
) -> None:
    tool: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    one, two = host.opens(SHADOW), host.opens(SHADOW, tools=[tool])

    assert runs(one) == runs(two) == NATIVE
    assert len(asking.asked) == 1


def test_a_harness_is_here_where_the_machine_has_none(
    host: _Host, asking: _Asking
) -> None:
    asking.returncode = 69

    assert runs(host.opens(SHADOW)) == IN_MIRROR


@pytest.mark.parametrize("hook", ["permission_request", "pre_tool_use"])
def test_a_harness_is_here_for_a_hook_that_gates_tools(
    host: _Host, asking: _Asking, hook: str
) -> None:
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
    host: _Host, asking: _Asking, memory: bool, asked: dict[str, Any], landed: Any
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
    host: _Host, asking: _Asking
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
    host: _Host, package: Path, hook: str, blocking: bool, remedy: str
) -> None:
    if not blocking:
        _without(package, "blocking-pre-tool-use-hook")

    said = refusal(lambda: host.opens(BOX, ENV, hooks=[hook]), "UnsupportedOperation")

    assert "harness cannot run where harness_env (env) says" in said
    assert said.endswith(remedy)


def test_a_machine_without_the_cli_is_refused_where_it_was_asked_for(
    host: _Host, asking: _Asking
) -> None:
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
    host: _Host,
    asking: _Asking,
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
    host: _Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failed(*_: Any, **__: Any) -> _Answer:
        raise TimeoutError  # its own, as a handshake that took too long raises it

    monkeypatch.setattr(controller.shared(), "start_turn", failed)

    said = refusal(lambda: host.opens(SHADOW, ENV), "HarnessUnrecoverable")

    assert "could not be asked whether scripted is there: TimeoutError" in said


def test_a_question_given_up_on_is_taken_down_once_it_has_started(
    host: _Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, go_on, cancelled = threading.Event(), threading.Event(), Cancelled()
    asked = _Answer(None)

    def slow(*_: Any, **__: Any) -> _Answer:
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


def test_a_harness_is_put_on_another_environment_s_machine(
    host: _Host, tmp_path: Path
) -> None:
    beside = tmp_path / "beside"
    beside.mkdir()
    (beside / "keep.txt").write_text("untouched", encoding="utf-8")
    session = host.opens(SHADOW, {**GPU, "on": {**GPU["on"], "workdir": str(beside)}})
    assert runs(session) == AFAR
    host.turn(session)
    session.closes()
    # Its mirror is kept apart: nothing is written where that environment works.
    (kept,) = beside.iterdir()
    assert kept.read_text(encoding="utf-8") == "untouched"
    assert runs(host.opens(SHADOW, HERE)) == IN_MIRROR


def test_a_machine_reached_two_ways_is_one(host: _Host, asking: _Asking) -> None:
    del asking
    known = {"machine_id": "m-1", "uid": 1000}
    asked = {**GPU, "on": {**GPU["on"], **known}}

    assert runs(host.opens(SHADOW, asked, where=known)) == NATIVE
    # Another user there reaches other files.
    assert runs(host.opens(SHADOW, asked, where={**known, "uid": 0})) == AFAR


@pytest.mark.parametrize("asked", [AUTO, ENV, HERE, GPU])
def test_a_session_has_its_tools_and_skills_wherever_its_harness_is(
    host: _Host, asking: _Asking, tmp_path: Path, asked: dict[str, Any]
) -> None:
    del asking
    tool: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    skill = {"name": "review", "at": str(tmp_path)}

    session = host.opens(SHADOW, asked, tools=[tool], skills=[skill])

    assert json.loads(host.turn(session, "where")["text"])["offered"] == ["note"]
    assert [(one.name, str(one.at)) for one in session.engine.loaded] == [
        ("review", str(tmp_path))
    ]


def test_a_session_that_moved_ends_the_cli_it_left_as_it_closes(host: _Host) -> None:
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


def test_a_harness_elsewhere_is_refused_for_work_on_a_tcp_target(host: _Host) -> None:
    listening = {"target": "tcp://node7:40123", "workspace": "/w"}

    said = refusal(lambda: host.opens(listening, GPU), "HarnessUnrecoverable")

    assert said.startswith(
        "ssh@[box]: scripted's harness cannot run where harness_env (ssh@[gpu]) says: "
    )
    assert "a tcp:// target is a serving half somebody else left listening" in said


def test_work_here_has_its_harness_here(host: _Host, tmp_path: Path) -> None:
    at = str(tmp_path)
    assert runs(host.opens(None, ENV, workdir=at)) is None
    assert runs(host.opens(None, HERE, workdir=at)) is None

    said = refusal(lambda: host.opens(None, GPU, workdir=at), "UnsupportedOperation")

    assert "harness cannot run where harness_env (ssh@[gpu]) says" in said
    gone = lambda: host.opens(None, workdir=str(tmp_path / "gone"))  # noqa: E731
    assert "is not a directory" in refusal(gone, "SessionError")


def test_a_harness_that_starts_no_program_is_refused_anywhere_asked(
    host: _Host, package: Path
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
    host: _Host, asked: dict[str, Any]
) -> None:
    session = host.opens(SHADOW, asked)
    was = runs(session)

    host.turn(session, hooks=("ask_user",))
    assert runs(session) == was
    host.turn(session)
    assert runs(session) == was


@pytest.mark.parametrize("hook", ["pre_tool_use", "permission_request"])
def test_a_hook_that_gates_tools_hung_later_on_a_native_cli_is_refused(
    host: _Host, asking: _Asking, hook: str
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
    host: _Host, asking: _Asking, workdir: str, asked: dict[str, Any]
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
    host: _Host, asking: _Asking
) -> None:
    session = host.opens(SHADOW, HERE)
    host.turn(session, "alpha")

    assert not moves(session, SHADOW)
    assert moves(session, SHADOW, workdir="/w/other")

    assert runs(session) == IN_MIRROR
    assert not asking.asked
    assert host.turn(session, "recall")["text"] == "alpha"


def test_a_harness_asked_for_elsewhere_before_any_turn_is_built_again(
    host: _Host, asking: _Asking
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
    host: _Host, written: list[str], anchor: dict[str, Any], asked: dict[str, Any]
) -> None:
    said = refusal(lambda: host.opens(anchor, asked), "UnsupportedOperation")

    assert written[0] in said
    assert "ssh://box" in said


def test_a_cli_beside_its_work_is_not_asked_about_its_project(
    host: _Host, asking: _Asking, written: list[str], tmp_path: Path
) -> None:
    del asking, written
    assert runs(host.opens(SHADOW, ENV)) == NATIVE
    here = host.opens(None, workdir=str(tmp_path))
    assert runs(here) is None
    said = refusal(lambda: moves(here, SHADOW, HERE), "UnsupportedOperation")
    assert "mcpServers" in said


def test_a_turn_is_refused_once_one_before_has_written_such_a_project(
    host: _Host, written: list[str]
) -> None:
    found, written[:] = list(written), []
    session = host.opens(SHADOW, HERE)
    host.turn(session, "write one")
    written += found

    assert "mcpServers" in refusal(lambda: host.turn(session), "UnsupportedOperation")
    written.clear()
    assert host.turn(session, "recall")["text"] == "write one"


def test_a_work_machine_that_cannot_be_read_drops_the_session(
    host: _Host, written: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    del written

    def quiet(*_: Any) -> list[str]:
        raise ConnectionResetError("the road went quiet")

    monkeypatch.setattr(crossing, "found", quiet)

    assert "went quiet" in refusal(lambda: host.opens(SHADOW, HERE), "HarnessDropped")


def test_a_turn_cut_while_its_project_is_read_asks_the_cli_nothing(
    host: _Host, written: list[str], monkeypatch: pytest.MonkeyPatch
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
    host: _Host, written: list[str], monkeypatch: pytest.MonkeyPatch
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
    host: _Host, asking: _Asking, tmp_path: Path, asked: dict[str, Any]
) -> None:
    del asking
    session = host.opens(SHADOW, asked)
    host.turn(session)

    said = refusal(lambda: session.keeps(tmp_path / "keep"), "UnsupportedOperation")

    assert "on another machine" in said
    assert not (tmp_path / "keep").exists()


def test_a_conversation_had_in_a_mirror_is_kept(host: _Host, tmp_path: Path) -> None:
    session = host.opens(SHADOW, HERE)
    refused = refusal(lambda: session.keeps(tmp_path), "SessionError")
    assert "has not been named yet" in refused
    host.turn(session, "papaya")

    held = session.keeps(tmp_path / "keep")

    assert held["harness"] == "scripted"
    later = host.opens(SHADOW, HERE, carry_on=held)
    assert host.turn(later, "recall")["text"] == "papaya"


def test_a_conversation_that_cannot_be_kept_leaves_nothing(
    host: _Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
    host: _Host, asking: _Asking, kept: dict[str, Any], tmp_path: Path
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
    host: _Host, asking: _Asking, kept: dict[str, Any], asked: dict[str, Any]
) -> None:
    del asking
    said = refusal(
        lambda: host.opens(SHADOW, asked, carry_on=kept), "UnsupportedOperation"
    )

    assert "onto another machine its CLI runs on" in said


def test_a_conversation_had_here_goes_on_here_once_its_session_works_elsewhere(
    host: _Host, asking: _Asking, tmp_path: Path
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


# --------------------------------------------- its own, after its driver process was lost


def _lacking(package: Path, trait: str) -> None:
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


def recorded(host: _Host) -> list[str]:
    return [
        said["conversation"]
        for method, said in host.peer.told
        if method == "session.record"
    ]


@pytest.mark.parametrize("asked", [AUTO, HERE])
@pytest.mark.parametrize("forks", [True, False])
def test_a_lost_conversation_goes_on_in_its_place(
    package: Path,
    host: _Host,
    asking: _Asking,
    lost: dict[str, Any],
    asked: dict[str, Any],
    forks: bool,
) -> None:
    """REQ-HRNDRV-028: whether or not its harness makes copies."""
    if not forks:
        _lacking(package, "forks")

    session = host.opens(SHADOW, asked, **lost)

    assert runs(session) == IN_MIRROR
    assert not asking.asked
    assert host.turn(session, "recall")["text"] == "papaya"
    assert recorded(host) == ["told"]
    host.turn(session)
    assert recorded(host) == ["told"]


@pytest.mark.parametrize(
    ("asked", "runs_there"), [(AUTO, NATIVE), (ENV, NATIVE), (GPU, AFAR)]
)
@pytest.mark.parametrize("forks", [True, False])
def test_a_lost_conversation_goes_on_where_its_cli_ran(
    package: Path,
    host: _Host,
    asking: _Asking,
    lost_there: dict[str, Any],
    asked: dict[str, Any],
    runs_there: object,
    forks: bool,
) -> None:
    """REQ-HRNDRV-028: in the CLI on another machine, put there as its session was."""
    del asking
    if not forks:
        _lacking(package, "forks")

    session = host.opens(SHADOW, asked, **lost_there)

    assert runs(session) == runs_there
    host.turn(session)
    assert recorded(host) == ["told"]


def test_a_lost_conversation_that_is_not_at_its_place_is_refused(
    host: _Host, lost: dict[str, Any], tmp_path: Path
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
    package: Path, host: _Host, lost: dict[str, Any]
) -> None:
    """REQ-HRNDRV-028."""
    _lacking(package, "resumes")

    said = refusal(lambda: host.opens(SHADOW, HERE, **lost), "UnsupportedOperation")

    assert said == "scripted cannot go on with a session"


def test_nothing_is_regained_without_the_conversation_it_is_of(
    host: _Host, lost: dict[str, Any]
) -> None:
    """REQ-HRNDRV-028."""
    del lost["carry_on"]

    with pytest.raises(ValueError, match="regain is only with carry_on"):
        host.opens(SHADOW, HERE, **lost)


@pytest.mark.parametrize(
    "said",
    ['conversation "told" not found', "Session told is already in use by process 7"],
)
def test_a_lost_conversation_its_cli_withholds_is_a_session_error(
    host: _Host, asking: _Asking, lost_there: dict[str, Any], said: str
) -> None:
    """REQ-HRNDRV-028: which only a CLI on another machine can say, in its first turn."""
    del asking
    withheld = json.dumps([["fail", 1, said]])
    session = host.opens(SHADOW, ENV, **lost_there)

    assert said in refusal(lambda: host.turn(session, withheld), "SessionError")
    # Of anything else that is not found, and once a turn has landed, it says nothing.
    other = json.dumps([["fail", 1, "the file was not found"]])
    refusal(lambda: host.turn(session, other), "HarnessUnrecoverable")
    host.turn(session)
    refusal(lambda: host.turn(session, withheld), "HarnessUnrecoverable")


def test_a_kept_conversation_that_is_another_s_or_gone_is_refused(
    host: _Host, kept: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
    host: _Host, kept: dict[str, Any]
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
    host: _Host,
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
    grok: _Host, tmp_path: Path, tooled: bool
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
