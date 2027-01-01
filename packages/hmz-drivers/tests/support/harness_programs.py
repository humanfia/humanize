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
import tempfile
import threading
import time
from dataclasses import dataclass
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

from .harness_owner import BUILTIN, OWNED

if TYPE_CHECKING:
    from .harness_owner import Owner

#: The package of a harness whose owner starts its CLI.
SWITCHED = Path(__file__).parent / "switched"
#: The most that is sent and not acknowledged.
UNACKNOWLEDGED = 1 << 20


@dataclass(frozen=True, slots=True)
class Kept:
    """Where a CLI keeps what is its user's, and what an owner tells it of a home of its own.

    Attributes:
      home: Its directory in the user's home, or "" for one of which none is known.
      variable: The variable that says it is another one.
      sessions: Its conversations, in that directory.
      copied: What of it is copied into a home and not linked.
      own: A variable that is told where the user's own still is.
      flag: What names it on the command line, beside the user's own, where no variable does.
      within: Its directory in what the variable names, for one that others of a kind share.
    """

    home: str
    variable: str
    sessions: str
    copied: tuple[str, ...] = ()
    own: str = ""
    flag: str = ""
    within: str = ""

    def of_user(self, home: Path) -> Path:
        """The user's own directory of it, whose home is that unless the variable names one."""
        said = os.environ.get(self.variable)
        return Path(said) / self.within if said else home / self.home


#: By harness, each whose owner starts its CLI.
KEPT = {
    "switched": Kept(".switched", "SWITCHED_HOME", "sessions", ("config.json",)),
    "acp": Kept("", "", ""),
    "agy": Kept(".gemini/antigravity-cli", "", "conversations", flag="--app_data_dir"),
    "claude": Kept(
        ".claude",
        "CLAUDE_CONFIG_DIR",
        "projects",
        ("remote-settings.json",),
        "CLAUDE_SECURESTORAGE_CONFIG_DIR",
    ),
    "codex": Kept(".codex", "CODEX_HOME", "sessions", ("config.toml",)),
    "cursor-agent": Kept(".cursor", "CURSOR_CONFIG_DIR", "chats", ("mcp.json",)),
    "devin": Kept(".local/share/devin", "", "cli/sessions"),
    "grok": Kept(".grok", "GROK_HOME", "sessions", ("config.toml",)),
    "mimo": Kept(".local/share/mimocode", "XDG_DATA_HOME", ".", within="mimocode"),
    "omp": Kept(".omp/agent", "PI_CODING_AGENT_DIR", "sessions"),
    "opencode": Kept(".local/share/opencode", "XDG_DATA_HOME", ".", within="opencode"),
    "pi": Kept(".pi/agent", "PI_CODING_AGENT_DIR", "sessions"),
    "qwen": Kept(".qwen", "QWEN_HOME", "projects"),
}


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


#: A server of a flow's tools, on its standard input and output: each says what it was given.
TOOLS = """
import json, sys

(named,) = sys.argv[1:]
for line in sys.stdin:
    asked = json.loads(line)
    answers = {
        "initialize": lambda: {"protocolVersion": "2025-06-18", "capabilities": {}},
        "tools/list": lambda: {"tools": [{"name": named, "inputSchema": {"type": "object"}}]},
        "tools/call": lambda: {"content": [
            {"type": "text", "text": json.dumps(asked["params"]["arguments"])}]},
    }
    if "id" in asked:
        said = {"jsonrpc": "2.0", "id": asked["id"], "result": answers[asked["method"]]()}
        print(json.dumps(said), flush=True)
"""


def starting(owner: Owner, tmp_path: Path) -> Owner:
    """An owner that starts what its driver asks for, where that asks at all, and is said where.

    A session it opens or moves with no word of `runs` runs its CLI here, in the directory its
    placement names, with its conversations where the call has them kept.
    """
    if owner.plugin["root"] in {str(BUILTIN / one) for one in OWNED}:
        programs = Programs(owner, tmp_path, owner.plugin["id"])
        owner.adds, owner.lets_go = programs.says, programs.ends
    return owner


def standing_alone(harness: str, tmp_path: Path) -> Path:
    """The package of a driver that starts its CLI itself, though Humanize's own of it does not.

    Any does that is not one of Humanize's own which says otherwise: so does a copy of one. What
    the engine does for such a driver is tested by it for as long as there is any.
    """
    package = tmp_path / "packaged"
    shutil.copytree(BUILTIN / harness, package)
    return package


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

    def __init__(self, owner: Owner, tmp_path: Path, harness: str = "switched") -> None:
        self.owner, self.at = owner, tmp_path
        self.harness, self.keeps = harness, KEPT[harness]
        self.opened: dict[str, dict[str, Any]] = {}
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

    def says(self, method: str, asked: dict[str, Any]) -> dict[str, Any]:
        """What a session is opened or moved with, and where its CLI runs."""
        if method not in ("session.open", "session.move"):
            return asked
        id_ = asked["session_id"]
        if "runs" not in asked:
            home = self.keeps.of_user(self.at / "home")
            was = self.opened.get(id_, {})
            kept = asked.get("sessions") or was.get("sessions")
            at = home if kept is None else Path(kept) / self.harness
            where = asked["placement"]["workdir"]
            keeps = {"home": str(home), "kept": str(at)}
            if not self.keeps.home:
                keeps = dict.fromkeys(keeps)
            said = runs(self.at, id_, cwd=where, **keeps)
            asked = {**asked, "runs": said}
        self.opened[id_] = {**self.opened.get(id_, {}), **asked}
        return asked

    def ends(self) -> None:
        """Ends every program that still runs, with all it started."""
        for one in self.running.values():
            for kin in one.tree():
                _sends(kin, signal.SIGKILL)
            with contextlib.suppress(OSError, AttributeError):
                one.ran.stdin.close()  # pyright: ignore[reportOptionalMemberAccess]

    def _user(self) -> Path:
        return self.keeps.of_user(self.at / "home")

    # -------------------------------------------------------------------- programs

    def _spawned(
        self, asked: dict[str, Any], stdin: int
    ) -> subprocess.Popen[bytes] | None:
        env = dict(os.environ)
        opened = self.opened.get(asked.get("session_id", ""), {})
        account: dict[str, Any] = (
            asked.get("account") or opened.get("agent", {}).get("account") or {}
        )
        argv: list[str] = asked["argv"]
        found = shutil.which(argv[0])
        if found is None:
            return None
        # One of no session works anywhere.
        works = self.at / "work" if (self.at / "work").is_dir() else self.at
        # What the placement says lies over the account's and under what the driver says.
        harness: dict[str, Any] = opened.get("placement", {}).get("harness") or {}
        placed: dict[str, Any] = harness.get("env_vars") or {}
        for name, value in {**account.get("env", {}), **placed}.items():
            env.pop(name, None)
            if value is not None:
                env[name] = value
        env |= asked.get("env", {})
        if home := asked.get("home"):
            at = self.homes[home]["at"]
            if self.keeps.flag:
                beside = os.path.relpath(at, self._user().parent)
                argv = [argv[0], f"{self.keeps.flag}={beside}", *argv[1:]]
            else:
                env[self.keeps.variable] = str(at)
            if self.keeps.own:
                env[self.keeps.own] = str(self._user())
        for name in asked.get("unset", []):
            env.pop(name, None)
        return subprocess.Popen(
            [found, *argv[1:], *account.get("args", [])],
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=asked.get("cwd") or opened.get("runs", {}).get("cwd", works),
            start_new_session=True,
        )

    def _start(self, asked: dict[str, Any]) -> dict[str, Any]:
        if ("session_id" in asked) == ("account" in asked):
            return fault("InvalidParams", "a session or an account", -32602)
        if (why := _misnamed(asked)) is not None:
            return why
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
        if (why := _misnamed(asked)) is not None:
            return why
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
        users = self._user()
        # Another owner of the same test may have one of that name.
        (self.at / "homes").mkdir(exist_ok=True)
        at = Path(tempfile.mkdtemp(prefix=f"{id_}-", dir=self.at / "homes"))
        for one in users.iterdir() if users.is_dir() else ():
            if one.name in self.keeps.copied:
                shutil.copy(one, at)
            else:
                (at / one.name).symlink_to(one)
        opened = self.opened.get(asked["session_id"], {})
        if (kept := opened.get("runs", {}).get("kept")) is not None:
            sessions = Path(kept) / self.keeps.sessions
            sessions.mkdir(parents=True, exist_ok=True)
            (at / self.keeps.sessions).unlink(missing_ok=True)
            (at / self.keeps.sessions).symlink_to(sessions)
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
        opened = self.opened.get(held["asked"]["session_id"], {})
        if opened.get("runs", {}).get("where") == "there":
            named = {
                "own": "directories of its own",
                "copies": "copies",
                "files": "files",
            }
            for name, what in named.items():
                if asked.get(name):
                    said = f"A home on another machine cannot be given {what}."
                    return fault("UnsupportedOperation", said)
        at = held["at"]
        for one in asked.get("makes", []):
            (self._user() / one).mkdir(parents=True, exist_ok=True)
            if not (at / one).exists():
                (at / one).symlink_to(self._user() / one)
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
            # The home's own, whatever of the user's is linked there.
            (at / one["path"]).unlink(missing_ok=True)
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
        users = self._user()
        for name in held["own"]:
            for one in (held["at"] / name).iterdir():
                if not one.is_symlink():
                    (users / name).mkdir(parents=True, exist_ok=True)
                    shutil.copy(one, users / name)
        shutil.rmtree(held["at"])
        self.closed.append(id_)
        return {}

    def _reads(self, asked: dict[str, Any]) -> dict[str, Any]:
        opened = self.opened.get(asked["session_id"], {})
        at = Path(opened.get("runs", {}).get("cwd", self.at / "work")) / asked["path"]
        if at.exists() and not at.is_file():
            return fault("InvalidParams", f"{at} is no file.", -32602)
        if not at.is_file():
            return {"data": None}
        return {"data": base64.b64encode(at.read_bytes()).decode()}


def _misnamed(asked: dict[str, Any]) -> dict[str, Any] | None:
    """What refuses a program that is said to need a path that is not absolute, or None."""
    needs: dict[str, list[str]] = asked.get("needs") or {}
    for what in ("read", "write"):
        for path in needs.get(what, []):
            if not Path(path).is_absolute():
                why = f"needs.{what}: {path!r} is no absolute path"
                return fault("InvalidParams", why, -32602)
    return None


def _sends(one: psutil.Process, number: int) -> None:
    with contextlib.suppress(psutil.Error):
        one.send_signal(number)
