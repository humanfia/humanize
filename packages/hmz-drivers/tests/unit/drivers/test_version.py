"""The release the drivers say they are of."""

from __future__ import annotations

import importlib.metadata
import shutil
from importlib.util import module_from_spec, spec_from_file_location
from typing import TYPE_CHECKING

import pytest

from hmz.drivers._internal import version as told
from hmz.drivers._internal.version import version

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def _nothing_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)


def test_the_version_is_the_installed_one() -> None:
    assert version() == importlib.metadata.version("hmz")


@pytest.mark.usefixtures("_nothing_installed")
@pytest.mark.parametrize(
    ("kept", "said"), [("drivers/1.2.3b1", "1.2.3b1"), ("packages/hmz-drivers", "")]
)
def test_the_version_is_that_of_the_release_it_was_fetched_for(
    tmp_path: Path, kept: str, said: str
) -> None:
    """Where the daemon keeps what it fetched; anywhere else, unknown."""
    at = tmp_path / kept / "_kit/hmz/drivers/_internal/version.py"
    at.parent.mkdir(parents=True)
    shutil.copy(told.__file__, at)
    spec = spec_from_file_location("fetched", at)
    assert spec is not None
    assert spec.loader is not None
    fetched = module_from_spec(spec)
    spec.loader.exec_module(fetched)
    assert fetched.version() == (said or "unknown")
