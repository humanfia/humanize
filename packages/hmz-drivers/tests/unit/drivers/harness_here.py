"""One harness driver's package, served in the test's own process with sessions opened on it.

What is asked of it is what its document has, and the session it answers is looked at from
within: what its engine is configured with is no part of any answer.
"""

from __future__ import annotations

import contextlib
import errno
import shutil
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import harnessed
from hmz.coganchor.owned import Owner, Refused
from hmz.coganchor.providers import lent
from hmz.drivers._internal.hello import Plugin
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers._internal.wire import Fault
from hmz.drivers.harnessdriving import params, placing
from hmz.drivers.harnessdriving.opening import opened
from hmz.drivers.harnessdriving.served import Served
from hmz.drivers.harnessdriving.turn import Turn

from ...support.harness_owner import SCRIPTED, unchanged
from ...support.harness_talk import opening

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping

    from hmz.drivers.harnessdriving.cutting import Origin
    from hmz.drivers.harnessdriving.session import Session

AUTO: dict[str, Any] = {"kind": "auto"}
ENV: dict[str, Any] = {"kind": "env"}
#: On this machine, wherever the work is.
HERE: dict[str, Any] = {
    "kind": "env",
    "on": {"driver": "local", "provider": "", "workdir": "/"},
}
#: On the machine another environment of the run is open on.
GPU: dict[str, Any] = {
    "kind": "env",
    "on": {"driver": "ssh", "provider": "gpu", "workdir": "/"},
}


@dataclass(frozen=True, slots=True)
class At:
    """Where a session works, and where its owner has put its CLI for that.

    Attributes:
      driver: The env driver of the work.
      provider: Which of its machines.
      harness: Where the harness was asked to run.
      where: Where it runs, as `runs` says.
      cwd: What directory it runs in, where that is not the one of the work.
    """

    driver: str = "ssh"
    provider: str = "box"
    harness: Mapping[str, Any] = field(default_factory=lambda: AUTO)
    where: str = "here"
    cwd: str | None = None

    def asks(self, **over: Any) -> At:
        """The same, its harness asked for with that besides."""
        return replace(self, harness={**self.harness, **over})

    def placement(self, workdir: str) -> dict[str, Any]:
        return {
            "driver": self.driver,
            "provider": self.provider,
            "workdir": workdir,
            "harness": self.harness,
        }


#: This machine has both.
LOCAL = At("local", "")
#: Work on another machine, whose CLI runs here in a mirror at a path of its own.
MIRRORED = At(cwd="/mirrors/w")
#: The CLI runs where the work is.
THERE = At(where="there")
#: And on a third machine.
APART = At(harness=GPU, where="apart")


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
      owner: Who starts its CLIs: one that has started none, unless a test has another.
      asked: What the owner was asked besides, which it refused.
    """

    def __init__(self, root: Path, id_: str = "scripted") -> None:
        # The manifest says which object it is, which only a driver of another format reads here.
        self.served = Served(Plugin(id=id_, root=root, format="0", object="x:y"))
        self.served.registers()
        self.peer = Peer()
        self.asked: list[str] = []
        self.owner = Owner(self._refuses)
        self.n = 0

    def _refuses(self, method: str, *_: Any, **__: Any) -> dict[str, Any]:
        self.asked.append(method)
        raise Refused(errno.EACCES, f"this owner does no {method}")

    def runs(
        self, at: At, workdir: str, sessions: str | None = None, **over: Any
    ) -> dict[str, Any]:
        """Where the owner runs the CLI of a session."""
        named = f".{self.served.id}"
        home = str(Path.home() / named) if at.where == "here" else f"/home/it/{named}"
        kept = home if sessions is None else f"{sessions}/{self.served.id}"
        return {
            "where": at.where,
            "cwd": at.cwd or workdir,
            "home": home,
            "kept": kept,
            "given": None,
            "unpacked": None,
            "skills": None,
            "answers": False,
            "fenced": False,
            "native": False,
            "tools": ["hmz-tools", "--stdio"],
            "hook": ["hmz-hook"],
            **over,
        }

    def opens(
        self,
        at: At = LOCAL,
        *,
        workdir: str = "/w/desk",
        cancelled: Cancelled | None = None,
        forked: Origin | None = None,
        **over: Any,
    ) -> Session:
        self.n += 1
        runs = self.runs(at, workdir, over.get("sessions"), **over.pop("runs", {}))
        placement = {**at.placement(workdir), **over.pop("placed", {})}
        asked = opening(workdir, f"s{self.n}", placement=placement, runs=runs, **over)
        peer: Any = self.peer
        return opened(
            self.served,
            params.SessionOpen.model_validate(asked),
            peer,
            self.owner,
            Cancelled() if cancelled is None else cancelled,
            forked,
        )

    def moves(
        self, session: Session, at: At = LOCAL, *, workdir: str = "/w/desk", **over: Any
    ) -> bool:
        """Has a session's next turns work somewhere else."""
        said = params.Placement.model_validate(at.placement(workdir))
        runs = params.Runs.model_validate(
            self.runs(at, workdir, session.sessions, **over)
        )
        return session.moves(placing.placed(said), runs, Cancelled())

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


def lacking(package: Path, *mixins: str) -> None:
    """Has a package's manifest say that its harness has not these."""
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    for one in mixins:
        assert f'"{one}"' in said
        said = said.replace(f'    "{one}",\n', "")
    manifest.write_text(said, encoding="utf-8")


def refusal(does: Callable[[], object], kind: str) -> str:
    """What something is refused with, which is of this kind."""
    with pytest.raises(Fault) as refused:
        does()
    assert refused.value.kind == kind, str(refused.value)
    return str(refused.value)


def runs(session: Session) -> tuple[str, str]:
    """Where a session's CLI runs, and in what directory."""
    return session.owned.runs.where, session.owned.runs.cwd
