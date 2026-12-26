"""Records what the Python daemon makes of random texts, paths and errors, as `words.txt`.

    <oracle>/.venv/bin/python packages/hmz-daemon/tests/differential/envs/record_words.py \
        --seed 1 --each 40 > packages/hmz-daemon/tests/differential/envs/words.txt

Each line is a JSON list of what was asked, what it was given and what it came to. The unit tests of
`src/envs/` ask the same.
"""

# ruff: noqa: SLF001 -- what is recorded is what the daemon makes of them within

from __future__ import annotations

import argparse
import json
import random
import shlex
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from hmz.flows import EnvError
from hmz.runtime.flowing import environing, environing_driver, environing_ssh

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

LETTERS = "aB9.-_/ '\"\\\n\t\x00\x7f\xa0é£日\u200b\U0001f600$~|"
PARTS = ["a", "b.c", "..", ".", "", "~", "é f", "private", "var", "tmp", "etc"]
NUMBERS = [1, 2, 5, 13, 17, 18, 20, 21, 28, 30, 32, 39, 40, 95, 104, 107, 110, 111, 113]


def text(rng: random.Random) -> str:
    many = rng.choice([0, 1, 3, 8, 30, 100, 130])
    letters = rng.choice([LETTERS, "abc-", LETTERS[:12]])
    return "".join(rng.choice(letters) for _ in range(many))


def words(rng: random.Random) -> list[str]:
    return [text(rng) for _ in range(rng.randrange(1, 5))]


def path(rng: random.Random) -> str:
    said = "/".join(rng.choice(PARTS) for _ in range(rng.randrange(1, 7)))
    return rng.choice(["", "/", "~/", "/"]) + said.lstrip("/")


def gpus(rng: random.Random) -> list[object]:
    lines = [
        rng.choice(
            [
                f"{n}, GPU-{rng.choice('abc')}{n}, {rng.randrange(5000)}",
                f"{n},GPU-a,[N/A]",
                "garbage",
                f"x, GPU-a{n}, 10",
                f" {n} , GPU-b , 7 , more",
            ]
        )
        for n in range(rng.randrange(5))
    ]
    named = ["0", "1", "2", "3", "GPU-a", "GPU-b1", "GPU-", "bogus", " 0 ", "", "-1"]
    chosen = ",".join(rng.choice(named) for _ in range(rng.randrange(1, 4)))
    return [lines, rng.choice([None, chosen, chosen])]


def tidied(workdir: str) -> list[object]:
    try:
        return [True, str(environing.tidy_workdir(PurePosixPath(workdir)))]
    except EnvError as error:
        return [False, str(error)]


def failed(rng: random.Random) -> list[object]:
    number = rng.choice(NUMBERS)
    flags = [rng.random() < 0.5 for _ in range(3)]
    return [number, *flags]


def failure(number: int, missing: bool, reported: bool, beneath: bool) -> list[str]:
    import os

    said = environing.env_error(
        OSError(number, os.strerror(number)),
        "could not do it",
        missing=missing,
        reported=reported,
        beneath=PurePosixPath("/w") if beneath else None,
    )
    return [type(said).__name__, str(said)]


def facts(rng: random.Random) -> list[object]:
    lines = [
        f"home={rng.choice(['/home/me', '/', '/h/', '/h/../k', 'relative', ''])}",
        f"state={rng.choice(['/home/me/.hmz', '', 'x', '/a/./b/..'])}",
        f"cpus={rng.choice(['8', '0', '-2', 'many', ''])}",
        f"memkb={rng.choice(['1024', 'x', ''])}",
        f"memory={rng.choice(['4096', 'x', ''])}",
        f"cuda={rng.choice(['0', '1', '', 'bogus'])}",
        f"gpu=0, GPU-a, {rng.randrange(200)}",
        "gpu=1, GPU-b, 50",
        f"git={rng.choice('01')}",
        "bash=1",
        "junk",
    ]
    kept = [one for one in lines if one.startswith("home=/") or rng.random() < 0.6]
    return ["\n".join(kept)]


def told(said: str) -> list[object]:
    try:
        read = environing_ssh.facts_of(said)
    except EnvError as error:
        return [False, type(error).__name__, str(error)]
    has = read.resources
    amounts = [has.cpu_count, has.memory, has.gpu_count, has.gpu_memory]
    return [True, str(read.home), str(read.state), amounts, dict(read.tools)]


def everything(rng: random.Random, each: int) -> Iterator[list[object]]:
    def asks(
        name: str, given: Callable[[], list[object]], does: Callable[..., object]
    ) -> None:
        for _ in range(each):
            args = given()
            made.append([name, args, does(*args)])

    made: list[list[object]] = []
    keeps = [32, 40]
    asks("repr", lambda: [text(rng)], repr)
    asks("joined", lambda: [words(rng)], shlex.join)
    asks("shown", lambda: [words(rng)], environing._shown)
    asks("script", lambda: [text(rng)], environing._shown)
    asks(
        "said",
        lambda: [rng.randrange(-3, 200), text(rng), text(rng)],
        environing._said,
    )
    asks(
        "general",
        lambda: [
            rng.choice(
                [
                    float(rng.randrange(100)),
                    rng.random(),
                    rng.random() * 10 ** rng.randrange(-8, 12),
                    0.0,
                    1e16,
                    float(rng.randrange(10**9)),
                ]
            )
        ],
        lambda number: f"{number:g}",
    )
    asks(
        "readable",
        lambda: [text(rng), rng.choice(keeps)],
        lambda said, keep: environing._readable(said, keep=keep),
    )
    asks("digest", lambda: [text(rng)], environing._digest)
    for name in ("clone_dir", "scratch_dir"):
        asks(
            name,
            lambda: [
                str(PurePosixPath("/s", path(rng))),
                "/" + path(rng).lstrip("/"),
                text(rng),
            ],
            lambda state, source, one, name=name: str(
                getattr(environing, name)(PurePosixPath(state), _tidy(source), one)
            ),
        )
    asks("tidy", lambda: [path(rng)], tidied)
    asks("gpus_of", lambda: gpus(rng), environing.gpus_of)
    asks("facts", lambda: facts(rng), told)
    asks("failure", lambda: failed(rng), failure)
    asks(
        "named",
        lambda: [rng.choice(["docker", "ssh"]), text(rng), text(rng)],
        lambda *said: environing_driver._named(*said)[: -len("-01234567")],
    )
    yield from made


def _tidy(source: str) -> PurePosixPath:
    return environing._normal(PurePosixPath(source))


def main() -> None:
    asks = argparse.ArgumentParser(description=__doc__)
    asks.add_argument("--seed", type=int, default=1)
    asks.add_argument("--each", type=int, default=40)
    asked = asks.parse_args()
    rng = random.Random(asked.seed)  # noqa: S311 -- a case is to be made again
    for one in everything(rng, asked.each):
        print(json.dumps(one))


if __name__ == "__main__":
    main()
