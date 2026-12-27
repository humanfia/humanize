"""What the processes of drivers leave beside the modules they import.

`protocol/harnessdriver/effects.yaml` and `protocol/envdriver/effects.yaml`: what Python compiled
of Humanize's own, of what it stands on and of the standard library, and nothing beside a driver
from elsewhere, what that one depends on, or a flow.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import pytest

import hmz
from tests.support.installed import Installation, compiled

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

#: A driver from elsewhere, by its type, which imports a module of its own. Its directory holds
#: an `hmz` of its own too, which is none of Humanize's.
MODULE = "import box_more\nimport hmz.boxed\n\nclass Box:\n    pass\n"


@pytest.fixture
def humanize(tmp_path: Path) -> Path:
    """A copy of Humanize that nothing was compiled of yet, first on the module path."""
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


def ran(
    site: Path | Installation,
    *argv: str,
    said: str = "",
    env: Mapping[str, str] | None = None,
    on: Path | None = None,
) -> str:
    """All a process says that is told some lines, and whose input ends once each is answered."""
    kept = {
        name: value
        for name, value in os.environ.items()
        if name not in {"PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"}
    }
    python, its = sys.executable, {"PYTHONPATH": str(site)}
    if isinstance(site, Installation):
        python, its = site.python, site.env
    with subprocess.Popen(
        [python, "-Pm", *argv],
        env={**kept, **its, **(env or {})},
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


def asked(root: Path) -> str:
    """The lines a driver's process is asked what it is with."""
    plugin = {"id": "box", "root": str(root), "format": "0", "object": "box:Box"}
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


def test_a_worker_after_a_driver_s_process_compiles_nothing(
    installation: Installation, tmp_path: Path
) -> None:
    """INV-HRNDRV-006, INV-ENVDRV-006: it is kept "for the next process", which keeps nothing."""
    for kind in ("harness-driver", "env-driver"):
        ran(installation, "hmz.drivers", said=asked(package(tmp_path / kind, kind)))
        # Whichever comes first, nothing is left to the other to keep.
        said = worker(installation, tmp_path)
        assert "the daemon is gone" in said
        assert "code object from" in said
        assert from_source(said) == [], kind
        for at in installation.library.rglob("__pycache__"):
            shutil.rmtree(at)


def worker(installation: Installation, at: Path) -> str:
    """All the worker of a flow says that no daemon is there for, with what it imported."""
    callback = {"HMZ_FLOW_CALLBACK": f"token:{at / 'nobody'}", "PYTHONVERBOSE": "1"}
    return ran(installation, "hmz.flows.worker", env=callback)


def from_source(said: str) -> list[str]:
    """The modules a verbose Python says it compiled."""
    every = re.findall(r"^# code object from '?([^'\n]+?\.py)'?$", said, re.MULTILINE)
    # Python takes the one it runs from its source each time.
    return [one for one in every if not one.endswith("hmz/flows/worker.py")]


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


def test_a_driver_s_process_keeps_what_the_workers_of_flows_import(
    humanize: Path, tmp_path: Path
) -> None:
    """effects.yaml: what Python compiled is "for the next process", whichever that is."""
    ran(humanize, "hmz.drivers", said=asked(package(tmp_path / "box", "env-driver")))
    kept = compiled(humanize)
    imports = (
        "import sys\n"
        "from hmz.flows import worker\n"
        "from hmz.flows._internal import client, engine, link, serving\n"
        "print(*(n for n in sys.modules if n.startswith('hmz.')))"
    )

    said = subprocess.run(
        [sys.executable, "-Pc", imports],
        env={**os.environ, "PYTHONPATH": str(humanize)},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()

    assert "hmz.flows._internal.serving" in said
    named = {one.replace(".", "/") for one in said}
    assert {one for one in named if one not in kept} == {
        one for one in named if f"{one}/__init__" in kept
    }


def test_what_is_kept_of_another_source_is_kept_anew(
    humanize: Path, tmp_path: Path
) -> None:
    root = package(tmp_path / "box", "env-driver")
    ran(humanize, "hmz.drivers", said=asked(root))
    source = humanize / "hmz" / "flows" / "worker.py"
    (kept,) = (source.parent / "__pycache__").glob("worker.*.pyc")
    was = kept.stat().st_mtime_ns
    ran(humanize, "hmz.drivers", said=asked(root))
    assert kept.stat().st_mtime_ns == was

    source.write_text(f"{source.read_text()}\n# more\n")
    ran(humanize, "hmz.drivers", said=asked(root))

    assert kept.stat().st_mtime_ns != was


@pytest.mark.parametrize("where", ["its own", "elsewhere", "nowhere"])
def test_nothing_is_compiled_for_workers_where_it_cannot_be_kept(
    humanize: Path, tmp_path: Path, where: str
) -> None:
    """Whoever ends a driver's process waits for it."""
    keeps = (
        "from importlib.machinery import SourceFileLoader\n"
        "from hmz.drivers._internal import compiled\n"
        "compiled.keeps_own()\n"
        "was, made = SourceFileLoader.source_to_code, []\n"
        "def counts(self, data, path, *more, **named):\n"
        "    made.append(path)\n"
        "    return was(self, data, path, *more, **named)\n"
        "SourceFileLoader.source_to_code = counts\n"
        "compiled.keeps_workers()\n"
        "print(len(made))"
    )
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in {"PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"}
    }
    if where == "elsewhere":
        env["PYTHONPYCACHEPREFIX"] = str(tmp_path / "kept")
    at = humanize / "hmz" / "flows"
    every = [one for one in (at, *at.rglob("*")) if one.is_dir()]
    if where == "nowhere":
        for one in every:
            one.chmod(0o555)
        if os.access(at, os.W_OK):
            pytest.skip("whoever runs this may write anywhere")
    try:
        said = subprocess.run(
            [sys.executable, "-Pc", keeps],
            env={**env, "PYTHONPATH": str(humanize)},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    finally:
        for one in every:
            one.chmod(0o755)

    assert (int(said) > 0) == (where == "its own")


def test_a_bridge_leaves_nothing_beside_its_driver(
    humanize: Path, tmp_path: Path
) -> None:
    root = package(tmp_path / "box", "env-driver")

    said = ran(humanize, "hmz.envdrivers.bridge", str(root), "-", "h", "--", "true")

    assert "Box" in said
    assert compiled(root) == set()


def test_nothing_is_kept_where_python_is_told_so(
    humanize: Path, tmp_path: Path
) -> None:
    root = package(tmp_path / "box", "harness-driver")

    ran(
        humanize,
        "hmz.drivers",
        said=asked(root),
        env={"PYTHONDONTWRITEBYTECODE": "1"},
    )

    assert compiled(humanize) == compiled(root) == set()
