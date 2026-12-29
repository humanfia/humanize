"""A fence put up with bubblewrap, around a real program, by `hmz internal fence`.

Where this machine has a `bwrap` that starts, a program is run under `--sandbox=bwrap` and is
held to what the fence grants -- its network included, where the one way out is the proxy,
reached through the relay `coganchor` carries loopback across the namespace's edge with, and a
port the program listens on is reached from outside it the same way. One started by root,
as in a container, holds no capability.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import binary
from hmz.coganchor.fence import NONE, READ, WRITE, Fence
from hmz.places import data
from tests.support.doubles_anchor import GATED, LOADER, helper

if TYPE_CHECKING:
    from collections.abc import Generator


def _free() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _echoed(sock: socket.socket) -> bytes:
    with sock:
        sock.settimeout(10)
        sock.sendall(b"ping")
        sock.shutdown(socket.SHUT_WR)
        held = b""
        while chunk := sock.recv(4096):
            held += chunk
        return held


# ------------------------------------------------------------------- for real, under bwrap


#: What coganchor's probe puts a fence up with (`bubblewrap::probe`), before its program.
_PROBED = (
    "--ro-bind",
    "/",
    "/",
    "--die-with-parent",
    "--unshare-pid",
    "--as-pid-1",
    "--proc",
    "/proc",
    "--cap-drop",
    "ALL",
)


def _started(*line: str) -> bool:
    """Whether `line` exits 0; whatever it leaves in its process group ends with it.

    A bubblewrap that dies putting a fence up can leave the namespace it was making behind,
    blocked for good: its group is ended before it is collected, while the number is its own.
    """
    held = subprocess.Popen(
        line,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        process_group=0,
    )
    os.waitid(os.P_PID, held.pid, os.WEXITED | os.WNOWAIT)
    os.killpg(held.pid, signal.SIGKILL)
    return held.wait() == 0


def _fenced_here(*, net: bool) -> None:
    """Skips the test where bubblewrap puts no fence up here, and holds coganchor to it.

    Bubblewrap is asked itself, run as coganchor's probe runs it, cutting the network too where
    `net`, rather than `internal able`, which answers by putting a fence up around coganchor's
    own relay: a fault there fails these tests rather than skipping them. Where bubblewrap does
    put one up, coganchor must say it can. Where `HMZ_BUBBLEWRAP_REQUIRED` is set, as a run that
    exists to put fences up sets it, a test that would be skipped fails instead.
    """
    unable = pytest.fail if os.environ.get("HMZ_BUBBLEWRAP_REQUIRED") else pytest.skip
    bwrap = shutil.which("bwrap")
    if sys.platform != "linux" or bwrap is None:
        unable("there is no bubblewrap here")
    if not _started(bwrap, *_PROBED, *(["--unshare-net"] if net else []), "--", "true"):
        unable(f"bubblewrap cannot {'cut the network' if net else 'fence paths'} here")
    asked = subprocess.run(
        [str(binary.here()), "internal", "able", "--sandbox=bwrap"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert asked.returncode == 0, asked.stderr
    assert json.loads(asked.stdout)["net" if net else "fs"] is True, asked.stdout


def test_bubblewrap_shows_only_its_own_processes_and_closes_mount_fds(
    tmp_path: Path,
) -> None:
    """Neither a recursive bind of / nor a mount descriptor may expose host procfs."""
    _fenced_here(net=False)
    fence = Fence(read=("/",), write=("/proc", str(tmp_path)))
    # Inspect the shell from ls so its directory descriptor is not counted.
    script = """
        test /proc/self -ef /proc/$$
        for process in /proc/[0-9]*; do
            test "$process/ns/pid" -ef /proc/self/ns/pid
        done
        ls -1 /proc/$$/fd
        readlink /proc/self/ns/pid
    """
    done = subprocess.run(
        [
            str(binary.here()),
            "cog",
            "--plain",
            "--sandbox=bwrap",
            f"--fence={fence.dumps()}",
            "--",
            "/bin/sh",
            "-ec",
            script,
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    *fds, namespace = done.stdout.splitlines()
    assert fds == ["0", "1", "2"]
    assert namespace != str(Path("/proc/self/ns/pid").readlink())


def test_bwrap_starts_from_the_root_with_no_environment_and_its_program_as_before(
    tmp_path: Path,
) -> None:
    """`bwrap` starts from `/` with no environment, and its program as before.

    `bwrap` runs outside the fence, while the program inside finds its own environment and
    directory, as it always did, with `PWD` as bubblewrap set it.
    """
    _fenced_here(net=False)
    work, gate = tmp_path / "work", tmp_path / "gate"
    work.mkdir()
    gate.mkdir()
    fence = Fence(read=("/",), write=(str(gate),))
    held = subprocess.Popen(
        [
            str(binary.here()),
            "internal",
            "fence",
            f"--policy={fence.dumps()}",
            "--sandbox=bwrap",
            "--",
            sys.executable,
            "-I",
            "-c",
            GATED,
            str(gate),
        ],
        cwd=work,
        env={**os.environ, **LOADER, "ONLY_FOR_THE_PROGRAM": "yes"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        own, at = helper(held.pid, "bwrap", gate, alive=lambda: held.poll() is None)
    finally:
        (gate / "go").touch()
        out, err = held.communicate(timeout=60)

    if own:  # names alone, never values, in what a failure says
        pytest.fail(f"bwrap was started with {sorted(own)}")
    assert at == "/"
    assert held.returncode == 0, err
    said = json.loads(out)
    assert said["cwd"] == said["env"]["PWD"] == str(work.resolve())
    assert {name: said["env"].get(name) for name in LOADER} == LOADER
    assert said["env"]["ONLY_FOR_THE_PROGRAM"] == "yes"


#: What the program inside tries, and says it could: each path it reads and writes, and a
#: tunnel through the proxy it was handed to a host the fence does not name.
_SCRIPT = r"""
import json, os, socket, sys
work, outside, secret = sys.argv[1:4]
said = {}
def tried(name, act):
    try:
        act()
        said[name] = True
    except OSError:
        said[name] = False
tried("write scratch", lambda: open(os.path.join(work, "scratch", "made"), "w").close())
tried("write work", lambda: open(os.path.join(work, "made"), "w").close())
tried("read work", lambda: os.listdir(work))
tried("write outside", lambda: open(os.path.join(outside, "made"), "w").close())
tried("read outside", lambda: open(os.path.join(outside, "kept")).read())
tried("read secret", lambda: open(os.path.join(secret, "key")).read())
tried("write secret", lambda: open(os.path.join(secret, "new"), "w").close())
proxy = os.environ.get("HTTPS_PROXY", "")
port = int(proxy.rsplit(":", 1)[1]) if proxy else 0
def ask():
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(b"CONNECT example.com:443 HTTP/1.1\r\n\r\n")
        said["proxy said"] = sock.recv(12).decode()
tried("reach proxy", ask)
def direct():
    socket.create_connection(("1.1.1.1", 443), timeout=3).close()
tried("reach internet", direct)
print(json.dumps(said))
"""


def test_a_program_under_bwrap_is_held_to_its_fence(tmp_path: Path) -> None:
    _fenced_here(net=True)
    work, outside = tmp_path / "work", tmp_path / "outside"
    secret = work / "secret"
    secret.mkdir(parents=True)
    (secret / "key").write_text("k")
    (work / "scratch").mkdir()
    outside.mkdir()
    (outside / "kept").write_text("x")
    # The workdir read and not written, so that `/tmp` -- where the test's own directories
    # are -- is not written either.
    fence = Fence.of(
        rules=[(".", READ), ("./scratch", WRITE), ("./secret", NONE)],
        online=False,
        workdir=work,
        home=tmp_path / "nobody",
        hosts=("api.example.org",),
    ).granting(read=[str(tmp_path / "script.py")])
    (tmp_path / "script.py").write_text(_SCRIPT)
    env = dict(os.environ)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        env.pop(name, None)
        env.pop(name.lower(), None)

    done = subprocess.run(
        [
            str(binary.here()),
            "internal",
            "fence",
            f"--policy={fence.dumps()}",
            "--sandbox=bwrap",
            "--",
            sys.executable,
            "-I",
            str(tmp_path / "script.py"),
            str(work),
            str(outside),
            str(secret),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=work,
        env=env,
    )

    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    assert said == {
        "write scratch": True,
        "write work": False,
        "read work": True,
        "write outside": False,
        "read outside": False,
        "read secret": False,
        "write secret": False,
        "reach proxy": True,
        "proxy said": "HTTP/1.1 403",
        "reach internet": False,
    }
    assert (work / "scratch" / "made").exists()
    assert not (outside / "made").exists()


def test_a_written_root_keeps_its_devices_under_bwrap(tmp_path: Path) -> None:
    _fenced_here(net=False)
    work = tmp_path / "work"
    (work / "secret").mkdir(parents=True)
    # The carve-out is what sends a fence that writes `/` to a backend at all.
    fence = Fence.of(
        rules=[("/", WRITE), ("./secret", NONE)],
        online=True,
        workdir=work,
        home=tmp_path / "nobody",
    )

    done = subprocess.run(
        [
            str(binary.here()),
            "internal",
            "fence",
            f"--policy={fence.dumps()}",
            "--sandbox=bwrap",
            "--",
            "sh",
            "-c",
            'echo x >/dev/null && head -c 4 /dev/urandom | wc -c && "$0" -I -c "$1"',
            sys.executable,
            # A pseudo-terminal of its own, which is one of this machine's here, a line carried
            # across it.
            (
                "import os; m, s = os.openpty(); os.write(s, b'carried\\n'); "
                "print(os.read(m, 64).decode().strip())"
            ),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        cwd=work,
        env=os.environ,
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["4", "carried"], done.stderr


#: What the program inside does with pseudo-terminals: opens the one it is given the name of,
#: then one of its own, carrying a line across it. Each says what came of it, or the error it
#: met.
_TERMINALS = r"""
import errno, os, sys
def tried(act):
    try:
        return act()
    except OSError as e:
        return errno.errorcode[e.errno]
def named():
    os.close(os.open(sys.argv[1], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK))
    return "opened"
def own():
    master, slave = os.openpty()
    os.write(slave, b"carried\n")
    return "carried" if b"carried" in os.read(master, 64) else "lost"
print(tried(named), tried(own))
"""


def test_the_pseudo_terminals_under_bwrap_are_the_ones_its_program_opens(
    tmp_path: Path,
) -> None:
    _fenced_here(net=False)
    fence = Fence.of(
        rules=[(".", WRITE)], online=True, workdir=tmp_path, home=tmp_path / "nobody"
    )
    master, slave = os.openpty()
    try:
        done = subprocess.run(
            [
                str(binary.here()),
                "internal",
                "fence",
                f"--policy={fence.dumps()}",
                "--sandbox=bwrap",
                "--",
                sys.executable,
                "-I",
                "-c",
                _TERMINALS,
                os.ttyname(slave),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            cwd=tmp_path,
            start_new_session=True,
        )
    finally:
        os.close(master)
        os.close(slave)

    assert done.returncode == 0, done.stderr
    named, own = done.stdout.split()
    assert named != "opened"
    assert own == "carried"


def test_a_carve_out_that_is_not_there_is_refused_under_bwrap(tmp_path: Path) -> None:
    _fenced_here(net=False)
    work = tmp_path / "work"
    work.mkdir()
    fence = Fence.of(
        rules=[("/", READ), (".", WRITE), ("./missing", NONE)],
        online=True,
        workdir=work,
        home=tmp_path / "nobody",
    )

    done = subprocess.run(
        [
            str(binary.here()),
            "internal",
            "fence",
            f"--policy={fence.dumps()}",
            "--sandbox=bwrap",
            "--",
            "true",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        cwd=work,
        env=os.environ,
    )

    assert done.returncode == 126
    assert "not there" in done.stderr


def _run_true(fence: Fence, work: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    """`true`, or `argv`, under bubblewrap."""
    return subprocess.run(
        [
            str(binary.here()),
            "internal",
            "fence",
            f"--policy={fence.dumps()}",
            "--sandbox=bwrap",
            "--",
            *(argv or ("true",)),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        cwd=work,
    )


def test_an_uncreatable_store_only_stops_a_fence_that_could_create_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fenced_here(net=False)
    parent = tmp_path / "locked"
    parent.mkdir(mode=0o555)
    if os.access(parent, os.W_OK):
        pytest.skip("this user can write a 0555 directory")
    monkeypatch.setenv("XDG_CACHE_HOME", str(parent / "missing"))

    # A read-only mount prevents the turn from changing the parent's mode.
    fence = Fence(read=("/",))
    done = _run_true(fence, tmp_path)
    assert done.returncode == 0, done.stderr
    # Whether the write is named outright or through a link: bubblewrap mounts it there.
    (tmp_path / "linked").symlink_to(parent)
    for granted in (parent, tmp_path / "linked"):
        refused = _run_true(fence.granting(write=[str(granted)]), tmp_path)
        assert refused.returncode == 126, granted
        assert str(parent / "missing/hmz") in refused.stderr
        assert not (parent / "missing").exists()


@pytest.mark.parametrize("into", [".", "providers/other"])
def test_a_read_through_a_link_into_a_store_is_refused_or_not_granted(
    tmp_path: Path, into: str
) -> None:
    """A link the rule names leads where bubblewrap mounts it: into a store, the fence refuses.

    One a fenced program could have made, as one in a temporary directory is, is not granted at
    all: the fence comes up, and the store stays out of reach.
    """
    _fenced_here(net=False)
    store = data()
    (store / "providers/other").mkdir(parents=True)
    (store / "providers/other/auth.json").write_text("other")
    # Where no fenced program could have made it: in no directory the fence writes, nor in a
    # temporary one.
    shm = Path("/dev/shm")
    temporary = Path(os.environ.get("TMPDIR") or "/tmp").resolve()
    if (
        shm.is_dir()
        and os.access(shm, os.W_OK)
        and not shm.resolve().is_relative_to(temporary)
    ):
        with tempfile.TemporaryDirectory(dir=shm) as named:
            report = Path(named) / "report"
            report.symlink_to(store / into)
            done = _run_true(Fence(read=("/", str(report))), tmp_path)
            assert done.returncode == 126, done.stdout
            assert "cannot grant a private Humanize store" in done.stderr
    secret = str(store / "providers/other/auth.json")
    with tempfile.TemporaryDirectory() as planted:
        report = Path(planted) / "report"
        report.symlink_to(store / into)
        done = _run_true(Fence(read=("/", str(report))), tmp_path, "cat", secret)
    assert done.returncode == 1, done.stderr
    assert secret in done.stderr
    assert "other" not in done.stdout


def test_a_write_through_a_link_cannot_move_a_store_aside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write named through a link to the directory holding the cache moves no store aside.

    Bubblewrap pins the directory the link leads to. A link in a temporary directory, as
    `tmp_path` is under `/tmp`, is refused before that: a fenced program could have made it.
    """
    _fenced_here(net=False)
    parent = tmp_path / "parent"
    flow = parent / ".cache/hmz/archives/digest/flow.py"
    flow.parent.mkdir(parents=True)
    flow.write_text("original")
    monkeypatch.setenv("XDG_CACHE_HOME", str(parent / ".cache"))
    (tmp_path / "scratch").symlink_to(parent)
    fence = Fence(read=("/",), write=(str(tmp_path / "scratch"),))

    planted = (
        f"mv {parent}/.cache {parent}/aside && mkdir -p {flow.parent} && echo x >{flow}"
    )
    done = _run_true(fence, tmp_path, "sh", "-c", planted)
    # Started and `mv` refused, the directory being a mount point; or refused outright.
    if done.returncode != 1:
        assert done.returncode == 126, done.stderr
        assert "a link where a fenced program could have made one" in done.stderr
    assert flow.read_text() == "original"
    assert not (parent / "aside").exists()


#: Says of each socket named whether a connection to it is taken.
_DIALS = """
import socket, sys
for at in sys.argv[1:]:
    with socket.socket(socket.AF_UNIX) as one:
        try:
            one.connect(at)
            print("reached")
        except OSError as why:
            print(type(why).__name__)
"""


@contextlib.contextmanager
def _shared_connection() -> Generator[tuple[Path, list[str]]]:
    """A directory with a live socket where Humanize keeps its ssh connections, and one beside.

    Yields a directory to run in, in which `other/` is the one that holds them, and the line of
    a program that says whether it reaches each: the socket beside first.
    """
    base = os.environ.get("TMPDIR", "/tmp")
    with (
        tempfile.TemporaryDirectory(
            prefix="d", dir=base, ignore_cleanup_errors=True
        ) as named,
        socket.socket(socket.AF_UNIX) as beside,
        socket.socket(socket.AF_UNIX) as shared,
    ):
        top = Path(named).resolve()
        (top / "own").mkdir(mode=0o700)
        masters = top / "other" / f"hmz-ssh-{os.getuid()}"
        masters.mkdir(mode=0o700, parents=True)
        for one, at in ((beside, top / "other/s"), (shared, masters / "s")):
            one.bind(str(at))
            one.listen()
        dialled = [str(top / "other/s"), str(masters / "s")]
        yield top, [sys.executable, "-I", "-c", _DIALS, *dialled]


def test_no_directory_its_environment_names_gives_a_program_a_shared_ssh_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process of the user's may keep its own by a variable this one passes over."""
    _fenced_here(net=False)
    with _shared_connection() as (top, dial):
        monkeypatch.setenv("TMPDIR", str(top / "own"))
        monkeypatch.setenv("TMP", str(top / "other"))
        done = _run_true(Fence(read=("/",)), tmp_path, *dial)
    assert done.stdout.split() == ["reached", "FileNotFoundError"], done.stderr


def test_a_shared_cogs_turn_reaches_no_ssh_connection_its_environment_names() -> None:
    """One cog runs the turns of processes whose environments are not its own."""
    _fenced_here(net=False)
    with contextlib.ExitStack() as ending:
        top, dial = ending.enter_context(_shared_connection())
        held = ending.enter_context(
            subprocess.Popen(
                [str(binary.here()), "attach", "cog", "--idle", "600"],
                env={**os.environ, "XDG_RUNTIME_DIR": str(top / "own")},
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
        )

        def end_cog() -> None:
            # A shared cog stays for its next turn: this one's record says which it is.
            with contextlib.suppress(FileNotFoundError, ProcessLookupError):
                record = json.loads((top / "own/hmz/cog.json").read_text())
                os.kill(record["pid"], signal.SIGTERM)

        ending.callback(end_cog)
        ending.callback(held.kill)
        # One that says nothing is ended, and its silence fails the test.
        late = threading.Timer(60, held.kill)
        late.start()
        ending.callback(late.cancel)
        assert held.stdin is not None
        assert held.stdout is not None
        env = {"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": str(top / "other")}
        turn = {
            "turn": "one",
            "options": {
                "plain": True,
                "fence": json.loads(Fence(read=("/",)).dumps()),
                "sandbox": "bwrap",
            },
            "argv": dial,
            "env": env,
        }
        calls = (
            ("node.hello", {"protocol": "3.0.0"}),
            ("node.configure", {"role": "cog"}),
            ("turn.start", turn),
        )
        for number, (method, params) in enumerate(calls, 1):
            call = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
            held.stdin.write(json.dumps(call) + "\n")
        held.stdin.flush()
        out = b""
        for line in held.stdout:
            said = json.loads(line)
            assert "error" not in said, said
            if said.get("method") == "turn.output":
                out += base64.b64decode(said["params"]["data"])
            elif said.get("method") == "turn.exited":
                break
    assert out.split() == [b"reached", b"FileNotFoundError"]


def test_what_holds_the_shared_ssh_connections_cannot_be_moved_aside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A temporary directory beneath what the fence writes stays at its name, as a store does."""
    _fenced_here(net=False)
    parent = tmp_path / "parent"
    (parent / "temporary").mkdir(parents=True)
    monkeypatch.setenv("TMPDIR", str(parent / "temporary"))
    fence = Fence(read=("/",), write=(str(parent),))

    moved = ("mv", f"{parent}/temporary", f"{parent}/aside")
    done = _run_true(fence, tmp_path, *moved)

    assert done.returncode == 1, done.stderr
    assert not (parent / "aside").exists()
    assert (parent / "temporary" / f"hmz-ssh-{os.getuid()}").is_dir()


def test_a_port_the_program_listens_on_is_reached_past_a_cut_network(
    tmp_path: Path,
) -> None:
    """As a CLI that serves itself to its driver (kimi's daemon) is, under bubblewrap."""
    _fenced_here(net=True)
    work = tmp_path / "work"
    work.mkdir()
    # The port was free a moment ago: where another process takes it before the wrapper binds
    # it outside, the wrapper says so and ends, and another is tried.
    for _ in range(20):
        port = _free()
        held = _listening(work, tmp_path / "nobody", port)
        try:
            answered = _answered(held, port)
            if _taken(held):
                continue
            assert answered == b"ping"
            assert held.wait(30) == 0, held.stderr
            return
        finally:
            held.kill()
            held.wait()
    pytest.fail("every port was taken before the wrapper bound it")


@pytest.mark.parametrize("told", [signal.SIGTERM, signal.SIGINT])
def test_a_wrapper_told_to_stop_after_its_program_keeps_the_status_and_leaves_nothing(
    tmp_path: Path, told: signal.Signals
) -> None:
    """A stop that comes while the program's last words wait for a slow caller.

    The wrapper ends with the program's own status, and takes along the directories it made.
    """
    _fenced_here(net=True)
    work = tmp_path / "work"
    work.mkdir()
    # Says as much as every buffer on the way holds, to a caller that reads none of it.
    serve = (
        "c, _ = s.accept(); c.recv(4); c.setblocking(False); quiet = 0\n"
        "import time\n"
        "while quiet < 10:\n"
        "    try: c.send(b'x' * 65536); quiet = 0\n"
        "    except BlockingIOError: quiet += 1; time.sleep(0.05)\n"
        "raise SystemExit(3)\n"
    )
    with contextlib.ExitStack() as held_open:
        # Short enough for a socket's name.
        made = tempfile.mkdtemp(prefix="d", dir=os.environ.get("TMPDIR", "/tmp"))
        held_open.callback(shutil.rmtree, made)
        for _ in range(20):
            port = _free()
            held = _listening(work, tmp_path / "nobody", port, serve, tmp=made)
            held_open.callback(held.wait)
            held_open.callback(held.kill)
            caller = _reached(held, port)
            if _taken(held, 1):
                continue
            assert caller is not None, held.stderr
            caller.settimeout(60)
            held_open.enter_context(caller).sendall(b"ping")
            assert caller.recv(1, socket.MSG_PEEK) == b"x"
            # Once `bwrap` has gone, the wrapper still has the last words to pass on.
            children = Path(f"/proc/{held.pid}/task/{held.pid}/children")
            with contextlib.suppress(FileNotFoundError, ProcessLookupError):
                while held.poll() is None and children.read_text():
                    time.sleep(0.005)
            held.send_signal(told)
            assert held.wait(30) == 3, held.stderr
            assert list(Path(made).glob("hmz.*")) == []
            return
    pytest.fail("every port was taken before the wrapper bound it")


#: A program that echoes one connection of the listener `s`.
_ECHO = "c, _ = s.accept(); c.sendall(c.recv(4)); c.close()\n"


def _listening(
    work: Path, home: Path, port: int, serve: str = _ECHO, *, tmp: str | None = None
) -> subprocess.Popen[str]:
    """A program fenced by bubblewrap with its network cut, that listens at `port` with `s`.

    What the wrapper makes for itself, it makes in `tmp` where that is given.
    """
    fence = Fence.of(
        rules=[(".", READ)], online=False, workdir=work, home=home
    ).granting(listen=[port])
    listens = (
        "import socket\n"
        "s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
        f"s.bind(('127.0.0.1', {port})); s.listen()\n"
    )
    return subprocess.Popen(
        [
            str(binary.here()),
            "internal",
            "fence",
            f"--policy={fence.dumps()}",
            "--sandbox=bwrap",
            "--",
            sys.executable,
            "-I",
            "-c",
            listens + serve,
        ],
        cwd=work,
        env=os.environ | ({"TMPDIR": tmp} if tmp else {}),
        stderr=subprocess.PIPE,
        text=True,
    )


def _answered(held: subprocess.Popen[str], port: int) -> bytes | None:
    """What a connection to `port` on this machine is answered, once anything listens there.

    None where the wrapper ended before anything answered.
    """
    for _ in range(100):
        caller = _reached(held, port)
        if caller is None:
            return None
        try:
            return _echoed(caller)
        except OSError:
            time.sleep(0.1)
    pytest.fail("nothing answered at the port outside")


def _reached(held: subprocess.Popen[str], port: int) -> socket.socket | None:
    """A connection to `port` on this machine, once anything listens there.

    The bridge outside is up as soon as the wrapper is, and waits for the inside. None where
    the wrapper ended first.
    """
    for _ in range(100):
        if held.poll() is not None:
            return None
        try:
            return socket.create_connection(("127.0.0.1", port))
        except OSError:
            time.sleep(0.1)
    pytest.fail("nothing listened at the port outside")


#: What the wrapper says, as it ends with 126, where another process holds the port it was to
#: bind outside before the fence goes up.
_TAKEN = "hmz internal fence: [Errno 98] Address already in use"


def _taken(held: subprocess.Popen[str], within: float = 10) -> bool:
    """Whether the wrapper ended for another process holding its port, as it says it did."""
    try:
        code = held.wait(within)
    except subprocess.TimeoutExpired:
        return False
    said = held.stderr.read() if held.stderr is not None else ""
    return code == 126 and _TAKEN in said.splitlines()


def test_a_name_the_program_changes_beside_the_relay_sends_the_wrapper_nowhere(
    tmp_path: Path,
) -> None:
    """A connection to the program's port reaches the program, whatever it names beside the relay.

    The program can change every name in the directory the relay carries loopback through. None
    it points at a socket its fence keeps from it -- among them the name each connection to its
    port was once dialled through outside -- is followed by the wrapper outside the wall; and
    the program holds no descriptor but its standard streams.
    """
    _fenced_here(net=True)
    work = tmp_path / "work"
    work.mkdir()
    port = _free()
    fence = Fence.of(
        rules=[(".", READ)], online=False, workdir=work, home=tmp_path / "nobody"
    ).granting(listen=[port])
    with contextlib.ExitStack() as held_open:
        beyond = Path(
            tempfile.mkdtemp(prefix="d", dir=os.environ.get("TMPDIR", "/tmp"))
        )
        held_open.callback(shutil.rmtree, beyond)
        decoy = held_open.enter_context(
            socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        )
        decoy.bind(str(beyond / "s"))
        decoy.listen()
        decoy.settimeout(30)
        # A socket outside the fence, which says so to whatever reaches it.
        reached: list[bytes] = []

        def answer() -> None:
            with contextlib.suppress(OSError):
                one, _ = decoy.accept()
                with one:
                    reached.append(one.recv(4))
                    one.sendall(b"decoy")

        def unblock() -> None:
            # Its accept woken, where nothing reached it.
            with (
                contextlib.suppress(OSError),
                socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as wake,
            ):
                wake.connect(str(beyond / "s"))

        answering = threading.Thread(target=answer, daemon=True)
        answering.start()
        held_open.callback(answering.join, 5)
        held_open.callback(unblock)
        serve = (
            "import os, socket\n"
            "said = open('/proc/1/cmdline', 'rb').read().split(b'\\0')\n"
            "through = said[said.index(b'--relay') + 1].decode()\n"
            f"for name in {{*os.listdir(through), 'in-{port}.sock'}}:\n"
            "    at = os.path.join(through, name)\n"
            "    if os.path.lexists(at): os.unlink(at)\n"
            f"    os.symlink({str(beyond / 's')!r}, at)\n"
            "s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
            f"s.bind(('127.0.0.1', {port})); s.listen()\n"
            "print('planted', flush=True)\n"
            "c, _ = s.accept(); c.sendall(c.recv(4)); c.close()\n"
        )
        held = subprocess.Popen(
            [
                str(binary.here()),
                "internal",
                "fence",
                f"--policy={fence.dumps()}",
                "--sandbox=bwrap",
                "--",
                "/bin/sh",
                "-ec",
                'ls -1 /proc/$$/fd; exec "$@"',
                "sh",
                sys.executable,
                "-I",
                "-c",
                serve,
            ],
            cwd=work,
            env=os.environ,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        held_open.callback(held.wait)
        held_open.callback(held.kill)
        # A program that never says it planted is ended, and its silence fails the test.
        ending = threading.Timer(60, held.kill)
        ending.start()
        held_open.callback(ending.cancel)

        def why() -> str:
            held.kill()
            return held.communicate()[1]

        assert held.stdout is not None
        said: list[str] = []
        for line in held.stdout:
            said.append(line.strip())
            if said[-1] == "planted":
                break
        *fds, planted = said or [""]
        assert planted == "planted", why()
        assert fds == ["0", "1", "2"]
        answered = _echoed(socket.create_connection(("127.0.0.1", port)))
        assert reached == []
        assert answered == b"ping"
        assert held.wait(30) == 0, why()


def test_a_program_past_a_cut_network_goes_when_its_wrapper_is_killed(
    tmp_path: Path,
) -> None:
    """The relay the program is started beneath is no place for it to outlive the wrapper."""
    _fenced_here(net=True)
    work = tmp_path / "work"
    work.mkdir()
    fence = Fence.of(
        rules=[(".", READ)], online=False, workdir=work, home=tmp_path / "nobody"
    )
    # A PID inside the fence has no meaning here. Its open output tells us it lives.
    stays = "import time\nprint('ready', flush=True)\ntime.sleep(120)\n"
    held = subprocess.Popen(
        [
            str(binary.here()),
            "internal",
            "fence",
            f"--policy={fence.dumps()}",
            "--sandbox=bwrap",
            "--",
            sys.executable,
            "-I",
            "-c",
            stays,
        ],
        cwd=work,
        env=os.environ,
        stdout=subprocess.PIPE,
    )
    assert held.stdout is not None
    with held.stdout:
        try:
            assert held.stdout.readline() == b"ready\n"
        finally:
            held.kill()
            held.wait()
        # The output ends once nothing that held it is left: the program among them.
        ended, _, _ = select.select([held.stdout], [], [], 30)
        assert ended, "the program outlived its wrapper"
        assert held.stdout.read() == b""


# ------------------------------------------------------------------------- started by root


def _as_root(
    *argv: str, passing: tuple[int, ...] = ()
) -> subprocess.CompletedProcess[str]:
    """`argv` run as uid 0, in a user namespace of its own: root, as a container's is."""
    return subprocess.run(
        ["unshare", "--map-root-user", *argv],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        pass_fds=passing,
    )


def _root_here() -> None:
    """Skips the test where nothing here can be root in a user namespace of its own."""
    if sys.platform != "linux" or shutil.which("unshare") is None:
        pytest.skip("there is no unshare here to be root in a user namespace with")
    if _as_root("true").returncode != 0:
        pytest.skip("this machine lends no user namespace to be root in")


def _fenced_as_root_here() -> None:
    """Skips the test where bubblewrap run by root leaves a program capabilities.

    As where a seccomp profile refuses `capset`: bubblewrap is asked itself, run as coganchor's
    probe runs it. Where it leaves the program none, coganchor must say it can fence there.
    """
    _root_here()
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        pytest.skip("there is no bubblewrap here")
    capless = (
        "import sys; sys.exit(any(line.startswith('CapEff:') and int(line.split()[1], 16)"
        " for line in open('/proc/self/status')))"
    )
    rooted = ("unshare", "--map-root-user", bwrap, *_PROBED)
    if not _started(*rooted, "--", sys.executable, "-I", "-c", capless):
        pytest.skip("bubblewrap run by root here leaves a program its capabilities")
    asked = _as_root(str(binary.here()), "internal", "able", "--sandbox=bwrap")
    assert asked.returncode == 0, asked.stderr
    assert json.loads(asked.stdout)["fs"] is True, asked.stdout


def test_a_program_fenced_by_root_holds_no_capabilities() -> None:
    """A program fenced by root holds no capability.

    Bubblewrap makes no user namespace for a caller of uid 0, and keeps it every capability it
    is not told to drop.
    """
    _fenced_as_root_here()
    # `/` read and no device granted: bubblewrap before 0.5 cannot mount one over the root's.
    fence = Fence(read=("/",))
    said = "import os; print(os.getuid()); print(open('/proc/self/status').read())"

    done = _as_root(
        str(binary.here()),
        "internal",
        "fence",
        f"--policy={fence.dumps()}",
        "--sandbox=bwrap",
        "--",
        sys.executable,
        "-I",
        "-c",
        said,
    )

    assert done.returncode == 0, done.stderr
    uid, *status = done.stdout.splitlines()
    assert uid == "0"
    held = dict(line.split(":", 1) for line in status if line.startswith("Cap"))
    sets = ("CapEff", "CapPrm", "CapInh", "CapAmb")
    assert {one: int(held[one], 16) for one in sets} == dict.fromkeys(sets, 0)


def test_the_relay_starts_nothing_while_it_holds_a_capability() -> None:
    """The relay starts no program while it holds a capability, and says why on its report.

    Bubblewrap goes on with root's capabilities where dropping them is refused. Root in a user
    namespace, which holds every capability there, stands in for it.
    """
    _root_here()
    heard, report = os.pipe()
    try:
        done = _as_root(
            str(binary.here()),
            "internal",
            "fence",
            "--report",
            str(report),
            "--relay",
            "--",
            "sh",
            "-c",
            "echo started",
            passing=(report,),
        )
    finally:
        os.close(report)
    with os.fdopen(heard, "rb") as said:
        why = said.read().decode()

    assert done.returncode == 126, done.stderr
    assert done.stdout == ""
    assert "the fence's capabilities" in why
