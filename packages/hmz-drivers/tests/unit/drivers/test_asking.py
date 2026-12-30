"""What a machine is asked before a CLI is driven natively on it, and for how long it is believed.

The question is put to this machine's own shell in place of a machine's: what would carry it
there is coganchor's.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from hmz.coganchor import AnchorConfig, backends
from hmz.coganchor.fence import Fence
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers._internal.wire import Fault
from hmz.drivers.harnessdriving import asking
from hmz.drivers.harnessdriving.asking import Machines

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

BOX = AnchorConfig(target="ssh://box", workspace="/w")


class Asked:
    """A machine, every question put to it noted, and what it says of its fences."""

    def __init__(self, bins: Path) -> None:
        self.bins = bins
        self.anchors: list[AnchorConfig] = []
        self.checks = 0
        self.hello: dict[str, Any] = {"fence": {"fs": True, "net": True}}
        self.now = 0.0
        self.machines = Machines(now=lambda: self.now)

    def has(self, name: str, says: str = "exit 0") -> None:
        at = self.bins / name
        at.write_text(f"#!/bin/sh\n{says}\n")
        at.chmod(0o755)

    def refuses(
        self,
        program: str = "roofer",
        *,
        anchor: AnchorConfig = BOX,
        fence: Fence | None = None,
        cancelled: Cancelled | None = None,
    ) -> Fault | None:
        return self.machines.refuses(
            anchor,
            fence,
            program=program,
            named="Roofer",
            harness="claude",
            where="ssh@[box]",
            cancelled=cancelled or Cancelled(),
        )


@pytest.fixture
def box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Asked:
    one = Asked(tmp_path)

    def command(self: AnchorConfig, argv: Sequence[str]) -> list[str]:
        one.anchors.append(self)
        return list(argv)

    def check(anchor: AnchorConfig) -> dict[str, Any]:
        del anchor
        one.checks += 1
        return one.hello

    monkeypatch.setattr(AnchorConfig, "command", command)
    monkeypatch.setattr("hmz.coganchor.check", check)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    return one


def shut(*, online: bool = True) -> Fence:
    return Fence(write=("/w",), online=online)


def test_a_cli_is_looked_for_by_its_name_and_by_the_end_of_its_path(box: Asked) -> None:
    why = box.refuses("/opt/here/roofer")
    assert why is not None
    assert why.kind == "HarnessNotInstalled"
    assert str(why).startswith("Roofer is not installed on ssh@[box]: ")
    assert backends.installing("claude") in str(why)
    box.now = 60
    box.has("roofer")
    assert box.refuses("/opt/here/roofer") is None
    assert box.refuses("roofer") is None
    # Over the road a turn there would take: the CLI's own, with no mirror here.
    assert all(one.native and one.shadow is None for one in box.anchors)


def test_what_a_machine_has_stays_and_what_it_lacks_may_come(box: Asked) -> None:
    assert box.refuses() is not None
    box.has("roofer")
    box.now = 59
    assert box.refuses() is not None
    assert len(box.anchors) == 1
    box.now = 60
    assert box.refuses() is None
    box.now = 10_000
    assert box.refuses() is None
    assert len(box.anchors) == 2


def test_each_cli_of_each_machine_is_asked_about_apart(box: Asked) -> None:
    box.has("roofer")
    assert box.refuses() is None
    assert box.refuses("mason") is not None
    # A machine told of another directory its programs are in may have it there.
    more = AnchorConfig(target="ssh://box", workspace="/w", target_paths=("/opt/bin",))
    other = AnchorConfig(target="ssh://other", workspace="/w")
    for one in (more, other):
        box.refuses(anchor=one)
        box.refuses(anchor=one)
    assert len(box.anchors) == 4


def test_a_machine_is_asked_for_a_fence_of_each_kind_that_is_needed(box: Asked) -> None:
    box.has("roofer")
    box.hello = {"fence": {"fs": True, "net": False}}
    assert box.refuses() is None
    assert box.refuses(fence=Fence(write=("/",))) is None
    assert box.checks == 0, "nothing is to be held"
    assert box.refuses(fence=shut()) is None
    assert box.refuses(fence=shut()) is None
    assert box.checks == 1
    why = box.refuses(fence=shut(online=False))
    assert why is not None
    assert why.kind == "HarnessSandboxed"
    assert box.checks == 2


@pytest.mark.parametrize("raised", [OSError("no road"), ValueError("no such box")])
def test_a_machine_that_cannot_be_asked_of_its_fences_says_why(
    box: Asked, monkeypatch: pytest.MonkeyPatch, raised: Exception
) -> None:
    box.has("roofer")

    def fails(_: object) -> None:
        raise raised

    monkeypatch.setattr("hmz.coganchor.check", fails)
    why = box.refuses(fence=shut())
    assert why is not None
    assert (why.kind, str(why)) == (
        "HarnessUnrecoverable",
        f"ssh@[box] could not be asked whether it can fence: {raised}",
    )


@pytest.mark.parametrize(
    ("script", "last"),
    [
        ("echo first >&2; echo 'no road to box' >&2; exit 255", "no road to box"),
        ("exit 7", "exit status 7"),
    ],
)
def test_a_machine_that_could_not_say_is_answered_for_in_its_own_words(
    box: Asked, monkeypatch: pytest.MonkeyPatch, script: str, last: str
) -> None:
    def command(_self: AnchorConfig, _argv: Sequence[str]) -> list[str]:
        return ["/bin/sh", "-c", script]

    monkeypatch.setattr(AnchorConfig, "command", command)
    why = box.refuses()
    assert why is not None
    assert (why.kind, str(why)) == (
        "HarnessUnrecoverable",
        f"ssh@[box] could not be asked whether Roofer is there: {last}",
    )


def test_a_machine_that_does_not_say_is_not_waited_for_and_what_asked_is_ended(
    box: Asked, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    noted = tmp_path / "pid"

    def command(_self: AnchorConfig, _argv: Sequence[str]) -> list[str]:
        return ["/bin/sh", "-c", f"sleep 600 & echo $! > {noted}; wait"]

    monkeypatch.setattr(AnchorConfig, "command", command)
    monkeypatch.setattr(asking, "_ASKING", 1.0)
    why = box.refuses()
    assert why is not None
    assert str(why) == "ssh@[box] did not say within 1s whether Roofer is there"
    assert why.kind == "HarnessUnrecoverable"
    child = int(noted.read_text())
    ends = time.monotonic() + 10
    while _runs(child):
        assert time.monotonic() < ends, "what it started goes on"
        time.sleep(0.01)


def _runs(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def test_a_session_given_up_does_not_wait_for_what_another_asked(
    box: Asked, monkeypatch: pytest.MonkeyPatch
) -> None:
    box.has("roofer")
    entered, goes_on = threading.Event(), threading.Event()
    answered: list[Fault | None] = []

    def check(_: object) -> dict[str, Any]:
        entered.set()
        assert goes_on.wait(60)
        return box.hello

    monkeypatch.setattr("hmz.coganchor.check", check)
    first = threading.Thread(
        target=lambda: answered.append(box.refuses(fence=shut())), daemon=True
    )
    first.start()
    assert entered.wait(60)
    cancelled = Cancelled()
    cancelled.set()
    with pytest.raises(Fault) as refused:
        box.refuses(fence=shut(), cancelled=cancelled)
    assert refused.value.kind == "Cancelled"
    goes_on.set()
    first.join(60)
    assert answered == [None]
