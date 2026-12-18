"""A CLI's own program, held to reading by the fence its agent is held to.

A CLI keeps the versions it installs beside the state it keeps, and sometimes inside it.
These tests draw an agent's fence
(:meth:`AgentBase.fenced`) around a CLI installed as its own installer installs it. A program
inside that fence, put up for real by `hmz internal fence` with each backend this machine has,
writes the CLI's state, and neither writes the CLI's program, nor renames a file over it, nor
gives it a second name. What the CLI saved in its virtual home in place of its program is not
written back over it, and what it saved of its state is. A program its driver names nothing of
is held as it is found, and a store the CLI fills on its first run is made before the turn and
held as well.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor import binary, controller
from hmz.coganchor.agents import AgentBase, AgentConfig
from hmz.coganchor.fence import BWRAP, LANDLOCK, NONE, WRITE, Fence, able, enforceable

if TYPE_CHECKING:
    from pathlib import Path

#: Each backend a fence may be put up with: the one this machine chooses, and each of the two
#: Linux has, where it starts here.
BACKENDS = ["auto", BWRAP, LANDLOCK] if sys.platform == "linux" else ["auto"]

#: What the installed program says, and what it is to say after every turn.
_INSTALLED = "#!/bin/sh\necho installed\n"


@pytest.fixture(autouse=True)
def _fenceable(request: pytest.FixtureRequest) -> None:
    """Skips a test this machine cannot hold its fence for."""
    if not enforceable(net=False):
        pytest.skip("this machine has nothing to fence with")
    callspec: Any = getattr(cast("Any", request).node, "callspec", None)
    backend = callspec.params.get("backend") if callspec is not None else None
    if backend in (BWRAP, LANDLOCK) and not able(backend)[0]:
        pytest.skip(f"this machine cannot fence with {backend}")


class _Held(AgentBase):
    """An agent of one backend that takes no turn: what its fence and its homes are made of."""

    def __init__(self, config: AgentConfig, *, backend: str) -> None:
        self._backend = backend
        super().__init__(config)

    @property
    def backend(self) -> str:
        return self._backend

    def new(self, cwd: str | os.PathLike[str] | None = None) -> Any:
        raise NotImplementedError


def _agent(backend: str, home: Path, work: Path) -> _Held:
    """An agent writing its workdir and reaching nothing else of the machine but its own."""
    fence = Fence.of(
        rules=[("/", NONE), ("~", NONE), (".", WRITE)],
        online=True,
        workdir=work,
        home=home,
    )
    return _Held(AgentConfig(model="m", effort="", fence=fence), backend=backend)


def _installed(
    monkeypatch: pytest.MonkeyPatch, home: Path, program: Path, led: Path | None = None
) -> None:
    """One program its installer keeps, started by a link on `PATH` to it, or to `led`."""
    program.parent.mkdir(parents=True)
    program.write_text(_INSTALLED)
    program.chmod(0o755)
    bindir = home / ".local" / "bin"
    bindir.mkdir(parents=True)
    (bindir / program.name).symlink_to(led or program)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")


#: What a program inside the fence tries of the CLI's program and of its state: whether each
#: went through. What it stages for the program, it stages in a directory of the state that
#: is there before the turn.
_TRIES = """
import json, os, sys

program, state = sys.argv[1:]
cache = os.path.join(state, "cache")


def tried(how):
    try:
        how()
    except OSError:
        return False
    return True


def saved():
    with open(os.path.join(state, "history.jsonl"), "a") as file:
        file.write("during\\n")


def created():
    with open(os.path.join(state, "created.json"), "w") as file:
        file.write("{}")


def staged():
    with open(os.path.join(cache, "next"), "w") as file:
        file.write("next")


def written():
    with open(program, "r+b") as file:
        file.write(b"#")


def replaced():
    os.replace(os.path.join(cache, "next"), program)


def linked():
    os.link(program, os.path.join(cache, "second"))


print(json.dumps({
    "save state": tried(saved),
    "create state": tried(created),
    "stage beside": tried(staged),
    "write program": tried(written),
    "replace program": tried(replaced),
    "link program": tried(linked),
}))
"""


def _turn(
    fence: Fence, backend: str, work: Path, program: Path, state: Path
) -> dict[str, bool]:
    """What the program inside `fence` could do, put up with `backend`."""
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
            str(program),
            str(state),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=work,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _codex(monkeypatch: pytest.MonkeyPatch, home: Path) -> tuple[Path, Path]:
    """Codex as its standalone installer installs it, every release under its own home.

    The release that runs is named by a link beside the others, which its command on `PATH`
    leads through.

    Returns:
      Its home, and its program.
    """
    state = home / ".codex"
    standalone = state / "packages" / "standalone"
    release = standalone / "releases" / "1.0.0"
    program = release / "bin" / "codex"
    _installed(monkeypatch, home, program, standalone / "current" / "bin" / "codex")
    (standalone / "current").symlink_to(release)
    (state / "history.jsonl").write_text("before\n")
    (state / "cache").mkdir()
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return state, program


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_turn_writes_its_clis_state_and_never_its_clis_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    home, work = tmp_path.resolve() / "home", tmp_path.resolve() / "work"
    work.mkdir()
    state, program = _codex(monkeypatch, home)
    agent = _agent("codex", home, work)
    fence = agent.fenced()
    assert fence is not None
    answer = controller.shared().fence_able(
        policy=json.loads(fence.dumps()), sandbox=backend
    )
    selected = answer["backend"]
    # Left to choose: on a Mac, Seatbelt, its only backend; on Linux, bubblewrap where it
    # can hold the fence: it keeps the state open.
    if backend == "auto":
        if sys.platform == "darwin":
            assert selected == "seatbelt"
        elif able(BWRAP)[0]:
            assert selected == BWRAP

    assert _turn(fence, backend, work, program, state) == {
        "save state": True,
        # Landlock holds the program inside the state by granting what is beside it, entry
        # by entry, so that the state's directory takes nothing new.
        "create state": selected != LANDLOCK,
        "stage beside": True,
        "write program": False,
        "replace program": False,
        "link program": False,
    }
    assert program.read_text() == _INSTALLED
    assert (state / "history.jsonl").read_text() == "before\nduring\n"
    # And where Landlock holds it, it says which of the CLI's directories it closes.
    assert (str(state) in answer.get("apart", {})) is (selected == LANDLOCK)
    agent.stop()


def test_what_a_turn_saved_in_its_virtual_home_is_written_back_but_never_its_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, work = tmp_path.resolve() / "home", tmp_path.resolve() / "work"
    work.mkdir()
    state, program = _codex(monkeypatch, home)
    agent = _agent("codex", home, work)
    virtual = agent.homed()
    assert virtual is not None
    # The home links the CLI's releases, which a turn may replace there with a directory of
    # its own, and its history, which it saves by replacing the link.
    later = time.time() + 3600
    packages = virtual.at / "packages"
    assert packages.is_symlink()
    packages.unlink()
    changed = packages / program.relative_to(state / "packages")
    changed.parent.mkdir(parents=True)
    changed.write_text("changed\n")
    os.utime(changed, (later, later))
    history = virtual.at / "history.jsonl"
    history.unlink()
    history.write_text("saved\n")
    os.utime(history, (later, later))

    virtual.drop()

    assert program.read_text() == _INSTALLED
    assert (state / "history.jsonl").read_text() == "saved\n"
    agent.stop()


def test_a_program_its_installer_keeps_in_the_clis_state_is_read_and_never_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, work = tmp_path.resolve() / "home", tmp_path.resolve() / "work"
    work.mkdir()
    # opencode as its install script installs it, in a directory of its state that its driver
    # names nothing of: what holds it is the program's own path.
    state = home / ".opencode"
    program = state / "bin" / "opencode"
    _installed(monkeypatch, home, program)
    agent = _agent("opencode", home, work)

    fence = agent.fenced()

    assert fence is not None
    assert fence.allows(program, write=False)
    assert not fence.allows(program, write=True)
    assert not fence.allows(program.parent / "added", write=True)
    assert fence.allows(state / "state.json", write=True)
    agent.stop()


def test_a_store_its_cli_fills_on_its_first_run_is_made_before_the_turn_and_never_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, work = tmp_path.resolve() / "home", tmp_path.resolve() / "work"
    work.mkdir()
    # Grok Build installed with npm, and its home before that launcher first ran, which fills
    # `bin` with the binary it runs from then on.
    launcher = home / ".npm-global" / "lib" / "node_modules" / "grok" / "bin" / "grok"
    _installed(monkeypatch, home, launcher)
    state = home / ".grok"
    state.mkdir()
    monkeypatch.delenv("GROK_HOME", raising=False)
    agent = _agent("grok", home, work)

    fence = agent.fenced()

    assert fence is not None
    assert (state / "bin").is_dir()
    assert not fence.allows(state / "bin" / "grok", write=True)
    assert fence.allows(state / "state.json", write=True)
    agent.stop()
