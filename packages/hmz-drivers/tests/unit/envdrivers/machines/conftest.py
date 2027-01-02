"""A `docker` and a `container`, faked, so that no machine is ever brought up."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from .doubles_machines import Runs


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
