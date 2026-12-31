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
from tests.support.homes import ON_CI

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

#: Auto can prefer a mask over Landlock when a store lies under a requested write.
BACKENDS = ["auto", BWRAP, LANDLOCK] if sys.platform == "linux" else ["auto"]


def _redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skips a test on a machine that cannot redirect credentials, which no Linux of CI is."""
    from hmz.coganchor.providers import redirect

    # Asked anew: another test of this process may have asked where nothing can be supervised.
    monkeypatch.setattr(redirect, "_SUPERVISES", [])
    if not redirect.supervises():
        unable = pytest.fail if ON_CI and sys.platform == "linux" else pytest.skip
        unable("this machine cannot redirect credentials")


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
    # A Landlock fence is held with the suite's directories apart from the temporary ones; but
    # the test that says it is refused where they are not (`runtime` false) runs either way.
    # As `auto` is held on a machine that has no bubblewrap.
    landlocked = backend == LANDLOCK or (backend == "auto" and not able(BWRAP)[0])
    if landlocked and callspec is not None and callspec.params.get("runtime", True):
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


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_fenced_cli_reads_its_sign_in_and_sessions_but_no_other_accounts_or_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    from hmz.coganchor import fence as fencing
    from hmz.coganchor import launch, providers
    from hmz.drivers._internal.places import config, data, machine, state
    from hmz.drivers.harnessdriving.fencing import fenced
    from hmz.drivers.harnessdriving.params import Permission
    from hmz.harnessdrivers.builtin.codex.codex_driver.agent import CodexAgent
    from hmz.harnessdrivers.builtin.codex.codex_driver.config import CodexAgentConfig

    _redirects(monkeypatch)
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
        Permission(preset="workspace-write", network=True),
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


_HOMES = """
import json, os, sys

own, *others = sys.argv[1:]


def tried(how):
    try:
        how()
    except OSError:
        return False
    return True


def write(at):
    with open(at, "w") as file:
        file.write("changed")


def read(at):
    with open(at) as file:
        file.read()


def listed(at):
    try:
        return sorted(os.listdir(at))
    except OSError:
        return None


said = {
    "read own": tried(lambda: read(os.path.join(own, "config.toml"))),
    "write own": tried(lambda: write(os.path.join(own, "made"))),
    "homes listed": listed(os.path.dirname(own)),
    "make a home": tried(lambda: os.mkdir(os.path.join(os.path.dirname(own), "hmz.planted"))),
}
for name, other in zip(("sibling", "theirs"), others):
    said |= {
        f"read {name}": tried(lambda: read(os.path.join(other, "config.toml"))),
        f"list {name}": tried(lambda: os.listdir(other)),
        f"write {name}": tried(lambda: write(os.path.join(other, "config.toml"))),
        f"make {name}": tried(lambda: write(os.path.join(other, "made"))),
    }
print(json.dumps(said))
"""


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_process_reaches_its_own_virtual_home_and_no_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    from hmz.coganchor import fence as fencing
    from hmz.coganchor import launch
    from hmz.coganchor.homes import GIVEN, STAGED, UNPACKED
    from hmz.drivers.harnessdriving.fencing import fenced
    from hmz.drivers.harnessdriving.params import Permission
    from hmz.harnessdrivers.builtin.codex.codex_driver.agent import CodexAgent
    from hmz.harnessdrivers.builtin.codex.codex_driver.config import CodexAgentConfig

    monkeypatch.setattr(fencing, "chosen", lambda: backend)
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "config.toml").write_text('model = "theirs"\n')
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    work = tmp_path / "work"
    work.mkdir()
    fence = fenced(
        Permission(preset="workspace-write", network=True),
        workdir=str(work),
        home=str(home),
        profile=None,
        environ={},
    )
    mine = CodexAgent(CodexAgentConfig(model="m", effort="", fence=fence))
    theirs = CodexAgent(CodexAgentConfig(model="m", effort="", fence=fence))
    try:
        # Another process's home of the same agent, there as one being built is, and another
        # agent's.
        own, sibling, other = mine.homed(), mine.homed(), theirs.homed()
        assert own is not None
        assert sibling is not None
        assert other is not None
        command = mine.spawned(
            [
                sys.executable,
                "-I",
                "-c",
                _HOMES,
                *map(str, (own.at, sibling.at, other.at)),
            ],
            home=own,
        )
        done = launch.run(
            command, cwd=work, capture_output=True, text=True, timeout=120
        )
        assert done.returncode == 0, done.stderr
        said = json.loads(done.stdout)
        # Not listed at all, or -- where bubblewrap mounts what it grants in an empty
        # directory -- listed as holding that home, and what is given the agent, alone.
        listed = said.pop("homes listed")
        assert listed is None or set(listed) <= {own.at.name, GIVEN, STAGED, UNPACKED}
        assert said == {
            "read own": True,
            "write own": True,
            "make a home": False,
            **{
                f"{how} {name}": False
                for name in ("sibling", "theirs")
                for how in ("read", "list", "write", "make")
            },
        }
        for one in (sibling, other):
            assert (one.at / "config.toml").read_text() == 'model = "theirs"\n'
            assert not (one.at / "made").exists()
        assert not (own.at.parent / "hmz.planted").exists()
        for one in (own, sibling, other):
            one.drop()
    finally:
        mine.stop()
        theirs.stop()


_GIVEN = """
import json, os, sys

given, unpacked, theirs = sys.argv[1:]


def tried(how):
    try:
        how()
    except OSError:
        return False
    return True


def write(at):
    with open(at, "w") as file:
        file.write("changed")


def read(at):
    with open(at) as file:
        file.read()


print(json.dumps({
    "read given": tried(lambda: read(os.path.join(given, "loaded.js"))),
    "write given": tried(lambda: write(os.path.join(given, "loaded.js"))),
    "write unpacked": tried(lambda: write(os.path.join(unpacked, "module.node"))),
    "read theirs": tried(lambda: read(os.path.join(theirs, "loaded.js"))),
    "write theirs": tried(lambda: write(os.path.join(theirs, "loaded.js"))),
}))
"""


@pytest.mark.parametrize("backend", BACKENDS)
def test_what_is_given_an_agents_cli_is_read_by_that_agent_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    from hmz.coganchor import fence as fencing
    from hmz.coganchor import launch
    from hmz.drivers.harnessdriving.fencing import fenced
    from hmz.drivers.harnessdriving.params import Permission
    from hmz.harnessdrivers.builtin.codex.codex_driver.agent import CodexAgent
    from hmz.harnessdrivers.builtin.codex.codex_driver.config import CodexAgentConfig

    monkeypatch.setattr(fencing, "chosen", lambda: backend)
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    work = tmp_path / "work"
    work.mkdir()
    fence = fenced(
        Permission(preset="workspace-write", network=True),
        workdir=str(work),
        home=str(home),
        profile=None,
        environ={},
    )
    mine = CodexAgent(CodexAgentConfig(model="m", effort="", fence=fence))
    theirs = CodexAgent(CodexAgentConfig(model="m", effort="", fence=fence))
    try:
        for one in (mine, theirs):
            (one.given() / "loaded.js").write_text("given\n")
        command = mine.spawned(
            [
                sys.executable,
                "-I",
                "-c",
                _GIVEN,
                *map(str, (mine.given(), mine.unpacked(), theirs.given())),
            ]
        )
        done = launch.run(
            command, cwd=work, capture_output=True, text=True, timeout=120
        )
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout) == {
            "read given": True,
            "write given": False,
            "write unpacked": True,
            "read theirs": False,
            "write theirs": False,
        }
        for one in (mine, theirs):
            assert (one.given() / "loaded.js").read_text() == "given\n"
    finally:
        mine.stop()
        theirs.stop()


_STAGED = """
import sys

with open(sys.argv[1]) as file:
    print(file.read(), end="", flush=True)
sys.stdin.read()
"""

_READS = """
import json, sys


def read(at):
    try:
        with open(at) as file:
            return file.read()
    except OSError:
        return None


print(json.dumps([read(one) for one in sys.argv[1:]]))
"""


def _signed_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    """A Codex home, and an account whose sign-in is its own, named."""
    from hmz.coganchor import providers

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    selected = providers.add("codex", "work")
    (providers.at(selected) / "home/auth.json").write_text("work\n")
    return home, selected.name


def _staged_while_read(
    argv: list[str], cwd: Path, copies: Callable[[], list[Path]], theirs: Any = None
) -> tuple[list[Path], list[str | None]]:
    """The copies found while a program holds its credential read, and what others read.

    `copies` finds them while the program `argv` runs, and a process of `theirs`, where given,
    reads each of them meanwhile: while they are there to be read, as this process sees.
    """
    from hmz.coganchor import launch

    reading = launch.popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding="utf-8",
        cwd=cwd,
    )
    try:
        assert reading.stdout is not None
        assert reading.stdout.readline() == "work\n"
        staged = copies()
        unread = [] if theirs is None else _unread(theirs, staged, cwd)
        assert [one.read_text() for one in staged] == ["work\n"] * len(staged)
        return staged, unread
    finally:
        if reading.stdin is not None:
            reading.stdin.close()
        reading.wait(timeout=60)


def _unread(theirs: Any, staged: list[Path], cwd: Path) -> list[str | None]:
    """What a process of `theirs` reads of each of `staged`."""
    from hmz.coganchor import launch

    done = launch.run(
        theirs.spawned([sys.executable, "-I", "-c", _READS, *map(str, staged)]),
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_staged_credential_is_read_by_its_own_agent_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    from pathlib import Path

    from hmz.coganchor import fence as fencing
    from hmz.drivers.harnessdriving.fencing import fenced
    from hmz.drivers.harnessdriving.params import Permission
    from hmz.harnessdrivers.builtin.codex.codex_driver.agent import CodexAgent
    from hmz.harnessdrivers.builtin.codex.codex_driver.config import CodexAgentConfig

    _redirects(monkeypatch)
    monkeypatch.setattr(fencing, "chosen", lambda: backend)
    home, account = _signed_in(tmp_path, monkeypatch)
    work = tmp_path / "work"
    work.mkdir()
    fence = fenced(
        Permission(preset="workspace-write", network=True),
        workdir=str(work),
        home=str(home.parent),
        profile=None,
        environ={},
    )
    mine = CodexAgent(
        CodexAgentConfig(model="m", effort="", provider=account, fence=fence)
    )
    theirs = CodexAgent(CodexAgentConfig(model="m", effort="", fence=fence))
    try:
        held = mine.fenced()
        assert held is not None
        assert held.stage
        # While its process runs, the copy it was answered with is in its own directory for
        # them, and nowhere another agent's fence reaches.
        staged, unread = _staged_while_read(
            mine.spawned(
                [sys.executable, "-I", "-c", _STAGED, str(home / "auth.json")]
            ),
            work,
            lambda: [
                *sorted(Path(held.stage).glob("*/*auth.json")),
                *sorted(Path(held.tmp).glob("*/*auth.json")),
            ],
            theirs,
        )
        assert [one.parent.parent for one in staged] == [Path(held.stage)]
        assert unread == [None]
        # And taken away with that process.
        assert not any(one.exists() for one in staged)
    finally:
        mine.stop()
        theirs.stop()


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_credential_staged_for_a_turn_in_no_wall_is_kept_where_no_fence_reaches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    import tempfile
    from pathlib import Path

    from hmz.coganchor import fence as fencing
    from hmz.drivers._internal.places import machine
    from hmz.drivers.harnessdriving.fencing import fenced
    from hmz.drivers.harnessdriving.params import Permission
    from hmz.harnessdrivers.builtin.codex.codex_driver.agent import CodexAgent
    from hmz.harnessdrivers.builtin.codex.codex_driver.config import CodexAgentConfig

    _redirects(monkeypatch)
    monkeypatch.setattr(fencing, "chosen", lambda: backend)
    home, account = _signed_in(tmp_path, monkeypatch)
    work = tmp_path / "work"
    work.mkdir()
    mine = CodexAgent(CodexAgentConfig(model="m", effort="", provider=account))
    theirs = CodexAgent(
        CodexAgentConfig(
            model="m",
            effort="",
            fence=fenced(
                Permission(preset="workspace-write", network=True),
                workdir=str(work),
                home=str(home.parent),
                profile=None,
                environ={},
            ),
        )
    )
    try:
        staged, unread = _staged_while_read(
            mine.spawned(
                [sys.executable, "-I", "-c", _STAGED, str(home / "auth.json")]
            ),
            work,
            lambda: [
                *sorted((machine() / "staged").glob("*/*auth.json")),
                *sorted(Path(tempfile.gettempdir()).glob("hmz.*/*auth.json")),
            ],
            theirs,
        )
        assert [one.parent.parent for one in staged] == [machine() / "staged"]
        assert unread == [None]
        assert not any(one.exists() for one in staged)
    finally:
        mine.stop()
        theirs.stop()


@pytest.mark.parametrize("runtime", [True, False], ids=["runtime", "no-runtime"])
@pytest.mark.parametrize("backend", BACKENDS)
def test_a_fence_naming_no_directory_for_copies_keeps_them_in_its_scratch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    backend: str,
    runtime: bool,
) -> None:
    if runtime:
        # The suite's runtime directory is the machine directory: held apart, or not at all.
        request.getfixturevalue("apart")
    from dataclasses import replace
    from pathlib import Path

    from hmz.coganchor import fence as fencing
    from hmz.coganchor.agents.config import Unfenced
    from hmz.drivers.harnessdriving.fencing import fenced
    from hmz.drivers.harnessdriving.params import Permission
    from hmz.harnessdrivers.builtin.codex.codex_driver.agent import CodexAgent
    from hmz.harnessdrivers.builtin.codex.codex_driver.config import CodexAgentConfig

    _redirects(monkeypatch)
    monkeypatch.setattr(fencing, "chosen", lambda: backend)
    if not runtime:
        # The machine directory then in the temporary directory the fence writes, which a wall
        # that masks it makes the scratch: never what a cog inside one chooses for itself.
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    home, account = _signed_in(tmp_path, monkeypatch)
    work = tmp_path / "work"
    work.mkdir()
    config = CodexAgentConfig(
        model="m",
        effort="",
        provider=account,
        fence=fenced(
            Permission(preset="workspace-write", network=True),
            workdir=str(work),
            home=str(home.parent),
            profile=None,
            environ={},
        ),
    )
    # Landlock alone -- pinned, or with no bubblewrap to mask it -- would take that temporary
    # directory's write to keep the machine directory out: the agent is refused as it is made,
    # naming the machine directory, rather than run with its temporary directory read-only.
    if not runtime and (backend == LANDLOCK or not able(BWRAP)[0]):
        with pytest.raises(Unfenced, match="machine directory"):
            CodexAgent(config)
        return
    mine = CodexAgent(config)
    try:
        full = mine.fenced()
        assert full is not None
        # As a fence another caller drew says it: no directory for the copies.
        held = replace(full, stage="")
        monkeypatch.setattr(mine, "fenced", lambda: held)
        staged, _ = _staged_while_read(
            mine.spawned(
                [sys.executable, "-I", "-c", _STAGED, str(home / "auth.json")]
            ),
            work,
            lambda: sorted(Path(held.tmp).rglob("*auth.json")),
        )
        assert [one.parent.parent for one in staged] == [Path(held.tmp)]
    finally:
        mine.stop()
