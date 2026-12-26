"""Asks the desk of the daemon written in Python what its panels are answered, for `golden.json`.

Run with the interpreter of a checkout that holds that daemon:
`<checkout>/.venv/bin/python oracle.py [how many trees] > golden.json`. Each tree is made at
random by a seed, by steps that make the same one again, and is asked about and changed as a
person at its panels would. An answer only this machine's git words is written down as refused.
"""

# Its trees are to be the same again, and what reads a tool's output is private to the desk.
# ruff: noqa: S311, SLF001

from __future__ import annotations

import asyncio
import base64
import importlib
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

#: How a tree is told of where it is, whichever machine it is made on.
ROOT = "<held>"

#: What the programs a tree is made and asked with are given, so that they say the same anywhere.
ENVIRONMENT = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_DATE": "2026-01-02T03:04:05Z",
    "GIT_COMMITTER_DATE": "2026-01-02T03:04:05Z",
    "LC_ALL": "C.UTF-8",
}

#: What a refusal is in the desk's own words by, rather than a tool's.
OWN = (
    "No such file: ",
    " is a directory",
    " changed since you read it.",
    "There is no file ",
    " is outside the env ",
    "this environment has no ",
    "a commit needs a message",
)

NAMES = (
    "a",
    "B",
    "[a]",
    "sp ace",
    "é",
    ".dot",
    "a:1:b",
    "-x",
    "q\"uote'",
    "tab\tbed",
    "$HOME",
    "~",
    "d/x.py",
    "d/e/y.txt",
    "node_modules/z",
    "ignored.log",
)
LINES = (
    "one",
    "Needle",
    "  é needle: 3",
    "needle needle",
    "",
    "a.b*c",
    "\\d+",
    "ÉCOLE",
    "end\r",
    "x" * 1200 + "needle",
)


@dataclass(frozen=True)
class Held:
    """An environment as the run holding it lists it."""

    role: str
    chain: str
    parent: str | None
    driver: Any
    declared: frozenset[type]


class Run:
    """A run that holds one environment."""

    def __init__(self, loop: asyncio.AbstractEventLoop, driver: Any) -> None:
        self.loop = loop
        self.driver = driver

    def held_envs(self) -> tuple[Held, ...]:
        """What it holds."""
        chain = f"local@{self.driver.workdir}"
        return (Held("repo", chain, None, self.driver, frozenset()),)

    def env_roles(self) -> dict[str, Any]:
        """The same by role."""
        return {"repo": self.driver}


def contents(rng: random.Random) -> str:
    """A file's bytes, in base64."""
    if rng.random() < 0.1:
        return base64.b64encode(rng.randbytes(rng.randrange(1, 40)) + b"\0").decode()
    text = "\n".join(rng.choices(LINES, k=rng.randrange(6)))
    return base64.b64encode(
        (text + rng.choice(("", "\n"))).encode(errors="replace")
    ).decode()


def change(rng: random.Random) -> list[str]:
    """One step a tree is changed by."""
    name = rng.choice(NAMES)
    return rng.choice(
        (
            ["put", name, contents(rng)],
            ["put", name, contents(rng)],
            ["remove", name],
            ["move", name, rng.choice(NAMES)],
            ["link", rng.choice(NAMES), rng.choice(("..", "d", "a", "gone", "/etc"))],
        )
    )


def making(rng: random.Random) -> list[list[str]]:
    """The steps one tree is made by."""
    steps = [["put", name, contents(rng)] for name in rng.sample(NAMES, 7)]
    if rng.random() < 0.2:
        return steps
    git = rng.choice(("main", "sp/ace"))
    steps.append(["git", "init", "-q", "-b", git])
    steps.append(["git", "config", "user.name", "Ada Ö"])
    steps.append(["git", "config", "user.email", "ada@example.com"])
    steps.append(["put", ".gitignore", base64.b64encode(b"*.log\n").decode()])
    if rng.random() < 0.1:
        return steps
    for commit in range(rng.randrange(1, 4)):
        steps += [change(rng) for _ in range(rng.randrange(4))]
        steps.append(["git", "add", "-A"])
        message = rng.choice(("first", "sub\x1fject", "é\n\nbody", "-m"))
        steps.append(["git", "commit", "-q", "--allow-empty", "-m", message])
        if commit == 0 and rng.random() < 0.4:
            steps.append(["git", "checkout", "-q", "-b", "other"])
            steps.append(["put", "a", contents(rng)])
            steps.append(["git", "add", "-A"])
            steps.append(["git", "commit", "-q", "--allow-empty", "-m", "theirs"])
            steps.append(["git", "checkout", "-q", git])
            steps.append(["put", "a", contents(rng)])
            steps.append(["git", "commit", "-q", "--allow-empty", "-a", "-m", "ours"])
            steps.append(["git", "merge", "-q", "other"])
    steps += [change(rng) for _ in range(rng.randrange(5))]
    if rng.random() < 0.6:
        steps.append(["git", "add", "-A", "--", rng.choice(("d", ".", "a"))])
        steps += [change(rng) for _ in range(rng.randrange(4))]
    if rng.random() < 0.2:
        steps.append(["git", "checkout", "-q", "--detach"])
    return steps


def made(root: Path, step: list[str]) -> None:
    """Does one step. One that cannot be done is not."""
    does, *args = step
    if does == "git":
        subprocess.run(["git", *args], cwd=root, capture_output=True, check=False)
        return
    at = root / args[0]
    try:
        if does == "put":
            at.parent.mkdir(parents=True, exist_ok=True)
            at.write_bytes(base64.b64decode(args[1]))
        elif does == "remove":
            at.unlink()
        elif does == "move":
            to = root / args[1]
            if not to.is_symlink() and not to.exists():
                to.parent.mkdir(parents=True, exist_ok=True)
                at.rename(to)
        else:
            at.symlink_to(args[1])
    except OSError:
        return


def asking(rng: random.Random) -> tuple[str, dict[str, Any]]:
    """One request of a panel's, or of `hosts.env.*`."""
    path = rng.choice(
        (*NAMES, ".", "d", "gone", "d/../a", "é/../a", "[a]/..", "a//", "./a", "/etc")
    )
    paths = rng.choices(NAMES, k=rng.choice((1, 1, 2)))
    query = rng.choice(
        ("needle", "Needle", "a.b*c", "é", "needle.*3", "(", "^n", "x+n", "\\")
    )
    # Of one file it found nothing, a fault of its own.
    under = rng.choice(("d", "node_modules", "gone", "..", "d/..//d"))
    matching = {
        "query": query,
        "regex": rng.random() < 0.5,
        "case": rng.random() < 0.5,
        **rng.choice(({}, {"glob": "*.py"}, {"glob": "*"}, {"glob": "d/*"})),
    }
    changing: list[tuple[str, dict[str, Any]]] = [
        ("env.git.stage", {"paths": paths}),
        ("env.git.unstage", {"paths": paths}),
        ("env.git.discard", {"paths": paths}),
        ("env.git.commit", {"message": rng.choice(("done", " ", "ü\n\n#x"))}),
        ("env.git.commit", {"message": "again", "amend": True}),
        ("env.write", {"path": path, "data": contents(rng), "if_match": None}),
        ("env.write", {"path": path, "data": contents(rng), "if_match": ""}),
        ("env.rename", {"path": path, "to": rng.choice(NAMES)}),
        ("env.remove", {"path": rng.choice(NAMES)}),
        ("env.mkdir", {"path": rng.choice(("new/deep", "d"))}),
    ]
    looking: list[tuple[str, dict[str, Any]]] = [
        ("env.git.status", {}),
        ("env.git.status", {}),
        ("env.git.log", {"limit": rng.choice((1, 50))}),
        ("env.git.diff", {"path": path}),
        ("env.git.diff", {"path": path, "staged": True}),
        ("env.list", {"path": path}),
        ("env.stat", {"path": path}),
        ("env.read", {"path": path, "offset": rng.randrange(9), "length": 700}),
        ("env.find", {}),
        ("env.search", matching),
        ("env.search", matching),
        ("hosts.env.list", {}),
        ("hosts.env.read", {"env": "repo", "path": path, "offset": 1, "length": 9}),
        ("hosts.env.write", {"env": "repo", "path": path, "text": "ö"}),
        ("hosts.env.grep", {"env": "repo", "pattern": query, "path": under}),
        ("hosts.env.exec", {"env": "repo", "argv": ["cat", "--", path]}),
    ]
    return rng.choice(rng.choice((changing, looking)))


def plain(said: Any, root: str) -> Any:
    """An answer as any machine gives it: when a file changed is left out."""
    if isinstance(said, dict):
        items: Any = said.items()  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
        left_out = {"mtime", "size"} if said.get("kind") == "dir" else {"mtime"}  # pyright: ignore[reportUnknownMemberType]
        return {k: plain(v, root) for k, v in items if k not in left_out}
    if isinstance(said, list):
        return [plain(one, root) for one in said]  # pyright: ignore[reportUnknownVariableType]
    return said.replace(root, ROOT) if isinstance(said, str) else said


def ordered(method: str, answer: dict[str, Any]) -> None:
    """Puts what a tool lists in the order a directory happens to be in, in one of its own."""
    for key in ("paths", "matches"):
        if key in answer and method != "env.git.stage":
            answer[key].sort(key=lambda one: json.dumps(one, sort_keys=True))


def asked(seed: int, open_env: Callable[[Path], Any], loop: Any) -> dict[str, Any]:
    """Makes one tree and asks about it."""
    desks = importlib.import_module("hmz.runtime.doing.desk")
    envs = importlib.import_module("hmz.runtime.doing.envs")
    rng = random.Random(seed)
    steps = making(rng)
    asks: list[Any] = []
    with tempfile.TemporaryDirectory() as made_at:
        held = Path(made_at).resolve() / "held"
        root = held / "tree"
        for one in (root, held / "home"):
            one.mkdir(parents=True)
        os.environ["HOME"] = str(held / "home")
        for step in steps:
            made(root, step)
        run = Run(loop, open_env(root))
        desk = desks.Desk(
            post=lambda _client, _said: None,
            record=lambda _said: None,
            guard=lambda _run, _driver: None,
        )
        (listed,) = desk.refresh(1, run, going=True)
        for _ in range(rng.randrange(6, 16)):
            method, said = asking(rng)
            try:
                if method.startswith("hosts."):
                    answer = envs.answered(run, {"do": method, **said})
                else:
                    whole = {"env": listed["id"], **said}
                    answer = desk.asked("c1", "alice", method, whole)
                ordered(method, answer)
                asks.append([method, said, plain(answer, str(held))])
            except Exception as why:  # noqa: BLE001 -- an answer too: refused
                word = plain(str(why), str(held))
                exact = "--exact" in sys.argv and method.startswith("env.git.")
                known = exact or any(own in word for own in OWN)
                asks.append([method, said, word if known else None])
    return {"seed": seed, "steps": steps, "asks": asks}


def tables() -> dict[str, Any]:
    """What the parts that read a tool's output make of what no tool prints on demand."""
    desks = importlib.import_module("hmz.runtime.doing.desk")
    git = importlib.import_module("hmz.runtime.doing.gitdesk")
    flows = importlib.import_module("hmz.flows")
    rng = random.Random(0)
    piece = ("a", "./b c", "1", "é", ":", ":7:", "\0", "\0003:x", " ", "R100", "\n")
    texts = ["".join(rng.choices(piece, k=rng.randrange(1, 14))) for _ in range(150)]
    side = ("y", "n", "big", ".", "", "aGk=", "aGk", "AAAA")
    mixins = [name for name in dir(flows) if name.endswith("EnvMixin")]
    parts = ("a", "..", ".", "", "~", "b c", "é")
    paths = [
        rng.choice(("", "/")) + "/".join(rng.choices(parts[: 3 + n % 5], k=1 + n % 6))
        for n in range(150)
    ]
    sides = ["\n".join(rng.choices(side, k=rng.randrange(12))) for _ in range(150)]
    hits = [
        {
            "type": rng.choice(("match", "match", "begin")),
            "data": {
                "path": rng.choice(({"text": "./é"}, {"bytes": "b2Rk/w=="}, None)),
                "lines": rng.choice(
                    ({"text": "é needle\r\n"}, {"bytes": "/25lZWRsZQo="})
                ),
                "line_number": rng.choice((7, None)),
                "submatches": rng.choice(([], [{"start": rng.randrange(9)}])),
            },
        }
        for _ in range(60)
    ]
    found = [(text, rng.choice(("a", "É", ":", "(", "b c"))) for text in texts]
    return {
        "caps": [[[one], desks.caps_of({getattr(flows, one)})] for one in mixins],
        "paths": [
            [path, desks._absolute("/work/dir", path)]
            for path in paths
            if not path.startswith("//")
        ],
        "renames": [[text, git.parse_renames(text)] for text in texts],
        "sides": [
            [
                text,
                [
                    [None if one is None else base64.b64encode(one).decode(), big]
                    for one, big in git._sides(text)
                ],
            ]
            for text in sides
        ],
        "grep": [
            [text, query, desks._grep(text, query, regex=True, exact=False, limit=5)]
            for text, query in found
        ],
        "rg": [[json.dumps(one), desks._rg(json.dumps(one), 5)] for one in hits],
    }


def main() -> None:
    """Writes every tree asked for, one to a line."""
    os.environ.update(ENVIRONMENT)
    environments = importlib.import_module("hmz.runtime.flowing.environments")
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    count = next((int(one) for one in sys.argv[1:] if one.isdigit()), 40)

    def opened(root: Path) -> Any:
        return environments.local_env(root)

    lines = [json.dumps({"tables": tables()}, ensure_ascii=False)]
    trees = (asked(seed, opened, loop) for seed in range(count))
    lines += [json.dumps(tree, ensure_ascii=False) for tree in trees]
    sys.stdout.write("[\n" + ",\n".join(lines) + "\n]\n")


if __name__ == "__main__":
    main()
