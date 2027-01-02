"""A home that has a little of everything to ask about, and what its daemon made since."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import shut
from cases.chat import talker, written
from cases.drivers import package
from cases.epic import flows
from cases.repos import commit, flow, put, verse
from cases.runs import DONE, SPENT
from drawn import AGENT
from records import Record, began, journal

if TYPE_CHECKING:
    from sides import Side

#: Programs of this machine that reach others, or what is not this home's.
OUTWARD = (
    "ssh", "scp", "sftp", "srun", "sbatch", "salloc", "scancel", "squeue", "sinfo", "scontrol",
    "docker", "podman", "container", "systemctl", "loginctl", "gh", "curl", "wget", "codex",
    "opencode", "npm", "npx", "node", "pip", "uv", "sudo", "nvidia-smi",
)  # fmt: skip

#: A flow that asks a person one thing after another for as long as it runs, every other one held to
#: a schema, and has no turn of an agent open for a line to go into.
ASKS = '''
from pydantic import BaseModel, field_validator

from hmz.flows import AgentCollection, EnvCollection, LocalEnv, Outworlder, flow


class Agents(AgentCollection):
    human: Outworlder


class Envs(EnvCollection):
    workspace: LocalEnv


class Many(BaseModel):
    many: int

    @field_validator("many")
    @classmethod
    def is_even(cls, many: int) -> int:
        if many % 2:
            raise ValueError(f"{many} is odd")
        return many


@flow(agents=Agents, envs=Envs)
async def asks(task, *, agents, envs, params, ctx):
    """Asks how many and why, over and over."""
    human = agents["human"]
    session = await human.spawn()
    while True:
        await human.run("how many?", session=session, output_schema=Many)
        await human.run("why?", session=session)
'''
MANIFEST = """\
format = "0"
type = "flow"
id = "asks"
name = "asks"

[entries.asks]
function = "__init__:asks"
description = "Asks how many and why, over and over."
"""


def _git(at: Path, *words: str) -> None:
    alone = {"PATH": "/usr/bin:/bin", "HOME": str(at), "GIT_CONFIG_SYSTEM": "/dev/null"}
    said = ["git", "-c", "user.name=t", "-c", "user.email=t@t.test", *words]
    subprocess.run(said, cwd=at, env=alone, check=True, capture_output=True)


def laid(on: Side) -> None:
    """Lays the home out, before its daemon starts."""
    on.by = [sys.executable, str(Path(shut.__file__)), str(on.root)]
    for one in OUTWARD:
        on.program(one, "raise SystemExit(255)\n")
    on.program("claude", talker())
    on.env["SHELL"] = "/bin/sh"
    for at, said in {
        "project/a.txt": "one\ntwo\n", "project/d/e/f": "deep", "project/é ü": "odd",
        "project/empty": "", "other/x": "x", "beside/kept": "kept", "beside/hmz.toml": "[",
        "home/kept": "kept", "project/.gitignore": "ignored\nworks/\nasks/\ngoing\n",
        "project/ignored": "ignored", "project/asks/__init__.py": ASKS,
        "project/asks/hmz.toml": MANIFEST,
    }.items():  # fmt: skip
        to = on.root / at
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text(said)
    (on.project / "bin").write_bytes(bytes(range(256)) * 3)
    (on.project / "link").symlink_to("d/e")
    (on.project / "gone").symlink_to("nowhere")
    (on.root / "linked").symlink_to("project")
    flows(on)
    _git(on.project, "init", "-q", "-b", "main")
    for one in ("one", "two"):
        _git(on.project, "add", "--all")
        _git(on.project, "commit", "-q", "-m", one)
        (on.project / "a.txt").write_text(f"one\ntwo\n{one}\n")
    # A catalogue of one flow, in a repository of this machine's own that an id names.
    theirs = on.root / "srv/theirs"
    put(
        verse(theirs) / "inner/hmz.toml",
        'format = "0"\ntype = "ref"\n\n[ref]\nof = "flow"\nid = "git.example/theirs//inner"\n',
    )
    flow(theirs / "inner", "inner")
    commit(theirs, "v1.0.0")
    with on.gits.open("a") as gits:
        gits.write(
            f'[url "file://{on.root}/srv/"]\n\tinsteadOf = https://git.example/\n'
        )
    package(on.root / "one", "env", "one")
    commit(on.root / "one")
    kept = on.root / "kept.git"
    kept.mkdir()
    _git(kept, "init", "-q", "--bare", "--initial-branch=main")
    on.settings(
        f'[[backup.targets]]\nname = "own"\nurl = "{kept}"\n'
        '[nous.one]\nmodels = ["claude/claude-haiku-4-5"]\n'
    )
    _records(on)


def _records(on: Side) -> None:
    names = [f"20260101T00000{n}.000Z-aaaaaa" for n in range(4)]
    one = Record(on, names[0], began(on), SPENT)
    one.registers("said.txt", b"what it said")
    one.says(DONE)
    two = Record(on, names[1], began(on, resumable=True, ref="ralph"), SPENT)
    two.holds("resume.jsonl", journal(None, 1, [2]))
    two.says(DONE | {"how": "stopped"})
    Record(on, names[2], began(on), "not a line\n")
    Record(on, names[3], began(on, backup=["own"]), DONE | {"how": "failed"})
    written(on, "20260102T030405.000Z", "Fix the build")
    written(on, "20260102T030406.000Z", "")
    bundles = sorted((Path(__file__).parents[1] / "brought/0.4.5").glob("*.hmzepic"))
    shutil.copyfile(bundles[0], on.root / "tmp/one.hmzepic")


#: The prologues whose host the second session follows too.
FOLLOWED = {"chat", "asks", "host"}
#: What a sequence begins with, each asked by the first session: nothing, a chat between two turns,
#: a run whose flow goes on, one whose flow waits for an answer, or a host that has none.
PROLOGUES = {
    "nothing": [],
    "chat": [
        ("chat.start", {"workspace": "{root}/project", "agent": AGENT, "task": "one"}),
        ("epic.attach", {"workspace": "{root}/project", "slot": "{slot}"}),
    ],
    "flow": [
        ("epic.attach", {"workspace": "{root}/project"}),
        (
            "epic.start",
            {
                "sub": "{sub}",
                "flow": "./works:works",
                "task": "x",
                "agents": {"worker": AGENT},
                "params": {"how": "waits"},
                "budget": {"duration": 600},
            },
        ),
    ],
    "asks": [
        ("epic.attach", {"workspace": "{root}/project"}),
        (
            "epic.start",
            {
                "sub": "{sub}",
                "flow": "./asks:asks",
                "task": "x",
                "budget": {"duration": 600},
            },
        ),
    ],
    "host": [("epic.attach", {"workspace": "{root}/project"})],
}  # fmt: skip


def is_ready(prologue: str, message: dict[str, Any], has: set[str]) -> bool:
    """Whether what a prologue began stands still, by what was told of it so far."""
    kind = message.get("type")
    if kind == "asked" and message.get("mode") == "listen":
        has.add("listens")
    if kind == "pending" and message.get("pending"):
        has.add("asks")
    if kind == "envs" and message.get("envs"):
        has.add("envs")
    if kind == "live":
        has.add("live")
    needs = {
        "chat": {"listens", "envs"},
        "flow": {"live", "envs"},
        "asks": {"live", "envs", "asks"},
        "host": {"live"},
    }
    return needs[prologue] <= has


#: What a daemon and those it starts write beneath the home it is given, by where it is.
OWN = (
    "config/hmz", "data/hmz", "state", "cache", "run", "tmp", "project", "other", "home",
    "claude", "daemon.out", "kept.git", "bin/models-asked", "config/anthropic",
)  # fmt: skip


def elsewhere(on: Side) -> dict[str, tuple[int, int, str]]:
    """Everything of the home that nothing asked may change."""
    found = {}
    for above, directories, files in os.walk(on.root):
        at = Path(above).relative_to(on.root)
        directories[:] = [
            one
            for one in directories
            if not str(at / one).startswith(OWN) and one != "__pycache__"
        ]
        for one in [*directories, *files]:
            if str(at / one).startswith(OWN):
                continue
            held = (Path(above) / one).lstat()
            is_file = one in files and not (Path(above) / one).is_symlink()
            text = (Path(above) / one).read_bytes().hex()[:2000] if is_file else ""
            found[str(at / one)] = (held.st_mode, held.st_size if is_file else 0, text)
    return found
