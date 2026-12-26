"""What the Python daemon reads out of random flow names, refs and `-a`/`-e` specs.

Run with the Python of a checkout that still has that daemon; it writes `flow_names.json`
beside itself, which `tests/flow_names_table.rs` holds this daemon to::

    <checkout>/.venv/bin/python flow_names.py [--seed N] [--count N] [--out FILE]
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shlex
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

SETTINGS = """
spelling = 2
[clis]
mine = ["mine", "--acp"]
broken = "mine --acp"
odd = { command = ["odd"], nope = 1 }
[machines.ssh.gpu-box]
host = "gpu.example"
workdir = "~/work"
fallback = ["ssh:spare", "docker:local", "docker:box", "gone:x"]
[machines.ssh.spare]
host = "spare.example"
fallback = []
[machines.docker.box]
endpoint = "local"
workdir = "/srv/box"
fallback = []
[runtimes.docker.old]
endpoint = "local"
fallback = []
[machines.slurm.lab]
fallback = []
"""

WORDS = ["goal", "review", "a", "x1", "ralph_loop", "gen-plan", "local", "user", "main"]
WORDS += ["official", "theirs", "Loop", "é", "_x", "9z", "a.b", ".hid", "..", "", " "]
JOINS = ["/", ":", "@", "#", "=", ",", "[", "]", " ", "?", "%20", "\t", "'", '"', "\\"]

REFS = [
    "git+https://host.example/o/r",
    "git+ssh://git@host.example:22/o/r.git",
    "git+file:///srv/r",
    "git+git://h/r",
    "git+https://",
    "git+ftp://h/r",
    "git+HTTPS://H/r",
    "git+https:/o/r",
    "git+https://[::1]/r",
    "git+https://[::1/r",
    "git+https://u:p@h/r",
    "https://h/r",
    "@v1.0",
    "@feat/x",
    "#sub",
    "#sub/dir",
    ":key",
    "./here",
    "~/flows/x",
    "/abs/x",
    "@local/",
    "@theirs/",
    *WORDS,
    *JOINS,
]

#: What a `url` of an `hmz.toml` is made of.
URLS = [
    *REFS[:17],
    "https://",
    "https://h/a",
    "https://h/a",
    "HTTPS://h",
    "http://h/a",
    "file:///srv/a",
    "git+",
    "/r",
    ".zip",
    ".zip",
    ".TAR.GZ",
    ".tar",
    "%2Ezip",
    "%zip",
    "?x",
    "#a/../b",
    "#",
    "/",
    "..",
    "\\",
    " ",
    "./here",
    "~/x",
]

AGENTS = [
    "coder=",
    "reviewer =",
    "coder",
    "=",
    "9=",
    "claude",
    "codex",
    "mine",
    "broken",
    "odd",
    "nobody",
    "claude-code",
    "cursor-agent",
    "gemini",
    "opencode",
    "@work",
    "@ ",
    "/opus",
    "/gpt-5",
    "/a/b:c",
    "/ ",
    "/",
    ":high",
    ":auto",
    ":",
    ":8b",
    ":extra high",
    "[a=1,b=2]",
    "[a=1",
    ",",
    ", ",
    " ",
    "coder=claude/opus",
    "coder=codex@work/gpt-5:low",
]

ENVS = [
    "repo=",
    "scratch =",
    "repo",
    "9=",
    "=",
    "é=",
    "local",
    "ssh",
    "docker",
    "swarm",
    "slurm",
    "apple-container",
    "nope",
    "@gpu-box",
    "@box",
    "@old",
    "@lab",
    "@local",
    "@unsaved",
    "@me@far.example",
    "@[me@far.example:22]",
    "@[]",
    "@[ ]",
    "@[a b]",
    "@",
    "@ gpu-box ",
    "/srv/x",
    "/~/x",
    "/~",
    "/",
    "//x//y/",
    "/a/./b/../c",
    ",",
    ", ",
    " ",
    "[",
    "]",
    "repo=local/tmp",
    "box=ssh@gpu-box",
]


def spelled(rng: random.Random, pool: Sequence[str], most: int) -> str:
    return "".join(rng.choice(pool) for _ in range(rng.randint(1, most)))


#: What each part of a spec may be, the first ones as they are meant to be.
AGENT = [
    ["coder=", "reviewer=", " coder =", "é=", "", "9=", "="],
    ["claude", "codex", "mine", "gemini", "claude-code", " kimi ", "nobody", "broken"],
    ["", "", "@work", "@ work ", "@", "@ "],
    ["/opus", "/a/b:c", "/gpt-5", "/m[a=1,b=2]", "/custom:gw/m", "/ ", "", "/"],
    ["", ":high", ":auto", ":extra high", ": low ", ":", ":8b", ":x_y", ":a1"],
]
ENV = [
    ["repo=", "scratch=", " repo =", "é=", "", "9=", "="],
    ["local", "ssh", "docker", "swarm", "slurm", "apple-container", " ssh ", "nope"],
    [
        "",
        "",
        "@gpu-box",
        "@spare",
        "@box",
        "@old",
        "@lab",
        "@local",
        "@unsaved",
        "@me@far.example",
        "@[me@far.example:22]",
        "@[far]",
        "@[]",
        "@[ ]",
        "@",
        "@a]",
    ],
    ["/srv/x", "/~/x", "/~", "/", "//x//y/", "/a/./b/../c", "", "", "/a b"],
]


def slotted(rng: random.Random, slots: Sequence[Sequence[str]]) -> str:
    return "".join(one[0] if rng.random() < 0.65 else rng.choice(one) for one in slots)


def lasting(rng: random.Random) -> Any:
    """A duration as somebody may write one: seconds, ISO 8601, a clock's, or no duration."""
    if rng.random() < 0.5:
        # Short of where pydantic wraps a whole number round instead of refusing it.
        size = 10 ** rng.uniform(-7, 13.9)
        said = rng.choice([1, 1, -1]) * rng.choice([size, round(size, 3), int(size)])
        return rng.choice([said, said, rng.randrange(400) * 86400, True, 0])
    many = [rng.choice(["", str(rng.randrange(40))]) for _ in range(6)]
    days = "".join(one + of for one, of in zip(many[:3], "YMD", strict=False) if one)
    clock = "".join(one + of for one, of in zip(many[3:], "HMS", strict=True) if one)
    return rng.choice(
        [
            f"P{days}{clock and 'T'}{clock}",
            f"-PT{clock}",
            f"P{rng.randrange(9)}W",
            f"{rng.randrange(24):02}:{rng.randrange(60):02}:{rng.randrange(75):02}",
            f"PT{rng.randrange(9)}.{rng.randrange(10**7)}S",
            f"PT{clock}T",
            "an hour",
            "",
        ]
    )


def answered(does: Callable[[], Any]) -> dict[str, Any]:
    try:
        return {"is": does()}
    except ValueError as why:
        return {"why": str(why)}


def distinct(rng: random.Random, count: int, made: Callable[[], Any]) -> list[Any]:
    held: dict[str, Any] = {}
    for _ in range(count * 4):
        one = made()
        held.setdefault(json.dumps(one), one)
        if len(held) == count:
            break
    return list(held.values())


def table(rng: random.Random, count: int) -> dict[str, Any]:
    from hmz.coganchor import backends
    from hmz.coganchor._internal.model.agents import read_back, written
    from hmz.coganchor._internal.model.machines import respelled
    from hmz.daemon._internal.model import AgentSpecError, role_items, verses
    from hmz.daemon._internal.model.kinds import where
    from hmz.daemon.api.flows import _saved
    from hmz.runtime.envdriving.known import kinds
    from hmz.runtime.flowing.finding import _split
    from hmz.runtime.flowing.loading import parse
    from hmz.runtime.flowing.manifest import source
    from hmz.runtime.flowing.specs import fallbacks, parse_agents, parse_envs
    from hmz.runtime.flowing.spi import harness_of

    def ref(said: str) -> list[str | None]:
        read = parse(said)
        return [read.url, read.rev, read.where, read.sub]

    def envs(said: list[str]) -> list[Any]:
        return [
            [
                one.role,
                str(one.driver),
                one.provider,
                str(one.workdir),
                [where(on.driver, on.provider, on.workdir) for on in fallbacks(one)],
            ]
            for one in parse_envs(said)
        ]

    def agents(said: list[str]) -> list[Any]:
        return [
            [
                one.role,
                str(one.harness),
                one.provider,
                one.model,
                one.effort,
                one.cli,
                str(one),
            ]
            for one in parse_agents(said)
        ]

    def url(said: str, *, local: bool) -> None:
        source(said, local=local)

    def back(said: str) -> str | None:
        read = read_back(said, harness=backends.named)
        return None if read is None else written(read)

    def saved(driver: str, name: str) -> bool:
        return (driver, name) in {("ssh", "gpu"), ("docker", "local")}

    def lists(slots: Sequence[Sequence[str]], pool: Sequence[str]) -> list[Any]:
        def one() -> str:
            if rng.random() < 0.15:
                return spelled(rng, pool, 5)
            held = [slotted(rng, slots) for _ in range(rng.choice([1, 1, 1, 2]))]
            return rng.choice([",", ", "]).join(held)

        return distinct(
            rng, count, lambda: [one() for _ in range(rng.choice([1, 1, 2]))]
        )

    names = distinct(rng, count, lambda: spelled(rng, [*WORDS, *JOINS, "./", "@"], 5))
    there = ["official", "theirs", "local", "user", "a"]
    return {
        "settings": SETTINGS,
        "clis": {
            alias: [one.name, str(harness_of(one.name))]
            for one in backends.profiles()
            for alias in one.aliases
        },
        "drivers": {
            id_: [
                one.here_default,
                None if one.address is None else one.address.pattern,
            ]
            for id_, one in kinds().items()
        },
        "refs": [
            [one, answered(lambda one=one: ref(one))]
            for one in distinct(rng, count, lambda: spelled(rng, REFS, 5))
        ],
        "names": [
            [
                one,
                answered(lambda one=one: list(verses.split(one))),
                list(_split(one)),
                verses.renamed(one, there),
                verses.placed(one),
                verses.plain(one),
            ]
            for one in names
        ],
        "items": [
            [
                one,
                repeats,
                answered(
                    lambda one=one, repeats=repeats: role_items(
                        one, "-a", AgentSpecError, allow_duplicates=repeats
                    )
                ),
            ]
            for one in lists(AGENT, AGENTS)
            for repeats in [rng.random() < 0.5]
        ],
        "agents": [
            [one, answered(lambda one=one: agents(one))] for one in lists(AGENT, AGENTS)
        ],
        "envs": [
            [one, answered(lambda one=one: envs(one))] for one in lists(ENV, ENVS)
        ],
        "kept": [
            [one, back(one)]
            for one in distinct(
                rng,
                count,
                lambda: rng.choice(["", "", "\n"]).join(
                    [slotted(rng, AGENT[1:]), rng.choice(["", "", "x"])]
                ),
            )
        ],
        "urls": [
            [
                one,
                is_ref,
                answered(lambda one=one, is_ref=is_ref: url(one, local=is_ref)),
            ]
            for one in distinct(rng, count, lambda: spelled(rng, URLS, 6))
            for is_ref in [rng.random() < 0.5]
        ],
        "commands": [
            [one, answered(lambda one=one: shlex.split(one)).get("is")]
            for one in distinct(
                rng,
                count,
                lambda: spelled(rng, ["mine", "--acp", *JOINS, *JOINS, "é", "\n"], 9),
            )
        ],
        "budgets": [
            [one, _saved(one)]
            for one in distinct(
                rng,
                count,
                lambda: {
                    **({"duration": lasting(rng)} if rng.random() < 0.9 else {}),
                    **rng.choice([{}, {"cost": 1.5}, {"graceful": False}]),
                },
            )
        ],
        "respelled": [
            [one, respelled(one, saved)]
            for one in distinct(
                rng,
                count,
                lambda: slotted(rng, [ENV[1], [*ENV[2], "@gpu", "@ gpu "], ENV[3]]),
            )
        ],
    }


def main() -> None:
    at = Path(__file__).with_suffix(".json")
    said = argparse.ArgumentParser()
    said.add_argument(
        "--seed", type=int, default=random.SystemRandom().randrange(1 << 32)
    )
    said.add_argument("--count", type=int, default=400)
    said.add_argument("--out", type=Path, default=at)
    given = said.parse_args()
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as home:
        for name in ("CONFIG", "DATA", "STATE", "CACHE"):
            os.environ[f"XDG_{name}_HOME"] = f"{home}/{name.lower()}"
        os.environ["HOME"] = os.environ["TMPDIR"] = home
        os.environ.pop("XDG_RUNTIME_DIR", None)
        kept = Path(home, "config/hmz/settings.toml")
        kept.parent.mkdir(parents=True)
        kept.write_text(SETTINGS, encoding="utf-8")
        os.chdir(home)
        made = table(random.Random(given.seed), given.count)  # noqa: S311
        # Where the settings were is nobody's to know: the test says its own.
        rows = json.dumps({"seed": given.seed, **made}, ensure_ascii=False)
        rows = rows.replace(str(kept), "<settings>").replace("]], [", "]],\n[")
    given.out.write_text(rows + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
