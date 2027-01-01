"""What a fence carves out of a grant, held around a real program by `hmz internal fence`.

The workdir is written and the system read, but beneath the workdir one directory is kept out
of reach and another kept to reading. The program is this Python, walled in by Seatbelt on a
Mac or by Landlock on Linux -- where a directory holding a carve-out is granted entry by entry,
so that what is there beforehand is all that is written -- and by bubblewrap where it starts,
which mounts an empty directory over what is kept out of reach.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor import binary, controller
from hmz.coganchor.fence import (
    BWRAP,
    LANDLOCK,
    NONE,
    READ,
    WRITE,
    Fence,
    able,
    enforceable,
)
from hmz.drivers._internal.places import cache

if TYPE_CHECKING:
    from pathlib import Path

#: Auto can prefer a mask over Landlock when a store lies under a requested write.
BACKENDS = ["auto", BWRAP, LANDLOCK] if sys.platform == "linux" else ["auto"]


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
    if backend in (BWRAP, LANDLOCK) and not able(backend)[0]:
        pytest.skip(f"this machine cannot fence with {backend}")
    # A Landlock fence is held with the suite's directories apart from the temporary ones, as
    # `auto` is on a machine that has no bubblewrap.
    if backend == LANDLOCK or (backend == "auto" and not able(BWRAP)[0]):
        request.getfixturevalue("apart")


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
    "read cache": tried(lambda: read(sys.argv[2])),
    "write cache": tried(lambda: write(sys.argv[2])),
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
    cached = cache() / "archives/digest/flow.py"
    cached.parent.mkdir(parents=True)
    cached.write_text("original")
    fence = Fence.of(
        rules=[
            *granted,
            (str(cache().parent), WRITE),
            ("./secret", NONE),
            ("./ro", READ),
        ],
        online=True,
        workdir=work,
        home=tmp_path.resolve() / "home",
    )

    # Auto considers both kernel support and the exclusions in this policy.
    selected = controller.shared().fence_able(
        policy=json.loads(fence.dumps()), sandbox=backend
    )["backend"]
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
            str(cached),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=work,
    )

    # A bubblewrap before 0.5 cannot mount over a socket, a FIFO, or a device where devices are
    # off: a fence that would is refused, naming the bubblewrap -- which says it is that old. One
    # that reads `/` has a `/dev` of its own, which the devices it grants are bound into, and runs.
    old = re.search(
        r"^hmz internal fence: (.+) is bubblewrap \d+\.\d+, which cannot mount over .+: "
        r"this fence needs bubblewrap 0\.5 or later$",
        done.stderr,
        re.MULTILINE,
    )
    if (
        done.returncode == 126
        and old
        and selected == "bwrap"
        and ("/", READ) in granted
    ):
        said = subprocess.run(
            [old[1], "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
            cwd=work,
        )
        assert re.fullmatch(r"bubblewrap 0\.[0-4](\.\d+)*\s*", said.stdout), said.stdout
        assert (work / "ok").read_text() == "ok"
        return
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "write ok": True,
        "read cache": False,
        "write cache": False,
        "read secret": False,
        # Bubblewrap keeps it out of reach by mounting an empty directory over it.
        "list secret": selected == "bwrap",
        "write ro": False,
        "read ro": True,
        # Seatbelt and bubblewrap carve out of a grant; Landlock grants what was there,
        # entry by entry.
        "make new": selected != "landlock",
        "move secret": False,
        "link secret": False,
    }
    assert (work / "ok").read_text() == "changed"
    assert cached.read_text() == "original"
    assert (work / "ro" / "notes").read_text() == "notes"
    assert (work / "secret" / "key").read_text() == "key"
