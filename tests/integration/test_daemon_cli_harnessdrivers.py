"""`hmz driver harness`, asked of a real daemon over its socket, and the SDK's `HarnessDrivers`.

A harness driver package the test writes, depending on one package that a `uv` of the test's own
installs: installed from its directory and from an archive of it, alongside a copy in the
project's `.hmz/harnessdrivers`, an invalid one skipped with why, one that will not load said so,
Humanize's own listed as legacy beside them, and removed.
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
from hmz.sdk import HarnessDrivers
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

#: A driver of no CLI at all: a profile, and an agent and a config that are never built.
DRIVER = """from hmz.harnessdrivers import Profile


class Agent:
    pass


class Config:
    pass


class Toy:
    profile = Profile(
        name="{id}",
        aliases=("{id}", "{id}-code"),
        home_var="",
        home_dir=".{id}",
        logs=(),
        efforts=(),
    )
    agent = Agent
    config = Config
"""


def _package(at: Path, id_: str = "toy", *, dependencies: str = '"six"') -> Path:
    at.mkdir(parents=True)
    module = f"{id_.replace('-', '_')}_driver_{at.parent.name.replace('.', '_').replace('-', '_')}"
    (at / "hmz.toml").write_text(
        f'format = "0"\ntype = "harness-driver"\nid = "{id_}"\nname = "Toy Code"\n'
        f"dependencies = [{dependencies}]\n\n"
        f'[driver]\nobject = "{module}:Toy"\naliases = ["{id_}-code"]\n'
        'agent-mixins = ["fork"]\n'
    )
    (at / f"{module}.py").write_text(DRIVER.replace("{id}", id_))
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


def _packaged(said: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """The drivers listed that are packages of the test's own, by id and place."""
    return [
        (one["id"], one["origin"])
        for one in said
        if one["origin"] not in ("legacy", "builtin")
    ]


def test_listing_skips_a_project_driver_without_importing_it(
    capsys: pytest.CaptureFixture[str], workspace: Path
) -> None:
    """INV-HRNDRV-001: discovery reads only the manifest of a workspace driver."""
    source = _package(workspace / ".hmz" / "harnessdrivers" / "toy", dependencies="")
    (module,) = source.glob("*.py")
    marker = workspace / "imported"
    with module.open("a") as out:
        out.write(f"\nfrom pathlib import Path\nPath({str(marker)!r}).touch()\n")

    listed = _json(capsys, "driver", "harness", "list")
    assert not marker.exists()
    assert any(one["at"] == str(source) for one in listed["skipped"])


def test_a_project_source_cannot_hide_an_installed_driver(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, workspace: Path
) -> None:
    source = _package(tmp_path / "toy")

    installed = _json(capsys, "driver", "harness", "install", str(source))

    touched = installed["touched"]
    assert installed["said"] == "installed toy"
    assert (touched["id"], touched["origin"]) == ("toy", "user")
    assert touched["at"] == str(data() / "harnessdrivers" / "toy")
    assert touched["installed"]["url"] == str(source)
    assert touched["ready"]
    assert touched["loads"], touched["error"]
    assert (touched["aliases"], touched["agent_mixins"]) == (["toy-code"], ["fork"])
    assert (Path(touched["site"]) / "six.py").is_file()

    mine = workspace / ".hmz" / "harnessdrivers"
    _package(mine / "toy", dependencies="")
    # REQ-HRNDRV-002: a manifest missing the required driver fields is rejected.
    (mine / "bad").mkdir()
    (mine / "bad" / "hmz.toml").write_text('format = "0"\ntype = "harness-driver"\n')
    broken = _package(data() / "harnessdrivers" / "broken", "broken", dependencies="")
    (broken / "hmz.toml").write_text(
        (broken / "hmz.toml").read_text().replace(":Toy", ":Nothing")
    )
    listed = _json(capsys, "driver", "harness", "list")
    assert _packaged(listed["harness_drivers"]) == [
        ("broken", "user"),
        ("toy", "user"),
    ]
    # Humanize's own drivers are listed after them, packages of its own or not yet.
    own = {
        one["id"]: one
        for one in listed["harness_drivers"]
        if one["origin"] in ("legacy", "builtin")
    }
    assert (own["claude"]["name"], own["claude"]["origin"]) == (
        "Claude Code",
        "builtin",
    )
    assert {one["id"]: one["loads"] for one in listed["harness_drivers"]}[
        "broken"
    ] is False
    assert listed["shadowed"] == []
    skipped, source = listed["skipped"]
    assert source["at"] == str(mine / "toy")
    assert "driver harness install" in source["why"]
    assert skipped["at"] == str(mine / "bad")
    assert "id: Field required" in skipped["why"]

    shown = _json(capsys, "driver", "harness", "show", "toy-code")
    assert (shown["id"], shown["origin"], shown["site"]) == (
        "toy",
        "user",
        touched["site"],
    )
    assert shown["shadowed"] == []
    assert (
        _json(capsys, "driver", "harness", "show", "nope", status=1)["error"]["code"]
        == 404
    )

    removed = _json(capsys, "driver", "harness", "rm", "toy", "-y")
    assert (removed["said"], removed["removed"]) == ("removed toy", True)
    again = _json(capsys, "driver", "harness", "rm", "toy", "-y", status=1)
    assert again["error"]["code"] == 400
    assert "driver harness install" not in again["error"]["message"]
    assert (mine / "toy" / "hmz.toml").is_file()
    missing = _json(capsys, "driver", "harness", "show", "toy", status=1)
    assert missing["error"]["code"] == 404
    assert "driver harness install" in missing["error"]["message"]


def test_an_archive_is_installed_and_the_sdk_sees_it(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    packed = _package(tmp_path / "boxed", "boxed")
    archive = tmp_path / "boxed.tar.gz"
    with tarfile.open(archive, "w:gz") as writing:
        writing.add(packed, arcname="boxed")

    assert (
        _json(capsys, "driver", "harness", "install", str(archive))["touched"]["id"]
        == "boxed"
    )

    drivers = HarnessDrivers()
    assert [
        one.id for one in drivers.all() if one.origin not in ("legacy", "builtin")
    ] == ["boxed"]
    found = drivers.find("boxed-code")
    assert found is not None
    assert found.installed is not None
    assert found.installed.url == str(archive)
    assert drivers.find("nope") is None
    assert drivers.remove("boxed") is True
    assert [
        one for one in drivers.all() if one.origin not in ("legacy", "builtin")
    ] == []
