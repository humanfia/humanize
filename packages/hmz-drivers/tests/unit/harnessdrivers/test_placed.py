"""What a driver whose owner starts its CLI asks of where that runs and what holds it there."""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.drivers._internal.fence import Fence
from hmz.harnessdrivers._engine.config import Unserved
from hmz.harnessdrivers._engine.hooks import UNTABLED
from hmz.harnessdrivers._engine.owned import Permit
from hmz.harnessdrivers._shared.placed import (
    Grant,
    goes_back,
    grant,
    granted,
    is_here,
    is_local,
    is_mirrored,
    is_online,
    is_there,
    refuses_gate,
    trusts_own_sandbox,
    users_own,
    writes,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path


def _agent(where: str, *, afar: bool = False) -> Any:
    runs = SimpleNamespace(where=where)
    return cast("Any", SimpleNamespace(runs=runs, works_afar=afar))


def _held(permit: Permit) -> Any:
    return cast("Any", SimpleNamespace(permit=permit))


def _names(monkeypatch: pytest.MonkeyPatch, *harnesses: str) -> None:
    """Has the settings of this machine name those in `sandbox.native`."""

    def named() -> frozenset[str]:
        return frozenset(harnesses)

    monkeypatch.setattr("hmz.drivers._internal.fence.natives", named)


def _permit(
    *rules: tuple[str, str], online: bool = True, fenced: bool = True
) -> Permit:
    return Permit(rules=rules, cwd="/w", online=online, fenced=fenced)


@pytest.mark.parametrize(
    ("where", "afar", "here", "mirrored"),
    [
        ("here", False, True, False),
        ("here", True, True, True),
        ("there", True, False, False),
        ("apart", True, False, False),
        # On another machine than this, for work of this one.
        ("apart", False, False, False),
    ],
)
def test_where_a_cli_runs(where: str, afar: bool, here: bool, mirrored: bool) -> None:
    agent = _agent(where, afar=afar)
    assert (is_here(agent), is_mirrored(agent)) == (here, mirrored)


def test_a_turn_in_a_mirror_is_refused_a_gate_and_no_other_is() -> None:
    with pytest.raises(Unserved) as refused:
        refuses_gate(_agent("here", afar=True))
    assert str(refused.value) == UNTABLED
    for agent in (_agent("here"), _agent("there", afar=True)):
        refuses_gate(agent)


def test_what_holds_a_cli_cuts_the_network_or_does_not() -> None:
    assert is_online(_held(_permit()))
    assert not is_online(_held(_permit(online=False)))


@pytest.mark.parametrize(
    ("rules", "somewhere"),
    [
        ((), False),
        ((("/", "read"),), False),
        ((("/", "write"),), True),
        ((("/", "read"), ("/w", "write")), True),
        ((("/w", "write"), ("/w", "read")), False),
        ((("/w", "write"), ("/", "read")), False),
        ((("/w/a", "write"), ("/w", "none")), False),
        # A later rule beneath one leaves the rest of it, and one beside it all of it.
        ((("/w", "write"), ("/w/a", "read")), True),
        ((("/w", "write"), ("/wide", "read")), True),
    ],
)
def test_whether_a_permission_writes_is_read_off_the_rules_that_stand(
    rules: Sequence[tuple[str, str]], somewhere: bool
) -> None:
    assert writes(_held(_permit(*rules))) is somewhere


def test_what_holds_a_cli_to_nothing_writes() -> None:
    assert writes(_held(_permit(fenced=False)))


@pytest.mark.parametrize(
    ("where", "afar", "local", "there"),
    [
        ("here", False, True, False),
        ("here", True, False, False),
        ("there", True, False, True),
        ("apart", True, False, False),
        ("apart", False, False, False),
    ],
)
def test_the_own_sandbox_of_a_cli_is_trusted_for_work_of_this_machine_alone(
    where: str, afar: bool, local: bool, there: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And where the settings said so as the session was opened, and say so still."""
    for native in (False, True):
        for named in ((), ("codex",)):
            _names(monkeypatch, *named)
            runs = SimpleNamespace(where=where, native=native)
            agent = cast("Any", SimpleNamespace(runs=runs, works_afar=afar))
            assert (is_local(agent), is_there(agent)) == (local, there)
            trusted = trusts_own_sandbox(agent, "codex")
            assert trusted is (local and native and bool(named))


@pytest.mark.parametrize("backend", ["codex", "mycodex"])
def test_a_sandbox_is_trusted_by_the_name_of_its_cli_and_not_by_a_driver_s_own(
    monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    """A copy of a package is no name of its own for it: the settings have the one."""
    runs = SimpleNamespace(where="here", native=True)
    agent = cast("Any", SimpleNamespace(runs=runs, backend=backend, works_afar=False))
    assert is_local(agent)
    assert not is_there(agent)
    for named, trusted in (("codex", True), ("mycodex", False), ("claude", False)):
        _names(monkeypatch, named)
        assert trusts_own_sandbox(agent, "codex") is trusted


#: What stands for whether it is open, writes, writes outward and is said in full by its roots.
_SAID = ("open", "writes", "outward", "plain")
#: What a permission that writes where it works writes besides.
_OWN = ("/work/it", "/tmp", "/var/tmp", "/scratch/mine")
#: Each with what it comes to, and the directories it writes: as the fence grants that the
#: controller puts up of the same rules.
_CASES: list[
    tuple[tuple[tuple[str, str], ...], tuple[bool, bool, bool, bool], tuple[str, ...]]
] = [
    ((("/", "read"),), (False, False, False, True), ()),
    ((("/", "read"), (".", "write")), (False, True, False, True), _OWN),
    ((("/", "write"),), (True, True, True, True), (*_OWN, "/")),
    ((("/", "write"), ("./keep", "read")), (False, True, True, False), (*_OWN, "/")),
    ((("/", "write"), ("/srv", "none")), (False, True, True, False), (*_OWN, "/")),
    (
        (("/", "read"), (".", "write"), ("./keep", "read")),
        (False, True, False, False),
        _OWN,
    ),
    (
        (("/", "read"), (".", "write"), ("./none", "none")),
        (False, True, False, False),
        _OWN,
    ),
    ((("/", "read"), ("/srv/kept", "none")), (False, False, False, False), ()),
    ((("/", "read"), ("/srv", "write")), (False, True, True, True), ("/srv",)),
    ((("/", "read"), (".", "write"), (".", "read")), (False, False, False, True), ()),
    # It reads less than all, which no list of directories to write says.
    ((("/", "none"),), (False, False, False, False), ()),
    ((("/", "none"), (".", "write")), (False, True, False, False), _OWN),
    (
        (("/", "none"), ("/srv", "read"), (".", "write")),
        (False, True, False, False),
        _OWN,
    ),
    # A temporary directory is written wherever the work is, whatever is said of it.
    (
        (("/", "read"), (".", "write"), ("/tmp", "none")),
        (False, True, False, True),
        _OWN,
    ),
    (
        (("/", "read"), (".", "write"), ("/tmp/x", "none")),
        (False, True, False, False),
        _OWN,
    ),
    (
        (("/", "read"), ("./a", "write"), ("./a/b", "write")),
        (False, True, False, True),
        ("/work/it/a", "/work/it/a/b"),
    ),
    # A home written writes whatever its user may.
    ((("/", "read"), ("~", "write")), (True, True, True, True), ("/", "/home/me")),
    ((("/", "read"), ("/home", "write")), (True, True, True, True), ("/", "/home")),
    ((("/", "none"), ("~", "write")), (True, True, True, True), ("/", "/home/me")),
    (
        (("/", "read"), ("~", "write"), ("~/x", "none")),
        (False, True, True, False),
        ("/", "/home/me"),
    ),
    (
        (("/", "read"), ("~", "write"), ("/srv", "read")),
        (False, True, True, False),
        ("/", "/home/me"),
    ),
    ((("/", "read"), ("~/x", "write")), (False, True, True, True), ("/home/me/x",)),
]


@pytest.mark.parametrize("online", [True, False])
@pytest.mark.parametrize(("rules", "said", "roots"), _CASES)
def test_what_a_permit_grants_is_what_the_fence_of_its_rules_does(
    rules: tuple[tuple[str, str], ...],
    said: tuple[bool, bool, bool, bool],
    roots: tuple[str, ...],
    online: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TMPDIR", "/scratch/mine")
    monkeypatch.setattr("os.geteuid", lambda: 1000)
    cwd = "/work/it"
    absolute = tuple(
        (path.replace(".", cwd, 1).replace("~", "/home/me", 1), access)
        for path, access in rules
    )
    whole = "/" in roots
    permitted = grant(
        _held(Permit(rules=absolute, cwd=cwd, online=online, fenced=True, whole=whole))
    )
    drawn = Fence.of(rules=rules, online=online, workdir=cwd, home="/home/me")
    for one in (permitted, granted(drawn)):
        assert tuple(getattr(one, name) for name in _SAID) == (
            said[0] and online,
            *said[1:],
        )
        assert one.online is online
    assert permitted.roots == roots
    for path in (cwd, f"{cwd}/a/new", "/srv/x", "/tmp/y", "/etc", "/scratch/mine/z"):
        within = any(path == one or path.startswith(f"{one}/") for one in roots)
        assert permitted.may_write(path) is (whole or within)


def test_what_is_held_to_nothing_is_granted_everything() -> None:
    assert grant(_held(_permit(fenced=False))) == Grant(
        online=True, open=True, writes=True, outward=True, plain=True, roots=("/",)
    )


class _Home:
    """A home of an owner's, whose copy of the user's is made once what it is to have is said."""

    def __init__(self, at: Path) -> None:
        self.at = str(at)
        self.closes: Callable[[], None] = lambda: None

    def ending(self, does: Callable[[], None]) -> None:
        self.closes = does


def _says(at: Path, text: str, *, when: int) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(text)
    os.utime(at, (when, when))


@pytest.fixture
def copied(tmp_path: Path) -> tuple[Path, Path, _Home]:
    """A directory of the user's, a home that is to have a copy of `s` and `note`, and that."""
    users, home = tmp_path / "users", tmp_path / "home"
    home.mkdir()
    for name in ("s/log", "s/in/kept", "s/mine", "note"):
        _says(users / name, "before", when=1_000)
    return users, home, _Home(home)


def _copies(users: Path, home: Path) -> None:
    for name in ("s/log", "s/in/kept", "s/mine", "note"):
        _says(home / name, (users / name).read_text(), when=1_000)


def _free(*, write: bool) -> Callable[[str], bool]:
    del write
    return lambda _at: True


def test_what_a_program_changes_of_a_copy_goes_back_and_nothing_else(
    copied: tuple[Path, Path, _Home],
) -> None:
    users, home, housed = copied
    goes_back(
        cast("Any", SimpleNamespace(permits=_free)),
        cast("Any", housed),
        str(users),
        ("s", "note"),
    )
    _copies(users, home)
    _says(home / "s/log", "more", when=2_000)
    _says(home / "s/in/new", "new", when=2_000)
    _says(home / "s/mine", "ours", when=2_000)
    _says(home / "beside", "beside", when=2_000)
    # The user's by then, of what the program changed, and of what it did not.
    _says(users / "s/mine", "theirs", when=3_000)
    (users / "note").unlink()

    housed.closes()

    found = {
        str(one.relative_to(users)): one.read_text()
        for one in users.rglob("*")
        if one.is_file()
    }
    assert found == {
        "s/log": "more",
        "s/in/kept": "before",
        "s/in/new": "new",
        "s/mine": "theirs",
    }


def test_what_goes_back_goes_through_no_link_and_nowhere_an_agent_may_not_write(
    copied: tuple[Path, Path, _Home], tmp_path: Path
) -> None:
    users, home, housed = copied
    _says(tmp_path / "secret", "secret", when=3_000)
    (tmp_path / "elsewhere").mkdir()

    def permits(*, write: bool) -> Callable[[str], bool]:
        assert write
        return lambda at: at != str(users / "s" / "log")

    agent = cast("Any", SimpleNamespace(permits=permits))
    goes_back(agent, cast("Any", housed), str(users), ("s", "note"))
    _copies(users, home)
    _says(home / "s/log", "more", when=2_000)
    # A link in the home leads to nothing that is taken for the program's own.
    (home / "s/stolen").symlink_to(tmp_path / "secret")
    (home / "s/there").symlink_to(tmp_path)
    # Nor does one of the user's lead what is the program's elsewhere.
    _says(home / "s/in/kept", "more", when=2_000)
    (users / "s/in/kept").unlink()
    (users / "s/in").rmdir()
    (users / "s/in").symlink_to(tmp_path / "elsewhere")
    _says(home / "note", "more", when=2_000)
    (users / "note").unlink()
    (users / "note").symlink_to(tmp_path / "elsewhere" / "note")

    housed.closes()

    assert sorted(one.name for one in (users / "s").iterdir()) == ["in", "log", "mine"]
    assert (users / "s/log").read_text() == "before"
    assert list((tmp_path / "elsewhere").iterdir()) == []
    assert (users / "note").is_symlink()


def test_what_is_or_is_in_a_link_is_not_copied_to_go_back(
    copied: tuple[Path, Path, _Home], tmp_path: Path
) -> None:
    users, _, housed = copied
    (users / "s").rename(tmp_path / "s")
    (users / "s").symlink_to(tmp_path / "s")
    agent = cast("Any", SimpleNamespace(permits=_free))
    for name in ("s", "s/in"):
        with pytest.raises(OSError, match=f"{name} is or is in a link"):
            goes_back(agent, cast("Any", housed), str(users), (name,))
    # The directory itself may be one, as where somebody keeps it elsewhere.
    (tmp_path / "linked").symlink_to(users)
    goes_back(agent, cast("Any", housed), str(tmp_path / "linked"), ("note",))


def test_a_configuration_is_a_user_s_by_a_whole_path_outside_the_work_alone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    work, home = tmp_path / "work", tmp_path / "home"
    for at in (work, home):
        at.mkdir()
        (at / "said.json").write_text(at.name)
    (home / "led.json").symlink_to(work / "said.json")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(home)

    assert users_own(home / "said.json", str(work)) == "home"
    # Wherever that is of the CLI, it is where this process runs of this one.
    assert users_own("said.json") is None
    assert users_own("said.json", str(work)) is None
    assert users_own(work / "said.json", str(work)) is None
    assert users_own(home / "led.json", str(work)) is None
    # A home that is worked in is the user's all the same.
    assert users_own(home / "said.json", str(tmp_path)) == "home"
    assert users_own(home / "none.json", str(work)) is None
