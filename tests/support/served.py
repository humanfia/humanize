"""Repositories of flows a test serves from its own disk, under the ids a user names them by.

An id is asked for at `https://<host>/<repository>`, through the user's own `insteadOf` where
there is one (hmz-run(1)): :func:`serve` writes one into the home's git configuration, which
sends that address to a bare repository under the test's own directory. Nothing leaves the
machine: the home sends every other address nowhere (`tests.support.homes.off_github`).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

#: What a git here is told: nothing of whoever runs the test, nor of the test's home.
_OWN = {
    "PATH": os.environ.get("PATH", os.defpath),
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "LC_ALL": "C",
}

#: The host the ids of a test name: no machine has it, so only an `insteadOf` reaches it.
HOST = "git.test"


def git(at: Path, *said: str) -> str:
    """Runs a git of the test's own in a directory, and answers what it printed."""
    who = (
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t.test",
        "-c",
        "commit.gpgsign=false",
    )
    done = subprocess.run(
        ["git", *who, *said],
        cwd=at,
        env=_OWN,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def committed(at: Path, message: str = "one", *tags: str) -> str:
    """Commits everything in a directory, a repository from then on, tags it, and answers it."""
    if not (at / ".git").exists():
        git(at, "init", "-q", "-b", "main")
    git(at, "add", "-A")
    git(at, "commit", "-q", "--allow-empty", "-m", message)
    for tag in tags:
        git(at, "tag", tag)
    return git(at, "rev-parse", "HEAD")


def serve(at: Path, repository: str, *, host: str = HOST) -> Path:
    """Serves the repository `at` as `https://<host>/<repository>`, a bare copy of it.

    The copy is beside `at`, and made again at each call, so that a commit made in `at` since
    is served too. The home's `insteadOf` is added once.

    Returns:
      The bare copy.
    """
    bare = at.with_name(f"{at.name}.git")
    if bare.exists():
        git(
            bare,
            "fetch",
            "-q",
            "--tags",
            "--force",
            str(at),
            "+refs/heads/*:refs/heads/*",
        )
    else:
        git(at.parent, "clone", "-q", "--bare", str(at), str(bare))
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "git" / "config"
    said = f'[url "file://{bare}"]\n\tinsteadOf = https://{host}/{repository}\n'
    held = config.read_text() if config.is_file() else ""
    if said not in held:
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(held + said)
    return bare
