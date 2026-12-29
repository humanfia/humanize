"""A driver package put where an installed one stands, as `hmz driver ... install` leaves it.

Installing is the daemon's. A test of what loads a driver needs one that is installed, and no
more of an install than its result: the copy in the user's place, its record in it, and what
it depends on there.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
from typing import TYPE_CHECKING

from hmz.drivers import harnessdriving
from hmz.drivers.envdriving import RECORD, Installed, prepared, user
from hmz.drivers.manifest import EnvDriver, HarnessDriver, read

if TYPE_CHECKING:
    from pathlib import Path


def placed(source: Path) -> Path:
    """Copies the driver package at `source` into the user's place, and says where it is."""
    said = read(source)
    assert isinstance(said, EnvDriver | HarnessDriver)
    root = user() if isinstance(said, EnvDriver) else harnessdriving.user()
    at = root / said.id
    shutil.rmtree(at, ignore_errors=True)
    shutil.copytree(source, at, ignore=shutil.ignore_patterns("__pycache__", RECORD))
    prepared(said)
    record = Installed(id=said.id, url=str(source))
    (at / RECORD).write_text(json.dumps(dataclasses.asdict(record)), encoding="utf-8")
    if isinstance(said, HarnessDriver):
        harnessdriving.forget()
    return at
