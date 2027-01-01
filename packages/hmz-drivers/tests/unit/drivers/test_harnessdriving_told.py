"""What the host of a harness driver makes of failures, moments, fences and waits."""

from __future__ import annotations

import subprocess
import threading
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import backends
from hmz.coganchor import fence as coganchor_fence
from hmz.coganchor.agents import (
    Failed,
    Moment,
    Occasion,
    Question,
    Stopped,
    Unfenced,
    Unrecoverable,
    Usage,
    Verdict,
)
from hmz.coganchor.anchor import NotInstalled
from hmz.coganchor.types import Billing, Counting
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers._internal.wire import Fault
from hmz.drivers.harnessdriving import faults, fencing, params
from hmz.drivers.harnessdriving.channel import Channel
from hmz.drivers.harnessdriving.moments import Moments
from hmz.drivers.harnessdriving.waiting import Late, Turnstile, waited

if TYPE_CHECKING:
    from collections.abc import Callable

# ------------------------------------------------------------------------------ failures


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (NotInstalled("claude is not installed"), "HarnessNotInstalled"),
        (Unfenced("no landlock"), "HarnessSandboxed"),
        (Stopped("stopped"), "SessionError"),
        (Failed(1, ["x"], fault="throttled"), "HarnessThrottled"),
        (Failed(1, ["x"], fault="spent"), "HarnessThrottled"),
        (Failed(1, ["x"], fault="contended"), "HarnessContended"),
        (Failed(1, ["x"], fault="refused"), "HarnessRefused"),
        (Failed(1, ["x"], fault="retired"), "ModelUnavailable"),
        (Failed(1, ["x"], fault="sandboxed"), "HarnessSandboxed"),
        (Failed(1, ["x"], fault="killed"), "HarnessKilled"),
        (Failed(1, ["x"], fault="dropped"), "HarnessDropped"),
        (Failed(1, ["x"], fault="missing"), "HarnessMissing"),
        (Failed(127, ["x"], fault="missing"), "HarnessNotInstalled"),
        (Failed(1, ["x"], fault="something new"), "HarnessUnrecoverable"),
        (Unrecoverable(1, ["x"]), "HarnessUnrecoverable"),
        (ConnectionResetError("reset"), "HarnessDropped"),
        (RuntimeError("closed"), "SessionError"),
        (NotImplementedError("no way to carry it there"), "UnsupportedOperation"),
        (ValueError("bad config"), "HarnessUnrecoverable"),
    ],
    ids=lambda one: one if isinstance(one, str) else type(one).__name__,
)
def test_a_failure_of_the_engine_s_is_answered_as_its_harness_error(
    error: BaseException, kind: str
) -> None:
    said = faults.raised(error, "claude")

    assert said.kind == kind
    assert str(said)


def test_a_failure_the_engine_did_not_classify_is_read_off_what_the_cli_wrote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read: list[tuple[str, str, str, int]] = []

    def trouble(backend: str, err: str, out: str, *, status: int) -> str:
        read.append((backend, err, out, status))
        return "throttled"

    monkeypatch.setattr(backends, "trouble", trouble)
    error = subprocess.CalledProcessError(2, ["claude"], output=b"o\xff", stderr="429")

    said = faults.raised(error, "claude")

    assert (said.kind, said.data["fault"]) == ("HarnessThrottled", "throttled")
    assert read == [("claude", "429", "o\ufffd", 2)]


def test_a_bug_says_what_it_was() -> None:
    said = faults.raised(KeyError("x"), "claude")

    assert (said.kind, str(said)) == ("HarnessUnrecoverable", "KeyError: 'x'")
    assert "fault" not in said.data


# ------------------------------------------------------------------------------- moments


class _Hooks:
    """The engine's hooks, each hung one kept by its moment."""

    moments = tuple(Moment)

    def __init__(self) -> None:
        self.hung: dict[Moment, Callable[[Occasion], Verdict | None]] = {}

    def on(self, moment: Moment, does: Callable[[Occasion], Verdict | None]) -> Any:
        self.hung[moment] = does
        return SimpleNamespace(off=lambda: self.hung.pop(moment))


class _Told:
    """A session whose owner answers every question the same."""

    def __init__(self, answer: Any, *mixins: str, reasonless: bool = False) -> None:
        self.asked: list[dict[str, Any]] = []
        self.words: list[str] = []
        self.engine: Any = SimpleNamespace(hooks=_Hooks(), ask=None)
        self.agent = SimpleNamespace(
            served=SimpleNamespace(mixins=frozenset(mixins)),
            flowing=SimpleNamespace(reasonless=reasonless),
        )
        self.conversation = SimpleNamespace(interject=self.words.append)
        self.channel = SimpleNamespace(asks=self._asks)
        self._answer = answer
        said: Any = self
        self.moments = Moments(said)
        self.moments.hangs(frozenset({"pre_tool_use"}))

    def _asks(self, method: str, **said: Any) -> Any:
        assert method == "hook.invoke"
        self.asked.append(said["moment"])
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer

    def fires(self, moment: Moment, **said: Any) -> Verdict | None:
        said_of = Occasion(moment=moment, agent="coder", **said)
        return self.engine.hooks.hung[moment](said_of)


BOTH = ("blocking-pre-tool-use-hook", "permission-request-hook")


@pytest.mark.parametrize(
    ("moment", "occasion", "told"),
    [
        (
            Moment.PRE_TOOL_USE,
            {"tool": "Bash", "input": {"command": "ls"}},
            {"hook": "pre_tool_use", "tool": "Bash", "input": {"command": "ls"}},
        ),
        (
            Moment.PERMISSION_REQUEST,
            {"tool": "Bash", "about": "ls -la"},
            {
                "hook": "permission_request",
                "tool": "Bash",
                "input": {"about": "ls -la"},
            },
        ),
        (
            Moment.PRE_TOOL_USE,
            {"tool": "Read"},
            {"hook": "pre_tool_use", "tool": "Read", "input": {}},
        ),
        (
            Moment.NOTIFICATION,
            {"said": "done soon"},
            {"hook": "notification", "message": "done soon"},
        ),
        (
            Moment.SUBAGENT_START,
            {"tool": "explorer", "about": "find it"},
            {"hook": "subagent_start", "subagent": "explorer", "task": "find it"},
        ),
        (
            Moment.SUBAGENT_STOP,
            {"tool": "explorer", "said": "found"},
            {"hook": "subagent_stop", "subagent": "explorer", "said": "found"},
        ),
    ],
)
def test_a_hook_is_told_what_its_kind_reads_off_the_moment(
    moment: Moment, occasion: dict[str, Any], told: dict[str, Any]
) -> None:
    """REQ-HRNDRV-016."""
    session = _Told({})

    session.fires(moment, **occasion)

    assert session.asked == [told]


def _refused(because: str) -> Verdict:
    return Verdict(refused=True, because=because)


@pytest.mark.parametrize(
    ("moment", "answer", "mixins", "verdict"),
    [
        (Moment.PRE_TOOL_USE, {"block": False, "reason": ""}, BOTH, None),
        (
            Moment.PRE_TOOL_USE,
            {"block": True, "reason": "no rm"},
            BOTH,
            _refused("no rm"),
        ),
        (
            Moment.PRE_TOOL_USE,
            {"block": True, "reason": ""},
            BOTH,
            _refused("refused by a hook"),
        ),
        # A harness that serves no blocking hook tells, and lets the tool run.
        (Moment.PRE_TOOL_USE, {"block": True, "reason": "x"}, (), None),
        (Moment.PERMISSION_REQUEST, {"allow": True, "reason": ""}, BOTH, None),
        (
            Moment.PERMISSION_REQUEST,
            {"allow": False, "reason": "not today"},
            BOTH,
            _refused("not today"),
        ),
        (Moment.NOTIFICATION, {}, BOTH, None),
        (Moment.SUBAGENT_STOP, {"block": True, "reason": "x"}, BOTH, None),
        (Moment.PRE_TOOL_USE, "cut", BOTH, _refused("the turn was cut off")),
        (Moment.NOTIFICATION, "cut", BOTH, None),
        (Moment.PRE_TOOL_USE, "late", BOTH, None),
        (Moment.PRE_TOOL_USE, Fault(-32603, "InternalError", "oops"), (), "oops"),
        (Moment.NOTIFICATION, Fault(-32603, "InternalError", "oops"), BOTH, None),
    ],
)
def test_only_a_tool_can_be_refused_by_what_a_hook_answered(
    moment: Moment, answer: Any, mixins: tuple[str, ...], verdict: Any
) -> None:
    """REQ-HRNDRV-016."""
    wanted = _refused(verdict) if isinstance(verdict, str) else verdict

    assert _Told(answer, *mixins).fires(moment, tool="Bash") == wanted


def test_a_cli_that_takes_no_reason_is_told_it_in_the_turn() -> None:
    """REQ-HRNDRV-016."""
    said = {"allow": False, "reason": "not today"}
    session = _Told(said, *BOTH, reasonless=True)

    session.fires(Moment.PERMISSION_REQUEST, tool="Bash")

    assert session.words == ["Using Bash was refused: not today"]


def test_tools_are_asked_about_only_while_a_hook_is_hung() -> None:
    session = _Told({}, *BOTH)
    hung = session.engine.hooks.hung
    assert Moment.PRE_TOOL_USE in hung
    session.moments.gates(frozenset())
    assert Moment.PRE_TOOL_USE not in hung
    assert Moment.PERMISSION_REQUEST in hung
    session.moments.gates(frozenset({"pre_tool_use"}))
    session.moments.lets_go()
    assert Moment.PRE_TOOL_USE not in hung


@pytest.mark.parametrize(
    ("answer", "mixins", "said"),
    [
        ({"answer": "yes"}, ("ask-user-hook",), "yes"),
        ({"answer": None}, ("ask-user-hook",), None),
        ({"answer": "yes"}, (), None),
        ("cut", ("ask-user-hook",), None),
        (Fault(-32603, "InternalError", "oops"), ("ask-user-hook",), None),
    ],
)
def test_a_question_is_answered_with_what_its_hook_said(
    answer: Any, mixins: tuple[str, ...], said: str | None
) -> None:
    """REQ-HRNDRV-016."""
    session = _Told(answer, *mixins)

    assert session.engine.ask(Question("push?", ("yes", "no"))) == said
    asked = {"hook": "ask_user", "question": "push?", "options": ["yes", "no"]}
    assert session.asked == [asked]


# -------------------------------------------------------------------------------- fences


def test_the_fence_is_the_permission_s_rules_around_the_workdir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drawn: list[dict[str, Any]] = []
    asked: list[tuple[object, object]] = []

    def of(**said: Any) -> str:
        drawn.append(said)
        return "the fence"

    def reachable(profile: object, environ: object) -> tuple[str, ...]:
        asked.append((profile, environ))
        return ("api.example.com",)

    monkeypatch.setattr(coganchor_fence.Fence, "of", of)
    monkeypatch.setattr(backends, "reachable", reachable)
    profile: Any = object()
    said = {
        "preset": "workspace-write",
        "network": True,
        "granular": [
            {"path": "~/.ssh", "access": "none"},
            {"path": "./out", "access": "read"},
        ],
    }
    carved = fencing.permitted(params.Permission.model_validate(said))

    narrowest = {
        "preset": "read-only",
        "network": False,
        "granular": [{"path": "/", "access": "none"}],
    }
    fencing.fenced(
        params.Permission.model_validate(narrowest),
        workdir="/w",
        home="/h",
        profile=profile,
        environ={"K": "V"},
    )
    fencing.fenced(carved, workdir="/w", home="/h", profile=None, environ={})

    around = {"workdir": "/w", "home": "/h"}
    assert drawn == [
        {
            "rules": [("/", "read"), ("/", "none")],
            "online": False,
            "hosts": ("api.example.com",),
            **around,
        },
        {
            "rules": [
                ("/", "read"),
                (".", "write"),
                ("~/.ssh", "none"),
                ("./out", "read"),
            ],
            "online": True,
            "hosts": (),
            **around,
        },
    ]
    assert asked == [(profile, {"K": "V"})]


# ------------------------------------------------------------------------------- charges


@pytest.mark.parametrize("best", [Counting.UNKNOWN, Counting.ACCOUNTED])
def test_an_attempt_is_known_no_better_than_its_agent_can_say(best: Counting) -> None:
    told: list[dict[str, Any]] = []

    def notify(_method: str, **said: Any) -> None:
        told.append(said)

    peer: Any = SimpleNamespace(notify=notify)
    channel = Channel(peer, "s", "t")

    charge = channel.attempts(best)
    # Of an agent that never says whose its tokens are, before anything is spent.
    assert [one["counting"] for one in told] == (
        ["unknown"] if best is Counting.UNKNOWN else []
    )
    charge({"m": Usage(output=3)}, Counting.EXACT, Billing.METERED)

    assert told[-1]["counting"] == best.name.lower()
    assert told[-1]["models"]["m"]["kinds"] == {"output": 3}


# --------------------------------------------------------------------------------- waits


def test_a_wait_is_given_up_and_what_comes_of_it_is_taken_back() -> None:
    cancelled, goes, undone = Cancelled(), threading.Event(), threading.Event()
    taken: list[str] = []

    def undo(said: str) -> None:
        taken.append(said)
        undone.set()

    def does() -> str:
        cancelled.set()
        goes.wait(10)
        return "made"

    with pytest.raises(Fault, match="cancelled"):
        waited(does, cancelled, undo=undo)
    goes.set()
    assert undone.wait(10)
    assert taken == ["made"]


def test_a_wait_too_long_is_told_from_a_failure_that_took_too_long() -> None:
    def times_out() -> None:
        raise TimeoutError("its own")

    with pytest.raises(Late):
        waited(threading.Event().wait, Cancelled(), timeout=0.01)
    with pytest.raises(TimeoutError, match="its own"):
        waited(times_out, Cancelled(), timeout=10)


def test_a_turnstile_lets_through_in_the_order_tickets_were_taken() -> None:
    stile, passed = Turnstile(), list[int]()
    tickets = [stile.ticket() for _ in range(20)]

    def passes(n: int) -> None:
        with tickets[n]:
            passed.append(n)

    through = [
        threading.Thread(target=passes, args=(n,)) for n in reversed(range(20)) if n % 3
    ]
    for one in through:
        one.start()
    for n in range(0, 20, 3):
        tickets[n].lets_go()
        tickets[n].lets_go()
    for one in through:
        one.join(10)
    assert passed == [n for n in range(20) if n % 3]
