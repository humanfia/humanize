"""What the processes of drivers leave beside the modules they import.

`protocol/harnessdriver/effects.yaml` and `protocol/envdriver/effects.yaml`: what Python
compiled of Humanize's own, and nothing beside a driver from elsewhere.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import pytest

import hmz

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
    site: Path, *argv: str, said: str = "", env: Mapping[str, str] | None = None
) -> str:
    """All a process says that is told some lines, and whose input ends once each is answered."""
    kept = {
        name: value
        for name, value in os.environ.items()
        if name not in {"PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"}
    }
    with subprocess.Popen(
        [sys.executable, "-Pm", *argv],
        env={**kept, "PYTHONPATH": str(site), **(env or {})},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        assert process.stdin is not None
        assert process.stdout is not None
        process.stdin.write(said)
        process.stdin.flush()
        answers = [process.stdout.readline() for _ in said.splitlines()]
        return "".join(answers) + process.communicate(timeout=60)[0]


def asked(root: Path) -> str:
    """The lines a driver's process is asked what it is with."""
    plugin = {"id": "box", "root": str(root), "format": "0", "object": "box:Box"}
    owner = {"pid": os.getpid(), "started": "2026-01-01T00:00:00Z"}
    hello = {"protocol": "1", "owner": owner, "plugin": plugin}
    calls: list[tuple[str, dict[str, Any]]] = [
        ("driver.hello", hello),
        ("driver.info", {}),
    ]
    return "".join(
        f"{json.dumps({'jsonrpc': '2.0', 'id': n, 'method': of, 'params': params})}\n"
        for n, (of, params) in enumerate(calls)
    )


def compiled(under: Path) -> set[str]:
    """The modules something compiled is kept of, by their paths under a directory."""
    return {
        str(one.parent.parent.relative_to(under) / one.name.split(".")[0])
        for one in under.rglob("__pycache__/*.pyc")
    }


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
        "def counts(self, data, path, **more):\n"
        "    made.append(path)\n"
        "    return was(self, data, path, **more)\n"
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
