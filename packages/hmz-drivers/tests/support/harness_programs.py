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
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any

import psutil

from .harness_owner import BUILTIN

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Mapping

    from hmz.harnessdrivers._engine.owned import Permit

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
    "echo-cli": Kept("", "", ""),
    "devin": Kept(".local/share/devin", "", "cli/sessions"),
    "dsh": Kept(".dsh", "DSH_HOME", "sessions"),
    "grok": Kept(".grok", "GROK_HOME", "sessions", ("config.toml",)),
    "kimi": Kept(".kimi-code", "KIMI_CODE_HOME", "sessions"),
    "litellm": Kept(
        ".local/state/hmz/litellm", "XDG_STATE_HOME", "sessions", within="hmz/litellm"
    ),
    "mcode": Kept(
        ".minimax", "MINIMAX_DATA_DIR", "v2/sessions", ("config.yaml", "mcp.json")
    ),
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
        "initialize": lambda: {
            "protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
            "serverInfo": {"name": named, "version": "1"}},
        "tools/list": lambda: {"tools": [{"name": named, "inputSchema": {"type": "object"}}]},
        "tools/call": lambda: {"content": [
            {"type": "text", "text": json.dumps(asked["params"]["arguments"])}]},
    }
    if "id" in asked:
        said = {"jsonrpc": "2.0", "id": asked["id"], "result": answers[asked["method"]]()}
        print(json.dumps(said), flush=True)
"""


def starting(owner: Owner, tmp_path: Path, room: int = UNACKNOWLEDGED) -> Owner:
    """An owner that starts what its driver asks for, and says where it does.

    A session it opens or moves with no word of `runs` runs its CLI here, in the directory its
    placement names, with its conversations where the call has them kept. At most `room` bytes of a
    program wait to be acknowledged.
    """
    programs = Programs(owner, tmp_path, owner.plugin["id"])
    programs.room = room
    owner.adds, owner.lets_go = programs.says, programs.ends
    return owner


def copied(harness: str, tmp_path: Path) -> Path:
    """A copy of the package of one of Humanize's own drivers, as somebody may install one."""
    package = tmp_path / "packaged"
    shutil.copytree(BUILTIN / harness, package)
    return package


class Room:
    """What may still be sent unacknowledged."""

    def __init__(self, left: int) -> None:
        self.left = self.whole = left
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
        self, id_: str, asked: dict[str, Any], ran: subprocess.Popen[bytes], room: int
    ) -> None:
        self.id, self.asked, self.ran = id_, asked, ran
        self.known: dict[tuple[int, float], psutil.Process] = {}
        self.room = Room(room)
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


def gone(those: list[psutil.Process], within: float) -> None:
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
      room: The most bytes of a program that are sent and not acknowledged.
      early: Whether a start is answered only once the program's first output was sent.
      afar: Whether to say that its programs run on another machine, whose processes are not seen.
      homes: Each home open, by its id.
      closed: The homes closed, in order.
      permits: What a session is held to, where a test has one told of here.
    """

    def __init__(self, owner: Owner, tmp_path: Path, harness: str = "switched") -> None:
        self.owner, self.at = owner, tmp_path
        self.harness, self.keeps = harness, KEPT[harness]
        self.opened: dict[str, dict[str, Any]] = {}
        self.permits: dict[str, Permit] = {}
        self.piece = 262_144
        self.room = UNACKNOWLEDGED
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
            # One in a directory of its user's is answered, and not linked.
            answers = kept is not None and "/" in self.keeps.sessions
            said = runs(self.at, id_, cwd=where, **keeps, answers=answers)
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
    ) -> subprocess.Popen[bytes] | dict[str, Any]:
        """What was started, or what refuses it."""
        env = dict(os.environ)
        opened = self.opened.get(asked.get("session_id", ""), {})
        account: dict[str, Any] = (
            asked.get("account") or opened.get("agent", {}).get("account") or {}
        )
        argv: list[str] = asked["argv"]
        found = shutil.which(argv[0])
        if found is None:
            said = f"{argv[0]} is not installed here"
            return fault("HarnessNotInstalled", said, 502)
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
            held = self.homes[home]
            if (why := self._laid(held)) is not None:
                return why
            if self.keeps.flag:
                beside = os.path.relpath(held["at"], self._user().parent)
                argv = [argv[0], f"{self.keeps.flag}={beside}", *argv[1:]]
            elif not held["asked"].get("bare"):
                env[self.keeps.variable] = str(held["at"])
            self._answered(held, asked, opened.get("runs", {}))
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

    def _answered(
        self, home: dict[str, Any], asked: dict[str, Any], runs: dict[str, Any]
    ) -> None:
        """Has what the program finds at a path of its home be what is at another, by copying."""
        pairs = [(Path(one), Path(to)) for one, to in asked.get("answered", [])]
        nested = self.keeps.sessions
        if runs.get("answers") and "/" in nested and runs["kept"] != runs["home"]:
            pairs.append((home["at"] / nested, Path(runs["kept"]) / nested))
        for one, to in pairs:
            if one.is_relative_to(home["at"]) and one.suffix:
                one.unlink(missing_ok=True)
                if to.is_file():
                    shutil.copy2(to, one)
                home["answered"].append((one, to))
            elif one.is_relative_to(home["at"]):
                to.mkdir(parents=True, exist_ok=True)
                if one.exists():
                    shutil.rmtree(one)
                shutil.copytree(to, one)
                home["answered"].append((one, to))

    def _start(self, asked: dict[str, Any]) -> dict[str, Any]:
        if ("session_id" in asked) == ("account" in asked):
            return fault("InvalidParams", "a session or an account", -32602)
        if (why := _misnamed(asked)) is not None:
            return why
        takes = asked.get("input", True)
        ran = self._spawned(asked, subprocess.PIPE if takes else subprocess.DEVNULL)
        if isinstance(ran, dict):
            return ran
        one = Program(f"p{next(self._ids)}", asked, ran, self.room)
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
        one.room.takes(one.room.whole)
        try:
            self.owner.call("process.exited", process=one.id, **one.ended())
        except (OSError, ValueError):  # Which is gone.
            return
        one.told.set()

    def _run(self, asked: dict[str, Any]) -> dict[str, Any]:
        if (why := _misnamed(asked)) is not None:
            return why
        ran = self._spawned(asked, subprocess.PIPE)
        if isinstance(ran, dict):
            return ran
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
            # Dropped unsaid, and no word on whether it runs: one that was killed is a moment
            # from having ended, and one that closed its input runs on.
            with contextlib.suppress(subprocess.TimeoutExpired):
                one.ran.wait(1)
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
        gone(one.tree(), asked.get("grace_ms", 5000) / 1000)
        for kin in one.tree():
            _sends(kin, signal.SIGKILL)
        gone(one.tree(), 10)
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
        """Makes an empty directory: what is in a home is there from the first start in it on."""
        users = self._user()
        files: dict[str, str | None] = {}
        for name in asked.get("reads", []):
            try:
                files[name] = _text(users / name)
            except (OSError, UnicodeError):
                said = f"{users / name} is no text in UTF-8: correct it."
                return fault("HarnessUnrecoverable", said, 502)
        id_ = f"h{next(self._ids)}"
        # Another owner of the same test may have one of that name.
        (self.at / "homes").mkdir(exist_ok=True)
        at = Path(tempfile.mkdtemp(prefix=f"{id_}-", dir=self.at / "homes"))
        self.homes[id_] = houses(at, asked)
        return {"home": id_, "at": str(at), "files": files}

    def _home_write(self, asked: dict[str, Any]) -> dict[str, Any]:
        """Takes down what it is to have, which is done as a program is started in it."""
        held = self.homes[asked["home"]]
        if held["laid"]:
            return fault("Conflict", "its process was started")
        opened = self.opened.get(held["asked"].get("session_id", ""), {})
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
        held["writes"].append(asked)
        return {}

    def _laid(self, held: dict[str, Any]) -> dict[str, Any] | None:
        """Lays a home out, once, or says what refuses it: whoever put anything there before."""
        if held["laid"]:
            return None
        at, asked = held["at"], held["asked"]
        if any(at.iterdir()):
            return fault("HarnessUnrecoverable", f"{at} is not empty", 502)
        held["laid"] = True
        users = self._user()
        links(held, users, self.keeps.copied)
        opened = self.opened.get(asked["session_id"], {})
        kept = opened.get("runs", {}).get("kept")
        # One in a directory of the user's is what is there answered with, as its program starts.
        if kept is not None and "/" not in self.keeps.sessions:
            sessions = Path(kept) / self.keeps.sessions
            sessions.mkdir(parents=True, exist_ok=True)
            (at / self.keeps.sessions).unlink(missing_ok=True)
            (at / self.keeps.sessions).symlink_to(sessions)
        edits(held, users, self.permits.get(asked.get("session_id", "")))
        return None

    def _home_close(self, asked: dict[str, Any]) -> dict[str, Any]:
        id_ = asked["home"]
        held = self.homes.get(id_)
        if held is None or id_ in self.closed:
            return {}
        program = held["program"]
        if program is not None and program.ran.poll() is None:
            return fault("Conflict", "its process runs")
        closes(held, self._user())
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


def houses(at: Path, asked: Mapping[str, Any]) -> dict[str, Any]:
    """What is kept of a home that is open at a directory, which was asked for with that."""
    return {
        "at": at,
        "program": None,
        "laid": False,
        "writes": [],
        "own": [],
        "copies": [],
        "answered": [],
        "asked": asked,
    }


def links(held: dict[str, Any], users: Path, copied: Collection[str] = ()) -> None:
    """Has a home have what is in the user's own, by a link to each but what is copied."""
    at, asked = held["at"], held["asked"]
    without = asked.get("without", [])
    for one in users.iterdir() if users.is_dir() else ():
        if one.name in without or asked.get("bare"):
            continue
        if one.name in copied:
            shutil.copy(one, at)
        else:
            (at / one.name).symlink_to(one)


def edits(held: dict[str, Any], users: Path, permit: Permit | None) -> None:
    """Does what every `home.write` said to a home, and what it was opened to rewrite."""
    at = held["at"]
    for one in held["asked"].get("rewrites", []):
        if (users / one).is_file():
            (at / one).unlink(missing_ok=True)
            shutil.copy(users / one, at / one)
    for said in held["writes"]:
        _edited(held, users, said, _withheld(permit))


def _withheld(permit: Permit | None) -> Callable[[str, list[str]], list[str]]:
    """What of a directory no copy has: what the permission of its session withholds."""
    return lambda at, names: [
        one for one in names if permit and not permit.reads(f"{at}/{one}")
    ]


def _edited(
    held: dict[str, Any],
    users: Path,
    asked: dict[str, Any],
    withheld: Callable[[str, list[str]], list[str]],
) -> None:
    """Does what one `home.write` said to a home."""
    at = held["at"]
    without = held["asked"].get("without", [])
    for one in asked.get("makes", []):
        (users / one).mkdir(parents=True, exist_ok=True)
        # Linked as all that was there before is, by the first name of it.
        first = PurePath(one).parts[0]
        if not (at / first).exists() and first not in without:
            (at / first).symlink_to(users / first)
    for one in asked.get("own", []):
        for own in _owned(at, one["path"]):
            linked = users / own.relative_to(at)
            own.unlink(missing_ok=True)
            own.mkdir(parents=True)
            for inside in linked.iterdir() if linked.is_dir() else ():
                named = str(inside.relative_to(users))
                if not any(PurePath(named).full_match(glob) for glob in without):
                    (own / inside.name).symlink_to(inside)
        if one["back"]:
            held["own"].append(one["path"])
    for one in asked.get("copies", []):
        for theirs in sorted(users.glob(one["path"])):
            copy = at / theirs.relative_to(users)
            assert not copy.parent.is_symlink(), f"{copy.parent} is not its own"
            copy.unlink(missing_ok=True)
            if theirs.is_dir():
                shutil.copytree(theirs, copy, symlinks=True, ignore=withheld)
            elif not withheld(str(theirs.parent), [theirs.name]):
                shutil.copy2(theirs, copy)
            for less in one.get("less", []):
                left = at / less
                shutil.rmtree(left) if left.is_dir() else left.unlink(missing_ok=True)
            held["copies"].append(copy)
    for one in asked.get("files", []):
        # The home's own, whatever of the user's is linked there.
        (at / one["path"]).unlink(missing_ok=True)
        (at / one["path"]).write_text(one["text"])


def closes(held: dict[str, Any], users: Path) -> None:
    """Has what a home's process wrote that is the user's be the user's, and removes the home."""
    for path, theirs in held["answered"]:
        if path.is_dir():
            shutil.copytree(path, theirs, dirs_exist_ok=True)
        elif path.is_file():
            shutil.copy2(path, theirs)
    for one in _written(held):
        theirs = users / one.relative_to(held["at"])
        if not theirs.exists() or theirs.stat().st_mtime_ns < one.stat().st_mtime_ns:
            theirs.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(one, theirs)
    shutil.rmtree(held["at"])


def _owned(at: Path, glob: str) -> list[Path]:
    """The links to directories of a home that are to be directories of its own."""
    named = [at / glob] if "*" not in glob else sorted(at.glob(glob))
    return [one for one in named if one.is_symlink() or not one.exists()]


def _text(at: Path) -> str | None:
    """What a file says, or None where it is missing."""
    try:
        return at.read_text("utf-8")
    except FileNotFoundError:
        return None


def _written(held: dict[str, Any]) -> Iterator[Path]:
    """The files of a home that go back: of its own directories, and of those made in them."""
    apart = [*held["copies"], *(one for one, _ in held["answered"])]
    seen: set[Path] = set()
    for name in held["own"]:
        for top in held["at"].glob(name):
            for at, _, files in top.walk():
                for file in files:
                    one = at / file
                    if one.is_symlink() or one in seen:
                        continue
                    seen.add(one)
                    if not any(one.is_relative_to(copy) for copy in apart):
                        yield one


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
