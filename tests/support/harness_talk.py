"""What a test asks of a harness driver's process, in the words of its document.

The parameters its calls take, each with everything a plain session leaves as it is, and one
session with its turns numbered.
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from tests.support.harness_owner import Owner


def agent(**over: Any) -> dict[str, Any]:
    return {
        "name": "worker",
        "harness": "scripted",
        "model": "counted-one",
        "effort": "low",
        "account": None,
        "strictness": "off",
        **over,
    }


def opening(workdir: str | Path, session_id: str = "s1", **over: Any) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "agent": agent(),
        "placement": placement(workdir),
        "permission": allowed(),
        "skills": [],
        "hooks": [],
        "tools": [],
        "clis": [],
        "sessions": None,
        "prices": {},
        **over,
    }


def placement(workdir: str | Path, **over: Any) -> dict[str, Any]:
    return {
        "driver": "local",
        "provider": "",
        "workdir": str(workdir),
        "anchor": None,
        **over,
    }


def allowed() -> dict[str, Any]:
    """A grant that holds nothing back."""
    return {"preset": "danger-full-access", "network": True}


def steps(*said: list[Any]) -> str:
    return json.dumps(said)


class Talk:
    """One session, its turns numbered."""

    def __init__(
        self, owner: Owner, workdir: Path, id_: str = "s1", **over: Any
    ) -> None:
        self.owner, self.id, self.n = owner, id_, 0
        assert owner.call("session.open", **opening(workdir, id_, **over)) == {}

    def start(self, *said: list[Any], prompt: str = "", **over: Any) -> Any:
        self.n += 1
        asked: dict[str, Any] = {
            "session_id": self.id,
            "turn_id": self.turn_id,
            "prompt": prompt or steps(*said),
            "hooks": [],
            **over,
        }
        return self.owner.start("turn.start", **asked)

    def turn(self, *said: list[Any], prompt: str = "", **over: Any) -> dict[str, Any]:
        return self.start(*said, prompt=prompt, **over).result()

    @property
    def turn_id(self) -> str:
        return f"{self.id}-t{self.n}"


def homed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *programs: str) -> Path:
    """A home of the test's own, and a directory to work in, which it answers.

    Args:
      tmp_path: What both are made under.
      monkeypatch: What sets the environment back.
      programs: The CLIs found on PATH, none of which is ever to be started.
    """
    home, binaries, workdir = (tmp_path / one for one in ("home", "bin", "work"))
    for one in (home, binaries, workdir):
        one.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in ("DATA", "CACHE", "STATE", "CONFIG"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    for name in programs:
        (binaries / name).write_text("#!/bin/sh\nexit 1\n")
        (binaries / name).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join((str(binaries), "/usr/bin", "/bin")))
    return workdir
