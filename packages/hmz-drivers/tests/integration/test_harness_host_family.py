"""OpenCode and its kin over the wire, each started by the owner of its driver's process.

What holds of every one of them: stand-ins on PATH, started for real.
"""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from tests.support.daemon.agents_helpers import OPENCODE
from tests.support.doubles_agents import CHATTING, Standins, standins

from ..support.harness_owner import BUILTIN, Owner
from ..support.harness_programs import KEPT, fault, runs, starting
from ..support.harness_talk import Talk, agent, homed, opening, placement
from .test_agents_omp import OMP
from .test_agents_pi import PI
from .test_agents_qwen import QWEN

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: Put before a stand-in of OpenCode's: its database, which knows each conversation it was in.
DATABASE = r"""
import contextlib, sqlite3

data = os.environ.get("XDG_DATA_HOME") or os.path.join(os.environ["HOME"], ".local/share")
kept = pathlib.Path(data, NAMED, NAMED + ".db")
kept.parent.mkdir(parents=True, exist_ok=True)
with contextlib.closing(sqlite3.connect(kept)) as rows, rows:
    rows.execute("create table if not exists session (id primary key, time_created)")
    rows.execute("insert or ignore into session values (?, 0)",
                 (flags.get("--session", "ses_stand_in"),))
"""

#: Put before one that logs each conversation in a file of its home: the log of the one it is in.
LOGGED = r"""
def logged(at, id):
    kept = pathlib.Path(os.environ[HOME], at.format(id=id))
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.touch()

"""

#: And of omp's, whose conversation is named by what it answers.
NAMED = r"""
unnamed = out


def out(obj):
    if obj.get("command") == "get_state":
        logged("sessions/work/0_{id}.jsonl", obj["data"]["sessionId"])
    unnamed(obj)

"""

#: By harness, its stand-in and the model it is asked for.
FAMILY = {
    "pi": (
        "HOME = 'PI_CODING_AGENT_DIR'\n"
        + LOGGED
        + "logged('sessions/work/0_{id}.jsonl', flags['--session-id'])\n"
        + PI,
        "vendor/stand-in",
    ),
    "qwen": (
        "HOME = 'QWEN_HOME'\n"
        + LOGGED
        + "logged('projects/work/chats/{id}.jsonl', "
        + "flags.get('--resume') or flags['--session-id'])\n"
        + CHATTING
        + QWEN,
        "stand-in",
    ),
    "mimo": ("NAMED = 'mimocode'\n" + DATABASE + OPENCODE, "vendor/stand-in"),
    "omp": ("HOME = 'PI_CODING_AGENT_DIR'\n" + LOGGED + NAMED + OMP, "vendor/stand-in"),
    "opencode": ("NAMED = 'opencode'\n" + DATABASE + OPENCODE, "vendor/stand-in"),
}

#: Those that keep their conversations in a database.
DATABASED = ("mimo", "opencode")


@pytest.fixture(params=FAMILY)
def harness(request: pytest.FixtureRequest) -> str:
    return request.param


@pytest.fixture
def held(harness: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    (tmp_path / "work").mkdir()
    made = standins(tmp_path, monkeypatch)
    made.install(harness, FAMILY[harness][0])
    return made


@pytest.fixture
def owner(held: Standins, harness: str, tmp_path: Path) -> Iterator[Owner]:
    del held
    with starting(Owner(BUILTIN / harness), tmp_path) as one:
        yield one


def talks(owner: Owner, tmp_path: Path, **over: Any) -> Talk:
    named = owner.plugin["id"]
    # Mimocode's own memory is kept out of a turn only where a run keeps its sessions.
    asked = agent(harness=named, model=FAMILY[named][1], effort="", memory=True)
    return Talk(owner, tmp_path / "work", agent=asked, **over)


def prompts(held: Standins) -> list[str]:
    """What the CLI was told to do, without what omp notes of being asked its session."""
    return [one for one in held.said() if not one.startswith("get_state ")]


def running(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def test_turn_after_turn_is_one_conversation(
    owner: Owner, held: Standins, tmp_path: Path
) -> None:
    talk = talks(owner, tmp_path)
    assert talk.turn(prompt="one")["text"] == "one"
    assert talk.turn(prompt="two")["text"] == "two"
    assert prompts(held) == ["one", "two"]
    assert {one.cwd for one in held.calls()} == {str(tmp_path / "work")}
    assert len({one["conversation"] for one in owner.of("session.record")}) == 1
    # Each turn is billed its own.
    spent = [owner.of("turn.usage", turn_id=f"s1-t{n}")[-1] for n in (1, 2)]
    assert spent[0]["models"] == spent[1]["models"]


def test_a_cli_that_dies_in_its_turn_fails_that_turn_alone(
    owner: Owner, held: Standins, tmp_path: Path
) -> None:
    talk = talks(owner, tmp_path)
    talk.turn(prompt="one")
    why = talk.start(prompt="crash").refused()
    assert why.data["returncode"] == 3
    assert "something broke" in why.message
    assert talk.turn(prompt="two")["text"] == "two"
    assert prompts(held) == ["one", "crash", "two"]
    assert len({one["conversation"] for one in owner.of("session.record")}) == 1


def test_a_turn_given_up_ends_its_cli_and_the_next_is_taken(
    owner: Owner, held: Standins, tmp_path: Path
) -> None:
    talk = talks(owner, tmp_path)
    going = talk.start(prompt="hang")
    owner.waits(lambda: "hang" in prompts(held))
    pid = held.calls()[-1].pid
    assert running(pid)
    going.cancel()
    assert going.refused().kind == "Cancelled"
    owner.waits(lambda: not running(pid), 30)
    assert talk.turn(prompt="two")["text"] == "two"


@pytest.mark.parametrize(
    ("harness", "method"),
    [
        *((harness, "process.start") for harness in FAMILY),
        *((harness, "home.open") for harness in ("pi", "qwen", "omp")),
        ("opencode", "process.run"),
    ],
    indirect=["harness"],
)
@pytest.mark.parametrize("kind", ["HarnessSandboxed", "HarnessMissing"])
def test_what_the_owner_refuses_a_cli_for_is_what_the_turn_is_refused_with(
    owner: Owner, held: Standins, tmp_path: Path, method: str, kind: str
) -> None:
    """Its kind and its words, whichever it was asked first; and no CLI goes on without it."""
    why = "nothing of this machine's holds it"
    owner.on[method] = lambda _asked: fault(kind, why)
    refused = talks(owner, tmp_path).start(prompt="one").refused()
    assert (refused.kind, refused.message) == (kind, why)
    assert "one" not in prompts(held)


#: A machine that the work is on, and another that the harness is asked to run on.
BOX: dict[str, Any] = {"target": "ssh://box", "workspace": "/w"}
GPU: dict[str, Any] = {"target": "ssh://gpu", "workspace": "/"}


@pytest.mark.parametrize("harness", ["mimo", "omp", "qwen"], indirect=True)
@pytest.mark.parametrize(
    ("asked", "where", "choice"),
    [
        ({"kind": "env"}, "there", "env"),
        (
            {"kind": "env", "on": placement("/", driver="ssh", provider="gpu")},
            "apart",
            "ssh@[gpu]",
        ),
    ],
)
def test_a_memory_kept_out_only_here_refuses_a_harness_asked_to_run_elsewhere(
    owner: Owner,
    held: Standins,
    tmp_path: Path,
    asked: dict[str, Any],
    where: str,
    choice: str,
) -> None:
    """In the words that name the runtime, what was asked of it and what to ask instead."""
    named = owner.plugin["id"]
    if on := asked.get("on"):
        asked = {**asked, "on": {**on, "anchor": GPU}}
    at = placement("/w", driver="ssh", provider="box", anchor=BOX, harness=asked)
    refused = owner.refused(
        "session.open",
        **opening(
            "/w",
            agent=agent(harness=named, model=FAMILY[named][1], effort="", memory=False),
            placement=at,
            runs=runs(tmp_path, where=where, cwd="/w", given=None),
        ),
    )
    assert refused.kind == "UnsupportedOperation"
    assert refused.message == (
        f"ssh@[box]: {named}'s harness cannot run where harness_env ({choice}) says: {named} "
        "keeps its own memory out of a turn only where this machine starts it; pass no "
        "harness_env, or a LocalEnv"
    )
    assert not held.calls()


@pytest.mark.parametrize("harness", ["qwen"], indirect=True)
def test_a_memory_of_the_run_s_refuses_a_harness_asked_to_run_elsewhere(
    owner: Owner, tmp_path: Path
) -> None:
    at = {"driver": "ssh", "provider": "box", "anchor": BOX, "harness": {"kind": "env"}}
    scoped = {"memory": True, "memory_dir": str(tmp_path / "memory")}
    refused = owner.refused(
        "session.open",
        **opening(
            "/w",
            agent=agent(harness="qwen", model=FAMILY["qwen"][1], effort="", **scoped),
            placement=placement("/w", **at),
            runs=runs(tmp_path, where="there", cwd="/w", given=None),
        ),
    )
    assert refused.kind == "UnsupportedOperation"
    assert refused.message == (
        "ssh@[box]: qwen's harness cannot run where harness_env (env) says: qwen scopes its "
        "own memory to this machine's run directory only where this machine starts it; pass no "
        "harness_env, or a LocalEnv"
    )


@pytest.mark.parametrize("harness", ["dsh", "kimi", "mcode"])
@pytest.mark.parametrize("kind", ["env", "auto"])
def test_a_cli_driven_only_here_refuses_to_run_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness: str, kind: str
) -> None:
    """In the same words, and in its own where nobody asked it to: its owner opens it again."""
    homed(tmp_path, monkeypatch)
    at = {"driver": "ssh", "provider": "box", "anchor": BOX, "harness": {"kind": kind}}
    with starting(Owner(BUILTIN / harness), tmp_path) as owner:
        refused = owner.refused(
            "session.open",
            **opening(
                "/w",
                agent=agent(harness=harness, model="a/b", effort="", memory=True),
                placement=placement("/w", **at),
                runs=runs(tmp_path, where="there", cwd="/w", given=None),
            ),
        )
    asked = f"ssh@[box]: {harness}'s harness cannot run where harness_env (env) says: "
    assert refused.kind == "UnsupportedOperation"
    assert refused.message == (
        f"{asked if kind == 'env' else ''}{harness} is driven only where this machine "
        "starts it; pass no harness_env, or a LocalEnv"
    )


def test_the_conversation_of_a_lost_driver_goes_on_in_another(
    held: Standins, harness: str, tmp_path: Path
) -> None:
    sessions = tmp_path / "run"
    owner = starting(Owner(BUILTIN / harness), tmp_path)
    talk = talks(owner, tmp_path, sessions=str(sessions))
    talk.turn(prompt="one")
    talk.start(prompt="hang")
    owner.waits(lambda: "hang" in prompts(held))
    owner.process.kill()
    owner.process.wait()
    owner.lets_go()
    (id_,) = {one["conversation"] for one in owner.of("session.record")}

    at = sessions / harness
    if harness in DATABASED:
        # The daemon has the CLI's own directory answered with the run's; this owner holds a
        # program to nothing, so its database is where the user's is.
        shutil.copytree(
            KEPT[harness].of_user(tmp_path / "home"), at, dirs_exist_ok=True
        )

    kept = {"harness": harness, "id": id_, "at": str(at)}
    with starting(Owner(BUILTIN / harness), tmp_path) as another:
        over = {"sessions": str(sessions), "carry_on": kept, "regain": True}
        assert talks(another, tmp_path, **over).turn(prompt="two")["text"] == "two"
        assert {one["conversation"] for one in another.of("session.record")} == {id_}
    assert prompts(held) == ["one", "hang", "two"]
