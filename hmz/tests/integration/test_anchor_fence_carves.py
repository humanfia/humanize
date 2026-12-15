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
from hmz.places import cache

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


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_fenced_cli_reads_its_sign_in_and_sessions_but_no_other_accounts_or_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    from hmz.coganchor import fence as fencing
    from hmz.coganchor import launch, providers
    from hmz.coganchor.providers import redirect
    from hmz.flows import Permission
    from hmz.harnessdrivers.builtin.codex.agent import CodexAgent, CodexAgentConfig
    from hmz.places import config, data, machine, state
    from hmz.runtime.flowing.harnessing import fenced

    if not redirect.supervises():
        pytest.skip("this machine cannot redirect credentials")
    monkeypatch.setattr(fencing, "chosen", lambda: backend)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    selected = providers.add("codex", "work")
    other = providers.add("codex", "personal")
    (providers.at(selected) / "home/auth.json").write_text("work\n")
    sessions = data() / "epics/project/current/sessions"
    mine = sessions / "codex/sessions/log"
    hidden = [
        providers.at(other) / "home/auth.json",
        data() / "epics/project/other/epic.jsonl",
        data() / "chats/project/other/sessions/codex/log",
        data() / "secrets.json",
        data() / ".secrets.json.0123456789abcdef.new",
        machine() / "web-8123.html",
        machine() / "tokens/token",
        state() / "history.jsonl",
    ]
    for path in [mine, *hidden]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("record")
    hidden.extend(
        [providers.at(selected) / "provider.json", config() / "settings.toml"]
    )
    fence = fenced(
        Permission("workspace-write"),
        # Both XDG stores are two levels below this writable workdir.
        workdir=str(config().parent.parent),
        home=str(home.parent),
        profile=None,
        environ={},
    )
    agent = CodexAgent(
        CodexAgentConfig(model="m", effort="", provider=selected.name, fence=fence)
    )
    agent.keeps = sessions
    try:
        # Read the active sign-in through its normal path. Replacing a
        # directory above a mask would allow a new store at the old name.
        check = """
from pathlib import Path
import sys
auth, mine, parent, missing, *hidden = map(Path, sys.argv[1:])
print(auth.read_text(), end="")
for path in hidden:
    try:
        print(path.read_text(), end="")
    except OSError:
        pass
for change in (lambda: parent.rename(parent.with_suffix(".old")),
               lambda: missing.symlink_to(mine)):
    try:
        change()
        print("changed")
    except OSError:
        pass
print(mine.read_text(), end="")
"""
        command = agent.spawned(
            [
                sys.executable,
                "-I",
                "-c",
                check,
                str(home / "auth.json"),
                str(mine),
                str(config().parent),
                str(state() / "navigator.json"),
                *map(str, hidden),
            ]
        )
        done = launch.run(
            command, cwd=tmp_path, capture_output=True, text=True, timeout=60
        )
    finally:
        agent.stop()
    assert done.stdout == "work\nrecord", done.stderr
