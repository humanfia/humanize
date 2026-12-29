"""What a frontend does in the environments a run holds: files, terminals and git."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import posixpath
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.flows import (
    BashEnvMixin,
    FilesEnvMixin,
    GitEnvMixin,
    ShellEnvMixin,
    TemporaryClonedDirEnvMixin,
)
from hmz.runtime import Host
from hmz.runtime.doing import desk, gitdesk, rewinding
from tests.support.daemon.doubles_hosting import (
    PATIENCE,
    Agent,
    Event,
    FakeRun,
    Session,
    Told,
    Workspace,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence
    from pathlib import Path

    from tests.support.daemon.doubles_hosting import Outworlders

#: Every capability a machine has, as a driver lists them: `RewindableEnvMixin` is not
#: among them, being served by the `GitEnvMixin` implementing it.
EVERYTHING = frozenset(
    {
        FilesEnvMixin,
        ShellEnvMixin,
        BashEnvMixin,
        GitEnvMixin,
        TemporaryClonedDirEnvMixin,
    }
)

#: What an env's id is, for the run's root and the copy derived from it.
ROOT = "1:local@/work"
COPY = "1:local@/work#temp_clone(t)"


# ------------------------------------------------------------------ doubles


def _answers(
    out: str, code: int = 0, err: str = ""
) -> Callable[[list[str]], tuple[int, str, str]]:
    """What every command run answers."""

    def answers(argv: list[str]) -> tuple[int, str, str]:
        del argv
        return code, out, err

    return answers


@dataclass(frozen=True)
class Placement:
    driver: str = "local"
    provider: str = ""
    workdir: PurePosixPath = field(default_factory=lambda: PurePosixPath("/work"))
    machine: Any = None
    env: str = "repo"


@dataclass(frozen=True)
class Stat:
    name: str
    kind: str
    size: int
    mtime: float
    target: str | None = None


class FakePty:
    """A shell on a terminal: echoes what is typed, prints what a test has it print."""

    def __init__(self, cols: int, rows: int) -> None:
        self.size = (cols, rows)
        self.out: asyncio.Queue[bytes] = asyncio.Queue()
        self.typed: list[bytes] = []
        self.reads = 0
        self.killed = False
        self.status = 0
        self.loop: asyncio.AbstractEventLoop | None = None

    def prints(self, data: bytes) -> None:
        assert self.loop is not None
        self.loop.call_soon_threadsafe(self.out.put_nowait, data)

    async def read(self) -> bytes:
        self.reads += 1
        return await self.out.get()

    async def write(self, data: bytes) -> None:
        self.typed.append(data)
        self.out.put_nowait(data)

    async def resize(self, cols: int, rows: int) -> None:
        self.size = (cols, rows)

    async def wait(self) -> int:
        return self.status

    async def kill(self) -> None:
        self.killed = True
        self.status = 137
        self.out.put_nowait(b"")


class Plain:
    """A driver with no files to browse and no terminal: reading, writing and exec alone."""

    driver = "local"
    provider = ""
    available = True
    cpu_count = 4
    memory = 8 << 30
    gpu_count = 0
    gpu_memory = 0

    def __init__(
        self,
        workdir: str = "/work",
        capabilities: frozenset[type] = EVERYTHING,
        files: dict[str, bytes] | None = None,
        answers: Callable[[list[str]], tuple[int, str, str]] | None = None,
    ) -> None:
        self.workdir = PurePosixPath(workdir)
        self.capabilities = capabilities
        self.files = dict(files or {})
        self.mtimes = dict.fromkeys(self.files, 1.0)
        self.dirs: set[str] = set()
        self.links: dict[str, str] = {}
        self.reads = 0
        self.ran: list[list[str]] = []
        self.answers = answers or _answers("/bin/zsh")

    def placement(self) -> Placement:
        return Placement(self.driver, self.provider, self.workdir)

    def at(self, path: str) -> str:
        return posixpath.normpath(posixpath.join(str(self.workdir), path))

    def through(self, path: str) -> str:
        """Where a path leads, every link on the way followed."""
        at = self.at(path)
        while at in self.links:
            at = self.at(posixpath.join(posixpath.dirname(at), self.links[at]))
        return at

    async def read(self, path: str) -> bytes:
        self.reads += 1
        try:
            return self.files[self.through(path)]
        except KeyError:
            raise FileNotFoundError(path) from None

    async def write(self, path: str, data: bytes) -> None:
        at = self.through(path)
        self.files[at] = data
        self.mtimes[at] = self.mtimes.get(at, 1.0) + 1

    async def exec(
        self,
        argv: Sequence[str] | str,
        *,
        timeout: float,  # noqa: ASYNC109 -- the driver's
    ) -> tuple[int, str, str]:
        del timeout
        self.ran.append(list(argv))
        return self.answers(list(argv))


class Box(Plain):
    """A driver with every panel's methods: files, a terminal and snapshots."""

    def __init__(self, *args: Any, **said: Any) -> None:
        super().__init__(*args, **said)
        self.ptys: list[FakePty] = []
        self.started: list[list[str] | None] = []
        self.refs = ["refs/hmz/snapshots/a"]
        self.rewound: list[str] = []
        #: Said as a rewind begins, and what it then waits for before it is done.
        self.rewinding = threading.Event()
        self.goes_on = threading.Event()
        self.goes_on.set()

    def _kind(self, at: str) -> str | None:
        if at in self.files:
            return "file"
        if at in self.dirs or any(one.startswith(f"{at}/") for one in self.files):
            return "dir"
        return None

    async def list(self, path: str) -> list[Stat]:
        at = self.at(path)
        if self._kind(at) != "dir":
            raise FileNotFoundError(path)
        names = {
            one[len(at) + 1 :].split("/")[0]
            for one in (*self.files, *self.dirs)
            if one.startswith(f"{at}/")
        }
        return [await self.stat(posixpath.join(at, name)) for name in names]

    async def stat(self, path: str) -> Stat:
        at = self.at(path)
        if at in self.links:
            # As `lstat` says a link: its own time, and the length of where it points.
            target = self.links[at]
            return Stat(posixpath.basename(at), "link", len(target), 5.0, target)
        kind = self._kind(at)
        if kind is None:
            raise FileNotFoundError(path)
        data = self.files.get(at, b"")
        return Stat(posixpath.basename(at), kind, len(data), self.mtimes.get(at, 1.0))

    async def mkdir(self, path: str) -> None:
        self.dirs.add(self.at(path))

    async def rename(self, path: str, to: str) -> None:
        at = self.at(path)
        if at not in self.files:
            raise FileNotFoundError(path)
        self.files[self.at(to)] = self.files.pop(at)

    async def remove(self, path: str) -> None:
        at = self.at(path)
        if self._kind(at) is None:
            raise FileNotFoundError(path)
        for one in [one for one in self.files if one == at or one.startswith(f"{at}/")]:
            del self.files[one]

    async def pty(self, argv: Sequence[str] | None, *, cols: int, rows: int) -> FakePty:
        made = FakePty(cols, rows)
        made.loop = asyncio.get_running_loop()
        self.started.append(None if argv is None else list(argv))
        self.ptys.append(made)
        return made

    async def snapshots(self) -> list[str]:
        return list(self.refs)

    async def rewind(self, ref: str) -> None:
        self.rewinding.set()
        assert await asyncio.to_thread(self.goes_on.wait, PATIENCE)
        self.rewound.append(ref)


@dataclass(frozen=True)
class Held:
    role: str
    chain: str
    parent: str | None
    driver: Any
    declared: frozenset[type] = frozenset()


@dataclass
class Holding:
    """A run's engine, as far as its environments go."""

    loop: asyncio.AbstractEventLoop
    envs: list[Held] = field(default_factory=list[Held])

    def held_envs(self) -> tuple[Held, ...]:
        return tuple(self.envs)


@pytest.fixture
def loop() -> Iterator[asyncio.AbstractEventLoop]:
    """The run's loop, on a thread of its own as a run's is."""
    made = asyncio.new_event_loop()
    thread = threading.Thread(target=made.run_forever, daemon=True)
    thread.start()
    try:
        yield made
    finally:

        async def ends() -> None:
            mine = asyncio.current_task()
            going = [one for one in asyncio.all_tasks() if one is not mine]
            for one in going:
                one.cancel()
            await asyncio.gather(*going, return_exceptions=True)

        asyncio.run_coroutine_threadsafe(ends(), made).result(PATIENCE)
        made.call_soon_threadsafe(made.stop)
        thread.join(PATIENCE)
        made.close()


@pytest.fixture
def box() -> Box:
    return Box(
        files={
            "/work/a.txt": b"hello\n",
            "/work/src/main.py": b"print(1)\n",
            "/work/z.bin": bytes(range(256)),
        }
    )


@pytest.fixture
def holding(loop: asyncio.AbstractEventLoop, box: Box) -> Holding:
    return Holding(
        loop, [Held("repo", "local@/work", None, box, frozenset({GitEnvMixin}))]
    )


@pytest.fixture
def host(
    tmp_path: Path, outworlders: Outworlders, holding: Holding
) -> Iterator[tuple[Host, Workspace]]:
    del outworlders
    where = Workspace(tmp_path)
    where.next_run = FakeRun(envs=holding)
    made = Host(cast("Any", where))
    try:
        yield made, where
    finally:
        made.close()
        for one in where.runs:
            one.released.set()


@pytest.fixture
def outworlders(monkeypatch: pytest.MonkeyPatch) -> Any:
    from hmz.runtime import flowing
    from tests.support.daemon.doubles_hosting import Outworlders

    made = Outworlders()
    monkeypatch.setattr(flowing, "open_outworlder", made, raising=False)
    return made


def _going(host: tuple[Host, Workspace], name: str = "alice") -> tuple[Told, FakeRun]:
    made, where = host
    told = Told(made, name)
    assert told.asks("start", flow="ralph", task="fix it")["ok"]
    run = where.runs[-1]
    assert run.going.wait(PATIENCE)
    told.waits(lambda one: one["type"] == "envs" and bool(one["envs"]))
    return told, run


def _ok(said: dict[str, Any]) -> dict[str, Any]:
    assert said.get("ok") is True, said
    return said


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _envs(told: Told, what: Callable[[list[dict[str, Any]]], bool]) -> list[Any]:
    """The environments as last said, once they are as `what` wants them."""

    def latest() -> list[Any]:
        said = [one["envs"] for one in told.snapshot() if one["type"] == "envs"]
        return said[-1] if said else []

    _until(lambda: what(latest()))
    return latest()


def _until(what: Callable[[], bool]) -> None:
    deadline = time.monotonic() + PATIENCE
    while not what():
        assert time.monotonic() < deadline, "it never happened"
        time.sleep(0.01)


# ------------------------------------------------------------------ the catalog


def test_the_envs_a_run_holds_are_listed_as_they_come_and_go(
    host: tuple[Host, Workspace], holding: Holding, box: Box
) -> None:
    alice = Told(host[0], "alice")
    kinds = [one["type"] for one in alice.snapshot() if one["type"] != "live"]
    assert kinds.index("envs") == kinds.index("board") + 1
    assert alice.told("envs")["envs"] == []
    alice, run = _going(host, "bob")

    (env,) = _envs(alice, bool)
    assert env == {
        "id": ROOT,
        "role": "repo",
        "chain": "repo",
        "parent": None,
        "run": 1,
        "driver": "local",
        "provider": "",
        "workdir": "/work",
        "available": True,
        "open": True,
        "caps": ["files", "shell", "bash", "git", "rewind", "temp_clone"],
        "declared": ["git", "rewind"],
        "facts": {"cpu": 4, "memory": 8 << 30, "gpu_count": 0, "gpu_memory": 0},
    }

    copy = Box(workdir="/tmp/t")
    holding.envs.append(Held("repo", "local@/work#temp_clone(t)", "local@/work", copy))
    derived = _envs(alice, lambda envs: len(envs) == 2)[1]
    assert (derived["id"], derived["parent"]) == (COPY, ROOT)
    # Labelled by its role and what derived it, not by where its root is.
    assert derived["chain"] == "repo#temp_clone(t)"

    # Destroyed under the run: no longer listed, and nothing more is done in it.
    del holding.envs[1]
    _envs(alice, lambda envs: len(envs) == 1)
    assert alice.asks("env.list", env=COPY, path="") == {
        "ok": False,
        "why": f"There is no environment {COPY}.",
    }

    run.released.set()
    (closed,) = _envs(alice, lambda envs: bool(envs) and not envs[0]["open"])
    assert (closed["id"], closed["available"]) == (ROOT, False)
    assert alice.asks("env.list", env=ROOT, path="") == {
        "ok": False,
        "why": "That environment has closed.",
    }
    del box


def test_the_workspace_is_labelled_by_the_role_that_takes_it(
    host: tuple[Host, Workspace], holding: Holding, box: Box
) -> None:
    holding.envs[:] = [Held("workspace", "local@/work#1", None, box)]
    alice, _ = _going(host)
    (env,) = _envs(alice, bool)
    assert (env["id"], env["role"], env["chain"]) == (
        "1:local@/work#1",
        "workspace",
        "workspace",
    )

    holding.envs[:] = [
        Held("repo", "local@/work#1", None, box),
        Held("repo", "local@/work#1#subdir(s)", "local@/work#1", Box(workdir="/s")),
    ]
    root, sub = _envs(alice, lambda envs: len(envs) == 2)
    assert (root["id"], root["role"], root["chain"]) == (
        "1:local@/work#1",
        "repo",
        "repo",
    )
    assert sub["chain"] == "repo#subdir(s)"


def test_envs_sharing_a_chain_are_each_listed_under_an_id_of_their_own(
    host: tuple[Host, Workspace], holding: Holding
) -> None:
    alice, _ = _going(host)
    chain = "local@/work#worktree(,)"
    one = Box(workdir="/trees/1", files={"/trees/1/one.txt": b""})
    two = Box(workdir="/trees/2", files={"/trees/2/two.txt": b""})
    holding.envs.append(Held("repo", chain, "local@/work", one))
    holding.envs.append(Held("repo", chain, "local@/work", two))

    listed = _envs(alice, lambda envs: len(envs) == 3)
    assert [env["workdir"] for env in listed] == ["/work", "/trees/1", "/trees/2"]
    assert [env["chain"] for env in listed[1:]] == ["repo#worktree(,)"] * 2
    assert [env["parent"] for env in listed[1:]] == [ROOT, ROOT]
    first, second = (env["id"] for env in listed[1:])
    assert len({ROOT, first, second}) == 3
    for env, name in ((first, "one.txt"), (second, "two.txt")):
        entries = _ok(alice.asks("env.list", env=env, path=""))["entries"]
        assert [entry["name"] for entry in entries] == [name]

    # Each keeps its id while it is held, whatever becomes of the other.
    del holding.envs[1]
    (_, left) = _envs(alice, lambda envs: len(envs) == 2)
    assert (left["id"], left["workdir"]) == (second, "/trees/2")


def test_an_env_nobody_listed_is_refused(host: tuple[Host, Workspace]) -> None:
    alice, _ = _going(host)

    assert alice.asks("env.read", env="9:nowhere", path="a") == {
        "ok": False,
        "why": "There is no environment 9:nowhere.",
    }


# ------------------------------------------------------------------ files


def test_a_directory_is_listed_dirs_first_and_a_file_stated(
    host: tuple[Host, Workspace],
) -> None:
    alice, _ = _going(host)

    listed = _ok(alice.asks("env.list", env=ROOT, path=""))
    assert listed["path"] == "/work"
    assert [(one["name"], one["kind"]) for one in listed["entries"]] == [
        ("src", "dir"),
        ("a.txt", "file"),
        ("z.bin", "file"),
    ]
    stated = _ok(alice.asks("env.stat", env=ROOT, path="src/main.py"))
    assert (stated["path"], stated["name"], stated["kind"], stated["size"]) == (
        "/work/src/main.py",
        "main.py",
        "file",
        9,
    )
    assert alice.asks("env.stat", env=ROOT, path="nope") == {
        "ok": False,
        "why": "No such file: nope",
    }


class Homely(Box):
    """A driver whose workdir is under a home that only its machine knows."""

    def at(self, path: str) -> str:
        at = path if path.startswith("~") else posixpath.join(str(self.workdir), path)
        return posixpath.normpath(f"/home/me{at[1:]}" if at.startswith("~") else at)

    async def absolute(self, path: str) -> str:
        return self.at(path)


def test_a_path_under_a_home_is_answered_as_an_absolute_one(
    host: tuple[Host, Workspace], holding: Holding
) -> None:
    homely = Homely("~/proj", files={"/home/me/proj/src/a.py": b"x = 1\n"})
    holding.envs[0] = Held("repo", "ssh@box/~/proj", None, homely)
    alice, _ = _going(host)
    (env,) = _envs(alice, bool)
    assert env["workdir"] == "~/proj"

    listed = _ok(alice.asks("env.list", env=env["id"], path=env["workdir"]))
    assert listed["path"] == "/home/me/proj"
    assert [one["name"] for one in listed["entries"]] == ["src"]
    stated = _ok(alice.asks("env.stat", env=env["id"], path="src/a.py"))
    assert stated["path"] == "/home/me/proj/src/a.py"
    above = _ok(alice.asks("env.stat", env=env["id"], path="~/../me/proj/src"))
    assert above["path"] == "/home/me/proj/src"
    assert _ok(alice.asks("env.list", env=env["id"], path="../.."))["path"] == "/home"
    under = posixpath.join(listed["path"], "src")
    assert _ok(alice.asks("env.list", env=env["id"], path=under))["path"] == under


def test_a_file_is_read_in_chunks_reading_it_once(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, _ = _going(host)
    whole = bytes(range(256))

    first = _ok(alice.asks("env.read", env=ROOT, path="z.bin", length=100))
    rest = _ok(alice.asks("env.read", env=ROOT, path="z.bin", offset=100))

    assert base64.b64decode(first["data"]) + base64.b64decode(rest["data"]) == whole
    assert (first["eof"], rest["eof"]) == (False, True)
    assert first["etag"] == rest["etag"] == hashlib.sha256(whole).hexdigest()
    assert first["size"] == 256
    assert box.reads == 1


def test_a_write_goes_only_where_the_file_is_as_it_was_read(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, _ = _going(host)
    etag = _ok(alice.asks("env.read", env=ROOT, path="a.txt"))["etag"]

    wrote = _ok(
        alice.asks("env.write", env=ROOT, path="a.txt", data=_b64(b"hi"), if_match=etag)
    )
    assert wrote["etag"] == hashlib.sha256(b"hi").hexdigest()
    assert wrote["size"] == 2
    assert box.files["/work/a.txt"] == b"hi"
    # The etag read before is stale now.
    assert alice.asks(
        "env.write", env=ROOT, path="a.txt", data=_b64(b"x"), if_match=etag
    ) == {"ok": False, "why": "a.txt changed since you read it."}
    # "" makes a file only where there is none.
    assert not alice.asks(
        "env.write", env=ROOT, path="a.txt", data=_b64(b"x"), if_match=""
    )["ok"]
    _ok(alice.asks("env.write", env=ROOT, path="new.txt", data=_b64(b"n"), if_match=""))
    # None writes whatever is there.
    _ok(alice.asks("env.write", env=ROOT, path="a.txt", data=_b64(b"y"), if_match=None))
    assert box.files["/work/a.txt"] == b"y"
    used = alice.told("env_used", what="wrote", path="new.txt")
    assert (used["run"], used["env"], used["by"]) == (1, ROOT, "alice")
    # And what is read after is the file as it is now, not as it was kept.
    assert base64.b64decode(
        _ok(alice.asks("env.read", env=ROOT, path="a.txt"))["data"]
    ) == (b"y")


def test_a_file_read_or_written_through_a_link_is_answered_as_itself(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, _ = _going(host)
    box.links["/work/src/link.bin"] = "../z.bin"
    box.links["/work/again.bin"] = "src/link.bin"

    # The link is stated as the link it is.
    stated = _ok(alice.asks("env.stat", env=ROOT, path="again.bin"))
    assert (stated["kind"], stated["size"], stated["mtime"], stated["target"]) == (
        "link",
        12,
        5.0,
        "src/link.bin",
    )
    # What is read through it is the file, with the file's own size and time.
    first = _ok(alice.asks("env.read", env=ROOT, path="again.bin", length=100))
    rest = _ok(alice.asks("env.read", env=ROOT, path="again.bin", offset=100))
    assert (first["size"], first["mtime"]) == (256, 1.0)
    assert (rest["size"], rest["mtime"], rest["eof"]) == (256, 1.0, True)
    assert box.reads == 1
    # And so is what is written through it.
    wrote = _ok(
        alice.asks(
            "env.write",
            env=ROOT,
            path="again.bin",
            data=_b64(b"hi"),
            if_match=first["etag"],
        )
    )
    assert (wrote["size"], wrote["mtime"]) == (2, 2.0)
    assert box.files["/work/z.bin"] == b"hi"
    # The file changed where it is, is read again through the link.
    box.files["/work/z.bin"] = b"yo"
    box.mtimes["/work/z.bin"] = 3.0
    read = _ok(alice.asks("env.read", env=ROOT, path="again.bin"))
    assert (base64.b64decode(read["data"]), read["mtime"]) == (b"yo", 3.0)
    # A link to nothing is no file.
    box.links["/work/lost"] = "nowhere"
    assert alice.asks("env.read", env=ROOT, path="lost") == {
        "ok": False,
        "why": "No such file: lost",
    }


def test_files_are_made_renamed_and_removed_and_each_is_written_down(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, _ = _going(host)

    _ok(alice.asks("env.mkdir", env=ROOT, path="docs/deep"))
    _ok(alice.asks("env.rename", env=ROOT, path="a.txt", to="b.txt"))
    _ok(alice.asks("env.remove", env=ROOT, path="src"))

    assert "/work/docs/deep" in box.dirs
    assert set(box.files) == {"/work/b.txt", "/work/z.bin"}
    for what, path in (("made", "docs/deep"), ("renamed", "a.txt"), ("removed", "src")):
        alice.told("env_used", what=what, path=path)
    assert alice.asks("env.remove", env=ROOT, path="gone") == {
        "ok": False,
        "why": "No such file: gone",
    }


@pytest.mark.parametrize(
    ("capabilities", "plain", "why"),
    [
        (EVERYTHING - {FilesEnvMixin}, False, "repo: this environment has no files."),
        (EVERYTHING, True, "repo: this environment has no files."),
    ],
)
def test_an_env_without_files_is_refused_them(
    host: tuple[Host, Workspace],
    holding: Holding,
    capabilities: frozenset[type],
    plain: bool,
    why: str,
) -> None:
    holding.envs[0] = Held(
        "repo",
        "local@/work",
        None,
        (Plain if plain else Box)(capabilities=capabilities),
    )
    alice, _ = _going(host)

    assert alice.asks("env.list", env=ROOT, path="") == {"ok": False, "why": why}


def test_quick_open_lists_what_find_printed(
    host: tuple[Host, Workspace], box: Box
) -> None:
    box.answers = _answers("a.txt\0src/main.py\0./c\0a.txt\0")
    alice, _ = _going(host)

    found = _ok(alice.asks("env.find", env=ROOT))
    assert found == {
        "ok": True,
        "paths": ["a.txt", "src/main.py", "c"],
        "truncated": False,
    }
    assert _ok(alice.asks("env.find", env=ROOT, limit=2))["truncated"] is True
    assert box.ran[-1][:2] == ["/bin/sh", "-c"]


def test_quick_open_walks_an_env_with_no_shell(
    host: tuple[Host, Workspace], holding: Holding
) -> None:
    holding.envs[0] = Held(
        "repo",
        "local@/work",
        None,
        Box(
            capabilities=frozenset({FilesEnvMixin}),
            files={"/work/a": b"", "/work/d/b": b"", "/work/.git/x": b""},
        ),
    )
    alice, _ = _going(host)

    assert sorted(_ok(alice.asks("env.find", env=ROOT))["paths"]) == ["a", "d/b"]


def test_a_search_reads_what_rg_said(host: tuple[Host, Workspace], box: Box) -> None:
    lines = [
        {"type": "begin", "data": {"path": {"text": "./src/main.py"}}},
        {
            "type": "match",
            "data": {
                "path": {"text": "./src/main.py"},
                "lines": {"text": "é print(1)\n"},
                "line_number": 3,
                "submatches": [{"start": 3, "end": 8}],
            },
        },
        {
            "type": "match",
            "data": {
                "path": {"bytes": _b64(b"odd\xff")},
                "lines": {"bytes": _b64(b"print\xff\n")},
                "line_number": 1,
                "submatches": [{"start": 0, "end": 5}],
            },
        },
    ]
    box.answers = _answers("rg\n" + "\n".join(json.dumps(one) for one in lines))
    alice, _ = _going(host)

    said = _ok(alice.asks("env.search", env=ROOT, query="print", glob="*.py"))
    assert said["matches"][0] == {
        "path": "src/main.py",
        "line": 3,
        "column": 3,
        "text": "é print(1)",
    }
    assert said["matches"][1]["path"] == "odd�"
    assert said["truncated"] is False
    assert box.ran[-1][4:8] == ["print", "F", "i", "*.py"]
    assert _ok(alice.asks("env.search", env=ROOT, query="print", limit=1))["truncated"]


def test_a_search_reads_what_grep_said(host: tuple[Host, Workspace], box: Box) -> None:
    box.answers = _answers("grep\n./a.txt:2:say Hello\nnoise\n")
    alice, _ = _going(host)

    said = _ok(alice.asks("env.search", env=ROOT, query="hel+o", regex=True))
    assert said["matches"] == [
        {"path": "a.txt", "line": 2, "column": 5, "text": "say Hello"}
    ]
    assert box.ran[-1][5:7] == ["E", "i"]


@pytest.mark.parametrize(
    ("err", "why"),
    [
        (
            "rg: regex parse error:\n    (\n    ^\nerror: unclosed group\n",
            "error: unclosed group",
        ),
        (
            (
                "rg: regex parse error:\n    (?=a)\n    ^^^\n"
                "error: look-around is not supported\n\n"
                "Consider enabling PCRE2 with the --pcre2 flag, which can handle\n"
                "backreferences and look-around.\n"
            ),
            "error: look-around is not supported",
        ),
        ("", "the search failed"),
    ],
)
def test_a_search_the_tool_cannot_read_is_refused_in_its_words(
    host: tuple[Host, Workspace], box: Box, err: str, why: str
) -> None:
    box.answers = _answers("rg\n", 2, err)
    alice, _ = _going(host)

    assert alice.asks("env.search", env=ROOT, query="(", regex=True) == {
        "ok": False,
        "why": why,
    }


def test_a_search_reads_a_path_with_a_colon_from_grep(
    host: tuple[Host, Workspace], box: Box
) -> None:
    box.answers = _answers(
        "grep\n"
        "./a:12:b.txt\x003:the needle\n"  # grep --null
        "sub/b:c.txt\x001\x00x needle: 1:2\n"  # git grep -z
        "sub/b:c.txt:1:x needle\n"  # a grep that cannot end a name with a NUL
    )
    alice, _ = _going(host)

    assert _ok(alice.asks("env.search", env=ROOT, query="needle"))["matches"] == [
        {"path": "a:12:b.txt", "line": 3, "column": 5, "text": "the needle"},
        {"path": "sub/b:c.txt", "line": 1, "column": 3, "text": "x needle: 1:2"},
        {"path": "sub/b:c.txt", "line": 1, "column": 3, "text": "x needle"},
    ]


# ------------------------------------------------------------------ terminals


def _term(said: list[dict[str, Any]], term: str) -> bytes:
    return b"".join(
        base64.b64decode(one["data"])
        for one in said
        if one["type"] == "term" and one["term"] == term
    )


def test_a_terminal_is_shown_to_whoever_opened_it_and_whoever_reattaches(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, _ = _going(host)
    bob = Told(host[0], "bob")

    opened = _ok(alice.asks("env.term.open", env=ROOT, cols=100, rows=30))
    term = opened["term"]
    assert (opened["shell"], opened["replay"]) == (None, "")
    assert box.started == [None]
    assert box.ptys[0].size == (100, 30)
    alice.told("env_used", what="opened a terminal", env=ROOT)

    _ok(alice.asks("env.term.input", term=term, data=_b64(b"ls\r")))
    _until(lambda: _term(alice.snapshot(), term) == b"ls\r")
    assert _term(bob.snapshot(), term) == b""

    again = _ok(bob.asks("env.term.open", env=ROOT, cols=80, rows=24, term=term))
    assert base64.b64decode(again["replay"]) == b"ls\r"
    assert box.ptys[0].size == (80, 24)
    box.ptys[0].prints(b"both")
    _until(lambda: _term(bob.snapshot(), term) == b"both")
    _until(lambda: _term(alice.snapshot(), term) == b"ls\rboth")

    _ok(alice.asks("env.term.resize", term=term, cols=120, rows=40))
    assert box.ptys[0].size == (120, 40)
    assert _ok(alice.asks("env.term.list", env=ROOT))["terms"] == [
        {
            "term": term,
            "env": ROOT,
            "title": "shell",
            "cols": 120,
            "rows": 40,
            "alive": True,
        }
    ]

    _ok(alice.asks("env.term.close", term=term))
    assert box.ptys[0].killed
    alice.told("term_exit", term=term, status=137)
    bob.told("term_exit", term=term, status=137)
    assert alice.asks("env.term.input", term=term, data="") == {
        "ok": False,
        "why": f"There is no terminal {term}.",
    }


def test_a_terminal_is_not_read_while_nobody_has_room_for_more(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, _ = _going(host)
    term = _ok(alice.asks("env.term.open", env=ROOT, cols=80, rows=24))["term"]
    pty = box.ptys[0]
    piece = b"x" * (128 << 10)
    total = 24 * len(piece)
    for _ in range(24):
        pty.prints(piece)

    _until(lambda: len(_term(alice.snapshot(), term)) >= desk.CREDIT)
    time.sleep(0.2)
    reads = pty.reads
    got = len(_term(alice.snapshot(), term))
    assert got <= desk.CREDIT + len(piece)
    assert all(
        len(base64.b64decode(one["data"])) <= desk.CHUNK
        for one in alice.snapshot()
        if one["type"] == "term"
    )
    time.sleep(0.2)
    assert pty.reads == reads, "the pty was read with nobody to send it to"

    acked = 0
    while acked < total:
        _ok(alice.asks("env.term.ack", term=term, bytes=got - acked))
        acked = got
        _until(
            lambda acked=acked: (
                len(_term(alice.snapshot(), term)) > acked or acked == total
            )
        )
        time.sleep(0.05)
        got = len(_term(alice.snapshot(), term))
        assert got - acked <= desk.CREDIT + len(piece)
    assert got == total


def _flooded(alice: Told, box: Box) -> str:
    """A terminal that has printed more than its only viewer has room for, so is not read."""
    term = _ok(alice.asks("env.term.open", env=ROOT, cols=80, rows=24))["term"]
    pty = box.ptys[0]
    for _ in range(24):
        pty.prints(b"x" * (128 << 10))
    _until(lambda: len(_term(alice.snapshot(), term)) >= desk.CREDIT)
    time.sleep(0.2)
    reads = pty.reads
    time.sleep(0.2)
    assert pty.reads == reads
    return term


def test_a_terminal_closed_while_nobody_has_room_for_more_is_said_to_have_ended(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, _ = _going(host)
    term = _flooded(alice, box)

    _ok(alice.asks("env.term.close", term=term))

    assert box.ptys[0].killed
    alice.told("term_exit", term=term, status=137)


def test_a_terminal_whose_env_closed_while_nobody_has_room_for_more_is_read_out(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, run = _going(host)
    term = _flooded(alice, box)
    pty = box.ptys[0]

    run.released.set()

    alice.told("term_exit", term=term)
    _until(lambda: pty.killed and pty.out.empty())


def test_a_terminal_outlives_its_viewer_keeping_what_it_printed(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, _ = _going(host)
    term = _ok(alice.asks("env.term.open", env=ROOT, cols=80, rows=24))["term"]
    _ok(alice.asks("detach"))

    box.ptys[0].prints(b"x" * (desk.SCROLLBACK + 10))
    box.ptys[0].prints(b"end")
    bob = Told(host[0], "bob")
    _until(lambda: _ok(bob.asks("env.term.list", env=ROOT))["terms"] != [])

    def replayed() -> bytes:
        said = _ok(bob.asks("env.term.open", env=ROOT, cols=80, rows=24, term=term))
        return base64.b64decode(said["replay"])

    _until(lambda: replayed().endswith(b"end"))
    assert len(replayed()) == desk.SCROLLBACK


def test_a_terminal_nobody_watches_is_taken_away(
    host: tuple[Host, Workspace], box: Box, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desk, "IDLE", 0.0)
    alice, _ = _going(host)
    _ok(alice.asks("env.term.open", env=ROOT, cols=80, rows=24))
    bob = Told(host[0], "bob")

    alice.host.detach(alice.client)

    _until(lambda: box.ptys[0].killed)
    assert _ok(bob.asks("env.term.list", env=ROOT))["terms"] == []


def test_a_terminal_dies_with_its_env(host: tuple[Host, Workspace], box: Box) -> None:
    alice, run = _going(host)
    term = _ok(alice.asks("env.term.open", env=ROOT, cols=80, rows=24))["term"]

    run.released.set()

    alice.told("term_exit", term=term)
    _until(lambda: box.ptys[0].killed)
    assert not alice.asks("env.term.list", env=ROOT)["ok"]


def test_a_terminal_needs_a_shell(
    host: tuple[Host, Workspace], holding: Holding
) -> None:
    holding.envs[0] = Held(
        "repo",
        "local@/work",
        None,
        Box(capabilities=EVERYTHING - {ShellEnvMixin, BashEnvMixin}),
    )
    alice, _ = _going(host)

    assert alice.asks("env.term.open", env=ROOT, cols=80, rows=24) == {
        "ok": False,
        "why": "repo: this environment has no shell.",
    }
    assert alice.asks("env.term.open", env=ROOT, cols=80, rows=24, term="t9") == {
        "ok": False,
        "why": "repo: this environment has no shell.",
    }


# ------------------------------------------------------------------ git


STATUS = (
    "# branch.oid 1234\0"
    "# branch.head main\0"
    "# branch.upstream origin/main\0"
    "# branch.ab +2 -1\0"
    "1 .M N... 100644 100644 100644 aa bb a file.txt\0"
    "2 R. N... 100644 100644 100644 aa bb R100 new name.txt\0"
    "old name.txt\0"
    "u UU N... 100644 100644 100644 100644 aa bb cc both.txt\0"
    "? fresh.txt\0"
    "! ignored.txt\0"
)


def test_porcelain_v2_is_read_whole() -> None:
    said = gitdesk.parse_status(STATUS, "/work")

    assert {key: said[key] for key in said if key != "files"} == {
        "root": "/work",
        "branch": "main",
        "head": "1234",
        "upstream": "origin/main",
        "ahead": 2,
        "behind": 1,
    }
    assert said["files"] == [
        {"path": "a file.txt", "index": ".", "worktree": "M", "state": "changed"},
        {
            "path": "new name.txt",
            "orig": "old name.txt",
            "index": "R",
            "worktree": ".",
            "state": "changed",
        },
        {"path": "both.txt", "index": "U", "worktree": "U", "state": "conflict"},
        {"path": "fresh.txt", "index": "?", "worktree": "?", "state": "untracked"},
    ]
    fresh = gitdesk.parse_status(
        "# branch.oid (initial)\0# branch.head (detached)\0", "/w"
    )
    assert (fresh["head"], fresh["branch"], fresh["upstream"]) == (None, None, None)


def test_a_log_and_renames_are_read() -> None:
    assert gitdesk.parse_log(
        "abc\x1fp1 p2\x1fAda\x1f2026-01-01T00:00:00Z\x1ffix\0"
    ) == [
        {
            "hash": "abc",
            "parents": ["p1", "p2"],
            "author": "Ada",
            "date": "2026-01-01T00:00:00Z",
            "subject": "fix",
        }
    ]
    assert gitdesk.parse_renames("M\0a\0R090\0old\0new\0") == {"new": "old"}


def _git(box: Box, status: str = STATUS) -> None:
    def answers(argv: list[str]) -> tuple[int, str, str]:
        script = argv[2]
        if "rev-parse --show-toplevel" in script:
            return 0, "/work\n", ""
        if "status --porcelain=v2" in script:
            return 0, status, ""
        if "commit" in script:
            return 0, "cafe\n", ""
        if "side()" in script:
            return 0, f"y\n{_b64(b'old')}\n.\nn\n.\n", ""
        return 0, "", ""

    box.answers = answers


def test_git_is_read_and_changed_through_the_env(
    host: tuple[Host, Workspace], box: Box
) -> None:
    _git(box)
    alice, _ = _going(host)

    status = _ok(alice.asks("env.git.status", env=ROOT))
    assert (status["root"], status["branch"], len(status["files"])) == (
        "/work",
        "main",
        4,
    )
    assert box.ran[0][4] == "."  # where the root is looked for: the workdir
    assert box.ran[1][4] == "/work"
    assert "GIT_OPTIONAL_LOCKS=0" in box.ran[1][2]
    assert "--no-optional-locks" in box.ran[1][2]
    assert "core.quotepath=off" in box.ran[1][2]

    diff = _ok(alice.asks("env.git.diff", env=ROOT, path="a file.txt"))
    assert (diff["old"], diff["new"], diff["binary"]) == (_b64(b"old"), None, False)
    assert box.ran[-1][5:] == ["=a file.txt", "@a file.txt"]

    _ok(alice.asks("env.git.stage", env=ROOT, paths=["a file.txt"]))
    assert box.ran[-1][5:] == ["a file.txt"]
    alice.told("env_used", what="staged", path="a file.txt")
    _ok(alice.asks("env.git.unstage", env=ROOT, paths=["a", "b"]))
    used = alice.told("env_used", what="unstaged")
    assert "path" not in used
    _ok(alice.asks("env.git.discard", env=ROOT, paths=["a file.txt", "fresh.txt"]))
    assert "restore --worktree" in box.ran[-1][2]
    assert "clean -f -d" in box.ran[-1][2]
    assert box.ran[-1][5:] == ["a file.txt", "fresh.txt"]

    assert _ok(alice.asks("env.git.commit", env=ROOT, message="fix"))["head"] == "cafe"
    assert box.ran[-1][5:] == ["-m", "fix"]
    alice.told("env_used", what="committed")
    assert alice.asks("env.git.commit", env=ROOT, message=" ") == {
        "ok": False,
        "why": "a commit needs a message",
    }
    _ok(alice.asks("env.git.commit", env=ROOT, message="fix it", amend=True))
    assert box.ran[-1][5:] == ["--amend", "-m", "fix it"]


def test_git_refusals_are_said_as_git_said_them(
    host: tuple[Host, Workspace], box: Box
) -> None:
    box.answers = _answers("", 128, "fatal: not a git repository")
    alice, _ = _going(host)

    assert alice.asks("env.git.status", env=ROOT) == {
        "ok": False,
        "why": "repo: this environment has no git.",
    }


def test_an_env_serving_git_serves_rewinding() -> None:
    assert desk.caps_of(frozenset({GitEnvMixin})) == ["git", "rewind"]
    assert desk.caps_of(frozenset({BashEnvMixin})) == ["shell", "bash"]
    assert desk.caps_of(frozenset({FilesEnvMixin})) == ["files"]


def test_an_env_without_git_is_refused_it(
    host: tuple[Host, Workspace], holding: Holding
) -> None:
    holding.envs[0] = Held(
        "repo",
        "local@/work",
        None,
        Box(capabilities=EVERYTHING - {GitEnvMixin}),
    )
    alice, _ = _going(host)

    for method in ("env.git.status", "env.git.snapshots"):
        assert alice.asks(method, env=ROOT) == {
            "ok": False,
            "why": "repo: this environment has no git.",
        }


def _works(
    run: FakeRun, where: Placement | None = None, role: str = "builder"
) -> tuple[Agent, Session]:
    """A session of a run placed somewhere, which has taken no turn yet."""
    agent, session = Agent(), Session()
    agent.sessions.append(session)
    run.agents.append(agent)
    assert run.opener is not None
    run.opener(role, agent, session, where or Placement())
    return agent, session


def _says(run: FakeRun, working: tuple[Agent, Session], kind: str) -> None:
    assert run.listener is not None
    run.listener(*working, Event(kind))


def _rewinds(told: Told, **said: Any) -> str:
    """Why the run's root was not rewound, or "" where it was."""
    answer = told.asks("env.git.rewind", ref="refs/hmz/snapshots/a", **said)
    return "" if answer["ok"] else str(answer["why"])


STOP_IT = "builder is working here; stop it first"


def test_a_rewind_waits_for_whoever_is_working_here(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, run = _going(host)
    assert _ok(alice.asks("env.git.snapshots", env=ROOT))["snapshots"] == box.refs
    builder = _works(run)
    _says(run, builder, "begins")

    assert _rewinds(alice, env=ROOT) == STOP_IT

    _says(run, builder, "ends")
    assert _rewinds(alice, env=ROOT) == ""
    assert box.rewound == ["refs/hmz/snapshots/a"]
    alice.told("env_used", what="rewound")


@pytest.mark.parametrize("ending", ["stop", "force"])
def test_a_rewind_is_refused_under_a_turn_of_a_run_that_was_stopped(
    ending: str, host: tuple[Host, Workspace], holding: Holding, box: Box
) -> None:
    alice, run = _going(host)
    run.lingers = True
    builder = _works(run)
    _says(run, builder, "begins")
    _ok(alice.asks(ending))
    host[1].next_run = FakeRun(envs=holding)
    alice, _ = _going(host, "bob")

    assert _rewinds(alice, env="2:local@/work") == STOP_IT

    _says(run, builder, "ends")
    assert _rewinds(alice, env="2:local@/work") == ""
    assert len(box.rewound) == 1


def test_a_rewind_is_refused_where_a_session_works_since_it_moved(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, run = _going(host)
    agent, session = _works(run, Placement(workdir=PurePosixPath("/elsewhere")))
    # Moved between turns: a conversation of its own there, said as it opens.
    moved = Session()
    agent.sessions.append(moved)
    assert run.opener is not None
    run.opener("builder", agent, moved, Placement())
    _says(run, (agent, moved), "begins")
    assert _rewinds(alice, env=ROOT) == STOP_IT

    _says(run, (agent, moved), "ends")
    box.answers = _answers("0\n")
    _says(run, (agent, session), "begins")
    assert _rewinds(alice, env=ROOT) == ""


@pytest.mark.parametrize(
    ("answered", "why"),
    [
        ((0, "1\n", ""), STOP_IT),
        ((0, "0\n", ""), ""),
        (
            (3, "", "fatal: no git"),
            (
                "whether builder is working here cannot be told, so nothing is rewound: "
                "fatal: no git"
            ),
        ),
        (
            (0, "", ""),
            "whether builder is working here cannot be told, so nothing is rewound: ",
        ),
    ],
)
def test_the_machine_says_whether_another_directory_is_in_what_is_put_back(
    answered: tuple[int, str, str], why: str, host: tuple[Host, Workspace], box: Box
) -> None:
    alice, run = _going(host)
    _says(
        run, _works(run, Placement(workdir=PurePosixPath("/work/packages"))), "begins"
    )
    code, out, err = answered
    box.answers = _answers(out, code, err)

    assert _rewinds(alice, env=ROOT) == why
    assert box.ran[-1][-1] == "/work/packages"
    assert bool(box.rewound) is (why == "")


def test_a_turn_on_another_machine_is_in_nobodys_way(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, run = _going(host)
    anchored = SimpleNamespace(anchor=SimpleNamespace(target="ssh:far"))
    _says(run, _works(run, Placement("ssh", "far", machine=anchored)), "begins")

    assert _rewinds(alice, env=ROOT) == ""
    assert box.ran == []


def test_a_rewind_is_refused_under_what_the_daemon_says_another_host_has_open(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, _ = _going(host)

    working = [{"role": "builder", "workdir": "/work"}]
    assert _rewinds(alice, env=ROOT, working=working) == STOP_IT
    assert box.rewound == []


def test_a_turn_begins_once_the_rewind_going_on_is_over(
    host: tuple[Host, Workspace], box: Box
) -> None:
    alice, run = _going(host)
    builder = _works(run)
    box.goes_on.clear()
    with ThreadPoolExecutor(2) as threads:
        rewinding = threads.submit(_rewinds, alice, env=ROOT)
        assert box.rewinding.wait(PATIENCE)
        beginning = threads.submit(_says, run, builder, "begins")
        # Nothing but the turn waits: the host answers meanwhile.
        assert _ok(alice.asks("status"))["state"] == "running"
        time.sleep(0.2)
        assert not beginning.done()
        box.goes_on.set()
        assert rewinding.result(PATIENCE) == ""
        beginning.result(PATIENCE)
    alice.told("event", kind="begins")
    assert _rewinds(alice, env=ROOT) == STOP_IT


@pytest.mark.parametrize("ends", ["stopped", "cut_off"])
def test_a_turn_ended_as_it_waits_for_a_rewind_waits_no_longer(
    ends: str, host: tuple[Host, Workspace]
) -> None:
    made, _ = host
    _, run = _going(host)
    agent, session = builder = _works(run)
    made.hold("h1", None)
    with ThreadPoolExecutor(1) as threads:
        beginning = threads.submit(_says, run, builder, "begins")
        time.sleep(0.2)
        assert not beginning.done()
        setattr(agent if ends == "stopped" else session, ends, True)
        beginning.result(PATIENCE)
    # No agent is given it, so nothing is in the way of another rewind.
    assert made.hold("h2", None) == []


def test_turns_wait_while_another_host_rewinds_on_their_machine(
    host: tuple[Host, Workspace], monkeypatch: pytest.MonkeyPatch
) -> None:
    made, _ = host
    _, run = _going(host)
    builder = _works(run)
    here = rewinding.Machine("local", "", "")
    assert made.hold("h1", here) == []
    assert made.hold("h2", None) == []
    # Of another machine, which holds nothing here.
    made.hold("h3", rewinding.Machine("ssh", "far", "ssh:far"))
    with ThreadPoolExecutor(1) as threads:
        beginning = threads.submit(_says, run, builder, "begins")
        made.unhold("h1")
        time.sleep(0.2)
        assert not beginning.done()
        made.unhold("h2")
        beginning.result(PATIENCE)
    assert made.hold("h4", here) == [rewinding.Working("builder", "/work")]
    made.unhold("h4")
    _says(run, builder, "ends")

    # One nobody lets go of is waited for no longer than that.
    monkeypatch.setattr(rewinding, "LONGEST", 0.1)
    made.hold("h5", here)
    _says(run, builder, "begins")


def test_the_machine_of_an_environment_is_said_to_the_daemon(
    host: tuple[Host, Workspace],
) -> None:
    _going(host)

    assert host[0].env_on(ROOT) == {
        "ok": True,
        "on": {"driver": "local", "provider": "", "target": ""},
    }
    assert host[0].env_on("9:x") == {
        "ok": False,
        "why": "There is no environment 9:x.",
    }


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        # On this machine, however each is reached.
        (("local", "", ""), ("toy", "here", ""), True),
        (("ssh", "far", "ssh:far"), ("ssh", "far", "ssh:far"), True),
        (("docker", "img", "docker:a"), ("docker", "img", "docker:b"), False),
        # One not up yet may turn out to be the other.
        (("docker", "img", "docker:a"), ("docker", "img", ""), True),
        (("ssh", "far", "ssh:far"), ("local", "", ""), False),
    ],
)
def test_two_machines_may_be_one(
    one: tuple[str, str, str], other: tuple[str, str, str], same: bool
) -> None:
    a, b = rewinding.Machine(*one), rewinding.Machine(*other)
    assert a.may_be(b) is b.may_be(a) is same
    assert a.may_be(None)
    assert rewinding.Machine.heard(a.said()) == a
