"""One harness driver's package, served in the test's own process with sessions opened on it.

What is asked of it is what its document has, and the session it answers is looked at from
within: what its engine is configured with is no part of any answer.
"""

from __future__ import annotations

import contextlib
import io
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import harnessed
from hmz.coganchor.providers import lent
from hmz.drivers._internal.hello import Plugin
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers._internal.wire import Fault
from hmz.drivers.harnessdriving import params, placing
from hmz.drivers.harnessdriving.asking import Machines
from hmz.drivers.harnessdriving.opening import opened
from hmz.drivers.harnessdriving.served import Served
from hmz.drivers.harnessdriving.turn import Turn

from ...support.harness_owner import SCRIPTED, unchanged
from ...support.harness_talk import opening

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping

    from hmz.coganchor.owned import Owner
    from hmz.drivers.harnessdriving.cutting import Origin
    from hmz.drivers.harnessdriving.session import Session

AUTO = {"kind": "auto"}
BOX = {"target": "ssh://box", "workspace": "/w"}
#: Work on another machine, whose mirror here is at a path of its own.
SHADOW = {**BOX, "shadow": "/mirrors/w"}
ENV = {"kind": "env"}
#: On this machine, wherever the work is.
HERE = {
    "kind": "env",
    "on": {"driver": "local", "provider": "", "workdir": "/", "anchor": None},
}
#: On the machine another environment of the run is open on.
GPU: dict[str, Any] = {
    "kind": "env",
    "on": {
        "driver": "ssh",
        "provider": "gpu",
        "workdir": "/",
        "anchor": {"target": "ssh://gpu", "workspace": "/"},
    },
}
#: What :func:`runs` says of each.
IN_MIRROR = ("ssh://box", False, "local", "/mirrors/w")
NATIVE = ("ssh://box", True, "local", None)
AFAR = ("ssh://box", False, "ssh://gpu", None)


class Peer:
    """The owner, which records all and hangs nothing that decides.

    Attributes:
      told: Every call and notification, in order.
      says: What a hook of a kind answers, in place of nothing.
    """

    def __init__(self) -> None:
        self.told: list[tuple[str, dict[str, Any]]] = []
        self.says: dict[str, dict[str, Any]] = {}

    def notify(self, method: str, **said: Any) -> None:
        self.told.append((method, said))

    def tells(self, method: str, says: Callable[[], dict[str, Any] | None]) -> bool:
        if (said := says()) is None:
            return False
        self.told.append((method, said))
        return True

    def call(self, method: str, *_cancelled: Any, **said: Any) -> dict[str, Any]:
        self.told.append((method, said))
        if method != "hook.invoke":
            return {}
        return self.says.get(said["moment"]["hook"]) or unchanged(said["moment"])


class Host:
    """One package served in this process, with sessions opened on it.

    Attributes:
      owner: Who starts its CLIs, where its driver has its owner do that; None as it does itself.
    """

    def __init__(self, root: Path, id_: str = "scripted") -> None:
        # The manifest says which object it is, which only a driver of another format reads here.
        self.served = Served(Plugin(id=id_, root=root, format="0", object="x:y"))
        self.served.registers()
        self.machines = Machines()
        self.peer = Peer()
        self.owner: Owner | None = None
        self.n = 0

    def opens(
        self,
        anchor: Mapping[str, Any] | None,
        harness: Mapping[str, Any] = AUTO,
        *,
        workdir: str = "/w/desk",
        cancelled: Cancelled | None = None,
        forked: Origin | None = None,
        **over: Any,
    ) -> Session:
        self.n += 1
        self.placement = there(anchor, harness, workdir=workdir)
        self.placement.update(over.pop("where", {}))
        asked = opening(workdir, f"s{self.n}", placement=self.placement, **over)
        peer: Any = self.peer
        return opened(
            self.served,
            params.SessionOpen.model_validate(asked),
            peer,
            self.machines,
            Cancelled() if cancelled is None else cancelled,
            forked,
            self.owner,
        )

    def turn(
        self,
        session: Session,
        prompt: str = "go",
        hooks: tuple[str, ...] = (),
        **over: Any,
    ) -> dict[str, Any]:
        self.n += 1
        asked = {
            "session_id": session.id,
            "turn_id": f"t{self.n}",
            "prompt": prompt,
            "hooks": list(hooks),
            **over,
        }
        turn = Turn(session, f"t{self.n}", Cancelled())
        return turn.taken(params.TurnStart.model_validate(asked))


@contextlib.contextmanager
def serving(root: Path, id_: str = "scripted") -> Generator[Host]:
    """A host of one package, coganchor's registry and store put back after."""
    before = harnessed.register(None)
    lent.lends(on=True)
    try:
        yield Host(root, id_)
    finally:
        lent.lends(on=False)
        harnessed.register(before)


def scripted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the scripted harness's package, whose modules are this test's own."""
    root = tmp_path / "package"
    shutil.copytree(SCRIPTED, root)
    # Its modules are kept by its root for as long as this process runs.
    named = f"scripted_{abs(hash(tmp_path)):x}"
    (root / "scripted.py").rename(root / f"{named}.py")
    manifest = (root / "hmz.toml").read_text(encoding="utf-8")
    (root / "hmz.toml").write_text(
        manifest.replace("scripted:Scripted", f"{named}:Scripted")
    )
    binaries = tmp_path / "bin"
    binaries.mkdir()
    (binaries / "scripted").write_text("#!/bin/sh\nexit 1\n")
    (binaries / "scripted").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binaries}:/usr/bin:/bin")
    return root


def ours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The same, as one of Humanize's own that starts its CLI itself, as each package then is."""
    root = scripted(tmp_path, monkeypatch)

    def packages() -> Path:
        return Path("/")

    monkeypatch.setattr("hmz.drivers.harnessdriving.served.builtin", packages)
    return root


def lacking(package: Path, *mixins: str) -> None:
    """Has a package's manifest say that its harness has not these."""
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    for one in mixins:
        assert f'"{one}"' in said
        said = said.replace(f'    "{one}",\n', "")
    manifest.write_text(said, encoding="utf-8")


def there(
    anchor: Mapping[str, Any] | None,
    harness: Mapping[str, Any] = AUTO,
    *,
    workdir: str = "/w/desk",
) -> dict[str, Any]:
    """A placement on the machine an anchor reaches, or on this one."""
    return {
        "driver": "local" if anchor is None else "ssh",
        "provider": "" if anchor is None else "box",
        "workdir": workdir,
        "anchor": anchor,
        "harness": harness,
    }


def moves(
    session: Session,
    anchor: Mapping[str, Any] | None,
    harness: Mapping[str, Any] = AUTO,
    *,
    workdir: str = "/w/desk",
) -> bool:
    """Has a session's next turns work somewhere else."""
    said = params.Placement.model_validate(there(anchor, harness, workdir=workdir))
    return session.moves(placing.placed(said), Cancelled())


def refusal(does: Callable[[], object], kind: str) -> str:
    """What something is refused with, which is of this kind."""
    with pytest.raises(Fault) as refused:
        does()
    assert refused.value.kind == kind, str(refused.value)
    return str(refused.value)


def runs(session: Session) -> tuple[str, bool, str, str | None] | None:
    """Where a session's CLI runs: the work's target, natively, elsewhere, or in what mirror."""
    machine: Any = session.machine
    if machine is None:
        return None
    anchor = machine.anchor
    return anchor.target, anchor.native, anchor.harness, anchor.shadow


class Answer:
    """A machine asked something as a turn of the controller's, which exits as told."""

    def __init__(self, returncode: int | None = 0) -> None:
        self.pid = None
        self.returncode = returncode
        self.sent: list[int] = []
        self.stdin, self.stdout, self.stderr = io.BytesIO(), io.BytesIO(), io.BytesIO()

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int | None:
        del timeout
        return self.returncode

    def send_signal(self, sig: int) -> None:
        self.sent.append(sig)


@dataclass
class Asking:
    """Every machine asked whether it has the CLI, counted: it has, unless told otherwise."""

    returncode: int = 0
    asked: list[Any] = field(default_factory=list[Any])

    def __call__(self, *argv: Any, **_: Any) -> Answer:
        self.asked.append(argv)
        return Answer(self.returncode)
