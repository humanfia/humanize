"""What a driver whose owner starts its CLI asks of where that runs and what holds it there."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor.agents import Unserved
from hmz.coganchor.agents.hooks import UNTABLED
from hmz.coganchor.anchor import AnchorConfig
from hmz.coganchor.fence import Fence
from hmz.coganchor.machines import AnchoredConfig
from hmz.coganchor.owned import Permit
from hmz.harnessdrivers._shared.placed import (
    Grant,
    grant,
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
    from collections.abc import Sequence
    from pathlib import Path


def _agent(where: str | None, *, afar: bool = False) -> Any:
    runs = None if where is None else SimpleNamespace(where=where)
    return cast("Any", SimpleNamespace(runs=runs, works_afar=afar, anchor=None))


def _by_itself(anchor: AnchorConfig) -> Any:
    """An agent of a copy of a driver's package, which starts its CLI itself."""
    return cast("Any", SimpleNamespace(runs=None, works_afar=True, anchor=anchor))


def _held(permit: Permit | None, fence: Fence | None = None) -> Any:
    config = SimpleNamespace(fence=fence)
    return cast("Any", SimpleNamespace(permit=permit, config=config))


def _names(monkeypatch: pytest.MonkeyPatch, *harnesses: str) -> None:
    """Has the settings of this machine name those in `sandbox.native`."""

    def named() -> frozenset[str]:
        return frozenset(harnesses)

    monkeypatch.setattr("hmz.coganchor.fence.natives", named)


def _permit(
    *rules: tuple[str, str], online: bool = True, fenced: bool = True
) -> Permit:
    return Permit(rules=rules, cwd="/w", online=online, fenced=fenced)


@pytest.mark.parametrize(
    ("where", "afar", "here", "mirrored"),
    [
        (None, False, True, False),
        ("here", False, True, False),
        ("here", True, True, True),
        ("there", True, False, False),
        ("apart", True, False, False),
        # On another machine than this, for work of this one.
        ("apart", False, False, False),
    ],
)
def test_where_a_cli_runs(
    where: str | None, afar: bool, here: bool, mirrored: bool
) -> None:
    agent = _agent(where, afar=afar)
    assert (is_here(agent), is_mirrored(agent)) == (here, mirrored)


def test_a_turn_in_a_mirror_is_refused_a_gate_and_no_other_is() -> None:
    with pytest.raises(Unserved) as refused:
        refuses_gate(_agent("here", afar=True))
    assert str(refused.value) == UNTABLED
    for agent in (_agent(None), _agent("here"), _agent("there", afar=True)):
        refuses_gate(agent)


@pytest.mark.parametrize(
    ("said", "here"),
    [
        ({}, True),
        ({"native": True}, False),
        ({"harness": "ssh://gpu"}, False),
    ],
)
def test_a_cli_its_driver_starts_runs_where_its_anchor_has_it(
    said: dict[str, Any], here: bool
) -> None:
    anchor = AnchorConfig(target="ssh://box", workspace="/w", **said)
    assert is_here(_by_itself(anchor)) is here
    assert is_mirrored(_by_itself(anchor)) is here


def test_what_holds_a_cli_cuts_the_network_or_does_not() -> None:
    assert is_online(_held(None))
    assert is_online(_held(_permit()))
    assert not is_online(_held(_permit(online=False)))
    assert is_online(_held(None, Fence(write=("/w",), online=True)))
    assert not is_online(_held(None, Fence(write=("/w",), online=False)))


def test_what_holds_a_cli_its_driver_starts_is_its_fence() -> None:
    assert writes(_held(None)) is None
    assert writes(_held(None, Fence(write=("/w",)))) is True
    assert writes(_held(None, Fence(read=("/w",)))) is False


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


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("up", [False, True])
def test_where_a_cli_its_driver_starts_works_is_said_before_its_machine_is_up(
    up: bool, native: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    anchor = AnchorConfig(target="ssh://box", workspace="/w", native=native)
    agent = cast(
        "Any",
        SimpleNamespace(
            runs=None,
            backend="codex",
            config=SimpleNamespace(machine=AnchoredConfig(anchor=anchor)),
            _anchor=anchor if up else None,
        ),
    )
    assert (is_local(agent), is_there(agent)) == (False, native)
    _names(monkeypatch, "codex")
    assert not trusts_own_sandbox(agent, "codex")


@pytest.mark.parametrize("backend", ["codex", "mycodex"])
@pytest.mark.parametrize("starts", [False, True])
def test_a_sandbox_is_trusted_by_the_name_of_its_cli_and_not_by_a_driver_s_own(
    monkeypatch: pytest.MonkeyPatch, backend: str, *, starts: bool
) -> None:
    """A copy of a package is no name of its own for it: the settings have the one."""
    runs = None if starts else SimpleNamespace(where="here", native=True)
    said = {"runs": runs, "backend": backend, "works_afar": False, "_anchor": None}
    agent = cast("Any", SimpleNamespace(**said, config=SimpleNamespace(machine=None)))
    assert is_local(agent)
    assert not is_there(agent)
    for named, trusted in (("codex", True), ("mycodex", False), ("claude", False)):
        _names(monkeypatch, named)
        assert trusts_own_sandbox(agent, "codex") is trusted


#: What stands for whether it is open, writes, writes outward and is said in full by its roots.
_SAID = ("open", "writes", "outward", "plain")
_CASES: list[tuple[tuple[tuple[str, str], ...], tuple[bool, bool, bool, bool]]] = [
    ((("/", "read"),), (False, False, False, True)),
    ((("/", "read"), (".", "write")), (False, True, False, True)),
    ((("/", "write"),), (True, True, True, True)),
    ((("/", "write"), ("./keep", "read")), (False, True, True, False)),
    ((("/", "write"), ("/srv", "none")), (False, True, True, False)),
    ((("/", "read"), (".", "write"), ("./keep", "read")), (False, True, False, False)),
    ((("/", "read"), (".", "write"), ("./none", "none")), (False, True, False, False)),
    ((("/", "read"), ("/srv/kept", "none")), (False, False, False, False)),
    ((("/", "read"), ("/srv", "write")), (False, True, True, True)),
    ((("/", "read"), (".", "write"), (".", "read")), (False, False, False, True)),
    # It reads less than all, which no list of directories to write says.
    ((("/", "none"),), (False, False, False, False)),
    ((("/", "none"), (".", "write")), (False, True, False, False)),
    ((("/", "none"), ("/srv", "read"), (".", "write")), (False, True, False, False)),
    # A temporary directory is written wherever the work is, whatever is said of it.
    ((("/", "read"), (".", "write"), ("/tmp", "none")), (False, True, False, True)),
    ((("/", "read"), (".", "write"), ("/tmp/x", "none")), (False, True, False, False)),
    ((("/", "read"), ("./a", "write"), ("./a/b", "write")), (False, True, False, True)),
    # A home written writes whatever its user may.
    ((("/", "read"), ("~", "write")), (True, True, True, True)),
    ((("/", "read"), ("/home", "write")), (True, True, True, True)),
    ((("/", "none"), ("~", "write")), (True, True, True, True)),
    ((("/", "read"), ("~", "write"), ("~/x", "none")), (False, True, True, False)),
    ((("/", "read"), ("~", "write"), ("/srv", "read")), (False, True, True, False)),
    ((("/", "read"), ("~/x", "write")), (False, True, True, True)),
]


@pytest.mark.parametrize("online", [True, False])
@pytest.mark.parametrize(("rules", "said"), _CASES)
def test_a_permit_and_the_fence_of_its_rules_grant_the_same(
    rules: tuple[tuple[str, str], ...],
    said: tuple[bool, bool, bool, bool],
    online: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """So that a CLI is told the same whether its owner starts it or its driver does."""
    monkeypatch.setenv("TMPDIR", "/scratch/mine")
    monkeypatch.setattr("os.geteuid", lambda: 1000)
    cwd = "/work/it"
    absolute = [
        (path.replace(".", cwd, 1).replace("~", "/home/me", 1), access)
        for path, access in rules
    ]
    fence = Fence.of(rules=rules, online=online, workdir=cwd, home="/home/me")
    permit = Permit(
        rules=tuple(absolute),
        cwd=cwd,
        online=online,
        fenced=True,
        whole="/" in fence.write,
    )
    by_permit, by_fence = grant(_held(permit)), grant(_held(None, fence))
    assert by_permit is not None
    assert by_fence is not None
    for one in (by_permit, by_fence):
        assert tuple(getattr(one, name) for name in _SAID) == (
            said[0] and online,
            *said[1:],
        )
        assert one.online is online
    devices = ("/dev", "/proc")
    assert by_permit.roots == tuple(
        one for one in by_fence.roots if not one.startswith(devices)
    )
    for path in (cwd, f"{cwd}/a/new", "/srv/x", "/tmp/y", "/etc", "/scratch/mine/z"):
        assert by_permit.may_write(path) == by_fence.may_write(path)


def test_what_is_held_to_nothing_and_what_nobody_holds_are_told_apart() -> None:
    assert grant(_held(None)) is None
    assert grant(_held(_permit(fenced=False))) == Grant(
        online=True, open=True, writes=True, outward=True, plain=True, roots=("/",)
    )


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
