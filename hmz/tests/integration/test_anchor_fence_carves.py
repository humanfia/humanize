"""What a fence carves out of a grant, held around a real program by `hmz internal fence`.

The workdir is written and the system read, but beneath the workdir one directory is kept out
of reach and another kept to reading. The program is this Python, walled in by Seatbelt on a
Mac or by Landlock on Linux -- where a directory holding a carve-out is granted entry by entry,
so that what is there beforehand is all that is written -- and by bubblewrap where it starts,
which mounts an empty directory over what is kept out of reach.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor import binary
from hmz.coganchor.fence import (
    BWRAP,
    NONE,
    READ,
    WRITE,
    Fence,
    able,
    enforceable,
    landlocked,
)

if TYPE_CHECKING:
    from pathlib import Path

#: Each backend a fence may be put up with: the one this machine chooses for itself, and
#: bubblewrap, where it starts here.
BACKENDS = ["auto", "bwrap"]


@pytest.fixture(autouse=True)
def _fenceable(request: pytest.FixtureRequest) -> None:
    """Skips a test this machine cannot hold its fence for.

    Asked as each test starts rather than as the module is read: what can fence is the
    controller's to say, and the one a test reaches is the one under its own directories.
    """
    if not enforceable(net=False):
        pytest.skip("this machine has nothing to fence with")
    callspec: Any = getattr(cast("Any", request).node, "callspec", None)
    backend = callspec.params.get("backend") if callspec is not None else None
    if backend == "bwrap" and (sys.platform != "linux" or not able(BWRAP)[0]):
        pytest.skip("this machine has no bwrap that starts")


_TRIES = """
import json, os, sys

w = sys.argv[1]


def tried(how):
    try:
        how()
    except OSError:
        return False
    return True


def write(name):
    with open(os.path.join(w, name), "w") as file:
        file.write("changed")


def read(name):
    with open(os.path.join(w, name)) as file:
        file.read()


def made():
    write("new")


def moved():
    os.rename(os.path.join(w, "secret"), os.path.join(w, "moved"))


def linked():
    os.link(os.path.join(w, "secret", "key"), os.path.join(w, "ro", "key"))


print(json.dumps({
    "write ok": tried(lambda: write("ok")),
    "read secret": tried(lambda: read("secret/key")),
    "list secret": tried(lambda: os.listdir(os.path.join(w, "secret"))),
    "write ro": tried(lambda: write("ro/notes")),
    "read ro": tried(lambda: read("ro/notes")),
    "make new": tried(made),
    "move secret": tried(moved),
    "link secret": tried(linked),
}))
"""


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    "granted",
    [
        pytest.param([("/", READ), (".", WRITE)], id="workspace"),
        # Everything written, the scratch reached through the links on the way to it.
        pytest.param([("/", WRITE)], id="everything"),
    ],
)
def test_a_fence_holds_what_it_carves_out_of_the_workdir(
    tmp_path: Path, granted: list[tuple[str, str]], backend: str
) -> None:
    work = tmp_path.resolve() / "work"
    (work / "secret").mkdir(parents=True)
    (work / "ro").mkdir()
    (work / "secret" / "key").write_text("key")
    (work / "ro" / "notes").write_text("notes")
    (work / "ok").write_text("ok")
    fence = Fence.of(
        rules=[*granted, ("./secret", NONE), ("./ro", READ)],
        online=True,
        workdir=work,
        home=tmp_path.resolve() / "home",
    )

    done = subprocess.run(
        [
            str(binary.here()),
            "internal",
            "fence",
            f"--policy={fence.dumps()}",
            f"--sandbox={backend}",
            "--",
            sys.executable,
            "-I",
            "-c",
            _TRIES,
            str(work),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=work,
    )

    # Bubblewrap holds it where asked for, and on Linux where Landlock cannot.
    bwrapped = backend == "bwrap" or (
        sys.platform == "linux" and not landlocked(net=False)
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "write ok": True,
        "read secret": False,
        # Bubblewrap keeps it out of reach by mounting an empty directory over it.
        "list secret": bwrapped,
        "write ro": False,
        "read ro": True,
        # Seatbelt and bubblewrap carve out of a grant; Landlock grants what was there,
        # entry by entry.
        "make new": sys.platform == "darwin" or bwrapped,
        "move secret": False,
        "link secret": False,
    }
    assert (work / "ok").read_text() == "changed"
    assert (work / "ro" / "notes").read_text() == "notes"
    assert (work / "secret" / "key").read_text() == "key"
