"""Whether a session is at work in what a rewind puts back, as git says it of a real repository."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import subprocess
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from hmz.runtime.doing import desk, rewinding
from hmz.runtime.flowing.environments import local_env

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator
    from pathlib import Path

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _git(at: Path, *args: str) -> None:
    said = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(at), *args]
    subprocess.run(said, check=True, capture_output=True)


@pytest.fixture
def loop() -> Iterator[asyncio.AbstractEventLoop]:
    made = asyncio.new_event_loop()
    thread = threading.Thread(target=made.run_forever, daemon=True)
    thread.start()
    try:
        yield made
    finally:
        made.call_soon_threadsafe(made.stop)
        thread.join(10)
        made.close()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository of one commit changed since, with others in and beside it."""
    at = tmp_path / "repo"
    (at / "packages" / "one").mkdir(parents=True)
    (at / "packages" / "one" / "kept.txt").write_text("as committed\n")
    (at / ".gitignore").write_text("vendored/\n")
    _git(tmp_path, "init", "-q", str(at))
    _git(at, "add", "-A")
    _git(at, "commit", "-qm", "first")
    for other in (
        "vendored/lib",
        "nested",
        "nested/vendored/tree",
        ".hmz/envs/tree",
        "../repository",
    ):
        (at / other).mkdir(parents=True)
        _git(at / other, "init", "-q")
    (tmp_path / "link").symlink_to(at / "packages")
    (at / "packages" / "one" / "kept.txt").write_text("worked on\n")
    return at


@dataclass(frozen=True)
class Held:
    driver: Any
    role: str = "repo"
    chain: str = "repo"
    parent: str | None = None
    declared: frozenset[type] = frozenset()


@dataclass
class Holding:
    loop: asyncio.AbstractEventLoop
    envs: list[Held]

    def held_envs(self) -> tuple[Held, ...]:
        return tuple(self.envs)


@pytest.fixture
def rewound(
    repo: Path, loop: asyncio.AbstractEventLoop
) -> Iterator[Callable[[Path | str], str]]:
    """Rewinds an environment in `packages/` of the repository, a session at work somewhere."""
    working: list[rewinding.Working] = []

    @contextlib.contextmanager
    def guard(on: rewinding.Machine) -> Generator[list[rewinding.Working]]:
        assert on == rewinding.Machine("local", "", "")
        yield working

    def nothing(*_: object) -> None:
        return None

    made = desk.Desk(post=nothing, record=nothing, guard=guard)
    driver = local_env(repo / "packages")
    (env,) = made.refresh(1, Holding(loop, [Held(driver)]), going=True)

    def rewinds(at: Path | str) -> str:
        working[:] = [
            rewinding.Working("elsewhere", "/"),
            rewinding.Working("coder", str(at)),
        ]
        try:
            made.asked("c1", "ada", "env.git.rewind", {"env": env["id"], "ref": "HEAD"})
        except desk.Refused as why:
            return str(why)
        return ""

    try:
        yield rewinds
    finally:
        asyncio.run_coroutine_threadsafe(driver.close(), loop).result(30)


@pytest.mark.parametrize(
    "at",
    [
        "packages",
        # The whole worktree is put back, above the environment's directory and below it.
        ".",
        "packages/one",
        "../link/one",
        # Cleaned away with everything in it, and one gone already.
        "nested",
        # Which goes with a repository around it, though it is ignored itself.
        "nested/vendored/tree",
        "packages/gone",
    ],
)
def test_a_session_at_work_in_the_worktree_put_back_refuses_the_rewind(
    at: str, repo: Path, rewound: Callable[[Path | str], str]
) -> None:
    assert rewound(f"{repo}/{at}") == "coder is working here; stop it first"
    assert (repo / "packages" / "one" / "kept.txt").read_text() == "worked on\n"


@pytest.mark.parametrize(
    "at", ["../repository", "vendored/lib", ".hmz/envs/tree", ".."]
)
def test_a_session_in_a_repository_a_rewind_leaves_be_is_in_nobodys_way(
    at: str, repo: Path, rewound: Callable[[Path | str], str]
) -> None:
    assert rewound(f"{repo}/{at}") == ""
    assert (repo / "packages" / "one" / "kept.txt").read_text() == "as committed\n"
    assert (repo / at).is_dir()


def test_a_session_in_the_home_directory_is_found_there(
    repo: Path,
    rewound: Callable[[Path | str], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOME", str(repo.parent))

    assert rewound("~/repo/packages/one") == "coder is working here; stop it first"
    assert rewound("~") == ""


def test_no_turn_begins_until_a_rewind_given_up_on_has_ended(
    repo: Path, loop: asyncio.AbstractEventLoop, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    goes = threading.Event()
    driver = local_env(repo)

    async def rewind(_driver: object, ref: str) -> None:
        goes.set()
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.5)
            said.append(f"{ref} killed")

    @contextlib.contextmanager
    def held(_on: rewinding.Machine) -> Generator[list[rewinding.Working]]:
        try:
            yield []
        finally:
            said.append("turns begin")

    def nothing(*_: object) -> None:
        return None

    monkeypatch.setattr(type(driver), "rewind", rewind)
    made = desk.Desk(post=nothing, record=nothing, guard=held)
    (env,) = made.refresh(1, Holding(loop, [Held(driver)]), going=True)

    def ends() -> None:
        assert goes.wait(30)
        made.refresh(1, Holding(loop, []), going=False)

    ending = threading.Thread(target=ends)
    ending.start()
    with pytest.raises(desk.Refused):
        made.asked("c1", "ada", "env.git.rewind", {"env": env["id"], "ref": "HEAD"})
    ending.join(30)

    assert said == ["HEAD killed", "turns begin"]


def test_nothing_is_rewound_where_git_does_not_say(
    repo: Path, rewound: Callable[[Path | str], str]
) -> None:
    (repo / ".git").rename(repo / "gone")

    assert rewound(repo).startswith(
        "whether elsewhere is working here cannot be told, so nothing is rewound: fatal: "
    )
