"""What a fence lets be reached of Humanize's own, and what is copied for an agent's CLI to load.

The fence is put up for real with `hmz internal fence`, with each backend this machine has.
"""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor import binary
from hmz.coganchor._internal.places import data
from hmz.coganchor.agents import AgentBase, AgentConfig
from hmz.coganchor.agents.skills import Loaded
from hmz.coganchor.fence import (
    BWRAP,
    LANDLOCK,
    Fence,
    able,
    enforceable,
)

from ...support.owner_scripted import Scripted

if TYPE_CHECKING:
    from pathlib import Path

#: Each backend a fence may be put up with: the one this machine chooses, and each of the two
#: Linux has, where it starts here.
BACKENDS = ["auto", BWRAP, LANDLOCK] if sys.platform == "linux" else ["auto"]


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
    """An agent that takes no turn: what its fence is made of."""

    @property
    def backend(self) -> str:
        return "codex"

    def new(self, cwd: Any = None) -> Any:
        raise NotImplementedError


def _put_up(fence: Fence, backend: str, work: Path, code: str, *args: str) -> str:
    """What a program inside this fence says."""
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
            code,
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=work,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


#: Of each path named, reads it and writes one beside it, and says which it could.
_TRIES = """
import sys
for at in sys.argv[1:]:
    said = []
    for name, mode in ((at, "r"), (at + ".new", "w")):
        try:
            open(name, mode).close()
            said.append(mode)
        except OSError:
            pass
    print("".join(said) or "refused")
"""


#: `XDG_RUNTIME_DIR` as a link itself, and as a directory reached through one.
LINKED = ["linked", "above/run"]


def _keeps_the_machine_directory_out(
    top: Path, monkeypatch: pytest.MonkeyPatch, backend: str, named: str
) -> None:
    """That a fence writing all around the machine directory lets nothing in it be reached.

    By neither of its names, `named` in `top` being the one `XDG_RUNTIME_DIR` gives it.
    """
    run = top / "top" / "run"
    kept = run / "hmz" / "homes" / "kept"
    kept.parent.mkdir(parents=True)
    for one in (run, run / "hmz"):
        one.chmod(0o700)
    for one in (kept, run / "beside"):
        one.write_text("kept\n")
    (top / "linked").symlink_to(run)
    (top / "above").symlink_to(top / "top")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(top / named))
    through = top / named / "hmz" / "homes" / "kept"

    said = _put_up(
        Fence(read=("/",), write=(str(run),)),
        backend,
        top,
        _TRIES,
        *(str(one) for one in (run / "beside", kept, through)),
    )
    beside, *held = said.split()

    # Landlock withdraws the write that holds the machine directory, and leaves the rest read.
    assert beside.startswith("r")
    assert held == ["refused", "refused"]
    assert [one.name for one in kept.parent.iterdir()] == ["kept"]


@pytest.mark.parametrize("named", LINKED)
@pytest.mark.parametrize("backend", BACKENDS)
def test_a_machine_directory_named_through_a_link_is_out_of_reach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, named: str
) -> None:
    _keeps_the_machine_directory_out(tmp_path.resolve(), monkeypatch, backend, named)


@pytest.mark.skipif(sys.platform != "darwin", reason="Seatbelt is a Mac's")
@pytest.mark.parametrize("named", LINKED)
def test_a_machine_directory_named_through_a_link_is_out_of_reach_on_a_mac(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, named: str
) -> None:
    """The same, among the tests a run on a Mac has for itself."""
    _keeps_the_machine_directory_out(tmp_path.resolve(), monkeypatch, "auto", named)


def test_a_skill_copied_for_an_agent_holds_none_of_humanizes_stores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What Humanize copies for an agent's CLI to load is what its protected fence reads."""
    home, work = tmp_path.resolve() / "home", tmp_path.resolve() / "work"
    (home / ".ssh").mkdir(parents=True)
    work.mkdir()
    monkeypatch.setenv("HOME", str(home))
    store = data()
    (store / "providers").mkdir(parents=True, exist_ok=True)
    (store / "providers" / "key").write_text("key\n")
    skill = store.parent
    (skill / "SKILL.md").write_text("---\nname: shared\ndescription: shared\n---\n")
    agent = _Held(AgentConfig(model="m", effort=""))
    agent.owned = Scripted(tmp_path).session(
        work, (("/", "read"), (str(home / ".ssh"), "none"), (str(work), "write"))
    )
    agent.loads([Loaded("shared", skill, "this flow")])

    try:
        agent.give(skill, work / "given")
    finally:
        agent.stop()

    assert (work / "given" / "SKILL.md").is_file()
    assert not (work / "given" / store.name).exists()
