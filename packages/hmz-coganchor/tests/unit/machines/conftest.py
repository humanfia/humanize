"""A `docker`, a `container` and a target handshake, faked, so no machine is ever reached."""

from __future__ import annotations

import shutil
import subprocess

import pytest

import hmz.coganchor
from tests.support.coganchor.machines import Handshake, Runs


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch) -> Runs:
    """Every command run, answered by rules; `docker` and `container` on `PATH`."""
    faked = Runs()
    monkeypatch.setattr(subprocess, "run", faked)

    def which(name: str, *_: object, **__: object) -> str | None:
        return None if name in faked.absent else f"/usr/bin/{name}"

    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    return faked


@pytest.fixture
def handshake(monkeypatch: pytest.MonkeyPatch) -> Handshake:
    faked = Handshake()
    monkeypatch.setattr(hmz.coganchor, "check", faked)
    return faked
