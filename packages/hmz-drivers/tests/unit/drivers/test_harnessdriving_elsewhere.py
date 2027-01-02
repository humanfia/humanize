"""A session whose harness its owner runs elsewhere than its work, or its work elsewhere than here.

No machine is reached and no CLI is started: the harness is
`tests/support/harnessdrivers/scripted`.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.drivers._internal import fence
from hmz.drivers._internal.hello import Plugin
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers._internal.wire import Fault
from hmz.drivers.harnessdriving import configuring, fencing, params, placing
from hmz.drivers.harnessdriving.checking import checked
from hmz.drivers.harnessdriving.served import Served
from hmz.harnessdrivers._engine import harnessed
from hmz.harnessdrivers._engine.base import AgentBase

from ...support.harness_owner import BUILTIN, SCRIPTED
from ...support.harness_talk import homed, opening
from .harness_here import (
    APART,
    LOCAL,
    MIRRORED,
    THERE,
    At,
    Host,
    lacking,
    refusal,
    runs,
    scripted,
    serving,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from hmz.drivers.harnessdriving.session import Session

FENCED = {"preset": "workspace-write", "network": True}
#: The CLI runs where the work is, as it was asked to and nowhere else.
ON_IT = THERE.asks(kind="env")
#: What :func:`runs` says of one in a mirror.
IN_MIRROR = ("here", "/mirrors/w")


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


# -------------------------------------------------------------------- where it may run


@pytest.mark.parametrize("at", [ON_IT, THERE, APART])
def test_a_memory_kept_out_only_here_keeps_the_harness_here(
    host: Host, monkeypatch: pytest.MonkeyPatch, at: At
) -> None:
    """One left to its owner is opened again by that, where it can be."""
    monkeypatch.setattr(host.served.driver().agent, "forgets_afar", False)
    agent = {**opening("/")["agent"], "memory": False}
    assert host.opens(MIRRORED, agent=agent)
    said = refusal(lambda: host.opens(at, agent=agent), "UnsupportedOperation")
    assert "keeps its own memory" in said
    assert host.opens(at, agent={**agent, "memory": True})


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
@pytest.mark.parametrize("at", [THERE, APART])
def test_a_hook_that_gates_tools_is_refused_to_a_harness_on_another_machine(
    host: Host, package: Path, at: At, hook: str, blocking: bool, remedy: str
) -> None:
    if not blocking:
        lacking(package, "blocking-pre-tool-use-hook")

    said = refusal(lambda: host.opens(at, hooks=[hook]), "UnsupportedOperation")

    assert f"a {hook} hook cannot gate the tools of a CLI on another machine" in said
    assert said.endswith(remedy)
    assert host.opens(MIRRORED, hooks=[hook])


@pytest.mark.parametrize("at", [THERE, MIRRORED, APART])
def test_a_session_has_its_tools_and_skills_wherever_its_harness_is(
    host: Host, tmp_path: Path, at: At
) -> None:
    tool: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    skill = {"name": "review", "at": str(tmp_path)}

    session = host.opens(at, tools=[tool], skills=[skill])

    assert json.loads(host.turn(session, "where")["text"])["offered"] == ["note"]
    assert [(one.name, str(one.at)) for one in session.engine.loaded] == [
        ("review", str(tmp_path))
    ]


def test_a_session_that_moved_ends_the_cli_it_left_as_it_closes(host: Host) -> None:
    session = host.opens(MIRRORED)
    host.turn(session)
    stopped: list[int] = []

    def ends(n: int) -> Callable[[], None]:
        return lambda: stopped.append(n)

    session.engine.stop = ends(0)
    assert host.moves(session, MIRRORED, workdir="/w/other")
    session.engine.stop = ends(1)
    session.closes()

    assert sorted(stopped) == [0, 1]


# ------------------------------------------------------------------ once it was put there


@pytest.mark.parametrize("at", [APART, MIRRORED])
def test_a_hook_hung_later_leaves_the_harness_where_it_was_put(
    host: Host, at: At
) -> None:
    session = host.opens(at)
    was = runs(session)

    host.turn(session, hooks=("ask_user",))
    assert runs(session) == was
    host.turn(session)
    assert runs(session) == was


@pytest.mark.parametrize("hook", ["pre_tool_use", "permission_request"])
def test_a_hook_that_gates_tools_hung_later_on_a_native_cli_is_refused(
    host: Host, hook: str
) -> None:
    session = host.opens(ON_IT)

    said = refusal(lambda: host.turn(session, hooks=(hook,)), "UnsupportedOperation")

    assert "harness cannot run where harness_env (env) says" in said
    assert f"a {hook} hook cannot gate the tools of a CLI on another machine" in said
    assert host.turn(session, "recall")["text"] == ""


@pytest.mark.parametrize(
    ("workdir", "at"),
    [("/w/desk", THERE), ("/w/other", THERE), ("/w/desk", APART)],
)
def test_a_session_with_a_turn_is_not_carried_to_another_harness(
    host: Host, workdir: str, at: At
) -> None:
    session = host.opens(MIRRORED)
    host.turn(session)
    was = session.placement

    said = refusal(
        lambda: host.moves(session, at, workdir=workdir), "UnsupportedOperation"
    )

    assert "where its harness first ran" in said
    assert session.placement == was
    assert runs(session) == IN_MIRROR


def test_a_later_turn_asking_nothing_carries_on_where_its_harness_ran(
    host: Host,
) -> None:
    session = host.opens(MIRRORED)
    host.turn(session, "alpha")

    assert not host.moves(session, MIRRORED)
    assert host.moves(session, MIRRORED, workdir="/w/other")

    assert runs(session) == IN_MIRROR
    assert host.turn(session, "recall")["text"] == "alpha"


def test_a_harness_asked_for_elsewhere_before_any_turn_is_built_again(
    host: Host,
) -> None:
    session = host.opens(THERE)

    assert host.moves(session, MIRRORED)

    assert runs(session) == IN_MIRROR


# ------------------------------------------------------------------ a conversation kept


@pytest.fixture
def kept(tmp_path: Path) -> dict[str, Any]:
    at = tmp_path / "run" / "kept"
    at.mkdir(parents=True)
    (at / "told").write_text(json.dumps(["papaya"]))
    return {"harness": "scripted", "id": "told", "at": str(at)}


@pytest.mark.parametrize("at", [THERE, APART])
def test_a_conversation_on_another_machine_is_not_kept_here(
    host: Host, tmp_path: Path, at: At
) -> None:
    session = host.opens(at)
    host.turn(session)

    said = refusal(lambda: session.keeps(tmp_path / "keep"), "UnsupportedOperation")

    assert "on another machine" in said
    assert not (tmp_path / "keep").exists()


def test_a_conversation_had_in_a_mirror_is_kept(host: Host, tmp_path: Path) -> None:
    session = host.opens(MIRRORED)
    refused = refusal(lambda: session.keeps(tmp_path), "SessionError")
    assert "has not been named yet" in refused
    host.turn(session, "papaya")

    held = session.keeps(tmp_path / "keep")

    assert held["harness"] == "scripted"
    later = host.opens(MIRRORED, carry_on=held)
    assert host.turn(later, "recall")["text"] == "papaya"


def test_a_conversation_that_cannot_be_kept_leaves_nothing(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = host.opens(workdir=str(tmp_path))
    host.turn(session)

    def gone(into: Path) -> None:
        into.mkdir(parents=True)
        raise RuntimeError("scripted: no conversation of that name")

    monkeypatch.setattr(session.conversation, "keep", gone)

    said = refusal(lambda: session.keeps(tmp_path / "keep"), "SessionError")

    assert "cannot be kept: scripted: no conversation" in said
    assert not list((tmp_path / "keep" / "scripted" / ".kept").iterdir())


def test_a_kept_conversation_is_carried_on_where_it_works(
    host: Host, kept: dict[str, Any], tmp_path: Path
) -> None:
    for one in ("one", "two", "three"):
        (tmp_path / one).mkdir()
    session = host.opens(workdir=str(tmp_path / "one"), carry_on=kept)
    # Moved before a turn cut its own from it, it is cut from the kept one again.
    assert host.moves(session, workdir=str(tmp_path / "two"))
    assert host.turn(session, "recall")["text"] == "papaya"
    assert host.moves(session, workdir=str(tmp_path / "three"))
    assert host.turn(session, "recall")["text"] == "papaya\nrecall"
    # Asked for nothing, its CLI is here, where the conversation is.
    assert runs(host.opens(MIRRORED, carry_on=kept)) == IN_MIRROR


@pytest.mark.parametrize("at", [THERE, APART])
def test_a_kept_conversation_is_refused_to_a_cli_on_another_machine(
    host: Host, kept: dict[str, Any], at: At
) -> None:
    said = refusal(lambda: host.opens(at, carry_on=kept), "UnsupportedOperation")

    assert "onto another machine its CLI runs on" in said


def test_a_conversation_had_here_goes_on_here_once_its_session_works_elsewhere(
    host: Host, tmp_path: Path
) -> None:
    """Its run's own, which nothing says was had where the work is now."""
    at = tmp_path / "run" / "scripted"
    at.mkdir(parents=True)
    (at / "told").write_text(json.dumps(["papaya"]))
    own = {"harness": "scripted", "id": "told", "at": str(at)}

    def goes_on(where: At, **over: Any) -> Session:
        kept = {**own, **over}
        return host.opens(where, sessions=str(at.parent), carry_on=kept)

    session = goes_on(MIRRORED)

    assert runs(session) == IN_MIRROR
    assert host.turn(session, "recall")["text"] == "papaya"
    assert json.loads((at / "told").read_text()) == ["papaya"]
    gone = refusal(lambda: goes_on(MIRRORED, id="untold"), "SessionError")
    assert "no conversation untold" in gone
    # On a machine it was not had on, its CLI would not find it.
    for afar in (THERE, APART):
        refusal(lambda where=afar: goes_on(where), "UnsupportedOperation")


# ------------------------------------------------------------- what it says of itself


def test_where_a_harness_runs_and_what_holds_it_is_its_owner_s_to_record(
    host: Host, tmp_path: Path
) -> None:
    """Its engine has nothing to say of it."""
    for at in (ON_IT, THERE, MIRRORED, APART, LOCAL):
        session = host.opens(at, workdir=str(tmp_path) if at is LOCAL else "/w/desk")
        host.turn(session, json.dumps([["say", "hi"]]))

    told = [said for method, said in host.peer.told if method == "session.record"]
    assert [set(one) for one in told] == [{"session_id", "conversation"}] * 5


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


@pytest.mark.parametrize("forks", [True, False])
def test_a_lost_conversation_goes_on_in_its_place(
    package: Path,
    host: Host,
    lost: dict[str, Any],
    forks: bool,
) -> None:
    """Whether or not its harness makes copies."""
    if not forks:
        _traitless(package, "forks")

    session = host.opens(MIRRORED, **lost)

    assert host.turn(session, "recall")["text"] == "papaya"
    assert recorded(host) == ["told"]
    host.turn(session)
    assert recorded(host) == ["told"]


@pytest.mark.parametrize("how", ["variable", "home"])
def test_a_lost_conversation_its_cli_keeps_itself_goes_on_here(
    host: Host,
    lost_there: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
) -> None:
    """Where the CLI has its home here, though none is kept with the run."""
    own = tmp_path / "me" / ".scripted"
    own.mkdir(parents=True)
    (own / "told").write_text(json.dumps(["papaya"]))
    at, where = MIRRORED, {"home": str(own), "kept": str(own)}
    if how == "home":
        monkeypatch.setenv("HOME", str(own.parent))
    else:
        at = at.asks(env_vars={"SCRIPTED_HOME": str(own)})

    session = host.opens(at, runs=where, **lost_there)

    assert host.turn(session, "recall")["text"] == "papaya"
    assert recorded(host) == ["told"]


@pytest.mark.parametrize("at", [THERE, APART])
@pytest.mark.parametrize("forks", [True, False])
def test_a_lost_conversation_goes_on_where_its_cli_ran(
    package: Path,
    host: Host,
    lost_there: dict[str, Any],
    at: At,
    forks: bool,
) -> None:
    """In the CLI on another machine, put there as its session was."""
    if not forks:
        _traitless(package, "forks")

    session = host.opens(at, **lost_there)

    host.turn(session)
    assert recorded(host) == ["told"]


def test_a_lost_conversation_that_is_not_at_its_place_is_refused(
    host: Host, lost: dict[str, Any], tmp_path: Path
) -> None:
    """As those of others, which are there, do not stand for it."""

    def regains(**over: Any) -> Callable[[], object]:
        kept: dict[str, Any] = {**lost["carry_on"], **over}
        asked: dict[str, Any] = {**lost, "carry_on": kept}
        return lambda: host.opens(MIRRORED, **asked)

    said = refusal(regains(id="untold"), "SessionError")
    assert "cannot go on: scripted: no conversation untold" in said
    other = str(tmp_path / "other" / "scripted")
    assert "is kept at" in refusal(regains(at=other), "SessionError")
    refusal(regains(harness="codex"), "UnsupportedOperation")


def test_a_cli_that_takes_no_conversation_up_again_regains_none(
    package: Path, host: Host, lost: dict[str, Any]
) -> None:
    _traitless(package, "resumes")

    said = refusal(lambda: host.opens(MIRRORED, **lost), "UnsupportedOperation")

    assert said == "scripted cannot go on with a session"


def test_nothing_is_regained_without_the_conversation_it_is_of(
    host: Host, lost: dict[str, Any]
) -> None:
    del lost["carry_on"]

    with pytest.raises(ValueError, match="regain is only with carry_on"):
        host.opens(MIRRORED, **lost)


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
    lost_there: dict[str, Any],
    said: str,
    gone: bool,
) -> None:
    """Which only a CLI on another machine can say, in its first turn."""
    withheld = json.dumps([["fail", 1, said]])
    session = host.opens(THERE, **lost_there)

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
    host: Host, lost_there: dict[str, Any], did: list[Any]
) -> None:
    """Its prompt was sent, whatever its CLI says as it goes."""
    session = host.opens(THERE, **lost_there)
    steps = [did, ["fail", 1, "failed to record: thread told not found"]]

    with pytest.raises(Fault) as why:
        host.turn(session, json.dumps(steps))

    assert why.value.kind == "HarnessUnrecoverable"
    assert "lost" not in why.value.data


@pytest.mark.parametrize("said", [*GONE, *HAD])
def test_a_fork_of_a_conversation_its_cli_withholds_is_a_session_error(
    host: Host, lost_there: dict[str, Any], said: str
) -> None:
    """Until it has one of its own."""
    withheld = json.dumps([["fail", 1, said]])
    session = host.opens(THERE, **lost_there)
    kept: dict[str, Any] = {
        "sessions": lost_there["sessions"],
        "forked": session.origin(),
    }
    fork = host.opens(THERE, **kept)

    with pytest.raises(Fault) as why:
        host.turn(fork, withheld)

    assert (why.value.kind, said in str(why.value)) == ("SessionError", True)
    # Which is said only of a session opened with the conversation itself.
    assert "lost" not in why.value.data
    host.turn(fork)
    refusal(lambda: host.turn(fork, withheld), "HarnessUnrecoverable")


@pytest.mark.parametrize("at", [THERE, APART])
def test_a_lost_conversation_is_forked_before_its_next_turn(
    host: Host, lost_there: dict[str, Any], at: At
) -> None:
    """Wherever its CLI runs."""
    session = host.opens(at, **lost_there)
    cast("Any", session.conversation).said = ["papaya"]  # what its CLI there has of it

    fork = host.opens(at, sessions=lost_there["sessions"], forked=session.origin())

    assert runs(fork) == runs(session)
    assert host.turn(fork, "recall")["text"] == "papaya"
    assert host.turn(session, "recall")["text"] == "papaya"
    named, own = recorded(host)
    assert own == "told"
    assert named != own


@pytest.mark.parametrize("at", [THERE, APART])
def test_a_lost_conversation_moves_before_its_next_turn(
    host: Host, lost_there: dict[str, Any], at: At
) -> None:
    """And once more before it has taken one."""
    session = host.opens(at, **lost_there)
    cast("Any", session.conversation).said = ["papaya"]

    # Its harness stays where it ran.
    other = APART if at is THERE else THERE
    refusal(lambda: host.moves(session, other), "UnsupportedOperation")
    for workdir in ("/w/other", "/w/third"):
        assert host.moves(session, at, workdir=workdir)
        assert runs(session) == (at.where, workdir)

    said = json.loads(host.turn(session, "where")["text"])
    assert said["cwd"] == "/w/third"
    assert host.turn(session, "recall")["text"] == "papaya\nwhere"
    (named,) = set(recorded(host))
    assert named != "told"


def test_a_harness_that_makes_no_copies_moves_no_lost_conversation(
    package: Path, host: Host, lost_there: dict[str, Any]
) -> None:
    """It is left where it was, and goes on there."""
    _traitless(package, "forks")
    session = host.opens(THERE, **lost_there)

    refusal(
        lambda: host.moves(session, THERE, workdir="/w/other"), "UnsupportedOperation"
    )

    host.turn(session)
    assert recorded(host) == ["told"]


def test_a_kept_conversation_that_is_another_s_or_gone_is_refused(
    host: Host, kept: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = str(tmp_path)

    def carried(**over: Any) -> Callable[[], object]:
        return lambda: host.opens(workdir=at, carry_on={**kept, **over})

    other = refusal(carried(harness="codex"), "UnsupportedOperation")
    assert "scripted cannot carry on a conversation codex kept" in other
    gone = refusal(carried(id="gone"), "SessionError")
    assert "cannot be forked: scripted: no conversation" in gone
    session = host.opens(workdir=at, carry_on=kept)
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
            lambda: host.opens(MIRRORED, carry_on=kept), "UnsupportedOperation"
        )
        assert "into a mirror of another machine's" in said
        carried = host.opens(At(), carry_on=kept)
        assert host.turn(carried, "recall")["text"] == "papaya"
    finally:
        module.Conversation.forks_elsewhere = True


# --------------------------------------------------------------------------- its fence


def test_a_permission_no_fence_can_be_drawn_for_is_refused(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before its harness is asked whether it could be held to that."""
    agent = configuring.configured(
        host.served, params.Agent.model_validate(opening("/")["agent"]), Cancelled()
    )
    granted = fencing.permitted(params.Permission.model_validate(FENCED))
    at = placing.placed(params.Placement.model_validate(LOCAL.placement("/w/desk")))
    assert agent.settled(granted, at, frozenset()).web_search is None

    def refuses(**_: Any) -> Any:
        raise ValueError("no such scope")

    monkeypatch.setattr(fence.Fence, "of", refuses)
    said = refusal(
        lambda: agent.settled(granted, at, frozenset()), "HarnessUnrecoverable"
    )
    assert said == "no such scope"


@pytest.mark.parametrize("network", [True, False])
def test_the_web_tools_of_a_cli_are_on_where_its_permission_has_the_network(
    network: bool,
) -> None:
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
            placement = placing.placed(
                params.Placement.model_validate(LOCAL.placement("/w"))
            )
            config = agent.settled(permission, placement, frozenset())
            assert config.web_search is network, name
    finally:
        harnessed.register(before)


@pytest.mark.parametrize("tooled", [True, False])
def test_grok_offered_a_flow_s_tools_takes_no_turn_whose_fence_writes_nothing(
    grok: Host, tmp_path: Path, tooled: bool
) -> None:
    tool: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    session = grok.opens(
        workdir=str(tmp_path / "work"),
        agent={**opening("/")["agent"], "harness": "grok", "model": "m"},
        permission={"preset": "read-only", "network": True},
        tools=[tool] if tooled else [],
        runs={"fenced": True},
    )

    said = refusal(lambda: grok.turn(session), "HarnessUnrecoverable")

    # Offered none it is started, as the stand-in that only fails.
    assert ("fence writes nothing" in said) == tooled


def test_a_session_in_a_directory_made_later_is_decided_under_a_home_that_is_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A worktree is made later and is never `/`: decided as any directory but `/` is."""

    def refuses(_: AgentBase, drawn: fence.Fence) -> str:
        return "" if drawn.open else "it is held"

    monkeypatch.setattr(AgentBase, "refuses", refuses)
    monkeypatch.setenv("HOME", "/")
    known = {**opening("/")["agent"], "harness": "scripted", "model": "counted-one"}
    with serving(SCRIPTED) as one:
        for dirs in ([], ["/"]):
            asked = {
                "agent": known,
                "permission": FENCED,
                "dirs": dirs,
                "elsewhere": False,
                "fenceless": False,
            }
            said = checked(
                one.served, params.AgentCheck.model_validate(asked), Cancelled()
            )
            assert said["unheld"] == "it is held"
