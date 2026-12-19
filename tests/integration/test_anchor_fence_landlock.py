"""A fence put up with Landlock, around a real program, by `hmz internal fence`.

Where this kernel's Landlock holds paths, a program is run under `--sandbox=landlock` and its
pseudo-terminals are its fence's own: a `devpts` of the fence's own where this machine lets an
ordinary user make a user and mount namespace and mount one in it, and none where it does not,
which coganchor then says. Both are asked of the kernel here, not of coganchor, so that a fault
in what coganchor makes of them fails these tests rather than skipping them. The terminal it was
started on it opens again either way, and a filesystem this machine mounts once the program has
started reaches it, as an automounter's does.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from hmz.coganchor import binary
from hmz.coganchor.fence import READ, WRITE, Fence

#: `landlock_create_ruleset`, the same number on every architecture, and the ABI it is first
#: allowed to hold paths at: below it a file that may only be read can still be emptied.
_CREATE_RULESET = 444
_PATHS_ABI = 3

#: What a fence's own pseudo-terminals need of this machine, done as coganchor's child does it:
#: a user and mount namespace of its own, the user's own uid and gid mapped, and a `devpts`
#: mounted in it.
_NAMESPACED = r"""
import ctypes, os
uid, gid = os.geteuid(), os.getegid()
os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNS)
for name, line in (("setgroups", "deny"), ("uid_map", f"{uid} {uid} 1"),
                   ("gid_map", f"{gid} {gid} 1")):
    with open(f"/proc/self/{name}", "w") as held:
        held.write(line)
libc = ctypes.CDLL(None, use_errno=True)
if libc.mount(b"devpts", b"/dev/pts", b"devpts", 0, b"newinstance,ptmxmode=0666,mode=620"):
    raise OSError(ctypes.get_errno(), "mount devpts")
"""

#: What `_BOUND` exits with where it can make no such namespace.
_UNBOUND = 77

#: Where this machine lets an ordinary user make a user and mount namespace: there, binds this
#: machine's `/dev/pts` at the path given too, as a chroot's `--rbind /dev` does, and runs the
#: rest of its command line; exits `_UNBOUND` where no such namespace can be made.
_BOUND = r"""
import ctypes, os, sys
uid, gid = os.geteuid(), os.getegid()
libc = ctypes.CDLL(None, use_errno=True)
try:
    os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNS)
    for name, line in (("setgroups", "deny"), ("uid_map", f"{uid} {uid} 1"),
                       ("gid_map", f"{gid} {gid} 1")):
        with open(f"/proc/self/{name}", "w") as held:
            held.write(line)
    if libc.mount(b"/dev/pts", sys.argv[1].encode(), None, 4096 | 16384, None):  # MS_BIND|MS_REC
        raise OSError(ctypes.get_errno(), "bind /dev/pts")
except OSError:
    sys.exit(77)  # _UNBOUND
os.execv(sys.argv[2], sys.argv[2:])
"""

#: Where this machine lets an ordinary user make a user and mount namespace: there, mounts a
#: shared tmpfs at the path given and runs the rest of its command line; once the program has
#: made `ready` in the working directory, mounts another tmpfs holding `marker` at `auto`
#: beneath the first, as an automounter mounts a filesystem when a path is first used, and makes
#: `go`. Exits `_UNBOUND` where no such namespace can be made, else as the command did.
_MOUNTED_LATER = r"""
import ctypes, os, subprocess, sys, time
uid, gid = os.geteuid(), os.getegid()
libc = ctypes.CDLL(None, use_errno=True)
def mount(source, at, kind, flags):
    if libc.mount(source, at.encode(), kind, flags, None):
        raise OSError(ctypes.get_errno(), "mount " + at)
shared, auto = sys.argv[1], os.path.join(sys.argv[1], "auto")
try:
    os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNS)
    for name, line in (("setgroups", "deny"), ("uid_map", f"{uid} {uid} 1"),
                       ("gid_map", f"{gid} {gid} 1")):
        with open(f"/proc/self/{name}", "w") as held:
            held.write(line)
    mount(None, "/", None, 16384 | 262144)  # MS_REC | MS_PRIVATE
    mount(b"tmpfs", shared, b"tmpfs", 0)
    mount(None, shared, None, 1048576)  # MS_SHARED
except OSError:
    sys.exit(77)  # _UNBOUND
os.mkdir(auto)
fenced = subprocess.Popen(sys.argv[2:])
while not os.path.exists("ready") and fenced.poll() is None:
    time.sleep(0.02)
if fenced.poll() is None:
    mount(b"tmpfs", auto, b"tmpfs", 0)
    with open(os.path.join(auto, "marker"), "w") as marker:
        marker.write("mounted later")
    open("go", "w").close()
sys.exit(fenced.wait())
"""

#: What the program inside does about a filesystem mounted after it started: makes `ready`,
#: waits for `go`, and says what `marker` in `auto` beneath the directory it is given holds, or
#: the error it met.
_LATER = r"""
import errno, os, sys, time
open("ready", "w").close()
deadline = time.monotonic() + 30
while not os.path.exists("go") and time.monotonic() < deadline:
    time.sleep(0.02)
try:
    with open(os.path.join(sys.argv[1], "auto", "marker")) as marker:
        print(marker.read())
except OSError as e:
    print(errno.errorcode[e.errno])
"""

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

#: What the program inside does with the terminal it was started on: opens it again, through
#: its descriptor and through `/dev/stderr`, as `tee /dev/stderr` does, and writes down what
#: came of each.
_SEAT = r"""
import errno, os
def tried(path, flags):
    try:
        os.close(os.open(path, flags | os.O_NOCTTY))
        return "opened"
    except OSError as e:
        return errno.errorcode[e.errno]
with open("seat", "w") as said:
    said.write(tried("/proc/self/fd/0", os.O_RDWR) + " " + tried("/dev/stderr", os.O_WRONLY))
"""


def _seated() -> bool:
    """Whether a Landlock fence here holds pseudo-terminals of its own, as the kernel says.

    Skips the test where this kernel's Landlock holds no paths at all.
    """
    if sys.platform != "linux":
        pytest.skip("Landlock is Linux's")
    libc = ctypes.CDLL(None, use_errno=True)
    abi = libc.syscall(_CREATE_RULESET, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    if abi < _PATHS_ABI:
        pytest.skip(f"this kernel's Landlock holds no paths (ABI {max(abi, 0)})")
    made = subprocess.run(
        [sys.executable, "-I", "-c", _NAMESPACED],
        capture_output=True,
        timeout=60,
        check=False,
    )
    return made.returncode == 0


def _bubblewrapped() -> bool:
    """Whether bubblewrap here puts up a fence with a `/dev` of its own, as bubblewrap says."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return False
    done = subprocess.run(
        [
            *(bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"),
            *("--unshare-pid", "--cap-drop", "ALL", "--", "true"),
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    return done.returncode == 0


def _able(fence: Fence, sandbox: str) -> dict[str, Any]:
    """What `internal able` says of `fence` under `sandbox`."""
    asked = subprocess.run(
        [
            str(binary.here()),
            "internal",
            "able",
            f"--sandbox={sandbox}",
            f"--policy={fence.dumps()}",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert asked.returncode == 0, asked.stderr
    return json.loads(asked.stdout)


def _fence(work: Path, access: str = WRITE) -> Fence:
    """A fence drawn from rules, which writes the pseudo-terminal devices, and reads coganchor."""
    return Fence.of(
        rules=[(".", access)],
        online=True,
        workdir=work,
        home=work / "nobody",
        read=(str(binary.here()),),
    )


def _fenced(fence: Fence, argv: list[str]) -> list[str]:
    """`argv` inside `fence` under Landlock."""
    return [
        str(binary.here()),
        "internal",
        "fence",
        f"--policy={fence.dumps()}",
        "--sandbox=landlock",
        "--",
        *argv,
    ]


def _terminals(
    line: list[str], work: Path, bound: Path | None = None
) -> tuple[str, str]:
    """What the program `line` ends in says of a pseudo-terminal made here and of its own.

    The one made here is named in `/dev/pts`, or in `bound` where `/dev/pts` is bound there.
    """
    master, slave = os.openpty()
    named = os.ttyname(slave)
    if bound is not None:
        named = str(bound / Path(named).name)
    try:
        done = subprocess.run(
            [*line, sys.executable, "-I", "-c", _TERMINALS, named],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            cwd=work,
            start_new_session=True,
        )
    finally:
        os.close(master)
        os.close(slave)
    if done.returncode == _UNBOUND:
        pytest.skip("no user and mount namespace an ordinary user may make here")
    assert done.returncode == 0, done.stderr
    opened, own = done.stdout.split()
    return opened, own


def _reopened(line: list[str], work: Path) -> list[str]:
    """What the program `line` ends in says of opening again the terminal it was started on.

    A terminal made here stands for the one a person starts a program on: the program's three
    standard streams.
    """
    master, slave = os.openpty()
    try:
        done = subprocess.run(
            [*line, sys.executable, "-I", "-c", _SEAT],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            timeout=60,
            check=False,
            cwd=work,
            start_new_session=True,
        )
        os.set_blocking(master, False)
        try:
            shown = os.read(master, 65536).decode(errors="replace")
        except OSError:
            shown = ""
    finally:
        os.close(master)
        os.close(slave)
    assert done.returncode == 0, shown
    return (work / "seat").read_text().split()


@pytest.mark.usefixtures("apart")
def test_the_pseudo_terminals_under_landlock_are_the_fences_own(tmp_path: Path) -> None:
    seated = _seated()
    fence = _fence(tmp_path)
    said = _able(fence, "landlock")
    assert said["backend"] == "landlock", said
    # Said where, and only where, the fence's program gets none.
    assert ("terminals" in said) is not seated, said
    # Left to choose: Landlock where it gives the fence its own; else bubblewrap where it puts
    # the fence up; else Landlock without them.
    chose = _able(fence, "auto")
    landlocked = seated or not _bubblewrapped()
    assert chose["backend"] == ("landlock" if landlocked else "bwrap"), chose
    assert ("terminals" in chose) is (landlocked and not seated), chose

    named, own = _terminals(_fenced(fence, []), tmp_path)

    assert named != "opened"
    assert (own == "carried") is seated, own
    # The terminal it was started on it opens again, whatever this machine lends.
    assert _reopened(_fenced(fence, []), tmp_path) == ["opened", "opened"]


def test_a_fence_inside_a_landlock_fence_keeps_its_pseudo_terminals(
    tmp_path: Path,
) -> None:
    seated = _seated()
    # The workdir only read, so that neither fence carves anything out: the inner one could
    # not list what the outer one took apart to hold it.
    fence = _fence(tmp_path, READ)

    named, own = _terminals(_fenced(fence, _fenced(fence, [])), tmp_path)

    assert named != "opened"
    assert (own == "carried") is seated, own


@pytest.mark.usefixtures("apart")
def test_a_devpts_mounted_elsewhere_is_carved_out_of_a_landlock_fence(
    tmp_path: Path,
) -> None:
    _seated()
    bound = tmp_path / "chroot"
    bound.mkdir()
    fence = _fence(tmp_path)

    named, _ = _terminals(
        [sys.executable, "-I", "-c", _BOUND, str(bound), *_fenced(fence, [])],
        tmp_path,
        bound,
    )

    assert named != "opened"


@pytest.mark.usefixtures("apart")
def test_a_filesystem_mounted_after_launch_reaches_a_landlock_fence(
    tmp_path: Path,
) -> None:
    _seated()
    shared = tmp_path / "shared"
    shared.mkdir()
    fence = _fence(tmp_path)
    reader = [sys.executable, "-I", "-c", _LATER, str(shared)]

    done = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            _MOUNTED_LATER,
            str(shared),
            *_fenced(fence, reader),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        cwd=tmp_path,
        start_new_session=True,
    )

    if done.returncode == _UNBOUND:
        pytest.skip("no user and mount namespace an ordinary user may make here")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "mounted later", done.stdout
