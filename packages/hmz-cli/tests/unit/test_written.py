"""A file a client writes whole, and the settings of an earlier release made into TOML."""

from __future__ import annotations

import os
import stat
import tomllib
from typing import TYPE_CHECKING

import pytest

from hmz.cli._internal import settings
from hmz.cli._internal.atomic import writes

if TYPE_CHECKING:
    from pathlib import Path


def test_a_new_file_gets_what_the_umask_leaves(tmp_path: Path) -> None:
    at = tmp_path / "file"
    was = os.umask(0o027)
    try:
        writes(at, "x")
    finally:
        os.umask(was)

    assert stat.S_IMODE(at.stat().st_mode) == 0o640


def test_a_missing_directory_is_an_os_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        writes(tmp_path / "missing" / "file", "x")

    assert list(tmp_path.iterdir()) == []


def test_a_yaml_file_is_converted_fixed_as_toml_holds_its_keys() -> None:
    """YAML reads a plain `on` as true and `123` as a number: both name a runtime by that text."""
    said = settings.from_yaml(
        "runtimes:\n"
        "  ssh:\n"
        "    on:\n      host: one.example.test\n"
        "    123:\n      host: two.example.test\n"
        "workspaces:\n"
        "  /x:\n    flows:\n      build:\n        envs:\n"
        "          one: ssh@on/x\n"
        "          two: ssh@123/x\n"
        "          host: ssh@gpu/x\n"
    )
    held = tomllib.loads(said)

    assert set(held["runtimes"]["ssh"]) == {"on", "123"}
    assert held["workspaces"]["/x"]["flows"]["build"]["envs"] == {
        "one": "ssh@on/x",
        "two": "ssh@123/x",
        # No runtime is named this, so it is a host.
        "host": "ssh@[gpu]/x",
    }
    assert held[settings.SPELLED] == settings.SPELLING
