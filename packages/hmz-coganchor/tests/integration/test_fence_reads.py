"""What a fence reads for its agent, held to where it was found to lead.

A flow's skills are read inside its agents' fences, and a flow kept in the project its agents
work on keeps them where its agents may write. These tests draw an agent's fence
(:meth:`AgentBase.fenced`) around such a skill and put it up for real with `hmz internal fence`,
with each backend this machine has. A program inside it replaces the skill with a link to what
the permission keeps it from; the fence drawn for the next turn reads none of what that link leads
to. Their fence writes their workdir, which makes a link left there one a fenced program could
have made wherever the workdir is; the unit tests of `coganchor` hold the rule elsewhere.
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
    NONE,
    READ,
    WRITE,
    Fence,
    able,
    enforceable,
)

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


#: Reads the file the permission keeps the agent from, and says whether it could.
_READS = """
import sys
try:
    open(sys.argv[1]).read()
except OSError:
    print("refused")
else:
    print("read")
"""

#: Replaces the skill with a link to the directory the permission keeps the agent from: the
#: skill itself where it can be moved, else the directory it is in, which is the workdir's
#: (bubblewrap mounts what a fence reads, and a mount is not moved).
_SWAPS = """
import os, sys
skill, kept = sys.argv[1:]
try:
    os.rename(skill, skill + ".moved")
except OSError:
    os.rename(os.path.dirname(skill), os.path.dirname(skill) + ".moved")
    os.mkdir(os.path.dirname(skill))
os.symlink(kept, skill)
print("swapped")
"""


def _turn(agent: _Held, backend: str, work: Path, code: str, *args: str) -> str:
    """What a program inside the fence the agent's next turn is held to says."""
    fence = agent.fenced()
    assert fence is not None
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


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_skill_a_turn_replaced_with_a_link_reads_nothing_it_leads_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    home, work = tmp_path.resolve() / "home", tmp_path.resolve() / "work"
    secret = home / ".ssh" / "id"
    secret.parent.mkdir(parents=True)
    secret.write_text("secret\n")
    skill = work / "flow" / "skills" / "notes"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: notes\ndescription: notes\n---\n")
    monkeypatch.setenv("HOME", str(home))
    agent = _Held(
        AgentConfig(
            model="m",
            effort="",
            fence=Fence.of(
                rules=[("/", READ), ("~/.ssh", NONE), (".", WRITE)],
                online=True,
                workdir=work,
                home=home,
            ),
            # The fence is drawn for the backend the turn is put up with, as a launch does.
            fence_backend="" if backend == "auto" else backend,
        )
    )
    agent.loads([Loaded("notes", skill, "this flow")])

    try:
        # The fence reads the skill for it, and not what its permission keeps it from.
        fence = agent.fenced()
        assert fence is not None
        assert str(skill) in fence.read
        assert _turn(agent, backend, work, _READS, str(skill / "SKILL.md")) == "read"
        assert _turn(agent, backend, work, _READS, str(secret)) == "refused"
        assert (
            _turn(agent, backend, work, _SWAPS, str(skill), str(secret.parent))
            == "swapped"
        )
        assert skill.is_symlink()
        fence = agent.fenced()
        assert fence is not None
        assert str(skill) not in fence.read
        assert str(secret.parent) not in fence.read
        assert _turn(agent, backend, work, _READS, str(secret)) == "refused"
    finally:
        agent.stop()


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
    agent = _Held(
        AgentConfig(
            model="m",
            effort="",
            fence=Fence.of(
                rules=[("/", READ), ("~/.ssh", NONE), (".", WRITE)],
                online=True,
                workdir=work,
                home=home,
            ),
        )
    )
    agent.loads([Loaded("shared", skill, "this flow")])

    try:
        agent.give(skill, work / "given")
    finally:
        agent.stop()

    assert (work / "given" / "SKILL.md").is_file()
    assert not (work / "given" / store.name).exists()
