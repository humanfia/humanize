"""Records what the Python daemon's local environment does to random trees, as `trees.jsonl`.

    <oracle>/.venv/bin/python packages/hmz-daemon/tests/differential/envs/record.py \
        --seed 1 --files 150 --gits 40 > packages/hmz-daemon/tests/differential/envs/trees.jsonl

Each line is one case: a tree, what is asked of an environment in it a step at a time, what each
step came to, and the tree there is at the end. `tests/envs_compared.rs` does the same steps over,
in Rust, and only what `settled` replaces may differ: the case's directory, and whatever is random.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import shutil
import stat
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

NAMES = ["a", "b", "c", "d.txt", "é", "a b", "-x"]
ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_DATE": "2020-01-01T00:00:00Z",
    "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z",
}

MADE = (
    "git init -q -b main . && git config user.name x && git config user.email x@y"
    " && git add -A ."
)

# ------------------------------------------------------------------------------ the cases


def path(rng: random.Random, made: Sequence[Sequence[object]] = ()) -> str:
    """A path as an agent may write one: within, out of and beside the workspace."""
    if made and rng.random() < 0.6:
        there = str(rng.choice(made)[0])
        there = there.removeprefix("w/") if there.startswith("w/") else f"../{there}"
        return there if rng.random() < 0.7 else f"{there}/{rng.choice(NAMES)}"
    said = "/".join(
        rng.choice([*NAMES[:3], *NAMES[:3], *NAMES, "..", "."])
        for _ in range(rng.choice([1, 1, 2, 2, 3, 4]))
    )
    kind = rng.random()
    if kind < 0.72:
        return said
    if kind < 0.8:
        return "$B/w/" + said
    if kind < 0.88:
        return "$B/out/" + said
    if kind < 0.92:
        return "~/" + said
    return rng.choice(
        ["", ".", "..", "/", "~", "a/", "a//b", "../out/a", "$B/w", "../w/a", "$B"]
    )


def content(rng: random.Random) -> str:
    return rng.choice(["", "one\n", "two", "\x00\xff\xfe", "x" * rng.randrange(1, 90)])


def tree(rng: random.Random, *, plain: bool) -> list[list[object]]:
    """Entries of `[path, kind, content or target, mode]`, each after what it is in.

    A plain one is all to be read and written, as git needs it.
    """
    made: list[list[object]] = [["w", "dir", "", 0o755], ["out", "dir", "", 0o755]]
    dirs = ["w", "w", "out"]
    taken = {"w", "out"}
    for _ in range(rng.randrange(2, 14)):
        at = f"{rng.choice(dirs)}/{rng.choice(NAMES)}"
        if at in taken:
            continue
        taken.add(at)
        kind = rng.choice(["file", "file", "dir", "dir", "link"])
        if kind == "dir":
            dirs.append(at)
            mode = 0o755 if plain else rng.choice([0o755] * 6 + [0o555, 0o700])
            made.append([at, kind, "", mode])
        elif kind == "link":
            to = rng.choice(
                [path(rng), rng.choice(NAMES), "../" + rng.choice(NAMES), "$B/out", "."]
            )
            made.append([at, kind, to.replace("~", "a") or "a", 0])
        else:
            odd = [0o755] if plain else [0o600, 0o755, 0o444, 0o000]
            mode = rng.choice([0o644] * 5 + odd)
            made.append([at, kind, content(rng), mode])
    return made


def file_steps(
    rng: random.Random, made: Sequence[Sequence[object]]
) -> list[list[object]]:
    steps: list[list[object]] = []
    for _ in range(rng.randrange(4, 12)):
        verb = rng.choice(
            ["read"] * 3
            + ["write"] * 3
            + ["list"] * 2
            + ["stat"] * 2
            + [
                "mkdir",
                "mkdir",
                "rename",
                "rename",
                "remove",
                "remove",
                "subdir",
                "exec",
            ]
        )
        on = 0 if rng.random() < 0.85 else 1
        step: list[object] = [on, verb]
        if verb == "write":
            to = path(rng, made)
            # The root is refused as a `ValueError` of `pathlib`'s, which is no failure the
            # contract has: it is an `EnvPermissionDenied` here.
            step += ["a" if to == "/" else to, content(rng)]
        elif verb == "rename":
            step += [path(rng, made), path(rng, made)]
        elif verb == "exec":
            step.append(
                rng.choice(
                    [
                        "pwd; exit 3",
                        "echo out; echo err >&2",
                        "cat a",
                        "kill -9 $$",
                        "printf '\\377x'",
                        ["pwd"],
                        ["no-such-program", "x"],
                        ["a"],
                        ["./a", "1"],
                        ["env", "-i", "sh", "-c", 'printf %s "$1"', "sh", "a b"],
                    ]
                )
            )
        else:
            step.append(path(rng, made))
        steps.append(step)
    return steps


def git_steps(rng: random.Random) -> list[list[object]]:
    """Steps over a git repository: its worktrees, copies and snapshots."""
    steps: list[list[object]] = []
    if rng.random() < 0.9:
        steps.append(
            [
                0,
                "exec",
                f"{MADE} 2>/dev/null; git commit -qm one --allow-empty; echo made",
            ]
        )
    refs = ["HEAD", "main", "gone", "", "-x", "$S0", "$S1", "$S2"]
    for _ in range(rng.randrange(5, 14)):
        verb = rng.choice(
            [
                *["snapshot"] * 3,
                *["rewind"] * 3,
                *["write"] * 3,
                *["temp_clone"] * 3,
                *["scratch"] * 2,
                *["worktree"] * 2,
                "snapshots",
                "remove",
                "list",
                "subdir",
                "destroy_temp_clone",
                "destroy_scratch",
                "exec",
            ]
        )
        on = 0 if rng.random() < 0.7 else rng.randrange(1, 3)
        inside = rng.choice(["a", "b", "c", "a/b", "new/file", "d.txt", ".gitignore"])
        name = rng.choice(["one", "two", "../a b/é", "", "x" * 70])
        step: list[object] = [on, verb]
        if verb == "snapshot":
            step.append(
                rng.choice([None, None, "kept", "no good", "a/b", "-x", "a..b"])
            )
        elif verb == "rewind":
            step.append(rng.choice(refs))
        elif verb == "write":
            step += [inside, rng.choice(["b\n", "a\n", content(rng)])]
        elif verb == "worktree":
            at = rng.choice([None, None, "../out/tree", "tree", "$B/out/other", "a"])
            step += [rng.choice([None, *refs]), at]
        elif verb == "temp_clone":
            step += [name, rng.choice(["me", "me", "other"])]
        elif verb in {"destroy_temp_clone", "scratch", "destroy_scratch"}:
            step.append(name)
        elif verb == "exec":
            step.append(
                rng.choice(
                    ["git status --short", "git log --format=%s", "rm -rf a", "ls -a"]
                )
            )
        elif verb != "snapshots":
            step.append(inside)
        steps.append(step)
    return steps


# ----------------------------------------------------------------------------- doing them


def settled(said: str, base: str) -> str:
    """What was said, with this case's directory and whatever is random taken out of it."""
    said = said.replace(base, "$B").replace(str(Path(base).parent), "$P")
    said = re.sub(r"\d{8}T\d{4,6}(?:\.\d{6}Z-[0-9a-f]{4})?", "<when>", said)
    said = re.sub(r"\b[0-9a-f]{7,40}\b", "<hex>", said)
    # Where a file system ends above the directory, git says so.
    return re.sub(
        r"\(or any parent up to mount point [^)]*\)\s+Stopping at[^)]*\)\.",
        "(or any of the parent directories): .git",
        said,
    )


def plants(base: Path, entries: list[list[object]]) -> None:
    for name in ("home", "state"):
        (base / name).mkdir(parents=True)
    modes = []
    for at, kind, held, mode in entries:
        there = base / str(at)
        said = str(held).replace("$B", str(base))
        if kind == "dir":
            there.mkdir()
        elif kind == "link":
            os.symlink(said, there)  # noqa: PTH211 -- a path is not kept as it is written
            continue
        else:
            there.write_bytes(str(held).encode("latin-1"))
        modes.append((there, mode))
    for there, mode in reversed(modes):
        there.chmod(mode)


def standing(base: Path) -> list[list[object]]:
    """Every path there is, but what git keeps."""
    found: list[list[object]] = []

    def walks(at: Path) -> None:
        for one in sorted(at.iterdir(), key=lambda one: one.name):
            named = settled(str(one), str(base)).removeprefix("$B/")
            said = one.lstat()
            mode = stat.S_IMODE(said.st_mode)
            if one.name == ".git":
                found.append([named, "git", "", 0])
            elif one.is_symlink():
                target = settled(os.readlink(one), str(base))  # noqa: PTH115
                found.append([named, "link", target, 0])
            elif one.is_dir():
                found.append([named, "dir", "", mode])
                one.chmod(0o700)
                walks(one)
            elif one.is_file():
                one.chmod(0o600)
                found.append([named, "file", one.read_bytes().decode("latin-1"), mode])
            else:
                found.append([named, "other", "", mode])

    walks(base)
    return found


async def does(base: Path, steps: list[list[object]]) -> list[object]:
    from hmz.flows import EnvError
    from hmz.runtime.flowing.environments import local_env

    envs = [local_env(base / "w")]
    snapshots: list[str] = []
    told: list[object] = []

    def full(said: object) -> object:
        if not isinstance(said, str):
            return said
        said = said.replace("$B", str(base))
        for number in range(3):
            kept = snapshots[number] if number < len(snapshots) else "refs/hmz/none"
            said = said.replace(f"$S{number}", kept)
        return said

    async def one(on: int, verb: str, *args: object) -> object:
        env = envs[on]
        given = [full(arg) for arg in args]
        match verb:
            case "read":
                return (await env.read(given[0])).decode("latin-1")
            case "write":
                await env.write(given[0], str(args[1]).encode("latin-1"))
            case "list" | "stat":
                found = await getattr(env, verb)(given[0])
                found = found if isinstance(found, list) else [found]
                return [
                    [
                        one.name,
                        one.kind,
                        one.size if one.kind == "file" else 0,
                        one.target,
                    ]
                    for one in found
                ]
            case "mkdir" | "rename" | "remove" | "rewind":
                await getattr(env, verb)(*given)
            case "destroy_temp_clone" | "destroy_scratch":
                await getattr(env, verb)(*given)
            case "exec":
                return list(await env.exec(args[0], timeout=60))
            case "snapshot":
                snapshots.append(await env.snapshot(given[0]))
                return snapshots[-1]
            case "snapshots":
                return await env.snapshots()
            case "subdir" | "scratch":
                envs.append(await getattr(env, f"derive_{verb}")(given[0]))
            case "temp_clone":
                envs.append(await env.derive_temp_clone(given[0], holder=given[1]))
            case "worktree":
                envs.append(await env.derive_worktree(ref=given[0], dir=given[1]))
        if verb in {"subdir", "scratch", "temp_clone", "worktree"}:
            return str(envs[-1].workdir)
        return None

    for on, *rest in steps:
        if on >= len(envs):
            told.append("no such environment")
            continue
        try:
            came = {"ok": await one(on, *rest)}
        except (EnvError, ValueError) as error:
            came = {"error": [type(error).__name__, str(error)]}
        told.append(
            json.loads(settled(json.dumps(came, ensure_ascii=False), str(base)))
        )
    await envs[0].close()
    return told


def recorded(
    entries: list[list[object]], steps: list[list[object]]
) -> dict[str, object]:
    base = Path(os.environ["HMZ_RECORD_IN"], "envs-case")
    os.environ["HOME"] = str(base / "home")
    os.environ["XDG_STATE_HOME"] = str(base / "state")
    try:
        plants(base, entries)
        told = asyncio.run(does(base, steps))
        return {"tree": entries, "steps": steps, "told": told, "left": standing(base)}
    finally:
        for at, _, _ in os.walk(base):
            Path(at).chmod(0o700)
        shutil.rmtree(base)


def main() -> None:
    asks = argparse.ArgumentParser(description=__doc__)
    asks.add_argument("--seed", type=int, default=1)
    asks.add_argument("--files", type=int, default=150)
    asks.add_argument("--gits", type=int, default=40)
    asked = asks.parse_args()
    rng = random.Random(asked.seed)  # noqa: S311 -- a case is to be made again
    os.umask(0o022)
    with tempfile.TemporaryDirectory() as held:
        os.environ.clear()
        os.environ.update(ENV, HMZ_RECORD_IN=held)
        for number in range(asked.files + asked.gits):
            is_git = number >= asked.files
            entries = tree(rng, plain=is_git)
            steps = git_steps(rng) if is_git else file_steps(rng, entries)
            said = recorded(entries, steps)
            print(json.dumps(said, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
