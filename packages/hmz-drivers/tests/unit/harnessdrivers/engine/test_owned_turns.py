"""The clocks of a turn, where the owner of its process started the CLI it rides."""

from __future__ import annotations

import signal
import subprocess
import threading
import time
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.harnessdrivers._engine import session_process
from hmz.harnessdrivers._engine.background import BackgroundWait
from hmz.harnessdrivers._engine.event import Failed, Unrecoverable
from hmz.harnessdrivers._engine.launch import Launch, popen
from hmz.harnessdrivers._engine.owned import Process
from hmz.harnessdrivers._engine.session_process import StreamSessionBase
from hmz.harnessdrivers._engine.watchdog import Watchdog
from tests.support.harness.doubles_core import Scripted

from ....support.owner_here import Here

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.harnessdrivers._engine.base import AgentBase, SessionBase
    from hmz.harnessdrivers._engine.event import Event

pytestmark = pytest.mark.usefixtures("_quickly")


@pytest.fixture
def _quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hmz.harnessdrivers._engine.watchdog._TICK", 0.02)


@pytest.fixture
def here(tmp_path: Path) -> Here:
    return Here(tmp_path)


def session(here: Here) -> tuple[Any, list[str]]:
    """A session whose CLI the owner starts, and what is noticed of it."""
    agent = Scripted()
    agent.owned = here.session()
    said: list[str] = []

    def told(_agent: AgentBase, _session: SessionBase | None, event: Event) -> None:
        if event.kind == "notice":
            said.append(event.text)

    agent.watch(told)
    return agent.new(), said


def started(here: Here, script: str) -> Process:
    made = popen(
        Launch(["sh", "-c", script], owned=here.session().start({})),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    assert isinstance(made, Process)
    return made


def looks(here: Here, **said: Any) -> None:
    """Has every look answer with that besides what it saw."""
    was = here.on["process.look"]
    here.on["process.look"] = lambda asked: {**was(asked), **said}


def until(is_so: Callable[[], object]) -> None:
    end = time.monotonic() + 20
    while not is_so():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_a_cli_that_waits_for_its_owner_is_not_silent(here: Here) -> None:
    """Nor is one whose child does, as `waiting` is above 0 for both."""
    looks(here, waiting=1)
    talk, said = session(here)
    proc = started(here, "sleep 60")
    with Watchdog(talk, riding=lambda: proc, window=0.3) as watch:
        time.sleep(1.5)
        assert watch.wedged() is None
    assert said == []
    proc.stops(0)


def test_a_program_beside_the_one_it_rides_may_wait(here: Here) -> None:
    beside = started(here, "sleep 60")
    was = here.on["process.look"]
    here.on["process.look"] = lambda asked: {
        **was(asked),
        "waiting": int(asked["process"] == beside.id),
    }
    talk, said = session(here)
    proc = started(here, "sleep 60")
    with Watchdog(talk, riding=lambda: proc, window=0.3):
        time.sleep(1)
    assert said == []
    proc.stops(0)
    beside.stops(0)


@pytest.mark.parametrize("deaf", [False, True])
def test_a_cli_that_says_nothing_is_ended_by_its_owner(
    here: Here, *, deaf: bool
) -> None:
    talk, said = session(here)
    proc = started(
        here,
        f"trap '{'' if deaf else 'exit 1'}' TERM; echo up; while :; do sleep 1; done",
    )
    assert proc.stdout is not None
    assert proc.stdout.readline() == "up\n"
    with Watchdog(talk, riding=lambda: proc, window=0.3) as watch:
        assert proc.stdout.read() == ""
        assert watch.wedged() is not None
    assert here.of("process.signal")[0]["signal"] == signal.SIGTERM
    assert any("has said nothing" in one for one in said)
    assert here.of("process.stop") or not deaf


class _Refusing(StreamSessionBase):
    """One whose CLI refuses before it has read a word."""

    def _command(self) -> list[str]:
        return ["sh", "-c", "echo '401 unauthorized' >&2; exit 3"]

    def _write(self, text: str, ticket: str = "") -> str:
        return f"{text}{ticket}\n"

    def _read(self, line: str) -> list[Event]:
        raise AssertionError(line)


def test_a_cli_its_owner_says_has_ended_is_reported_in_its_words(
    here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    writes = here.on["process.write"]
    said: list[dict[str, Any]] = []

    def ended(asked: dict[str, Any]) -> dict[str, Any]:
        here.programs.last().ran.wait(20)
        said.append(writes(asked))
        return said[-1]

    here.on["process.write"] = ended
    # Which comes after that answer, as it may.
    exited = here.owner.exited

    def later(*told: Any) -> None:
        until(lambda: said)
        exited(*told)

    monkeypatch.setattr(here.owner, "exited", later)
    agent = Scripted(session=cast("Any", _Refusing))
    agent.owned = here.session()
    with pytest.raises(Failed, match="401 unauthorized") as failed:
        agent.new()("hello")
    assert said[0] == {"open": False}
    assert failed.value.returncode == 3


class _Reading(_Refusing):
    """One whose CLI reads its prompt and ends, or takes no more of it and stays."""

    stays = False

    def _command(self) -> list[str]:
        does = "exec <&-; sleep 60" if self.stays else "read -r x; exit 9"
        return ["sh", "-c", does]


class _Staying(_Reading):
    stays = True


@pytest.mark.parametrize("spent", ["", "seconds"])
def test_a_cli_that_read_its_prompt_and_ended_says_how_alone(
    here: Here, monkeypatch: pytest.MonkeyPatch, spent: str
) -> None:
    """Whether the owner told first of its end or of the prompt, which it had read.

    And where its budget is spent, which ends no CLI before the answer that it is at.
    """
    writes = here.on["process.write"]
    said: list[dict[str, Any]] = []

    def ended(asked: dict[str, Any]) -> dict[str, Any]:
        writes(asked)
        here.programs.last().ran.wait(20)
        monkeypatch.setattr(talk, "_over", spent)
        said.append({"open": False})
        return said[-1]

    here.on["process.write"] = ended
    exited = here.owner.exited

    def later(*told: Any) -> None:
        until(lambda: said)
        time.sleep(0.2)
        exited(*told)

    monkeypatch.setattr(here.owner, "exited", later)
    agent = Scripted(session=cast("Any", _Reading))
    agent.owned = here.session()
    talk = agent.new()
    with pytest.raises(Failed) as failed:
        talk("hello")
    assert failed.value.returncode == 9
    assert str(failed.value).endswith("returned non-zero exit status 9.")


def test_a_turn_cut_off_as_its_cli_takes_no_more_is_over_at_once(here: Here) -> None:
    here.on["process.write"] = lambda _asked: {"open": False}
    agent = Scripted(session=cast("Any", _Staying))
    agent.owned = here.session()
    talk = agent.new()
    began: list[float] = []

    def cuts() -> None:
        until(lambda: here.of("process.write"))
        began.append(time.monotonic())
        talk.interrupt(why="enough")

    cutting = threading.Thread(target=cuts)
    cutting.start()
    assert talk("hello") == ""
    took = time.monotonic() - began[0]
    cutting.join()
    assert took < session_process.DRAIN_SECONDS / 2


def test_a_cli_that_takes_no_more_and_stays_is_not_told_by_how_it_was_ended(
    here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    here.on["process.write"] = lambda _asked: {"open": False}
    monkeypatch.setattr(session_process, "DRAIN_SECONDS", 0.5)
    agent = Scripted(session=cast("Any", _Staying))
    agent.owned = here.session()
    with pytest.raises(Failed, match="the agent is no longer listening") as failed:
        agent.new()("hello")
    assert failed.value.returncode == 1


def test_what_a_turn_leaves_running_is_waited_for(here: Here) -> None:
    proc = started(here, "sleep 0.2 & read -r x")
    before = frozenset[Any]()
    until(lambda: BackgroundWait.snapshot_children(proc))
    BackgroundWait.await_children(session(here)[0], proc, before)
    assert not BackgroundWait.snapshot_children(proc)
    proc.stops(0)


def test_what_ran_before_the_turn_is_not_the_turns(here: Here) -> None:
    proc = started(here, "sleep 60 & echo up; read -r x")
    until(lambda: BackgroundWait.snapshot_children(proc))
    before = BackgroundWait.snapshot_children(proc)
    BackgroundWait.await_children(session(here)[0], proc, before)
    assert BackgroundWait.snapshot_children(proc) == before
    proc.stops(0)


@pytest.mark.parametrize("writing", [False, True])
def test_a_session_is_closed_though_its_cli_reads_nothing(
    here: Here, *, writing: bool
) -> None:
    agent = Scripted(session=cast("Any", _Refusing))
    agent.owned = here.session()
    closed = cast("Any", agent.new())
    closed._proc = started(here, "exec sleep 600")  # noqa: SLF001
    if writing:
        # More than any pipe holds.
        said = ("x" * (1 << 20),)
        threading.Thread(target=closed._say, args=said, daemon=True).start()  # noqa: SLF001
        until(closed._writing.locked)  # noqa: SLF001
    closing = threading.Thread(target=closed.close, daemon=True)
    closing.start()
    closing.join(30)
    assert not closing.is_alive()
    assert here.of("process.stop")


def test_what_runs_past_what_is_allowed_is_ended(here: Here) -> None:
    proc = started(here, "sleep 60 & read -r x")
    until(lambda: BackgroundWait.snapshot_children(proc))
    with pytest.raises(Unrecoverable, match="still running"):
        BackgroundWait.await_children(
            session(here)[0], proc, frozenset(), limit=0.1, cleanup=0.5
        )
    assert not BackgroundWait.snapshot_children(proc)
    assert proc.poll() is None
    proc.stops(0)


def test_what_runs_past_a_cli_that_ended_is_ended_too(here: Here) -> None:
    """Its program is signalled no more once its end was told."""
    proc = started(here, "sleep 60 >&- 2>&- & read -r x")
    until(lambda: BackgroundWait.snapshot_children(proc))
    assert proc.stdin is not None
    ending = threading.Timer(0.5, proc.stdin.close)
    ending.start()
    here.on["process.signal"] = lambda _asked: {
        "error": {"message": "it has ended", "data": {"kind": "NotFound"}}
    }
    with pytest.raises(Unrecoverable, match="still running"):
        BackgroundWait.await_children(
            session(here)[0], proc, frozenset(), limit=2, cleanup=0.2
        )
    assert proc.poll() == 1
    assert not proc.looks().tree


def test_what_was_detached_is_not_waited_for(here: Here) -> None:
    """Though the owner has it still, and says so."""
    proc = started(
        here, "echo up; read -r x; (sleep 60 >&- 2>&- &); echo done; read -r y"
    )
    assert proc.stdin is not None
    assert proc.stdout is not None
    assert proc.stdout.readline() == "up\n"
    before = BackgroundWait.snapshot_children(proc)
    proc.stdin.write("\n")
    proc.stdin.flush()
    assert proc.stdout.readline() == "done\n"
    until(lambda: not BackgroundWait.snapshot_children(proc))
    assert len(proc.looks().tree or ()) == 2
    BackgroundWait.await_children(session(here)[0], proc, before, limit=0, cleanup=0)
    assert len(proc.looks().tree or ()) == 2
    proc.stdin.close()
    proc.wait(20)
    BackgroundWait.await_tree(session(here)[0], proc, limit=0, cleanup=0)
    proc.stops(0)


def test_what_is_waited_for_is_so_though_it_loses_its_parent(here: Here) -> None:
    proc = started(here, "sh -c 'sleep 2 & sleep 0.5; :'; read -r x")
    until(lambda: len(BackgroundWait.snapshot_children(proc)) >= 2)
    BackgroundWait.await_children(session(here)[0], proc, frozenset())
    assert len(proc.looks().tree or ()) == 1
    proc.stops(0)


def test_what_a_command_left_is_ended_past_what_is_allowed(here: Here) -> None:
    proc = started(here, "sleep 60 >&- 2>&- & read -r x")
    until(lambda: BackgroundWait.snapshot_children(proc))
    assert proc.stdin is not None
    proc.stdin.close()
    proc.wait(20)
    assert proc.looks().tree
    with pytest.raises(Unrecoverable, match="still running"):
        BackgroundWait.await_tree(session(here)[0], proc, limit=0.1, cleanup=0.2)
    assert not proc.looks().tree
