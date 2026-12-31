"""What the processes of drivers leave beside the modules they import, and what they heed.

`protocol/harnessdriver/effects.yaml` and `protocol/envdriver/effects.yaml`: what Python compiled
of Humanize's own, of what it stands on and of the standard library, and nothing beside a driver,
one of Humanize's own among them, what a driver depends on, or a flow.
"""

from __future__ import annotations

import json
import os
import shutil
import site
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

import hmz
from tests.support.installed import Installation, compiled

from ...support.harness_owner import BUILTIN

if TYPE_CHECKING:
    from collections.abc import Mapping

#: A driver from elsewhere, by its type, which imports a module of its own. Its directory holds
#: an `hmz` of its own too, which is none of Humanize's.
MODULE = "import box_more\nimport hmz.boxed\n\nclass Box:\n    pass\n"


@pytest.fixture
def humanize(tmp_path: Path) -> Path:
    """A copy of Humanize that nothing was compiled of yet."""
    site = tmp_path / "site"
    for one in hmz.__path__:
        shutil.copytree(
            one,
            site / "hmz",
            ignore=shutil.ignore_patterns("__pycache__"),
            dirs_exist_ok=True,
        )
    return site


def package(at: Path, kind: str) -> Path:
    (at / "hmz").mkdir(parents=True)
    (at / "hmz.toml").write_text(
        f'format = "0"\ntype = "{kind}"\nid = "box"\nname = "Box"\n'
        'description = "A box."\n\n[driver]\nobject = "box:Box"\n'
    )
    (at / "box.py").write_text(MODULE)
    (at / "box_more.py").write_text("")
    (at / "hmz" / "boxed.py").write_text("")
    return at


def hosts(kit: Path) -> Path:
    """An environment that has a copy of Humanize as the daemon's has its own: by a path file.

    What that stands on is found where this Python has it, and none of it is kept there.
    """
    at = kit.with_name(f"{kit.name}-hosts")
    python = at / "bin" / "python3"
    if not python.exists():
        base = Path(os.path.realpath(getattr(sys, "_base_executable", sys.executable)))
        python.parent.mkdir(parents=True)
        python.symlink_to(base)
        (at / "pyvenv.cfg").write_text(f"home = {base.parent}\n")
        packages = at / "lib" / Path(os.__file__).parent.name / "site-packages"
        packages.mkdir(parents=True)
        lines = (str(one) for one in (kit, *site.getsitepackages()))
        (packages / "hmz.pth").write_text("\n".join(lines))
    return python


def ran(
    of: Path | Installation,
    *argv: str,
    said: str = "",
    env: Mapping[str, str] | None = None,
    on: Path | None = None,
) -> str:
    """All a process says that is told some lines, and whose input ends once each is answered.

    It is started as the daemon starts it, on a Python that has a copy of Humanize or is an
    installation of it.
    """
    kept = {
        name: value
        for name, value in os.environ.items()
        if name not in {"PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"}
    }
    python = of.hosts if isinstance(of, Installation) else hosts(of)
    with subprocess.Popen(
        [python, "-EPm", *argv],
        env={**kept, **(env or {})},
        cwd=on,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        assert process.stdin is not None
        assert process.stdout is not None
        answers: list[str] = []
        for line in said.splitlines(keepends=True):
            process.stdin.write(line)
            process.stdin.flush()
            answers.append(process.stdout.readline())
        return "".join(answers) + process.communicate(timeout=60)[0]


def asked(root: Path, id_: str = "box") -> str:
    """The lines a driver's process is asked what it is with."""
    named = tomllib.loads((root / "hmz.toml").read_text())["driver"]["object"]
    plugin = {"id": id_, "root": str(root), "format": "0", "object": named}
    owner = {"pid": os.getpid(), "started": "2026-01-01T00:00:00Z"}
    hello = {"protocol": "1", "owner": owner, "plugin": plugin}
    calls: list[tuple[str, dict[str, Any]]] = [
        ("driver.hello", hello),
        ("driver.prepare", {}),
        ("driver.info", {}),
    ]
    return "".join(
        f"{json.dumps({'jsonrpc': '2.0', 'id': n, 'method': of, 'params': params})}\n"
        for n, (of, params) in enumerate(calls)
    )


@pytest.fixture
def installation(tmp_path: Path) -> Installation:
    return Installation(tmp_path / "installed")


#: Stands in for uv, which installs what a driver depends on where it is told to.
UV = """#!/bin/sh
while [ "$1" != --target ]; do shift; done
mkdir -p "$2" && : > "$2/box_depends.py"
"""


def depends(at: Path) -> tuple[Path, dict[str, str]]:
    """Has a driver from elsewhere depend on something: where that is installed, and with what."""
    said = (at / "hmz.toml").read_text()
    (at / "hmz.toml").write_text(f'dependencies = ["box-depends"]\n{said}')
    (at / "box_more.py").write_text("import box_depends\n")
    programs = at.parent / "programs"
    programs.mkdir()
    (programs / "uv").write_text(UV)
    (programs / "uv").chmod(0o755)
    cache = at.parent / "cache"
    return cache, {
        "PATH": f"{programs}:/usr/bin:/bin",
        "XDG_CACHE_HOME": str(cache),
    }


@pytest.mark.parametrize("kind", ["harness-driver", "env-driver"])
def test_a_driver_s_process_keeps_what_it_compiled_of_an_installation_alone(
    installation: Installation, tmp_path: Path, kind: str
) -> None:
    """INV-HRNDRV-006, INV-ENVDRV-006."""
    root = package(tmp_path / "box", kind)
    cache, env = depends(root)

    said = ran(installation, "hmz.drivers", said=asked(root), env=env)

    # It was imported with all it depends on, and is refused for what it is.
    assert "Box" in said
    assert "box_depends" not in said
    assert list(cache.rglob("box_depends.py")) != []
    kept = installation.compiled()
    serves = f"hmz/drivers/{kind.removesuffix('-driver')}driving/serving"
    # Imported once the driver is known, all three.
    ours = {f"site-packages/{one}" for one in (serves, "packaging/requirements")}
    assert ours | {"tarfile"} <= kept
    # Nowhere else, wherever that is.
    assert {f"{installation.library.relative_to(tmp_path)}/{one}" for one in kept} == (
        compiled(tmp_path)
    )


def test_a_driver_from_elsewhere_is_so_among_the_packages_of_this_python(
    installation: Installation,
) -> None:
    """INV-HRNDRV-006, INV-ENVDRV-006: whoever wrote it may have installed it there."""
    for kind in ("harness-driver", "env-driver"):
        root = package(installation.site / kind, kind)
        assert "Box" in ran(installation, "hmz.drivers", said=asked(root))
        assert compiled(root) == set(), kind
    line = (str(installation.site / "env-driver"), "-", "h", "--", "true")
    assert "Box" in ran(installation, "hmz.envdrivers.bridge", *line)
    assert compiled(installation.site / "env-driver") == set()
    # However it is spelled.
    said = ran(
        installation, "hmz.envdrivers.bridge", "env-driver", *line[1:], on=root.parent
    )
    assert "Box" in said
    assert compiled(root) == set()


@pytest.mark.parametrize("kind", ["harness-driver", "env-driver"])
def test_an_installation_within_a_driver_from_elsewhere_is_one(
    installation: Installation, tmp_path: Path, kind: str
) -> None:
    """INV-HRNDRV-006, INV-ENVDRV-006: whoever writes a driver may have it beside its source."""
    root = package(tmp_path, kind)

    assert "Box" in ran(installation, "hmz.drivers", said=asked(root))

    kept = installation.compiled()
    serves = f"hmz/drivers/{kind.removesuffix('-driver')}driving/serving"
    assert {f"site-packages/{serves}", "tarfile"} <= kept
    assert len(compiled(root)) == len(kept)


@pytest.mark.parametrize("own", ["claude", "ssh"])
def test_a_driver_of_humanizes_own_is_left_as_any_other(
    tmp_path: Path, own: str
) -> None:
    """INV-HRNDRV-006, INV-ENVDRV-006."""
    drivers = tmp_path / "drivers"
    for one in ("_kit", own):
        shutil.copytree(
            BUILTIN / one,
            drivers / one,
            ignore=shutil.ignore_patterns("__pycache__"),
        )

    said = ran(drivers / "_kit", "hmz.drivers", said=asked(drivers / own, own))

    assert '"error"' not in said
    assert "hmz/drivers/_internal/wire" in compiled(drivers / "_kit")
    assert compiled(drivers / own) == set()


def test_a_driver_s_process_compiles_nothing_for_the_worker_of_a_flow(
    installation: Installation, tmp_path: Path
) -> None:
    """The library of flows is none of a driver's, which runs where it is not installed."""
    flows = installation.site / "hmz" / "flows"
    ran(installation, "hmz.drivers", said=asked(package(tmp_path / "a", "env-driver")))
    assert compiled(flows) == set()
    shutil.rmtree(flows)

    said = ran(
        installation, "hmz.drivers", said=asked(package(tmp_path / "b", "env-driver"))
    )

    assert "Box" in said


def test_a_driver_s_process_leaves_an_installation_nobody_may_write_to(
    installation: Installation, tmp_path: Path
) -> None:
    """INV-HRNDRV-006, INV-ENVDRV-006: nothing is written, and nothing said of it."""
    root = package(tmp_path / "box", "env-driver")
    with installation.kept_from_writing():
        if os.access(installation.library, os.W_OK):
            pytest.skip("whoever runs this may write anywhere")
        said = ran(installation, "hmz.drivers", said=asked(root))

    assert installation.compiled() == set()
    assert said == ran(installation, "hmz.drivers", said=asked(root))


def test_a_bridge_leaves_what_its_driver_depends_on(
    installation: Installation, tmp_path: Path
) -> None:
    """INV-ENVDRV-006."""
    root = package(tmp_path / "box", "env-driver")
    (root / "box_more.py").write_text("import box_depends\n")
    site = tmp_path / "depended"
    site.mkdir()
    (site / "box_depends.py").write_text("")
    line = ["--site", str(site), str(root), "-", "h", "--", "true"]

    said = ran(installation, "hmz.envdrivers.bridge", *line)

    assert "Box" in said
    assert "box_depends" not in said
    assert "asyncio/runners" in installation.compiled()
    assert compiled(root) == compiled(site) == set()


@pytest.mark.parametrize("kind", ["harness-driver", "env-driver"])
def test_a_driver_s_process_keeps_what_it_compiled_of_humanize_alone(
    humanize: Path, tmp_path: Path, kind: str
) -> None:
    root = package(tmp_path / "box", kind)

    said = ran(humanize, "hmz.drivers", said=asked(root))

    # It was imported, and is refused for what it is.
    assert "Box" in said
    serves = f"hmz/drivers/{kind.removesuffix('-driver')}driving/serving"
    assert serves in compiled(humanize)
    assert compiled(root) == set()


def test_what_is_kept_of_another_source_is_kept_anew(
    humanize: Path, tmp_path: Path
) -> None:
    root = package(tmp_path / "box", "env-driver")
    ran(humanize, "hmz.drivers", said=asked(root))
    source = humanize / "hmz" / "drivers" / "manifest.py"
    (kept,) = (source.parent / "__pycache__").glob("manifest.*.pyc")
    was = kept.stat().st_mtime_ns
    ran(humanize, "hmz.drivers", said=asked(root))
    assert kept.stat().st_mtime_ns == was

    source.write_text(f"{source.read_text()}\n# more\n")
    ran(humanize, "hmz.drivers", said=asked(root))

    assert kept.stat().st_mtime_ns != was


def test_a_bridge_leaves_nothing_beside_its_driver(
    humanize: Path, tmp_path: Path
) -> None:
    root = package(tmp_path / "box", "env-driver")

    said = ran(humanize, "hmz.envdrivers.bridge", str(root), "-", "h", "--", "true")

    assert "Box" in said
    assert compiled(root) == set()


@pytest.mark.parametrize("of", ["a host", "a bridge"])
def test_what_is_kept_is_what_it_is_whatever_a_variable_has_python_do(
    humanize: Path, tmp_path: Path, of: str
) -> None:
    """INV-HRNDRV-006, INV-ENVDRV-006: those the user has set are for other programs."""
    root = package(tmp_path / "box", "env-driver")
    line = [str(root), "-", "h", "--", "true"]
    argv, said = (["hmz.envdrivers.bridge", *line], "")
    if of == "a host":
        argv, said = (["hmz.drivers"], asked(root))
    elsewhere = tmp_path / "elsewhere"

    for variables in (
        {"PYTHONPYCACHEPREFIX": str(elsewhere)},
        {"PYTHONDONTWRITEBYTECODE": "1"},
    ):
        assert "Box" in ran(humanize, *argv, said=said, env=variables)
        kept = compiled(humanize)
        assert "hmz/drivers/_internal/compiled" in kept
        assert compiled(root) == set()
        assert not elsewhere.exists()
        for one in humanize.rglob("__pycache__"):
            shutil.rmtree(one)


#: A driver that is refused for what it found: which module, and what a program it starts is given.
FINDS = """\
import importlib.util, os, subprocess, sys

there = importlib.util.find_spec("theirs") is not None
shows = "import os; print(os.environ['PYTHONPATH'], os.environ['PYTHONUTF8'])"
ran = subprocess.run([sys.executable, "-c", shows], capture_output=True, text=True)
raise RuntimeError(f"found: {there}; given: {ran.stdout.strip()}.")
"""


@pytest.mark.parametrize("kind", ["harness-driver", "env-driver"])
def test_a_host_heeds_no_variable_of_pythons_and_hands_each_on(
    humanize: Path, tmp_path: Path, kind: str
) -> None:
    """`servers.stdio` of both `asyncapi.yaml`."""
    root, users = package(tmp_path / "box", kind), tmp_path / "users"
    (root / "box.py").write_text(FINDS)
    users.mkdir()
    (users / "theirs.py").write_text("")
    env = {"PYTHONPATH": str(users), "PYTHONUTF8": "1"}

    said = ran(humanize, "hmz.drivers", said=asked(root), env=env)

    assert f"found: False; given: {users} 1." in said
