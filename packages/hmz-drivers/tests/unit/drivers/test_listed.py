"""What a harness is asked beside its sessions, answered in the words of its document.

Of Humanize's own drivers for what each reads out of its CLI's log, and of a stand-in for what
becomes of whatever a driver answers.
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from hmz.drivers._internal.peer import Cancelled
from hmz.drivers.harnessdriving.listing import Listing
from hmz.drivers.tracing.session import Action
from hmz.drivers.tracing.session import Session as Traced
from hmz.harnessdrivers import Installing, Mirroring, Tallying
from tests.support.harness_here import Host, refusal, scripted, serving
from tests.support.harness_owner import BUILTIN

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

NOON = 1_893_499_200.0


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Host]:
    with serving(scripted(tmp_path, monkeypatch)) as one:
        yield one


def always(said: object) -> Callable[..., object]:
    """What answers the same whatever it is asked."""

    def answers(*_: object) -> object:
        return said

    return answers


def asks(host: Host, method: str, **said: Any) -> Any:
    shape, does = Listing(host.served).methods[method]
    return does(shape().model_validate(said), Cancelled())


def tallied(harness: str, *rows: dict[str, Any]) -> list[dict[str, Any]]:
    with serving(BUILTIN / harness, harness) as host:
        return asks(host, "tally.parse", rows=list(rows))["entries"]


# ------------------------------------------------------------- what a log says was spent


def _pi(role: str, **usage: float) -> dict[str, Any]:
    said = {"role": role, "provider": "minimax", "model": "m2", "usage": usage}
    return {"message": said, "timestamp": NOON * 1000}


def test_an_answer_is_counted_by_the_model_that_gave_it_and_no_other_row_is() -> None:
    """REQ-HRNDRV-008."""
    dsh = {
        "message": {"source": {"model": "deepseek-v3"}},
        "usage": {"inputTokens": 3, "outputTokens": 4},
    }
    kimi = {"inputOther": 6, "output": 2}
    at = NOON * 1000
    rows: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
        "dsh": (
            {"type": "assistant/message", "time": at, "data": dsh},
            {"type": "user/message", "time": at, "data": {"usage": dsh["usage"]}},
        ),
        # The step's end says the same request's usage again.
        "kimi": (
            {"type": "usage.record", "time": at, "usage": kimi},
            {
                "type": "context.append_loop_event",
                "time": at,
                "event": {"type": "step.end", "usage": kimi},
            },
        ),
        "mcode": (
            _pi("assistant", input=2, output=3, cacheRead=4),
            _pi("user", input=5),
        ),
        "litellm": (
            _pi("assistant", input=2, output=3, cache_read=4),
            _pi("user", input=5),
        ),
    }
    cached = {"input": 2.0, "output": 3.0, "cache_read": 4.0}
    said = {
        "dsh": ("deepseek-v3", 7, {"input": 3.0, "output": 4.0}),
        # It says no model, which is then the session's own.
        "kimi": (None, 8, {"input": 6.0, "output": 2.0}),
        "mcode": ("minimax/m2", 9, cached),
        "litellm": ("minimax/m2", 9, cached),
    }
    for harness, pair in rows.items():
        answered, other = tallied(harness, *pair)
        read = answered["model"], answered["tokens"], answered["kinds"]
        assert read == said[harness], harness
        assert answered["written"] == NOON, harness
        assert (other["model"], other["tokens"], other["kinds"]) == (None, 0, {})


def test_claude_says_which_request_it_was_what_was_kept_an_hour_and_its_tier() -> None:
    """REQ-HRNDRV-008."""
    usage = {
        "input_tokens": 6,
        "output_tokens": 1,
        "cache_creation_input_tokens": 40,
        "cache_creation": {"ephemeral_1h_input_tokens": 30},
        "speed": "fast",
    }
    message = {"id": "m1", "model": "opus", "usage": usage}
    said = {"message": message, "timestamp": "2030-01-01T12:00:00Z"}
    first, again = tallied("claude", said, {**said, "timestamp": None})
    assert first == {
        "model": "opus",
        "tokens": 47,
        "kinds": {"input": 6.0, "output": 1.0, "cache_write": 40.0},
        "request": first["request"],
        "written": NOON,
        "hour": 30,
        "tier": "fast",
    }
    assert first["request"]
    # Written down again by a fork of it, it is the same request.
    assert again == {**first, "written": None}


#: A row of each harness's log that says when it was written.
_TIMED: dict[str, Callable[[object], dict[str, Any]]] = {
    "claude": lambda at: {"timestamp": at},
    "codex": lambda at: {"timestamp": at},
    "dsh": lambda at: {"time": at},
    "kimi": lambda at: {"time": at},
    "litellm": lambda at: {"timestamp": at},
    "mcode": lambda at: {"timestamp": at},
}


@pytest.mark.parametrize("harness", sorted(_TIMED))
def test_a_moment_is_read_however_a_log_spells_it(harness: str) -> None:
    """In epoch seconds, or none: one nobody could have meant fails no reading of the rest."""
    spelled: list[tuple[object, float | None]] = [
        ("2030-01-01T12:00:00Z", NOON),
        ("2030-01-01T12:00:00", NOON),
        ("2030-01-01T13:00:00+01:00", NOON),
        (NOON * 1000, NOON),
        (NOON, NOON),
        ("not a time", None),
        ("", None),
        (True, None),
        (["2030"], None),
        (None, None),
    ]
    row = _TIMED[harness]
    said = tallied(harness, *(row(at) for at, _ in spelled))
    assert [one["written"] for one in said] == [at for _, at in spelled]


def test_what_a_log_could_not_have_meant_is_nothing(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A count below nought would be money given back."""

    def spent(row: dict[str, Any]) -> Any:
        return None, row["n"], {"input": row["n"]}, None

    said = Tallying(
        kinds=(("input", "n"),),
        spent=spent,
        written=lambda row: None,
        hour=lambda row: row["n"],
    )
    driver = host.served.driver()
    monkeypatch.setattr(type(driver), "tallying", always(said), raising=False)
    low, whole = asks(host, "tally.parse", rows=[{"n": -3}, {"n": 3.0}])["entries"]
    assert (low["tokens"], low["kinds"], low["hour"]) == (0, {"input": 0}, 0)
    assert (whole["tokens"], whole["hour"], whole["tier"]) == (3, 3, "")


# ------------------------------------------------------------------ what it is installed as


@pytest.mark.parametrize(
    ("modules", "usable", "said"),
    [
        (("json",), True, (True, "", True)),
        (("json",), False, (True, "", False)),
        (("json", "nowhere_at_all"), True, (False, "not all here", False)),
    ],
)
def test_an_install_is_ready_where_it_is_here_and_the_workspace_has_what_it_wants(
    host: Host,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    modules: tuple[str, ...],
    usable: bool,
    said: tuple[bool, str, bool],
) -> None:
    """openrpc.json `install.check`."""
    asked: list[Path] = []

    def ready(workspace: Path) -> bool:
        asked.append(workspace)
        return usable

    needs = Installing(modules=modules, missing="not all here", ready=ready)
    driver = host.served.driver()
    monkeypatch.setattr(type(driver), "installing", always(needs), raising=False)
    answered = asks(host, "install.check", workspace=str(tmp_path))
    assert tuple(answered[one] for one in ("installed", "missing", "ready")) == said
    assert set(asked) == {tmp_path}


def test_only_a_program_named_whole_is_let_run_beside_a_mirror(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name alone would be whatever PATH has there."""
    asked: list[tuple[str, tuple[str, ...]]] = []

    def programs(program: str, shebang: tuple[str, ...]) -> list[str]:
        asked.append((program, shebang))
        return ["/opt/roofer", "roofer", "./roofer"]

    kept = Mirroring(state_paths=("~/.scripted",), programs=programs)
    driver = host.served.driver()
    monkeypatch.setattr(type(driver), "mirroring", always(kept), raising=False)
    said = asks(host, "mirror.programs", program="/bin/r", shebang=["/bin/sh", "-e"])
    assert said == {"programs": ["/opt/roofer"]}
    assert asked == [("/bin/r", ("/bin/sh", "-e"))]


def test_what_a_harness_cannot_do_is_refused(host: Host, tmp_path: Path) -> None:
    """REQ-HRNDRV-021."""
    said = refusal(
        lambda: asks(host, "skills.list", workspace=str(tmp_path)),
        "UnsupportedOperation",
    )
    assert said == "scripted cannot list its skills"


def test_a_skill_is_told_of_on_one_line(
    host: Host, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    skill = SimpleNamespace(
        name="lint", about=" Lints\n  what\tit finds. ", whose="yours"
    )
    driver = SimpleNamespace(skills=always([skill]))
    monkeypatch.setattr(host.served, "capable", always(driver))
    said = asks(host, "skills.list", workspace=str(tmp_path))["skills"]
    assert said == [{"name": "lint", "about": "Lints what it finds.", "whose": "yours"}]


# ---------------------------------------------------------------------------- its traces


def test_a_trace_is_asked_for_as_it_was_and_said_in_what_json_has(
    host: Host, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """REQ-HRNDRV-008."""
    asked: list[tuple[object, ...]] = []
    given: dict[Any, Any] = {
        "at": tmp_path,
        "rate": math.nan,
        "far": math.inf,
        "pair": (1, None),
        3: SimpleNamespace,
    }
    action = Action(
        name="tool",
        category="tool",
        start=1.0,
        end=2.5,
        args=given,
    )
    one = Traced(key="k", backend="scripted", ident="i", label="l", title="t")
    one.actions.append(action)

    def collect(_: object, *said: object) -> list[Traced]:
        asked.append(said)
        return [one]

    driver = host.served.driver()
    monkeypatch.setattr(type(driver), "collect", collect, raising=False)
    at = str(tmp_path)
    (trace,) = asks(
        host, "traces.collect", home=at, workspace=at, sessions=["i"], window=[1, 9.5]
    )["sessions"]
    (told,) = trace["actions"]
    assert (told["start"], told["end"]) == (1.0, 2.5)
    assert told["args"] == {
        "at": at,
        "rate": None,
        "far": None,
        "pair": [1, None],
        "3": str(SimpleNamespace),
    }
    asks(host, "traces.collect", home=at, workspace=None, sessions=None, window=[0, 0])
    assert asked == [
        (tmp_path, tmp_path, ("i",), (1, 9.5)),
        (tmp_path, None, None, (0, 0)),
    ]
