"""`hmz driver env`, asked of a real daemon over its socket, and the SDK's `EnvDrivers`.

A driver package the test writes, depending on one package that a `uv` of the test's own
installs: installed from its directory and from an archive of it, alongside a copy in the
project's `.hmz/envdrivers`, an invalid one skipped with why, and removed.
"""

from __future__ import annotations

import json
import os
import stat
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz import cli
from hmz.daemon._internal.places import data
from hmz.sdk import EnvDrivers
from tests.support.doubles_daemon import hosting, project

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.timeout(120)]

#: `uv pip install --target DIR REQ...`, stood in for: a module per requirement in `DIR`.
UV = """#!/bin/sh
target=""
while [ "$#" -gt 0 ]; do
  if [ "$1" = "--target" ]; then target="$2"; shift 2; break; fi
  shift
done
mkdir -p "$target"
for one in "$@"; do : > "$target/$one.py"; done
"""


def _package(at: Path, id_: str = "toy", *, dependencies: str = '"six"') -> Path:
    at.mkdir(parents=True)
    (at / "hmz.toml").write_text(
        f'format = "0"\ntype = "env-driver"\nid = "{id_}"\nname = "Toy"\n'
        f"dependencies = [{dependencies}]\n\n"
        '[driver]\nobject = "toy_driver:Toy"\nenv-mixins = ["image"]\n'
        'pool = "compute"\n'
    )
    (at / "toy_driver.py").write_text("class Toy:\n    pass\n")
    return at


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "uv").write_text(UV)
    (bin_ / "uv").chmod(stat.S_IRWXU)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    at = project(tmp_path, monkeypatch)
    with hosting():
        yield at.resolve()


def _json(capsys: pytest.CaptureFixture[str], *line: str, status: int = 0) -> Any:
    capsys.readouterr()
    assert cli.main([*line, "--json"]) == status
    said = capsys.readouterr()
    assert said.err == ""
    return json.loads(said.out)


def test_a_project_source_cannot_hide_an_installed_driver(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, workspace: Path
) -> None:
    source = _package(tmp_path / "toy")

    installed = _json(capsys, "driver", "env", "install", str(source))

    touched = installed["touched"]
    assert installed["said"] == "installed toy current"
    assert (touched["id"], touched["origin"]) == ("toy", "user")
    assert touched["at"] == str(data() / "envdrivers" / "toy")
    assert touched["installed"]["url"] == str(source)
    assert touched["ready"]
    assert touched["dependencies"] == ["six"]
    assert (Path(touched["site"]) / "six.py").is_file()

    mine = workspace / ".hmz" / "envdrivers"
    _package(mine / "toy", dependencies="")
    (mine / "bad").mkdir()
    (mine / "bad" / "hmz.toml").write_text('format = "0"\ntype = "env-driver"\n')
    listed = _json(capsys, "driver", "env", "list")
    # Humanize's own, found as `builtin`, are listed beside it.
    assert [
        (one["id"], one["origin"])
        for one in listed["env_drivers"]
        if one["origin"] != "builtin"
    ] == [("toy", "user")]
    assert listed["shadowed"] == []
    skipped, source = listed["skipped"]
    assert source["at"] == str(mine / "toy")
    assert "driver env install" in source["why"]
    assert skipped["at"] == str(mine / "bad")
    assert "id: Field required" in skipped["why"]

    shown = _json(capsys, "driver", "env", "show", "toy")
    assert (shown["origin"], shown["site"]) == ("user", touched["site"])
    assert shown["shadowed"] == []
    assert (
        _json(capsys, "driver", "env", "show", "nope", status=1)["error"]["code"] == 404
    )

    refused = _json(capsys, "driver", "env", "rm", "toy", "-y")
    assert (refused["said"], refused["removed"]) == ("removed toy", True)
    again = _json(capsys, "driver", "env", "rm", "toy", "-y", status=1)
    assert again["error"]["code"] == 400
    assert "driver env install" not in again["error"]["message"]
    assert (mine / "toy" / "hmz.toml").is_file()
    missing = _json(capsys, "driver", "env", "show", "toy", status=1)
    assert missing["error"]["code"] == 404
    assert "driver env install" in missing["error"]["message"]


def test_an_archive_is_installed_and_the_sdk_sees_it(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    packed = _package(tmp_path / "boxed", "boxed")
    archive = tmp_path / "boxed.tar.gz"
    with tarfile.open(archive, "w:gz") as writing:
        writing.add(packed, arcname="boxed")

    assert (
        _json(capsys, "driver", "env", "install", str(archive))["touched"]["id"]
        == "boxed"
    )

    drivers = EnvDrivers()
    assert [one.id for one in drivers.all() if one.origin != "builtin"] == ["boxed"]
    found = drivers.find("boxed")
    assert found is not None
    assert found.installed is not None
    assert found.installed.url == str(archive)
    assert drivers.find("nope") is None
    assert drivers.remove("boxed") is True
    assert [one for one in drivers.all() if one.origin != "builtin"] == []
