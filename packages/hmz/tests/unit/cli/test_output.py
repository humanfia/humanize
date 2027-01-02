"""`hmz.cli.output`: who is reading a run, and what each of them is shown."""

from __future__ import annotations

import io
import json
import os
import sys
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.cli.output import Out, Shown, colours, terminal, unclocking

if TYPE_CHECKING:
    from collections.abc import Callable

_SAID = "⏺" if sys.platform == "darwin" else "●"


@pytest.fixture(autouse=True)
def no_line_ran_here(monkeypatch: pytest.MonkeyPatch) -> None:
    """Not even one with `--no-color`, which a test before in this process may have run."""
    monkeypatch.setattr("hmz.cli.output._plain", False)


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


class _Closed:
    def isatty(self) -> bool:
        raise ValueError("I/O operation on closed file")


@pytest.mark.parametrize(
    ("stream", "expected"),
    [(_Tty(), True), (io.StringIO(), False), (_Closed(), False), (object(), False)],
)
def test_terminal_is_whether_a_terminal_reads_the_stream(
    stream: Any, expected: bool
) -> None:
    assert terminal(stream) is expected


def test_terminal_defaults_to_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", _Tty())
    assert terminal() is True


@pytest.fixture
def plain_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """No variable saying anything about colour."""
    for name in ("NO_COLOR", "FORCE_COLOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")


@pytest.mark.parametrize(
    ("environ", "tty", "expected"),
    [
        ({}, True, True),
        ({}, False, False),
        ({"NO_COLOR": "1"}, True, False),
        ({"NO_COLOR": "1", "FORCE_COLOR": "1"}, True, False),
        ({"TERM": "dumb"}, True, False),
        ({"TERM": "dumb", "FORCE_COLOR": "1"}, False, False),
        ({"FORCE_COLOR": "1"}, False, True),
        ({"FORCE_COLOR": "0"}, False, False),
        ({"NO_COLOR": ""}, True, True),
    ],
)
def test_colours_follows_the_three_conventions(
    plain_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    environ: dict[str, str],
    tty: bool,
    expected: bool,
) -> None:
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    assert colours(_Tty() if tty else io.StringIO()) is expected


@pytest.fixture
def plain(monkeypatch: pytest.MonkeyPatch) -> None:
    """A run written plainly, wherever it is written."""
    monkeypatch.setenv("NO_COLOR", "1")


def test_record_writes_one_object_a_line(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    out = Out(as_json=True)
    assert out.as_json
    out.record(kind="text", text="héllo", at=object())
    out.record(n=2)
    lines = capsys.readouterr().out.splitlines()
    assert json.loads(lines[0])["text"] == "héllo"
    assert "héllo" in lines[0]
    assert json.loads(lines[1]) == {"n": 2}


def test_json_sends_whatever_else_is_printed_to_stderr(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    with Out(as_json=True) as out:
        sys.stdout.write("stray\n")
        out.record(n=1)
    sys.stdout.write("after\n")
    captured = capsys.readouterr()
    assert captured.out == '{"n": 1}\nafter\n'
    assert captured.err == "stray\n"


def test_a_person_reading_keeps_stdout(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    with Out() as out:
        assert not out.as_json
        sys.stdout.write("printed\n")
        out.answer("the answer")
        out.aside("about the run")
    captured = capsys.readouterr()
    assert captured.out == "printed\nthe answer\n"
    assert captured.err == "about the run\n"


def test_a_plain_line_is_its_pieces_without_their_styles(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    Out().line(("a ", "dim"), ("b", "bold red"), ("", ""))
    assert capsys.readouterr().err == "a b\n"


def test_a_coloured_line_is_drawn_on_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("FORCE_COLOR", "1")
    Out().line(("hello ", "green"), ("there", ""))
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "hello" in captured.err
    assert "there" in captured.err
    assert "\x1b[" in captured.err


def test_no_clock_is_drawn_where_no_terminal_reads(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    with Out() as out:
        out.spins(lambda: "working")
        out.spins(None)
    assert capsys.readouterr() == ("", "")


@pytest.mark.usefixtures("plain_environment")
@pytest.mark.parametrize(
    ("environ", "stderr", "written"),
    [
        ({}, "terminal", b"\r\x1b[2K\x1b[?25h"),
        ({"NO_COLOR": "1"}, "terminal", b""),
        ({"TERM": "dumb"}, "terminal", b""),
        ({}, "file", b""),
        # Closed as the process began: no terminal, though stdout is one.
        ({}, "closed", b""),
    ],
)
def test_a_clock_is_taken_down_by_its_descriptor_alone_where_one_may_be_drawn(
    monkeypatch: pytest.MonkeyPatch,
    environ: dict[str, str],
    stderr: str,
    written: bytes,
) -> None:
    read, write = os.pipe()

    class _Descriptor(_Tty):
        def fileno(self) -> int:
            return write

    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "stdout", _Tty())
    streams = {"terminal": _Descriptor(), "file": io.StringIO(), "closed": None}
    monkeypatch.setattr(sys, "stderr", streams[stderr])
    with os.fdopen(read, "rb") as reading:
        try:
            unclocks = unclocking()
            # As from a signal's handler, which asks no stream anything, not even which it is.
            monkeypatch.setattr(sys, "stderr", None)
            unclocks()
        finally:
            os.close(write)
        assert reading.read() == written


#: What every `event` record says but its kind and text, as a host writes it.
_RECORD: dict[str, Any] = {
    "at": "t",
    "agent": "alice",
    "cli": "claude",
    "model": "m1",
    "ident": "s-1",
    "whose": "",
    "tokens": {},
    "spent": {},
    "cost": None,
    "money": "",
    "key": "alice/1",
    "session": "alice/1",
    "text": "",
}


def _opened(key: str) -> mock.Mock:
    """One session opened, as `Run.opened` hands it on."""
    return mock.Mock(key=key, agent="alice")


def _shown(*events: dict[str, Any]) -> None:
    with Out() as out, Shown(out) as shown:
        for event in events:
            shown.heard("alice", "alice/1", _RECORD | event)


@pytest.mark.parametrize(
    ("event", "lines"),
    [
        ({"kind": "text", "text": "one"}, [f"{_SAID} one"]),
        ({"kind": "text", "text": "one\ntwo"}, [f"{_SAID} one", "  two"]),
        ({"kind": "text", "text": ""}, [f"{_SAID} "]),
        ({"kind": "reasoning", "text": "hm\nso"}, ["hm", "so"]),
        ({"kind": "tool", "text": "Bash ls -la"}, [f"{_SAID} Bash(ls -la)"]),
        ({"kind": "tool", "text": "Read"}, [f"{_SAID} Read()"]),
        ({"kind": "notice", "text": "rate limited"}, [f"{_SAID} rate limited"]),
        ({"kind": "subagent", "text": "x explore"}, [f"{_SAID} x(explore) started"]),
        ({"kind": "subagent-ends", "text": "x explore"}, [f"{_SAID} x(explore) done"]),
        ({"kind": "asks", "text": "which?"}, [f"{_SAID} which?"]),
        ({"kind": "failed", "text": "it broke"}, ["hmz: it broke"]),
        ({"kind": "something new", "text": "x"}, []),
    ],
)
def test_each_kind_of_event_is_a_line_of_its_own(
    plain: None,
    capsys: pytest.CaptureFixture[str],
    event: dict[str, Any],
    lines: list[str],
) -> None:
    _shown(event)
    assert capsys.readouterr().err.splitlines() == lines


def test_a_turn_is_timed_from_its_beginning_to_its_end(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    _shown({"kind": "begins"}, {"kind": "ends"}, {"kind": "ends"})
    assert capsys.readouterr().err.splitlines() == [
        f"{_SAID} alice is working",
        "✻ Worked for 0s · alice",
        "✻ Worked for 0s · alice",
    ]


def test_a_turn_says_which_conversation_it_is_in_where_there_are_several(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    with Out() as out, Shown(out) as shown:
        for key in ("alice/1", "alice/2", "alice/3"):
            shown.opened("agent", _opened(key))
        for key in ("alice/2", None, "alice/9"):
            shown.heard("alice", key, _RECORD | {"kind": "begins", "key": key or ""})
    assert capsys.readouterr().err.splitlines() == [
        f"{_SAID} alice is working · conversation 2 of 3",
        f"{_SAID} alice is working",
        f"{_SAID} alice is working",
    ]


def test_a_result_says_the_daemons_price_and_puts_its_answer_on_stdout(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    spent = {"reasoning": 3, "zeta": 1, "output": 2_500_000, "input": 1500}
    _shown(
        {
            "kind": "result",
            "text": "done",
            "spent": spent,
            "tokens": {"m2": spent},
            "cost": 0.5,
            "money": "$0.50",
        }
    )
    captured = capsys.readouterr()
    assert captured.err.splitlines() == [
        "✻ input 1.5k · output 2.50M · reasoning 3 · zeta 1 · $0.50 · m2 · alice"
    ]
    assert captured.out == "done\n"


def test_a_result_on_a_model_nobody_prices_has_no_price(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    _shown({"kind": "result", "text": "", "spent": {"input": 999}, "tokens": {}})
    captured = capsys.readouterr()
    assert captured.err.splitlines() == ["✻ input 999 · m1 · alice"]
    assert captured.out == ""


def test_a_result_on_a_price_list_nobody_can_read_says_so(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    _shown({"kind": "result", "text": "", "spent": {"input": 9}, "money": "$?"})
    assert capsys.readouterr().err.splitlines() == ["✻ input 9 · $? · m1 · alice"]


def test_a_result_that_spent_nothing_has_no_footer(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    _shown({"kind": "result", "text": "answer"})
    assert capsys.readouterr() == ("answer\n", "")


def test_the_answer_is_not_said_twice_on_one_terminal(
    plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    stdout, stderr = _Tty(), _Tty()
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    _shown({"kind": "result", "text": "answer"})
    assert stdout.getvalue() == ""


def test_json_puts_each_event_out_as_one_object(
    plain: None,
    capsys: pytest.CaptureFixture[str],
    conforms: Callable[[Any, str], None],
) -> None:
    with Out(as_json=True) as out, Shown(out) as shown:
        shown.heard(
            "alice",
            None,
            _RECORD | {"at": 1.5, "kind": "text", "text": "hi", "tokens": {"m": {}}},
        )
    captured = capsys.readouterr()
    conforms(json.loads(captured.out), "run-event")
    assert json.loads(captured.out) == {
        "at": 1.5,
        "agent": "alice",
        "cli": "claude",
        "model": "m1",
        "session": "s-1",
        "kind": "text",
        "text": "hi",
        "whose": "",
        "tokens": {"m": {}},
        "spent": {},
    }
    assert captured.err == ""


def test_what_the_host_printed_is_on_stdout_or_beside_the_objects(
    plain: None, capsys: pytest.CaptureFixture[str]
) -> None:
    with Out() as out:
        out.printed("said")
    with Out(as_json=True) as out:
        out.printed("aside")
    assert capsys.readouterr() == ("said\n", "aside\n")


def test_the_clock_says_the_run_is_starting_until_its_first_turn_opens(
    plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock: list[Callable[[], str] | None] = []

    def spins(_: Out, says: Callable[[], str] | None) -> None:
        clock.append(says)

    monkeypatch.setattr(Out, "spins", spins)
    with Out() as out, Shown(out) as shown:
        says = clock[0]
        assert says is not None
        assert says() == "starting · 0s"
        shown.heard("alice", None, _RECORD | {"kind": "begins"})
        assert says() == "alice is working · 0s"
        shown.heard("alice", None, _RECORD | {"kind": "ends"})
        assert says() == ""
    assert clock[-1] is None
