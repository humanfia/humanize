"""An owner that starts programs: `process.*`, `home.*` and `work.read` of the document.

It stands in for the daemon, which refuses a program of a session until it can hold one: what is
asked is really run here, held to nothing. Written from the document alone, as `harness_owner` is.
"""

from __future__ import annotations

import base64
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

if TYPE_CHECKING:
    from .harness_owner import Owner

#: The package of a harness whose owner starts its CLI.
SWITCHED = Path(__file__).parent / "switched"
#: The most that is sent and not acknowledged.
UNACKNOWLEDGED = 1 << 20


def installed(tmp_path: Path) -> None:
    """Puts the CLI of that harness where :func:`~.harness_talk.homed` has PATH lead."""
    at = tmp_path / "bin" / "switched"
    said = (SWITCHED / "cli.py").read_text(encoding="utf-8")
    at.write_text(f"#!{sys.executable}\n{said}", encoding="utf-8")
    at.chmod(0o755)


def runs(tmp_path: Path, name: str = "s1", **over: Any) -> dict[str, Any]:
    """Where the owner runs a session's CLI: here, its directories made."""
    given, unpacked = (tmp_path / name / one for one in ("given", "unpacked"))
    for one in (given, unpacked):
        one.mkdir(parents=True, exist_ok=True)
    home = tmp_path / "home" / ".switched"
    return {
        "where": "here",
        "cwd": str(tmp_path / "work"),
        "home": str(home),
        "kept": str(home / "sessions"),
        "given": str(given),
        "unpacked": str(unpacked),
        "skills": None,
        "answers": False,
        "fenced": False,
        "native": False,
        "tools": ["hmz-tools", "--stdio"],
        "hook": ["hmz-hook"],
        **over,
    }


def fault(kind: str, message: str, code: int = 409) -> dict[str, Any]:
    """An answer that refuses."""
    return {"error": {"code": code, "message": message, "data": {"kind": kind}}}


class Room:
    """What may still be sent unacknowledged."""

    def __init__(self) -> None:
        self.left = UNACKNOWLEDGED
        self._changed = threading.Condition()

    def takes(self, size: int) -> None:
        with self._changed:
            self._changed.wait_for(lambda: self.left >= size)
            self.left -= size

    def gives(self, size: int) -> None:
        with self._changed:
            self.left += size
            self._changed.notify_all()


class Program:
    """One that runs, or ran."""

    def __init__(
        self, id_: str, asked: dict[str, Any], ran: subprocess.Popen[bytes]
    ) -> None:
        self.id, self.asked, self.ran = id_, asked, ran
        self.known: dict[tuple[int, float], psutil.Process] = {}
        self.room = Room()
        self.told = threading.Event()
        self.spoke = threading.Event()

    def tree(self) -> list[psutil.Process]:
        """It and all it started that still runs: its process group, and what left that."""
        for pid in psutil.pids():
            try:
                if os.getpgid(pid) == self.ran.pid:
                    kin = psutil.Process(pid)
                    self.known[pid, kin.create_time()] = kin
            except (OSError, psutil.Error):
                continue
        for one in list(self.known.values()):
            try:
                for kin in one.children(recursive=True):
                    self.known[kin.pid, kin.create_time()] = kin
            except psutil.Error:
                continue
        return [one for one in self.known.values() if _runs(one)]

    def ended(self) -> dict[str, int | None]:
        code = self.ran.wait(30)
        return {
            "code": code if code >= 0 else None,
            "signal": -code if code < 0 else None,
        }


def _runs(one: psutil.Process) -> bool:
    try:
        return one.is_running() and one.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def _gone(those: list[psutil.Process], within: float) -> None:
    """Waits until none of them runs, for so many seconds at most.

    Only watched, not waited for as `psutil` does: that takes the status of a child of this process,
    and its `Popen`, which finds none left, then says 0.
    """
    until = time.monotonic() + within
    while any(_runs(one) for one in those) and time.monotonic() < until:
        time.sleep(0.01)


class Programs:
    """What answers those calls of one owner's driver.

    Attributes:
      piece: The most bytes that one `process.output` brings.
      early: Whether a start is answered only once the program's first output was sent.
      afar: Whether to say that its programs run on another machine, whose processes are not seen.
      homes: Each home open, by its id.
      closed: The homes closed, in order.
    """

    def __init__(self, owner: Owner, tmp_path: Path) -> None:
        self.owner, self.at = owner, tmp_path
        self.piece = 262_144
        self.early = self.afar = False
        self.running: dict[str, Program] = {}
        self.homes: dict[str, dict[str, Any]] = {}
        self.closed: list[str] = []
        self._ids = count(1)
        for method in ("start", "run", "write", "signal", "stop", "look"):
            owner.on[f"process.{method}"] = getattr(self, f"_{method}")
        for method in ("open", "write", "close"):
            owner.on[f"home.{method}"] = getattr(self, f"_home_{method}")
        owner.on["work.read"] = self._reads

    def last(self) -> Program:
        """The program started last."""
        return list(self.running.values())[-1]

    # -------------------------------------------------------------------- programs

    def _spawned(
        self, asked: dict[str, Any], stdin: int
    ) -> subprocess.Popen[bytes] | None:
        env = dict(os.environ)
        account: dict[str, Any] = asked.get("account") or {}
        argv: list[str] = asked["argv"]
        found = shutil.which(argv[0])
        if found is None:
            return None
        env |= {**account.get("env", {}), **asked.get("env", {})}
        if home := asked.get("home"):
            env["SWITCHED_HOME"] = str(self.homes[home]["at"])
        for name in asked.get("unset", []):
            env.pop(name, None)
        return subprocess.Popen(
            [found, *argv[1:], *account.get("args", [])],
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=asked.get("cwd", self.at / "work"),
            start_new_session=True,
        )

    def _start(self, asked: dict[str, Any]) -> dict[str, Any]:
        if ("session_id" in asked) == ("account" in asked):
            return fault("InvalidParams", "a session or an account", -32602)
        takes = asked.get("input", True)
        ran = self._spawned(asked, subprocess.PIPE if takes else subprocess.DEVNULL)
        if ran is None:
            said = f"{asked['argv'][0]} is not installed here"
            return fault("HarnessNotInstalled", said, 502)
        one = Program(f"p{next(self._ids)}", asked, ran)
        self.running[one.id] = one
        if home := asked.get("home"):
            self.homes[home]["program"] = one
        pumps = [
            threading.Thread(target=self._pumps, args=(one, name), daemon=True)
            for name in ("stdout", "stderr")
        ]
        for pump in pumps:
            pump.start()
        threading.Thread(target=self._waits, args=(one, pumps), daemon=True).start()
        if self.early:
            one.spoke.wait(10)
        pid = None if self.afar else ran.pid
        return {"process": one.id, "pid": pid, "holder": None}

    def _pumps(self, one: Program, name: str) -> None:
        source = getattr(one.ran, name)
        while data := source.read1(self.piece):
            one.room.takes(len(data))
            said = base64.b64encode(data).decode()
            try:
                sent = self.owner.start(
                    "process.output", process=one.id, stream=name, data=said
                )
            except (OSError, ValueError):
                return
            one.spoke.set()

            def taken(sent: Any = sent, size: int = len(data)) -> None:
                sent.result(600)
                one.room.gives(size)

            threading.Thread(target=taken, daemon=True).start()

    def _waits(self, one: Program, pumps: list[threading.Thread]) -> None:
        one.ran.wait()
        for pump in pumps:
            pump.join(5)
        one.room.takes(UNACKNOWLEDGED)
        try:
            self.owner.call("process.exited", process=one.id, **one.ended())
        except (OSError, ValueError):  # Which is gone.
            return
        one.told.set()

    def _run(self, asked: dict[str, Any]) -> dict[str, Any]:
        ran = self._spawned(asked, subprocess.PIPE)
        if ran is None:
            said = f"{asked['argv'][0]} is not installed here"
            return fault("HarnessNotInstalled", said, 502)
        fed = base64.b64decode(asked.get("stdin", ""))
        within = asked.get("timeout_ms")
        late = False
        try:
            out, err = ran.communicate(fed, None if within is None else within / 1000)
        except subprocess.TimeoutExpired:
            late = True
            os.killpg(ran.pid, signal.SIGKILL)
            out, err = ran.communicate()
        code = ran.returncode
        return {
            "code": code if code >= 0 else None,
            "signal": -code if code < 0 else None,
            "out": base64.b64encode(out).decode(),
            "err": base64.b64encode(err).decode(),
            "timed_out": late,
        }

    def _write(self, asked: dict[str, Any]) -> dict[str, Any]:
        one = self.running[asked["process"]]
        stdin = one.ran.stdin
        assert stdin is not None
        try:
            if data := asked.get("data"):
                stdin.write(base64.b64decode(data))
                stdin.flush()
            if asked.get("eof"):
                stdin.close()
        except (OSError, ValueError):
            pass
        return {"open": one.ran.poll() is None}

    def _signal(self, asked: dict[str, Any]) -> dict[str, Any]:
        one = self.running[asked["process"]]
        pids = asked.get("pids")
        if pids is not None and self.afar:
            return fault("UnsupportedOperation", "another machine's")
        to = asked.get("to", "program")
        for kin in one.tree():
            if (
                (kin.pid in pids)
                if pids is not None
                else to == "tree" or kin.pid == one.ran.pid
            ):
                _sends(kin, asked["signal"])
        return {}

    def _stop(self, asked: dict[str, Any]) -> dict[str, Any]:
        one = self.running[asked["process"]]
        for kin in one.tree():
            _sends(kin, signal.SIGTERM)
        _gone(one.tree(), asked.get("grace_ms", 5000) / 1000)
        for kin in one.tree():
            _sends(kin, signal.SIGKILL)
        _gone(one.tree(), 10)
        return one.ended()

    def _look(self, asked: dict[str, Any]) -> dict[str, Any]:
        one = self.running[asked["process"]]
        tree: list[dict[str, Any]] = []
        for kin in one.tree():
            try:
                spent = sum(kin.cpu_times()[:2])
                tree.append(
                    {
                        "pid": kin.pid,
                        "parent": kin.ppid(),
                        "started": kin.create_time(),
                        "cpu_ms": int(spent * 1000),
                    }
                )
            except psutil.Error:
                continue
        waiting = (self.at / "work" / "waiting").exists()
        return {
            "running": one.ran.poll() is None,
            "waiting": int(waiting),
            "tree": None if self.afar else tree,
        }

    # ----------------------------------------------------------------------- homes

    def _home_open(self, asked: dict[str, Any]) -> dict[str, Any]:
        id_ = f"h{next(self._ids)}"
        users = self.at / "home" / ".switched"
        at = self.at / "homes" / id_
        at.mkdir(parents=True)
        for one in users.iterdir() if users.is_dir() else ():
            if one.name == "config.json":
                shutil.copy(one, at)
            else:
                (at / one.name).symlink_to(one)
        self.homes[id_] = {"at": at, "program": None, "own": [], "asked": asked}
        files = {
            name: (users / name).read_text() if (users / name).is_file() else None
            for name in asked.get("reads", [])
        }
        return {"home": id_, "at": str(at), "files": files}

    def _home_write(self, asked: dict[str, Any]) -> dict[str, Any]:
        held = self.homes[asked["home"]]
        if held["program"] is not None:
            return fault("Conflict", "its process was started")
        at = held["at"]
        for one in asked.get("own", []):
            own = at / one["path"]
            if own.is_symlink():
                linked = own.resolve()
                own.unlink()
                own.mkdir()
                for inside in linked.iterdir():
                    (own / inside.name).symlink_to(inside)
            own.mkdir(exist_ok=True)
            if one["back"]:
                held["own"].append(one["path"])
        for one in asked.get("files", []):
            (at / one["path"]).write_text(one["text"])
        return {}

    def _home_close(self, asked: dict[str, Any]) -> dict[str, Any]:
        id_ = asked["home"]
        held = self.homes.get(id_)
        if held is None or id_ in self.closed:
            return {}
        program = held["program"]
        if program is not None and program.ran.poll() is None:
            return fault("Conflict", "its process runs")
        users = self.at / "home" / ".switched"
        for name in held["own"]:
            for one in (held["at"] / name).iterdir():
                if not one.is_symlink():
                    (users / name).mkdir(parents=True, exist_ok=True)
                    shutil.copy(one, users / name)
        shutil.rmtree(held["at"])
        self.closed.append(id_)
        return {}

    def _reads(self, asked: dict[str, Any]) -> dict[str, Any]:
        at = self.at / "work" / asked["path"]
        if not at.is_file():
            return {"data": None}
        return {"data": base64.b64encode(at.read_bytes()).decode()}


def _sends(one: psutil.Process, number: int) -> None:
    with contextlib.suppress(psutil.Error):
        one.send_signal(number)
