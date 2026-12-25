"""Where Humanize keeps its files.

The user's base directories, the directories it makes for one use of its own, and what a
release left behind.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

import hmz.daemon._internal.places as _hmz_places
from hmz.flows import Agent, AgentCollection, FlowContext, flow

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.daemon._internal.rpc import Call

#: Each of Humanize's directories, by the variable naming its base and the base otherwise.
BASES = {
    "XDG_CONFIG_HOME": (_hmz_places.config, ".config"),
    "XDG_DATA_HOME": (_hmz_places.data, ".local/share"),
    "XDG_STATE_HOME": (_hmz_places.state, ".local/state"),
    "XDG_CACHE_HOME": (_hmz_places.cache, ".cache"),
}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home directory of the test's own, no base directory moved out of it."""
    mine = tmp_path / "me"
    mine.mkdir()
    monkeypatch.setenv("HOME", str(mine))
    monkeypatch.delenv("HUMANIZE_HOME", raising=False)
    for variable in BASES:
        monkeypatch.delenv(variable, raising=False)
    return mine


def test_each_directory_is_hmz_in_its_base_under_the_home(home: Path) -> None:
    for kept, otherwise in BASES.values():
        assert kept() == home / otherwise / "hmz"
    # Nothing to move, nothing made.
    assert list(home.iterdir()) == []


def test_a_base_named_by_its_variable_is_used_and_a_relative_one_ignored(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for variable, (kept, _) in BASES.items():
        monkeypatch.setenv(variable, str(tmp_path / variable))
        assert kept() == tmp_path / variable / "hmz"
    for variable, (kept, otherwise) in BASES.items():
        monkeypatch.setenv(variable, "relative/base")
        assert kept() == home / otherwise / "hmz"
        monkeypatch.setenv(variable, "")
        assert kept() == home / otherwise / "hmz"


def test_looking_up_current_places_never_migrates_an_earlier_home(home: Path) -> None:
    old = home / ".hmz"
    old.mkdir()
    (old / "settings.yaml").write_text("a: 1\n")

    for kept, _ in BASES.values():
        assert not kept().exists()

    assert list(old.iterdir()) == [old / "settings.yaml"]


def test_the_machine_directory_is_hmz_in_the_runtime_directory_or_the_temporary_one(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os
    import tempfile

    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    assert _hmz_places.machine() == run / "hmz"
    assert (run / "hmz").stat().st_mode & 0o777 == 0o700

    for unusable in ("relative", str(tmp_path / "missing"), ""):
        monkeypatch.setenv("XDG_RUNTIME_DIR", unusable)
        assert (
            _hmz_places.machine() == Path(tempfile.gettempdir()) / f"hmz-{os.getuid()}"
        )


def test_a_scratch_directory_is_hmz_dot_something_and_private(tmp_path: Path) -> None:
    made = _hmz_places.scratch(tmp_path / "kind")

    assert made.parent == tmp_path / "kind"
    assert made.name.startswith("hmz.")
    for one in (made, made.parent):
        assert one.stat().st_mode & 0o777 == 0o700


def test_where_a_private_daemon_keeps_its_home_and_its_machine_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Its home in `sdk/` of the user's cache directory, its machine directory in `sdk/` of the
    # user's machine directory, its temporary directory where the process's own is, and the
    # user's machine directory among what its fences keep out; nothing of it is left once it
    # closes. What must outlive the process is still kept in the user's own state directory.
    # The user's machine directory in the temporary directory, there being no runtime one.
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    import tempfile

    from hmz.daemon.faking import Fakes

    cache, mine, kept = (
        _hmz_places.cache(),
        _hmz_places.machine(),
        _hmz_places.state(),
    )
    temporary = Path(tempfile.gettempdir())
    fakes = Fakes()
    pipe = fakes.paired()
    try:
        home = _hmz_places.config().parent
        machine = _hmz_places.machine()
        held = Path(tempfile.gettempdir())
        roots = set(_hmz_places.private_roots())

        assert home.parent == cache / "sdk"
        assert machine.parent == mine / "sdk"
        assert held.parent == temporary
        assert _hmz_places.state() == home / "state"
        assert _hmz_places.state(lasting=True) == kept
        assert {
            ("config", home / "config", None),
            ("machine", machine, None),
            ("machine", mine, None),
        } <= roots
    finally:
        pipe.close()
        fakes.close()
    assert not any(one.exists() for one in (home, machine, held))
    assert _hmz_places.machine() == mine


def _exists_on_3_14(self: Path, *, follow_symlinks: bool = True) -> bool:
    """`Path.exists` as Python 3.14 has it: False for what it cannot look at, not an error."""
    # Not `Path.exists`, which is what this stands in for.
    return os.path.exists(self) if follow_symlinks else os.path.lexists(self)  # noqa: PTH110


def test_a_private_daemons_store_that_cannot_be_looked_at_stops_its_fences(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The temporary directory the process had, holding the user's machine directory and a
    # private daemon's own -- stores its fences keep out -- locked away: which stores to keep
    # out cannot be told, so no fence is drawn and nothing is asked of the controller, whatever
    # `Path.exists` says of what it cannot look at (on Python 3.14, no error). What Humanize
    # judges as it acts for an agent outside its fence still lists the user's.
    import tempfile

    from hmz.coganchor import controller
    from hmz.coganchor.fence import Fence, stores
    from hmz.daemon.faking import Fakes

    if os.geteuid() == 0:
        pytest.skip("no mode keeps root out")
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)

    def asked() -> None:
        pytest.fail("a fence was put to the controller")

    temporary, mine = Path(tempfile.gettempdir()), _hmz_places.machine()
    fakes = Fakes()
    pipe = fakes.paired()
    try:
        fence = Fence(read=("/",), deny=(str(_hmz_places.data()),))
        with monkeypatch.context() as patched:
            patched.setattr(Path, "exists", _exists_on_3_14)
            patched.setattr(controller, "shared", asked)
            temporary.chmod(0)
            try:
                looked = {path: error for _, path, error in _hmz_places.private_roots()}
                listed = stores()
                with pytest.raises(PermissionError):
                    fence.protection()
            finally:
                temporary.chmod(0o700)
    finally:
        pipe.close()
        fakes.close()

    assert isinstance(looked[mine], PermissionError)
    assert str(mine) in listed


def test_a_private_daemon_not_placed_leaves_nothing_and_the_next_is() -> None:
    from hmz.daemon.faking import Fakes

    config, cache, mine = (
        _hmz_places.config(),
        _hmz_places.cache(),
        _hmz_places.machine(),
    )
    # In the way of its machine directory, which is made once its home is.
    (mine / "sdk").touch()
    with pytest.raises(FileExistsError):
        Fakes().paired()
    assert list((cache / "sdk").iterdir()) == []
    assert _hmz_places.config() == config

    (mine / "sdk").unlink()
    fakes = Fakes()
    pipe = fakes.paired()
    try:
        assert _hmz_places.config().parent.parent == cache / "sdk"
        assert _hmz_places.machine().parent == mine / "sdk"
    finally:
        pipe.close()
        fakes.close()


class _Solo(AgentCollection):
    coder: Agent


@flow(agents=_Solo, resumable=True)
async def _stores(task: str, *, agents: _Solo, ctx: FlowContext) -> None:
    """Stores a session in its state, and carries it on from there."""
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run(task, session=session)
    state = ctx.state
    assert state is not None
    state["kept"] = session
    await coder.run(task, session=state["kept"])


def _stored() -> Path:
    """Where a run with no journal keeps a session its flow stored in its state."""
    import asyncio

    from hmz.runtime.flowing.fakes import FakeAgentDriver, run_fake

    coder = FakeAgentDriver(reply="ok")
    asyncio.run(run_fake(_stores, "remember", agents={"coder": coder}))
    _, carried = coder.sessions
    assert carried.carried_on is not None
    return carried.carried_on.at


class _Peer:
    """A session as a file handle is held by one, until it closes."""

    def __init__(self) -> None:
        self.closed = False
        self._closing: list[Callable[[], None]] = []

    def closing(self, told: Callable[[], None]) -> None:
        self._closing.append(told)

    def close(self) -> None:
        self.closed = True
        for told in self._closing:
            told()


def _sent() -> Path:
    """Where the bytes a client sends the daemon through a file handle are held."""
    import shutil
    from types import SimpleNamespace

    from hmz.daemon.api.files import METHODS, taken

    peer = _Peer()
    create = SimpleNamespace(peer=peer, params={"name": "e.hmzepic", "size": 0})
    handle = METHODS["files.create"](cast("Call", create))["handle"]
    _, at = taken(cast("Call", SimpleNamespace(peer=peer)), handle)
    # Taken away by the method the bytes were taken for, once it is done with them.
    shutil.rmtree(at.parent)
    peer.close()
    return at


@pytest.mark.parametrize(
    ("made", "under"),
    [
        (_stored, lambda: _hmz_places.state() / "sessions"),
        (_sent, lambda: _hmz_places.cache() / "files"),
    ],
    ids=["a-session-a-flow-stored", "a-file-sent-to-the-daemon"],
)
def test_what_humanize_copies_for_its_own_use_is_in_its_own_directories(
    made: Callable[[], Path], under: Callable[[], Path]
) -> None:
    assert made().is_relative_to(under())
