"""Repositories and packages a case lays out: every one of them is this machine's own."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

#: A role type, up to what it sets.
ROLE = "from hmz.flows import Agent\n\n\nclass A(Agent):\n"


def git(at: Path, *words: str) -> None:
    alone = {"PATH": "/usr/bin:/bin", "HOME": str(at), "GIT_CONFIG_SYSTEM": "/dev/null"}
    when = dict.fromkeys(
        ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"), "2026-01-01T00:00:00Z"
    )
    said = ["git", "-c", "user.name=t", "-c", "user.email=t@t.test", *words]
    subprocess.run(said, cwd=at, env=alone | when, check=True, capture_output=True)


def commit(at: Path, *tags: str) -> None:
    if not (at / ".git").exists():
        git(at, "init", "--quiet", "--initial-branch=main")
    git(at, "add", "--all")
    git(at, "commit", "--quiet", "--allow-empty", "-m", "x")
    for one in tags:
        git(at, "tag", one)


def put(at: Path, text: str) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(text)
    # One left where it is compared has the same mode whoever runs this.
    at.chmod(0o644)


def flow(at: Path, flow_id: str, *entries: str) -> None:
    said = f'format = "0"\ntype = "flow"\nid = "{flow_id}"\nname = "The {flow_id}"\n'
    said += f'description = "About {flow_id}"\n'
    for one in entries or ("main",):
        said += f'[entries.{one}]\nfunction = "__init__:{one}"\nname = "{one}"\n'
    put(at / "hmz.toml", said)
    put(at / "__init__.py", "def main(): ...\n")


def ref(at: Path, url: str, of: str = "flow") -> None:
    said = f'format = "0"\ntype = "ref"\n\n[ref]\nof = "{of}"\nurl = "{url}"\n'
    put(at / "hmz.toml", said)


def verse(at: Path, flows: str = "flows") -> Path:
    said = f'format = "0"\ntype = "flowverse"\nname = "Theirs"\nflows = "{flows}"\n'
    put(at / "hmz.toml", said)
    return at / flows
