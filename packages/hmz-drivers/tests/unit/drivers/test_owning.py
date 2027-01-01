"""`hmz.drivers.harnessdriving.owning`: an owner that starts CLIs, as the engine has it."""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.drivers._internal.wire import Fault
from hmz.drivers.harnessdriving import owning, params
from hmz.harnessdrivers import Profile

from ...support.harness_programs import runs

if TYPE_CHECKING:
    from pathlib import Path

PROFILE = Profile(
    name="it", aliases=(), home_var="IT_HOME", home_dir=".it", logs=(), efforts=()
)


def permit(
    at: Path,
    *granular: tuple[str, str],
    preset: str = "workspace-write",
    network: bool = False,
    **over: Any,
) -> Any:
    where: dict[str, Any] = {"fenced": True, **over}
    said = params.Runs.model_validate(runs(at, **where))
    permission = params.Permission.model_validate(
        {
            "preset": preset,
            "network": network,
            "granular": [{"path": path, "access": access} for path, access in granular],
        }
    )
    here = cast("Any", SimpleNamespace(machine=None))
    return owning.held(cast("Any", None), "s1", said, permission, here, PROFILE).permit


def test_a_permission_holds_the_paths_of_the_machine_the_cli_runs_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", "/home/me")
    keys = ("~/.keys", "none")
    here = permit(tmp_path, keys)
    assert not here.reads("/home/me/.keys/one")
    assert here.reads("/home/me/other")
    assert here.writes(tmp_path / "work" / "new")
    assert not here.writes("/home/me/other")
    assert not here.online

    there = permit(tmp_path, keys, where="there", cwd="/there/w", home="/root/.it")
    assert not there.reads("/root/.keys/one")
    assert there.reads("/home/me/.keys/one")
    assert there.writes("/there/w/new")
    # A home elsewhere nobody has said holds no path of any.
    unsaid = permit(tmp_path, keys, where="there", cwd="/there/w", home=None)
    assert unsaid.reads("/root/.keys/one")
    assert not unsaid.writes("/root/.keys/one")


def test_what_nothing_holds_may_all_be_touched(tmp_path: Path) -> None:
    for native in (False, True):
        free = permit(
            tmp_path,
            preset="danger-full-access",
            network=True,
            fenced=False,
            native=native,
        )
        assert free.writes("/etc/hosts")
        assert free.online
        assert not free.fenced


def test_a_permission_the_clis_own_sandbox_is_to_hold_is_said_as_it_is(
    tmp_path: Path,
) -> None:
    held = permit(tmp_path, preset="read-only", fenced=False, native=True)
    assert held.fenced
    assert not held.online
    assert not held.writes("/etc/hosts")
    assert not held.writes(tmp_path / "work" / "new")
    cut = permit(tmp_path, preset="danger-full-access", fenced=False, native=True)
    # A home written writes all that its user may, so no fence of it holds anything.
    whole = permit(
        tmp_path,
        ("~", "write"),
        preset="read-only",
        network=True,
        fenced=False,
        native=True,
    )
    assert whole.fenced is (os.geteuid() == 0)
    assert whole.whole is (os.geteuid() != 0)
    assert cut.fenced
    assert not cut.online


@pytest.mark.parametrize(
    ("granular", "over", "whole"),
    [
        ((("~", "write"),), {}, True),
        # Where it works is the home, and that alone is no word of the home.
        ((), {"cwd": "/home/me"}, False),
        ((("~", "write"),), {"cwd": "/home/me"}, True),
        ((("~", "write"),), {"where": "there", "home": "/root/.it"}, True),
        ((("~", "write"),), {"where": "there", "home": None}, False),
        ((("~/x", "write"),), {}, False),
        ((("~", "write"), ("~", "read")), {}, False),
        ((("/", "write"),), {}, True),
    ],
)
def test_one_that_writes_the_user_s_home_writes_whatever_its_user_may(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    granular: tuple[tuple[str, str], ...],
    over: dict[str, Any],
    *,
    whole: bool,
) -> None:
    """As a fence of it is drawn."""
    monkeypatch.setenv("HOME", "/home/me")
    monkeypatch.setattr("os.geteuid", lambda: 1000)
    assert permit(tmp_path, *granular, network=True, **over).whole is whole


@pytest.mark.parametrize(
    "said",
    [
        {"process": "p", "stream": "stdin", "data": "eA=="},
        {"process": "p", "stream": "stdout", "data": "%"},
        {"process": "p", "stream": "stdout", "data": ""},
        {"process": "", "stream": "stdout", "data": "eA=="},
        {"stream": "stdout", "data": "eA=="},
    ],
)
def test_output_that_is_none_is_refused(said: dict[str, Any]) -> None:
    with pytest.raises(Fault) as told:
        owning.takes_output(cast("Any", None), SimpleNamespace(params=said))
    assert told.value.kind == "InvalidParams"


@pytest.mark.parametrize("said", [{"code": 1}, {"code": "1", "signal": None}])
def test_an_end_that_is_none_is_refused(said: dict[str, Any]) -> None:
    call = SimpleNamespace(params={"process": "p", **said})
    with pytest.raises(Fault) as told:
        owning.takes_exited(cast("Any", SimpleNamespace(exited=None)), call)
    assert told.value.kind == "InvalidParams"
