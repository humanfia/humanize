"""`hmz.daemon.carrying`: a host's end of its link to the daemon, and what it prints and logs."""

from __future__ import annotations

import os
import threading
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz import where
from hmz.daemon.carrying import HOST_LOG, Carrier, Printed, keeps, logged, settles
from hmz.places import machine_path
from hmz.runtime.doing.rewinding import Machine, Working

if TYPE_CHECKING:
    from pathlib import Path


def test_the_host_log_is_a_file_name() -> None:
    assert "/" not in HOST_LOG


def test_printed_says_each_whole_line_and_holds_the_rest() -> None:
    host = mock.Mock()
    printed = Printed(host)
    assert printed.writable()
    assert printed.encoding == "utf-8"
    assert printed.write("one\ntw") == len("one\ntw")
    assert host.printed.call_args_list == [mock.call("one")]
    printed.write("o\n\nthree")
    assert host.printed.call_args_list == [
        mock.call("one"),
        mock.call("two"),
        mock.call(""),
    ]


def test_printed_is_a_stream_print_writes_to() -> None:
    host = mock.Mock()
    print("hello", "there", file=Printed(host))
    host.printed.assert_called_once_with("hello there")


def test_logged_writes_what_was_being_done_to_descriptor_two(
    capfd: pytest.CaptureFixture[str],
) -> None:
    def fails() -> None:
        raise ValueError("boom")

    logged("plain")
    try:
        fails()
    except ValueError:
        logged("handling")
    err = capfd.readouterr().err
    assert err.startswith("plain\n")
    assert "handling\nTraceback" in err
    assert "ValueError: boom" in err


def _kept(host: object, *pieces: bytes) -> None:
    reading, writing = os.pipe()
    for piece in pieces:
        os.write(writing, piece)
    os.close(writing)
    try:
        keeps(reading, host)  # pyright: ignore[reportArgumentType]
    finally:
        os.close(reading)


def test_keeps_writes_into_the_epic_of_the_run_held(tmp_path: Path) -> None:
    host = mock.Mock(epic=tmp_path)
    _kept(host, b"one\n", b"two\n")
    assert (tmp_path / HOST_LOG).read_bytes() == b"one\ntwo\n"


def test_keeps_writes_beside_the_daemon_before_any_run_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(where, "found", lambda: tmp_path)
    _kept(mock.Mock(epic=None), b"early\n")
    assert (tmp_path / where.LOG).read_bytes() == b"early\n"


def test_keeps_makes_no_directory_where_the_daemons_is_gone() -> None:
    where.at().rmdir()
    _kept(mock.Mock(epic=None), b"early\n")
    assert not machine_path().exists()


def test_keeps_survives_an_epic_that_cannot_be_written(tmp_path: Path) -> None:
    _kept(mock.Mock(epic=tmp_path / "missing"), b"lost\n")
    assert not (tmp_path / "missing").exists()


class _Call:
    """A call of the daemon's down the link, and how it was answered."""

    def __init__(self, method: str, *, peer: Any = None, **params: Any) -> None:
        self.method = method
        self.params = params
        #: The link it arrived on, which what the frontend it attaches is told goes down.
        self.peer = peer if peer is not None else mock.Mock()
        self.answered = threading.Event()
        self.said: dict[str, Any] = {}

    def answer(self, result: Any) -> None:
        self.said = {"result": result}
        self.answered.set()

    def fail(self, error: Any) -> None:
        self.said = {"error": error.message}
        self.answered.set()


def _carried(
    carrier: Carrier, method: str, *, peer: Any = None, **params: Any
) -> dict[str, Any]:
    call = _Call(method, peer=peer, **params)
    carrier.serve(call)  # pyright: ignore[reportArgumentType]
    assert call.answered.wait(5)
    return call.said


@pytest.fixture
def host() -> mock.Mock:
    held = mock.Mock(closed=False)
    held.attach.return_value = "c1"
    held.status.return_value = {"clients": [{"client": "c1"}, {"client": "c2"}]}
    held.clients.return_value = ["c1", "c2"]
    held.asked.return_value = {"ok": True, "run": 1}
    return held


def test_attach_takes_a_frontend_on_and_tells_its_messages_up_the_link(
    host: mock.Mock,
) -> None:
    carrier = Carrier(host, {"pid": 1})
    link = mock.Mock()

    said = _carried(
        carrier,
        "attach",
        peer=link,
        tag="t1",
        name="ana",
        kind="tui",
        replay=False,
        since={"epoch": "e", "seq": 4},
    )

    assert said == {"result": {"client": "c1"}}
    assert carrier.ever
    name, kind, heard = host.attach.call_args.args
    assert (name, kind) == ("ana", "tui")
    linked = host.attach.call_args.kwargs.pop("linked")
    assert host.attach.call_args.kwargs == {"replay": False, "since": ("e", 4)}
    # Bound to the link it came by: one that has closed starts nothing more.
    link.closed = False
    assert linked()
    link.closed = True
    assert not linked()
    heard({"type": "live"})
    link.notify.assert_called_once_with(
        "told", {"tag": "t1", "message": {"type": "live"}}
    )


def test_ask_is_answered_as_the_host_answers(host: mock.Mock) -> None:
    carrier = Carrier(host, {})

    said = _carried(carrier, "ask", client="c1", said={"do": "start"})

    assert said == {"result": {"ok": True, "run": 1}}
    host.asked.assert_called_once_with("c1", {"do": "start"})


def test_a_chat_is_asked_from_outside_every_frontend(host: mock.Mock) -> None:
    host.chatted.return_value = {"ok": False, "why": "no", "code": 400}
    carrier = Carrier(host, {})

    said = _carried(carrier, "chat", said={"do": "say", "text": "/clear"})

    assert said == {"result": {"ok": False, "why": "no", "code": 400}}
    host.chatted.assert_called_once_with({"do": "say", "text": "/clear"})


def test_env_is_answered_as_the_host_answers_it_attaching_nobody(
    host: mock.Mock,
) -> None:
    host.env.return_value = {"ok": True, "envs": []}

    said = _carried(Carrier(host, {}), "env", said={"do": "hosts.env.list"})

    assert said == {"result": {"ok": True, "envs": []}}
    host.env.assert_called_once_with({"do": "hosts.env.list"})
    host.attach.assert_not_called()


def test_the_turns_of_a_host_are_held_in_the_order_the_daemon_said_so() -> None:
    held = mock.Mock(closed=False)
    held.hold.return_value = [Working("coder", "/w")]
    held.env_on.return_value = {"ok": False, "why": "gone"}
    carrier = Carrier(held, {"pid": 1})
    here = {"driver": "local", "provider": "", "target": ""}

    said = _Call("hold", hold="h1", on=here)
    carrier.serve(said)  # pyright: ignore[reportArgumentType]
    # Carried out by the time it is served, and so before anything said after it.
    assert said.said == {"result": {"working": [{"role": "coder", "workdir": "/w"}]}}
    carrier.serve(_Call("hold", hold="h2", on=None))  # pyright: ignore[reportArgumentType]
    carrier.serve(_Call("unhold", hold="h1"))  # pyright: ignore[reportArgumentType]

    assert held.mock_calls == [
        mock.call.hold("h1", Machine("local", "", "")),
        mock.call.hold("h2", None),
        mock.call.unhold("h1"),
    ]
    assert _carried(carrier, "env_on", env="1:x") == {
        "result": {"ok": False, "why": "gone"}
    }
    held.env_on.assert_called_once_with("1:x")


def test_status_says_what_the_host_said_of_itself(host: mock.Mock) -> None:
    carrier = Carrier(host, {"pid": 7, "kind": "host"})

    said = _carried(carrier, "status")

    assert said["result"]["pid"] == 7
    assert said["result"]["clients"] == [{"client": "c1"}, {"client": "c2"}]


def test_detach_all_lets_every_frontend_go(host: mock.Mock) -> None:
    said = _carried(Carrier(host, {}), "detach_all")

    assert said == {"result": {"let_go": 2}}
    assert host.detach.call_args_list == [mock.call("c1"), mock.call("c2")]


def test_a_call_that_fails_is_answered_as_one(host: mock.Mock) -> None:
    host.attach.side_effect = RuntimeError("this host has closed")

    said = _carried(Carrier(host, {}), "attach", tag="t", name="", kind="sdk")

    assert said == {"error": "Something went wrong here: this host has closed"}


def test_close_closes_the_host(host: mock.Mock) -> None:
    closed = threading.Event()
    host.close.side_effect = closed.set
    call = _Call("close")

    Carrier(host, {}).serve(call)  # pyright: ignore[reportArgumentType]

    assert closed.wait(5)
    assert not call.answered.is_set()


def _recorded(
    monkeypatch: pytest.MonkeyPatch,
    at: Path,
    epics: list[Path],
    started: dict[str, Any],
    ended: Path | None = None,
) -> mock.Mock:
    """Stands a workspace's epics in, `ended` the one that ended; answers `settled`."""
    from hmz.runtime import epic as kept

    def journal(one: Path) -> Path:
        return one / "epic.jsonl"

    monkeypatch.setattr(where, "at", mock.Mock(return_value=at))
    monkeypatch.setattr(where, "recorded", mock.Mock(return_value=started))
    monkeypatch.setattr(kept, "epics", mock.Mock(return_value=epics))
    monkeypatch.setattr(kept, "chats", mock.Mock(return_value=[]))
    monkeypatch.setattr(kept, "journal", journal)

    # Written down, under its own lock, for each but the one that ended already.
    def settled(one: Path, how: str, *, pid: int, workspace: str) -> bool:
        del how, pid, workspace
        return one != ended

    said = mock.Mock(side_effect=settled)
    monkeypatch.setattr(kept, "settled", said)
    return said


def test_settles_fails_what_a_dead_runner_left_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    left, ended, older = tmp_path / "left", tmp_path / "ended", tmp_path / "older"
    for one in (left, ended, older):
        one.mkdir()
        (one / "epic.jsonl").write_text("")
    os.utime(older / "epic.jsonl", (1.0, 1.0))
    noted = _recorded(
        monkeypatch,
        tmp_path,
        [left, ended, older],
        {"started": 100.0, "pid": 4242},
        ended,
    )

    settles("/w", "")

    # Each only where the runner's own process opened it last, in its own workspace.
    assert noted.call_args_list == [
        mock.call(left, "failed", pid=4242, workspace="/w"),
        mock.call(ended, "failed", pid=4242, workspace="/w"),
    ]
    assert (left / HOST_LOG).read_text() == "the runner running this died\n"
    assert not (ended / HOST_LOG).exists()
    assert not (older / HOST_LOG).exists()


def test_settles_says_the_status_a_runner_ended_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "epic.jsonl").write_text("")
    _recorded(monkeypatch, tmp_path, [tmp_path], {"pid": 4242})

    settles("/w", "", 1)

    said = (tmp_path / HOST_LOG).read_text()
    assert said == "the runner running this died (status 1)\n"
