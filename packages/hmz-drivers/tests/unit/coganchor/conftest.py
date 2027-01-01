"""What a unit test of `hmz.coganchor` may ask for: a store of Humanize's with something in it."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from hmz.drivers._internal.places import data


@pytest.fixture
def data_store() -> Path:
    """The test's data directory, one of Humanize's stores, with the daemon's secrets in it.

    Returns:
      It, its links followed: `secrets.json` in it says `the daemon's secrets`.
    """
    held = Path(os.path.realpath(data()))
    held.mkdir(parents=True, exist_ok=True)
    (held / "secrets.json").write_text("the daemon's secrets\n")
    return held
