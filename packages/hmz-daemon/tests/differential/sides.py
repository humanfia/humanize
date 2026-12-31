"""One daemon in a home of its own, and everything it was asked, told and left behind."""

from __future__ import annotations

import contextlib
import functools
import itertools
import json
import os
import re
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

REPO = Path(__file__).resolve().parents[4]
ORACLE = REPO / "target/oracle"
RUST = Path(os.environ.get("HMZ_DAEMON", REPO / "target/debug/hmz-daemon"))
PYTHON = Path(os.environ.get("HMZ_PYTHON", REPO / ".venv/bin/python3"))
HAS_PYTHON = PYTHON.exists()
#: What stand-ins are run by: the system's own, which a fence lets a coding agent read wherever this
#: repository is. A Mac's own is a shim, which asks Xcode which it is and writes that down, and
#: each file it compiles in the home: there it is the one this is run by.
SYSTEMS = "/usr/bin/python3"
if sys.platform == "darwin":
    SYSTEMS = str(Path(getattr(sys, "_base_executable", sys.executable)).resolve())
#: Where every home is made: out of the temporary directory, which an agent's fence lets it write
#: and Humanize's own directories may not be in, and short, for the sockets under it.
HOMES = Path(os.environ.get("HMZ_TEST_HOMES", Path.home() / ".cache/hd"))
#: How long the path of a home is wherever it is made: as those the goldens were recorded in, for
#: the sizes of the links and traces that name it.
LONG = 31
SIDES = ("python", "rust")

#: Messages of a subscription that say how things now stand, each in place of the last: how many
#: there are is a matter of time.
SNAPSHOTS = {
    "clients", "claims", "away", "run", "sessions", "calls", "waiting", "pending", "usage",
    "board", "envs", "figures",
}  # fmt: skip

#: What has every machine fence an agent with the same means.
CONFINED = Path(__file__).with_name("confined.py")

#: What every home's settings begin with: nothing is asked of the network, nor of a stand-in what
#: a chat is to be called.
QUIET = """\
enable_sentry = false
prices = false
releases = false
scan_harnesses = false
chat.titles = false
"""

#: How long anything here waits for what should come: as long as a machine takes that has too
#: much to do, whose every turn of an agent starts half a dozen programs. Only what never comes
#: is waited for that long, and a run that is not to end by its budget is given twice as much.
PATIENCE = 300.0
#: How long what a run held may be open once it is over: a daemon looks twice a second.
LETS_GO = 3.0

#: What each side starts under, and writes its files' modes by, whoever runs this.
UMASK = 0o022


@functools.cache
def real_git() -> str:
    """The system's git: on a Mac the one that its shim at /usr/bin runs."""
    if sys.platform != "darwin":
        return "/usr/bin/git"
    said = subprocess.run(
        ["/usr/bin/xcrun", "--find", "git"], check=True, capture_output=True, text=True
    )
    return said.stdout.strip()


def listener(at: Path) -> int | None:
    """The pid of what listens at a socket, if anything does.

    A daemon that was killed may leave a listener behind for a moment, where a connection
    is taken and answered by nobody.
    """
    with socket.socket(socket.AF_UNIX) as reached:
        try:
            reached.connect(str(at))
        except OSError:
            return None
        if sys.platform == "darwin":
            # `SOL_LOCAL` and `LOCAL_PEERPID`, which Python does not name.
            return reached.getsockopt(0, 2)
        said = reached.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        return struct.unpack("3i", said)[0]


def environments() -> Iterator[tuple[int, list[bytes]]]:
    """The variables every process of whoever runs this was started with, by its pid.

    A Mac tells it of no program of its own, and with the arguments before it.
    """
    if sys.platform == "darwin":
        said = subprocess.run(
            ["ps", "-AEww", "-o", "pid=", "-o", "command="],
            check=True,
            capture_output=True,
        )
        for line in said.stdout.splitlines():
            pid, _, rest = line.strip().partition(b" ")
            yield int(pid), rest.split(b" ")
        return
    for one in Path("/proc").glob("[0-9]*/environ"):
        with contextlib.suppress(OSError):
            yield int(one.parent.name), one.read_bytes().split(b"\0")


def programs() -> dict[int, tuple[int, list[str]]]:
    """The parent and the command line of every process, by its pid."""
    if sys.platform == "darwin":
        said = subprocess.run(
            ["ps", "-Aww", "-o", "pid=", "-o", "ppid=", "-o", "args="],
            check=True,
            capture_output=True,
        )
        lines = said.stdout.decode(errors="replace").splitlines()
        rows = (line.split(maxsplit=2) for line in lines)
        return {
            int(pid): (int(above), " ".join(rest).split(" "))
            for pid, above, *rest in rows
        }
    found = {}
    for one in Path("/proc").glob("[0-9]*"):
        with contextlib.suppress(OSError):
            words = (one / "cmdline").read_bytes().decode(errors="replace").split("\0")
            above = (one / "stat").read_text().rpartition(")")[2].split()[1]
            found[int(one.name)] = int(above), words
    return found


def shuts(was: dict[str, Any] | None, now: dict[str, Any]) -> bool:
    """Whether environments stand as they did, but that some open still are not available."""
    if was is None or was == now:
        return False
    envs = [
        {**one, "available": one["available"] or one["open"]} for one in now["envs"]
    ]
    return envs == was["envs"]


class Elsewhere(Exception):  # noqa: N818 -- nothing failed
    """A case found that this machine has not what it needs, which it says."""


class Session:
    """One session with a daemon, whose every message is kept."""

    def __init__(
        self,
        at: Path,
        name: str,
        kept: list[Any],
        preamble: object = None,
        *,
        apart: bool = False,
    ) -> None:
        self._socket = socket.socket(socket.AF_UNIX)
        self._socket.connect(str(at))
        self._socket.settimeout(PATIENCE)
        self._lines = self._socket.makefile("rb")
        self._numbers = itertools.count(1)
        self._told: deque[dict[str, Any]] = deque()
        self._kept = kept
        #: The conversations each subscription was last told are open, and those told of an end
        #: and of none since.
        self._open: dict[str, list[str]] = {}
        self._over: set[str] = set()
        #: Those last told of a run that is over, and those of an environment that is open.
        self._ended: set[str] = set()
        self._holding: set[str] = set()
        self.name = name
        self.apart = apart
        self.closed = False
        if preamble is not None:
            self.says(preamble)

    def says(self, message: object) -> None:
        said = message if isinstance(message, str) else json.dumps(message)
        self._socket.sendall(said.encode() + b"\n")

    def hears(self) -> dict[str, Any] | None:
        """The next message, or None where the daemon has closed."""
        line = self._lines.readline()
        return json.loads(line) if line else None

    def call(self, method: str, /, **params: Any) -> Any:
        """Calls a method, and gives its result, or its error as `{"error": ...}`."""
        number = next(self._numbers)
        self.says({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        while (said := self.hears()) is not None:
            if said.get("id") == number:
                answer = {key: said[key] for key in ("result", "error") if key in said}
                asked = {"session": self.name, "method": method, "params": params}
                self._kept.append({**asked, **answer})
                return answer.get("result", answer)
            self._told.append(said)
        raise AssertionError(f"{method}: the daemon hung up")

    def raw(self, line: str) -> Any:
        """Sends a line as it is, and gives the one it is answered with."""
        self.says(line)
        said = self.hears()
        self._kept.append({"session": self.name, "line": line, "answer": said})
        return said

    def until(
        self, is_it: Callable[[dict[str, Any]], object], sub: str = ""
    ) -> dict[str, Any]:
        """Waits for a message of a subscription, or of `sub` alone, and gives it."""
        until = time.monotonic() + PATIENCE
        while time.monotonic() < until:
            try:
                said = self._told.popleft() if self._told else self.hears()
            except TimeoutError:
                break
            if said is None:
                break
            message = self._takes(said)
            if sub in {"", said["params"]["sub"]} and is_it(message):
                return message
        last = "\n".join(
            json.dumps(one)[:700] for one in self._kept[-24:] if "stands" not in one
        )
        raise AssertionError(f"what was waited for never came; last:\n{last}")

    def catches_up(self) -> None:
        """Takes in what it was told before the last answer it was given, and not waited for."""
        while self._told:
            self._takes(self._told.popleft())

    def _takes(self, said: dict[str, Any]) -> dict[str, Any]:
        params = said["params"]
        message = params.get("message", params)
        sub = params["sub"]
        whose = self.name if self.apart else sub
        self._kept.append({"session": self.name, "sub": whose, "told": message})
        if message.get("type") == "sessions":
            self._open[sub] = message["open"]
            self._over.discard(sub)
        elif message.get("type") == "envs":
            holds = any(one["open"] for one in message["envs"])
            (self._holding.add if holds else self._holding.discard)(sub)
        elif message.get("type") == "ended":
            self._over.add(sub)
            self._ended.add(sub)
        elif message.get("type") == "started":
            self._ended.discard(sub)
        return message

    def closes(self) -> None:
        """Takes in what is told of a run's conversations right after its end.

        A case may have waited for no more than the end. What else is told meanwhile it did not
        see, and is left out.
        """
        while any(self._open.get(sub) for sub in self._over):
            seen = len(self._kept)
            self.until(lambda one: one.get("type") == "sessions")
            told = self._kept[seen:-1]
            # But for that what it held is closed, which may be told before it.
            self._kept[seen:-1] = [one for one in told if one["told"]["type"] == "envs"]

    def lets_go(self) -> None:
        """Takes in that what a run held is closed, which is told of now and then after its end.

        Whether a case that waited for the end alone was told so before it is chance.
        """
        until = time.monotonic() + LETS_GO
        while self._holding & self._ended and (left := until - time.monotonic()) > 0:
            self._socket.settimeout(left)
            try:
                said = self._told.popleft() if self._told else self.hears()
            except OSError:
                break
            if said is None:
                break
            seen = any(one.get("sub") == said["params"]["sub"] for one in self._kept)
            if self._takes(said).get("type") != "envs" or not seen:
                self._kept.pop()

    def close(self) -> None:
        self.closed = True
        self._socket.close()


class Side:
    """One daemon, `python` or `rust`, ended with everything it started."""

    def __init__(self, side: str) -> None:
        self.side = side
        HOMES.mkdir(parents=True, exist_ok=True)
        self.root = self._made(HOMES.resolve())
        self.home, self.project = self.root / "home", self.root / "project"
        self.config, self.data = self.root / "config", self.root / "data"
        # What drivers are hosted on, which the Python daemon kept nowhere: what is there is held by
        # tests/driver_python.rs.
        self.hosted = self.data / "hmz/python"
        self.runtime, self.bin = self.root / "run", self.root / "bin"
        self.kept: list[Any] = []
        #: The names of agents a case found that nothing told says, which are made up too.
        self.named: list[str] = []
        #: The attempt of each run a case found that nothing told says, and what its agents were
        #: named.
        self.drawn: list[tuple[str, list[str]]] = []
        for one in (
            "home",
            "project",
            "config/hmz",
            "data/hmz",
            "state",
            "cache",
            "bin",
            "tmp",
        ):
            (self.root / one).mkdir(parents=True)
        self.runtime.mkdir(mode=0o700)
        self.settings("")
        # What a case put there itself, which is told by its text only once a daemon changed it.
        self.laid: dict[Path, bytes] = {}
        # What was in the home from before, which is told only once a daemon changed it.
        self.had: dict[Path, bytes] = {}
        # Humanize's own flowverse, which a daemon fetches as it starts, is nowhere.
        self.gits = self.config / "git/config"
        self.gits.parent.mkdir()
        self.gits.write_text(
            '[url "file:///nowhere/"]\n\tinsteadOf = https://github.com/\n'
        )
        self._sessions: list[Session] = []
        self._daemon: subprocess.Popen[bytes] | None = None
        self._confined = True
        #: What the daemon is run by, where a case holds it further than its machine does.
        self.by: list[str] = []
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "TMPDIR": str(self.root / "tmp"),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_DATA_HOME": str(self.data),
            "XDG_STATE_HOME": str(self.root / "state"),
            "XDG_CACHE_HOME": str(self.root / "cache"),
            "XDG_RUNTIME_DIR": str(self.runtime),
            "CLAUDE_CONFIG_DIR": str(self.root / "claude"),
            # Nobody is asked anything beyond this machine.
            **dict.fromkeys(
                ("http_proxy", "https_proxy", "all_proxy"), "http://127.0.0.1:9"
            ),
        }
        if sys.platform == "darwin":
            # A login shell there has the system's own programs before any other, and so before
            # what a case puts in their place. This one leaves what the daemon asks it as it was.
            shell = self.root / "shell"
            shell.write_text(
                '#!/bin/sh\n[ "$1" = -ilc ] && exec /bin/sh -c "$2"\nexec /bin/bash "$@"\n'
            )
            shell.chmod(0o755)
            self.env["SHELL"] = str(shell)
            # Its git is a shim too, which keeps where the real one is in a directory that a fence
            # lets nobody write, and says so to whoever runs it there once that is not kept.
            git = self.bin / "git"
            git.write_text(f'#!/bin/sh\nexec "{real_git()}" "$@"\n')
            git.chmod(0o755)

    @staticmethod
    def _made(above: Path) -> Path:
        """A directory of nobody else's, of a path :data:`LONG` where `above` leaves room."""
        letters = max(4, LONG - len(str(above)) - 1)
        while True:
            at = above / secrets.token_hex(letters)[:letters]
            with contextlib.suppress(FileExistsError):
                at.mkdir(mode=0o700)
                return at

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: object, *_: object) -> None:
        self.stop()
        if kind not in {None, Elsewhere}:
            for one in ("state/hmz/daemon.log", "daemon.out"):
                with contextlib.suppress(OSError):
                    print(
                        f"{self.side}: {one}:\n{(self.root / one).read_text()[-4000:]}"
                    )
        # Until there is none: one may start another as it is looked for, which would go on with no
        # runtime directory, and so make the one of this machine in its temporary directory. One
        # that is just becoming another program is seen with no variables: so it is looked twice.
        until, none = time.monotonic() + PATIENCE, 0
        while none < 2 and time.monotonic() < until:
            leaders = self._leaders()
            none = 0 if leaders else none + 1
            for one in leaders:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(one, signal.SIGKILL)
            time.sleep(0.01)
        shutil.rmtree(self.root, ignore_errors=True)

    def _leaders(self) -> set[int]:
        """The process groups of everything still running in this home.

        And in that of the other machine a case has in it, where an anchor stays for the next to
        come until it has been idle for ten minutes, and is given no runtime directory.
        """
        mine = {
            f"XDG_RUNTIME_DIR={self.runtime}".encode(),
            f"HOME={self.root}/there/home".encode(),
        }
        found = set()
        for pid, said in environments():
            if not mine.isdisjoint(said):
                with contextlib.suppress(OSError):
                    found.add(os.getpgid(pid))
        return found - {os.getpgid(0)}

    # What a case sets up before it starts the daemon.

    def settings(self, text: str) -> None:
        """Writes the settings file, after what keeps every home quiet."""
        at = self.config / "hmz/settings.toml"
        at.write_text(QUIET + text)
        at.chmod(0o666 & ~UMASK)

    def program(self, name: str, source: str) -> None:
        """Puts a Python program on PATH, a stand-in of a coding agent's."""
        at = self.bin / name
        at.write_text(f"#!{SYSTEMS}\n{source}")
        at.chmod(0o755)

    def fences(self) -> None:
        """Leaves the daemon bubblewrap, which some agents are held by and nothing else will do."""
        command = ["bwrap", "--unshare-user", "--unshare-pid", "--ro-bind", "/", "/"]
        command += ["--proc", "/proc", "/bin/true"]
        try:
            can = subprocess.run(
                command, check=False, capture_output=True, timeout=PATIENCE
            )
        except FileNotFoundError:
            raise Elsewhere("no bwrap on this machine") from None
        if can.returncode:
            raise Elsewhere("bwrap can fence nothing on this machine")
        self._confined = False

    def runs(self) -> tuple[list[str], dict[str, str]]:
        """The command of its daemon, and what it is run with."""
        if self.side == "python":
            return [str(ORACLE / ".venv/bin/hmz"), "ctl", "run"], self.env
        env = {**self.env, "HMZ_PYTHON": str(PYTHON)} if HAS_PYTHON else self.env
        return [str(RUST), "run"], env

    def speaks(self) -> str:
        """The protocol its daemon is greeted with."""
        return protocol()

    def start(self) -> Session:
        """Starts the daemon, and gives a session with it that has said hello."""
        command, env = self.runs()
        if self._confined:
            command = [sys.executable, str(CONFINED), *command]
        command = [*self.by, *command]
        log = (self.root / "daemon.out").open("ab")
        self._daemon = subprocess.Popen(
            command, env=env, cwd=self.home, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            start_new_session=True, umask=UMASK,
        )  # fmt: skip
        until = time.monotonic() + PATIENCE
        while True:
            if listener(self.runtime / "hmz/daemon.sock") == self._daemon.pid:
                return self.session()
            if self._daemon.poll() is not None or time.monotonic() > until:
                raise AssertionError((self.root / "daemon.out").read_text())
            time.sleep(0.02)

    def swaps(self) -> Session:
        """Puts the other daemon in place of the one there, in this very home, and starts it."""
        self.stop()
        self.side = "rust" if self.side == "python" else "python"
        return self.start()

    def stop(self) -> int | None:
        """Ends the daemon as a service manager does, leaving its runners.

        Gives its exit status, that of SIGKILL where it had not ended in time, or None where none
        was running.
        """
        for one in self._sessions:
            if not one.closed:
                if self.side == "rust":
                    one.closes()
                one.lets_go()
            one.close()
        self._sessions.clear()
        if self._daemon is None:
            return None
        self._daemon.terminate()
        try:
            status = self._daemon.wait(PATIENCE)
        except subprocess.TimeoutExpired:
            self._daemon.kill()
            status = self._daemon.wait()
        self._daemon = None
        return status

    def crashes(self) -> None:
        """Ends the daemon and everything it started at once, as a machine that loses its power."""
        for one in self._sessions:
            one.close()
        self._sessions.clear()
        for one in self._leaders():
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(one, signal.SIGKILL)
        if self._daemon is not None:
            self._daemon.wait()
            self._daemon = None

    def session(
        self,
        name: str = "test",
        kind: str = "cli",
        *,
        hello: bool = True,
        apart: bool = False,
    ) -> Session:
        """Another session with the daemon.

        What one is told is kept with what any other is by a subscription of the same name,
        and on its own where it is to be `apart`: as it stood for that one.
        """
        at = self.runtime / "hmz/daemon.sock"
        made = Session(at, name, self.kept, apart=apart)
        self._sessions.append(made)
        if hello:
            client = {"name": name, "kind": kind}
            made.call("session.hello", protocol=self.speaks(), client=client)
        return made

    def says(self, what: str, said: object) -> None:
        """Keeps something a case found out for itself."""
        self.kept.append({"case": what, "found": said})

    # What is compared.

    def told(self) -> dict[str, Any]:
        """Everything asked and told, and every file left."""
        self.stop()
        calls = [one for one in self.kept if "told" not in one]
        python = self.side == "python"
        subs: dict[str, dict[str, Any]] = {}
        # The environments of a run that is closing them: whether either daemon looks in that
        # moment is a matter of time, so once the run is over they are as they stood before it.
        shut: dict[str, dict[str, Any]] = {}
        for one in self.kept:
            if "told" in one:
                sub = subs.setdefault(one["sub"], {"records": [], "stands": {}})
                message = one["told"]
                over = any(told.get("type") == "ended" for told in sub["records"])
                if message.get("type") in {"envs", "ended"}:
                    shut.pop(one["sub"], None)
                if message.get("type") == "envs" and shuts(
                    sub["stands"].get("envs"), message
                ):
                    shut[one["sub"]] = message
                    continue
                if message.get("type") == "sessions" and python and over:
                    # Once a run is over, Python says a conversation of it open for as long as no
                    # garbage is collected; and before that, whether it closed is a matter of time.
                    message = {**message, "open": []}
                if (
                    message.get("type") == "ended"
                    and python
                    and "sessions" in sub["stands"]
                ):
                    sub["stands"]["sessions"] = {
                        **sub["stands"]["sessions"],
                        "open": [],
                    }
                if message.get("type") in SNAPSHOTS:
                    sub["stands"][message["type"]] = message
                elif message.get("type") == "live":
                    # Said once what came before is told again: how much that was is a matter of
                    # time, but it names the last of it: of what this attachment was told, where
                    # that is anything. One before may have been to another run, by the same name.
                    told = was = 0
                    for each in sub["records"]:
                        if each.get("type") == "welcome":
                            told, was = 0, told or was
                        told = each.get("seq", told)
                    told = told or was
                    sub["stands"]["live"] = {
                        **message, "seq": "<last>" if message["seq"] == told else message["seq"],
                    }  # fmt: skip
                else:
                    sub["records"].append(message)
        for one, message in shut.items():
            subs[one]["stands"]["envs"] = message
        files = {
            f"{base.name}/{at.relative_to(base)}": self.reads(at)
            for base in (self.config, self.data)
            for at in sorted(base.rglob("*"))
            if (at.is_file() or at.is_symlink())
            and at != self.gits
            and not at.is_relative_to(self.hosted)
            and at.parent.name != "__pycache__"
            and not (at in self.had and at.read_bytes() == self.had[at])
        }
        # What a stand-in `claude` noted of how it was started, and of each prompt it was given.
        heard = {
            name: [json.loads(line) for line in at.read_text("utf-8").splitlines()]
            for name in ("standin.log", "heard.log")
            if (at := self.root / "claude" / name).exists()
        }
        said = {"calls": calls, "told": list(subs.values())}
        # Before the files, whose order is that of their names, which are drawn anew.
        return {**said, **({"heard": heard} if heard else {}), "files": files}

    def reads(self, at: Path) -> object:
        """What a file holds, as it is compared."""
        if at.is_symlink():
            return {"link": str(at.readlink())}
        if at in self.laid and at.read_bytes() == self.laid[at]:
            return {"mode": oct(at.stat().st_mode & 0o777), "text": "<as it was put>"}
        try:
            text = at.read_text()
        except UnicodeDecodeError:
            return {"bytes": at.stat().st_size}
        if at.is_relative_to(self.data / "hmz/ai") and at.suffix == ".yaml":
            # Python quotes what it must, and Rust every string.
            text = re.sub(r"""(?m)(?<=[:-] )(['"])(.*)\1$""", r"\2", text)
        # A record is written by several at once, in no order between them; its lines are held to
        # their text, which says the order of the keys too.
        return {"mode": oct(at.stat().st_mode & 0o777), "text": text}


def protocol() -> str:
    said = json.loads((REPO / "protocol/daemon/openrpc.json").read_text())
    return str(said["info"]["version"])
