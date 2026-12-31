"""The session to `coganchor controller`, against a peer that stands in for one."""

from __future__ import annotations

import base64
import errno
import fcntl
import json
import os
import signal
import subprocess
import threading
import time
from concurrent.futures import Future
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor import binary, controller
from hmz.coganchor._internal.reach import ssh
from hmz.coganchor._internal.rpc import RpcError
from hmz.coganchor.agents import AgentBase, AgentConfig, Event, StreamSessionBase
from tests.support.homes import setting

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class FakePeer:
    """A session to a controller: each call answered by `answer`, nothing over any socket."""

    def __init__(
        self,
        serve: Callable[[Any], None],
        answer: Callable[[FakePeer, str, dict[str, Any]], Any],
    ) -> None:
        self.serve = serve
        self.answer = answer
        self.closed = False
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._closing: list[Callable[[], None]] = []

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        if self.closed:
            raise ConnectionResetError("closed")
        self.calls.append((method, params or {}))
        said = self.answer(self, method, params or {})
        if isinstance(said, Future):
            # One not answered yet, and maybe never.
            return cast("Future[Any]", said).result(timeout)
        if isinstance(said, BaseException):
            raise said
        return said

    def closing(self, told: Callable[[], None]) -> None:
        self._closing.append(told)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for told in self._closing:
            told()

    def tell(self, method: str, **params: Any) -> None:
        self.serve(SimpleNamespace(method=method, params=params))


class Dialer:
    """Opens fake sessions, keeping each."""

    def __init__(self, answer: Callable[[FakePeer, str, dict[str, Any]], Any]) -> None:
        self.answer = answer
        self.peers: list[FakePeer] = []

    def __call__(self, serve: Callable[[Any], None]) -> FakePeer:
        peer = FakePeer(serve, self.answer)
        self.peers.append(peer)
        return peer

    @property
    def peer(self) -> FakePeer:
        return self.peers[-1]


def answers(**by_method: Any) -> Callable[[FakePeer, str, dict[str, Any]], Any]:
    """Answer `session.hello` with the current protocol and other methods as given."""

    def answer(peer: FakePeer, method: str, params: dict[str, Any]) -> Any:
        if method == "session.hello":
            return {"version": "x", "protocol": controller.PROTOCOL, "pid": 7}
        said = by_method.get(method.replace(".", "_"), {})
        return said(peer, params) if callable(said) else said

    return answer


def opened(**by_method: Any) -> tuple[controller.Controller, Dialer]:
    dial = Dialer(answers(**by_method))
    return controller.Controller(dial, kind="daemon", name="test"), dial


def test_says_hello_with_its_protocol_and_kind() -> None:
    held, dial = opened()
    assert dial.peer.calls[0] == (
        "session.hello",
        {"protocol": controller.PROTOCOL, "client": {"name": "test", "kind": "daemon"}},
    )
    assert held.hello["pid"] == 7


def test_calls_carry_only_what_is_given() -> None:
    held, dial = opened(targets_check={"hostname": "h"}, anchors_open={"anchor": "a1"})
    assert held.targets_check("ssh://h") == {"hostname": "h"}
    assert held.anchors_open("local:/w", [{"virtual": "/w", "real": "/w"}]) == "a1"
    held.fence_able(sandbox="auto")
    assert dial.peer.calls[1:] == [
        ("targets.check", {"target": "ssh://h"}),
        (
            "anchors.open",
            {"target": "local:/w", "exports": [{"virtual": "/w", "real": "/w"}]},
        ),
        ("fence.able", {"sandbox": "auto"}),
    ]


def test_an_errno_is_raised_as_the_os_error() -> None:
    refused = RpcError(404, "No such file.", {"errno": errno.ENOENT})
    held, _ = opened(fs_stat=refused)
    with pytest.raises(FileNotFoundError) as caught:
        held.fs_stat("a1", "/w/x")
    assert caught.value.errno == errno.ENOENT


def test_other_errors_stay_rpc_errors() -> None:
    held, _ = opened(anchors_close=RpcError(409, "Busy."))
    with pytest.raises(RpcError):
        held.anchors_close("a1")


def test_reads_a_file_a_chunk_at_a_time() -> None:
    content = b"x" * (controller.CHUNK + 10)

    def read(_: FakePeer, params: dict[str, Any]) -> dict[str, Any]:
        at, length = params["offset"], params["length"]
        piece = content[at : at + length]
        return {"data": b64(piece), "eof": at + len(piece) >= len(content)}

    held, dial = opened(fs_read=read)
    assert held.read_file("a1", "/w/f") == content
    assert [p["offset"] for m, p in dial.peer.calls if m == "fs.read"] == [
        0,
        controller.CHUNK,
    ]


def test_writes_a_file_a_chunk_at_a_time_landing_it_at_the_last() -> None:
    content = os.urandom(2 * controller.CHUNK + 3)
    held, dial = opened(fs_write={"size": 0})
    held.write_file("a1", "/w/f", content, mode=0o644)
    writes = [p for m, p in dial.peer.calls if m == "fs.write"]
    assert [p["offset"] for p in writes] == [0, controller.CHUNK, 2 * controller.CHUNK]
    assert [p["eof"] for p in writes] == [False, False, True]
    assert [p["mode"] for p in writes] == [0o644] * 3
    assert b"".join(base64.b64decode(p["data"]) for p in writes) == content


def test_an_empty_file_is_still_written() -> None:
    held, dial = opened(fs_write={"size": 0})
    held.write_file("a1", "/w/empty", b"")
    assert [p for m, p in dial.peer.calls if m == "fs.write"] == [
        {"anchor": "a1", "path": "/w/empty", "data": "", "offset": 0, "eof": True}
    ]


def test_the_two_path_methods_name_src_and_dst() -> None:
    held, dial = opened()
    held.fs_rename("a1", "/w/a", "/w/b", replace=False)
    held.fs_link("a1", "/w/a", "/w/c")
    held.fs_symlink("a1", "/w/d", "a")
    assert dial.peer.calls[1:] == [
        ("fs.rename", {"anchor": "a1", "src": "/w/a", "dst": "/w/b", "replace": False}),
        ("fs.link", {"anchor": "a1", "src": "/w/a", "dst": "/w/c"}),
        ("fs.symlink", {"anchor": "a1", "path": "/w/d", "target": "a"}),
    ]


def test_an_os_error_carries_its_strerror_and_filename() -> None:
    refused = RpcError(
        409,
        "Permission denied",
        {"errno": errno.EACCES, "strerror": "Permission denied", "filename": "/r/x"},
    )
    held, _ = opened(fs_unlink=refused)
    with pytest.raises(PermissionError) as caught:
        held.fs_unlink("a1", "/w/x")
    assert (caught.value.strerror, caught.value.filename) == (
        "Permission denied",
        "/r/x",
    )


def test_a_turn_with_no_cog_is_sent_none() -> None:
    held, dial = opened(turns_start=started)
    held.turns_start({}, ["a"], fence={"policy": {}, "sandbox": "bwrap"})
    assert dial.peer.calls[-1] == (
        "turns.start",
        {"argv": ["a"], "fence": {"policy": {}, "sandbox": "bwrap"}},
    )


def test_a_dropped_session_is_opened_again_on_the_next_call() -> None:
    held, dial = opened(targets_check={"hostname": "h"})
    dial.peer.close()
    assert held.closed
    assert held.targets_check("local:") == {"hostname": "h"}
    assert len(dial.peers) == 2
    assert dial.peer.calls[0][0] == "session.hello"


def numbered(peer: FakePeer, _: dict[str, Any]) -> dict[str, Any]:
    """`callbacks.open` answered `callbacks-<n>`, counted from 1 on each session.

    Each session stands for a controller started anew, which names its handles from 1 again.
    """
    opened = sum(method == "callbacks.open" for method, _ in peer.calls)
    return {"callbacks": f"callbacks-{opened}"}


def called(peer: FakePeer, handle: str) -> str:
    """The line a `callbacks.call` of `handle` that came on `peer` is answered with."""
    answered: Future[dict[str, Any]] = Future()
    peer.serve(
        SimpleNamespace(
            id=1,
            method="callbacks.call",
            params={
                "callbacks": handle,
                "turn": "turn-1",
                "kind": "hook",
                "line": "{}",
            },
            answer=answered.set_result,
            fail=answered.set_exception,
        )
    )
    return answered.result(timeout=10)["line"]


def test_a_handle_name_given_again_is_answered_on_its_own_session() -> None:
    held, dial = opened(callbacks_open=numbered)
    stale = held.serving(lambda kind, line: "stale")
    assert stale.handle() == "callbacks-1"
    first = dial.peer
    first.close()
    live = held.serving(lambda kind, line: "live")
    assert live.handle() == "callbacks-1"

    assert stale.handle() == "callbacks-2"

    assert called(dial.peer, "callbacks-1") == "live"
    with pytest.raises(RpcError) as refused:
        called(first, "callbacks-1")
    assert refused.value.code == 404


def test_closing_a_stale_handle_leaves_the_live_one_of_its_name() -> None:
    held, dial = opened(callbacks_open=numbered)
    stale = held.serving(lambda kind, line: "stale")
    stale.handle()
    dial.peer.close()
    live = held.serving(lambda kind, line: "live")
    live.handle()

    stale.close()

    assert called(dial.peer, "callbacks-1") == "live"
    assert ("callbacks.close", {"callbacks": "callbacks-1"}) not in dial.peer.calls


def test_procs_run_is_shaped_as_subprocess_run() -> None:
    held, dial = opened(
        procs_run={"exit_code": 3, "stdout": b64(b"out"), "stderr": b64(b"err")}
    )
    done = held.procs_run(["ls"], input=b"in", timeout=5)
    assert (done.returncode, done.stdout, done.stderr) == (3, b"out", b"err")
    assert dial.peer.calls[-1] == (
        "procs.run",
        {"argv": ["ls"], "input": b64(b"in"), "timeout": 5},
    )


def started(peer: FakePeer, _: dict[str, Any]) -> dict[str, Any]:
    return {"turn": "t1", "sub": "s1"}


def test_a_turn_reads_as_a_popen() -> None:
    held, dial = opened(turns_start=started)
    turn = held.start_turn(
        {"harness": "claude"}, ["claude", "-p"], cwd="/w", env={"A": "1"}
    )
    assert turn.pid is None
    assert turn.poll() is None
    dial.peer.tell("turns.output", sub="s1", stream=1, data=b64(b"hello\n"))
    dial.peer.tell("turns.output", sub="s1", stream=2, data=b64(b"warn\n"))
    dial.peer.tell("turns.exited", sub="s1", exit_code=0)
    assert turn.wait(timeout=5) == 0
    assert turn.stdout is not None
    assert turn.stderr is not None
    assert turn.stdout.read() == b"hello\n"
    assert turn.stderr.read() == b"warn\n"
    assert dial.peer.calls[1] == (
        "turns.start",
        {
            "cog": {"harness": "claude"},
            "argv": ["claude", "-p"],
            "cwd": "/w",
            "env": {"A": "1"},
        },
    )


def test_a_launch_the_controller_refuses_fails_to_start_as_a_command_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmz.coganchor.launch import Launch, popen

    def refused(peer: FakePeer, _: dict[str, Any]) -> RpcError:
        return RpcError(503, "box cannot be reached: no route")

    held, _ = opened(turns_start=refused)
    monkeypatch.setattr(controller, "shared", lambda: held)
    with pytest.raises(OSError, match="box cannot be reached") as raised:
        popen(Launch(["claude"], cog={"harness": "claude"}))
    assert isinstance(raised.value.__cause__, RpcError)


def test_a_run_the_controller_refuses_fails_to_start_as_a_command_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmz.coganchor.launch import Launch, run

    def refused(peer: FakePeer, _: dict[str, Any]) -> RpcError:
        return RpcError(-32603, "the controller failed")

    held, _ = opened(procs_run=refused)
    monkeypatch.setattr(controller, "shared", lambda: held)
    with pytest.raises(OSError, match="the controller failed") as raised:
        run(Launch(["claude", "--version"], cred={"map": []}), capture_output=True)
    assert isinstance(raised.value.__cause__, RpcError)


def test_a_turn_in_text_sends_its_lines_and_its_end() -> None:
    held, dial = opened(turns_start=started)
    turn = held.start_turn({}, ["a"], encoding="utf-8", errors="replace")
    turn.stdin.write("héllo\n")
    turn.stdin.close()
    stdin = [p for m, p in dial.peer.calls if m == "turns.stdin"]
    assert stdin == [
        {"turn": "t1", "data": b64("héllo\n".encode())},
        {"turn": "t1", "data": "", "eof": True},
    ]
    dial.peer.tell("turns.output", sub="s1", stream=1, data=b64("ünï\n".encode()))
    dial.peer.tell("turns.exited", sub="s1", exit_code=0)
    assert turn.stdout is not None
    assert turn.stdout.readline() == "ünï\n"


def test_what_arrives_before_the_turn_is_taken_is_kept() -> None:
    def early(peer: FakePeer, _: dict[str, Any]) -> dict[str, Any]:
        peer.tell("turns.fenced", sub="s1", backend="bwrap", command=False)
        peer.tell("turns.output", sub="s1", stream=1, data=b64(b"first"))
        peer.tell("turns.fenced", sub="s1", backend="open", command=True)
        peer.tell("turns.exited", sub="s1", signal=int(signal.SIGTERM))
        return {"turn": "t1", "sub": "s1"}

    held, _ = opened(turns_start=early)
    turn = held.start_turn({}, ["a"])
    assert turn.wait(timeout=5) == -signal.SIGTERM
    assert turn.stdout is not None
    assert turn.stdout.read() == b"first"
    assert turn.fenced == (("bwrap", False), ("open", True))


def test_signals_go_to_a_running_turn_only() -> None:
    held, dial = opened(turns_start=started)
    turn = held.start_turn({}, ["a"])
    turn.terminate()
    turn.kill()
    dial.peer.tell("turns.exited", sub="s1", signal="KILL")
    assert turn.wait(timeout=5) == -signal.SIGKILL
    turn.terminate()
    assert [p for m, p in dial.peer.calls if m == "turns.signal"] == [
        {"turn": "t1", "sig": int(signal.SIGTERM)},
        {"turn": "t1", "sig": int(signal.SIGKILL)},
    ]


def test_a_turn_whose_session_drops_is_lost() -> None:
    held, dial = opened(turns_start=started)
    turn = held.start_turn({}, ["a"], stderr=subprocess.STDOUT)
    dial.peer.tell("turns.output", sub="s1", stream=2, data=b64(b"said"))
    dial.peer.close()
    assert turn.wait(timeout=5) == controller.LOST
    assert turn.stderr is None
    assert turn.stdout is not None
    assert turn.stdout.read() == b"said"


def test_waiting_runs_out() -> None:
    held, _ = opened(turns_start=started)
    turn = held.start_turn({}, ["a"])
    with pytest.raises(subprocess.TimeoutExpired):
        turn.wait(timeout=0.01)


def test_communicate_writes_reads_and_waits() -> None:
    def ran(peer: FakePeer, params: dict[str, Any]) -> None:
        if params.get("eof"):
            peer.tell("exec.output", sub="s2", stream=1, data=b64(b"echoed"))
            peer.tell("exec.exited", sub="s2", exit_code=0)

    held, dial = opened(exec_start={"exec": "e1", "sub": "s2"}, exec_stdin=ran)
    running = held.start_exec("a1", ["cat"], cwd="/w", env={})
    out, err = running.communicate(b"in", timeout=5)
    assert (out, err, running.returncode) == (b"echoed", b"", 0)
    running.hold(held=True)
    assert dial.peer.calls[-1] == ("exec.hold", {"exec": "e1", "held": True})


def unread(
    ends: Callable[[FakePeer, dict[str, Any]], None],
) -> tuple[controller.Controller, Dialer]:
    """A controller whose turn never reads its input: answered only once it is killed."""
    taken = threading.Event()

    def typed(_peer: FakePeer, _params: dict[str, Any]) -> None:
        assert taken.wait(30)

    def signalled(peer: FakePeer, params: dict[str, Any]) -> None:
        ends(peer, params)
        taken.set()

    return opened(turns_start=started, turns_stdin=typed, turns_signal=signalled)


def killed(peer: FakePeer, params: dict[str, Any]) -> None:
    peer.tell("turns.output", sub="s1", stream=1, data=b64(b"so far"))
    peer.tell("turns.exited", sub="s1", signal=params["sig"])


def test_communicate_runs_out_though_nothing_reads_what_it_writes() -> None:
    held, _ = unread(killed)
    turn = held.start_turn({}, ["a"])
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        turn.communicate(b"in", timeout=0.05)
    assert time.monotonic() - began < 15
    turn.kill()
    assert turn.wait(timeout=5) == -signal.SIGKILL


def test_a_launch_runs_out_though_nothing_reads_what_it_is_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmz.coganchor.launch import Launch, popen

    held, _ = unread(killed)
    monkeypatch.setattr(controller, "shared", lambda: held)
    process = popen(
        Launch(["a"], cog={"harness": "claude"}),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    with pytest.raises(subprocess.TimeoutExpired) as expired:
        process.communicate(b"in", timeout=0.05)
    assert expired.value.output == b"so far"
    assert process.wait(timeout=5) == -signal.SIGKILL


def finished(peer: FakePeer, params: dict[str, Any]) -> None:
    """The input of a turn that runs until that ends."""
    if params.get("eof"):
        peer.tell("turns.exited", sub="s1", exit_code=0)


def test_what_cannot_be_written_is_said_and_ends_the_input() -> None:
    from hmz.coganchor.launch import Launch, popen

    text: Any = "no bytes"
    held, _ = opened(turns_start=started, turns_stdin=finished)
    with pytest.raises(TypeError):
        held.start_turn({}, ["cat"]).communicate(text, timeout=20)
    held, _ = opened(turns_start=started, turns_stdin=finished)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(controller, "shared", lambda: held)
        process = popen(
            Launch(["cat"], cog={"harness": "claude"}),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        with pytest.raises(TypeError):
            process.communicate(text, timeout=20)


class _Session(StreamSessionBase):
    def _command(self) -> list[str]:
        raise NotImplementedError

    def _write(self, text: str, ticket: str = "") -> str:
        del ticket
        return text

    def _read(self, line: str) -> Iterable[Event]:
        raise NotImplementedError


class _Agent(AgentBase):
    @property
    def backend(self) -> str:
        return "pi"

    def new(self, cwd: str | os.PathLike[str] | None = None) -> _Session:
        return _Session(self, cwd)


def ends(stops: Callable[[], None]) -> bool:
    """Whether `stops` comes to its end though the machine of what it stops answers nothing."""
    stopping = threading.Thread(target=stops, daemon=True)
    stopping.start()
    stopping.join(40)
    return not stopping.is_alive()


def silent(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[subprocess.Popen[str], Dialer]:
    """A process of a cog whose machine stopped answering: its input is never said taken."""
    from hmz.coganchor.launch import Launch, popen

    never: Future[Any] = Future()
    held, dial = opened(turns_start=started, turns_stdin=never)
    monkeypatch.setattr(controller, "shared", lambda: held)
    process = popen(
        Launch(["a"], cog={"harness": "ssh://elsewhere"}),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    return process, dial


def signals(dial: Dialer) -> list[int]:
    return [p["sig"] for m, p in dial.peer.calls if m == "turns.signal"]


def test_an_idle_agent_is_stopped_though_its_machine_answers_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmz.coganchor.agents.acp import AcpConnection

    process, dial = silent(monkeypatch)
    link = AcpConnection(["a"])
    link.proc = process
    assert ends(link.stop)
    assert ("turns.stdin", {"turn": "t1", "data": "", "eof": True}) in dial.peer.calls
    assert signals(dial) == [signal.SIGTERM, signal.SIGKILL]


@pytest.mark.parametrize("writing", [False, True])
def test_a_session_is_closed_though_its_machine_answers_nothing(
    monkeypatch: pytest.MonkeyPatch,
    writing: bool,
) -> None:
    process, dial = silent(monkeypatch)
    session = _Agent(AgentConfig(model="m", effort="")).new()
    session._proc = process  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    if writing:
        threading.Thread(target=session._say, args=("on\n",), daemon=True).start()  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        while not any(method == "turns.stdin" for method, _ in dial.peer.calls):
            time.sleep(0.01)
    assert ends(session.close)
    assert signals(dial) == [signal.SIGTERM, signal.SIGKILL]


def test_a_tunnel_reads_until_its_far_end_closes() -> None:
    held, dial = opened(tunnel_open={"tunnel": "u1", "sub": "s3"})
    tunnel = held.open_tunnel("a1", "127.0.0.1", 80)
    dial.peer.tell("tunnel.data", sub="s3", data=b64(b"GET"))
    dial.peer.tell("tunnel.data", sub="s3", data="", eof=True)
    tunnel.send(b"x")
    tunnel.close_write()
    assert tunnel.recv(timeout=5) == b"GET"
    assert tunnel.recv(timeout=5) == b""
    assert [p for m, p in dial.peer.calls if m == "tunnel.send"] == [
        {"tunnel": "u1", "data": b64(b"x")},
        {"tunnel": "u1", "data": "", "eof": True},
    ]


def test_a_subscription_reads_as_a_queue() -> None:
    held, dial = opened()
    sub = held.subscription("s9")
    dial.peer.tell("exec.output", sub="s9", stream=1, data="")
    dial.peer.tell("exec.exited", sub="s9", exit_code=1)
    dial.peer.tell("exec.output", sub="s9", stream=1, data="late")
    assert [method for method, _ in sub] == ["exec.output", "exec.exited"]
    assert sub.get(timeout=0) is None


def test_the_controller_line(tmp_path: Path) -> None:
    line = binary.controller(tmp_path / "c.sock", tmp_path / "c.json", idle=30)
    assert line[1:] == [
        "controller",
        "--socket",
        str(tmp_path / "c.sock"),
        "--record",
        str(tmp_path / "c.json"),
        "--idle",
        "30",
    ]


def test_running_is_whether_the_lock_is_held(tmp_path: Path) -> None:
    record = tmp_path / controller.RECORD
    assert not controller.running(record)
    held = os.open(f"{record}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        assert not controller.running(record)
        fcntl.flock(held, fcntl.LOCK_EX)
        assert controller.running(record)
    finally:
        os.close(held)


class FakeStart:
    """A `coganchor controller` being started, saying what it is given to say."""

    said = b"listening 42\n"
    log = ""
    lines: list[list[str]]

    told: list[bytes]

    def __init__(self, line: list[str], **kwargs: Any) -> None:
        FakeStart.lines.append(line)
        if FakeStart.log:
            os.write(kwargs["stderr"], FakeStart.log.encode())

    def communicate(
        self, given: bytes = b"", timeout: float | None = None
    ) -> tuple[bytes, bytes]:
        del timeout
        FakeStart.told.append(given)
        return FakeStart.said, b""


@pytest.fixture
def starts(monkeypatch: pytest.MonkeyPatch) -> type[FakeStart]:
    FakeStart.said, FakeStart.log = b"listening 42\n", ""
    FakeStart.lines, FakeStart.told = [], []
    monkeypatch.setattr(subprocess, "Popen", FakeStart)
    return FakeStart


def test_ensure_starts_one_where_none_runs(
    tmp_path: Path, starts: type[FakeStart]
) -> None:
    assert controller.ensure(tmp_path) == tmp_path / controller.SOCKET
    assert starts.lines[0][1:6] == [
        "controller",
        "--socket",
        str(tmp_path / controller.SOCKET),
        "--record",
        str(tmp_path / controller.RECORD),
    ]
    assert starts.told == [b'{"ice_servers": []}\n']


def test_ensure_hands_on_the_settings(
    tmp_path: Path, starts: type[FakeStart], monkeypatch: pytest.MonkeyPatch
) -> None:
    servers = [{"urls": "stun:stun.example:3478"}]
    setting("ice_servers", value=servers)
    monkeypatch.setattr(ssh, "reused", lambda: False)
    controller.ensure(tmp_path)
    assert starts.lines[0][1:3] == ["--no-ssh-reuse", "controller"]
    assert json.loads(starts.told[0]) == {"ice_servers": servers}


def test_ensure_leaves_one_running_alone(
    tmp_path: Path, starts: type[FakeStart]
) -> None:
    held = os.open(tmp_path / f"{controller.RECORD}.lock", os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        controller.ensure(tmp_path)
    finally:
        os.close(held)
    assert starts.lines == []


def test_ensure_takes_one_started_a_moment_ago(
    tmp_path: Path, starts: type[FakeStart]
) -> None:
    starts.said = b""
    starts.log = f"coganchor: {tmp_path}/coganchor.json is held by pid 9\n"
    controller.ensure(tmp_path)


def test_ensure_says_why_one_did_not_come_up(
    tmp_path: Path, starts: type[FakeStart]
) -> None:
    starts.said = b""
    starts.log = "coganchor: cannot bind the socket\n"
    with pytest.raises(OSError, match="cannot bind the socket"):
        controller.ensure(tmp_path)


def test_a_turn_of_a_session_reopened_under_it_is_lost() -> None:
    held, dial = opened(turns_start=started, targets_check={})
    turn = held.start_turn({}, ["a"])
    first = dial.peer
    first.closed = True  # closed, its closing not yet told
    held.targets_check("local:")  # opens a second session
    assert len(dial.peers) == 2
    first.closed = False
    first.close()
    assert turn.wait(timeout=5) == controller.LOST


def test_a_sub_whose_session_ended_before_it_was_taken_is_lost() -> None:
    held, dial = opened(turns_start=started, targets_check={})
    said = held.turns_start({}, ["a"])
    dial.peer.close()
    held.targets_check("local:")
    sub = held.subscription(said["sub"])
    assert sub.get(timeout=5) is None


def test_communicate_with_a_process_that_went_returns_its_output() -> None:
    def gone(peer: FakePeer, _: dict[str, Any]) -> RpcError:
        return RpcError(410, "There is no turn t1.")

    held, dial = opened(turns_start=started, turns_stdin=gone)
    turn = held.start_turn({}, ["a"])
    dial.peer.tell("turns.output", sub="s1", stream=1, data=b64(b"done"))
    dial.peer.tell("turns.exited", sub="s1", exit_code=0)
    assert turn.communicate(b"ignored", timeout=5) == (b"done", b"")
