"""An older release upgraded in place by pip, which loses what one distribution takes over.

pip installs the distributions of a release one after another, what is depended on first, and
takes the old one of each away as it comes to it. So a file that is another distribution's now is
put there and then taken away with its old owner, unless the old owner is upgraded first: what
takes a file over depends on what had it. From 0.4.5, all of it one distribution that nothing
depends on, no order saves them, and `hmz` says what does. And one that nothing needs any more, as
`hmz-daemon` and `hmz-coganchor` are from 0.6.0 on, is not taken away at all: what took its files
over keeps them, for as long as nobody uninstalls it.

The wheels are of this checkout's own distributions, by what each needs of the others and which
part of `hmz` it ships, with next to nothing in them; those of the releases are by what PyPI has.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import sysconfig
import tomllib
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.__main__ import lost, mends

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

ROOT = Path(__file__).resolve().parents[2]
NEW, NEWER = "0.6.0", "0.7.0"

#: What each release has of `hmz`, by the distribution it is in, and what those need of another.
RELEASED: dict[str, dict[str, tuple[list[str], list[str]]]] = {
    "0.4.5": {
        "hmz": (
            [
                *("__main__.py", "cli", "coganchor", "daemon", "envdrivers", "flows"),
                *("harnessdrivers", "model", "runtime", "sdk", "tui", "web"),
            ],
            [],
        ),
    },
    "0.5.0b1": {
        "hmz": (
            ["__main__.py"],
            [
                *("hmz-daemon", "hmz-coganchor", "hmz-cli"),
                *("hmz-tui; extra == 'tui'", "hmz-web; extra == 'web'"),
                "hmz-daemon[dsh]; extra == 'dsh'",
                "hmz[tui,web,dsh]; extra == 'all'",
            ],
        ),
        "hmz-core": (["flows", "model", "rpc", "words"], []),
        "hmz-daemon": (
            ["daemon", "envdrivers", "harnessdrivers", "runtime"],
            ["hmz-core", "hmz-coganchor"],
        ),
        "hmz-coganchor": (["coganchor"], ["hmz-core"]),
        "hmz-cli": (["cli"], ["hmz-core", "hmz-sdk"]),
        "hmz-sdk": (["sdk"], ["hmz-core"]),
        "hmz-tui": (["tui"], ["hmz-core"]),
        "hmz-web": (["web"], ["hmz-core"]),
    },
}


def _wheel(
    into: Path,
    name: str,
    version: str,
    parts: Iterable[str],
    needs: Iterable[str],
    script: str = "",
) -> None:
    """Writes a wheel of `name` with a file of each part of `hmz` it has."""
    about = f"{name.replace('-', '_')}-{version}"
    files = {
        f"hmz/{part}" if part.endswith(".py") else f"hmz/{part}/__init__.py": ""
        for part in parts
    }
    if "hmz/__main__.py" in files:
        files["hmz/__main__.py"] = (
            ROOT / "packages/hmz/src/hmz/__main__.py"
        ).read_text()
    if "hmz/cli/__init__.py" in files:
        files["hmz/cli/__init__.py"] = f"def main():\n    print('hmz {version}')\n"
    extras = sorted({one for need in needs for one in re.findall(r"== '(.*)'", need)})
    files[f"{about}.dist-info/METADATA"] = "\n".join(
        [
            *("Metadata-Version: 2.1", f"Name: {name}", f"Version: {version}"),
            *(f"Provides-Extra: {one}" for one in extras),
            *(f"Requires-Dist: {one}" for one in needs),
            "",
        ]
    )
    files[f"{about}.dist-info/WHEEL"] = (
        "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    )
    if script:
        files[f"{about}.dist-info/entry_points.txt"] = (
            f"[console_scripts]\nhmz = {script}\n"
        )
    record = io.StringIO()
    rows = csv.writer(record, lineterminator="\n")
    for at, text in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest())
        rows.writerow([at, f"sha256={digest.decode().rstrip('=')}", len(text.encode())])
    rows.writerow([f"{about}.dist-info/RECORD", "", ""])
    files[f"{about}.dist-info/RECORD"] = record.getvalue()
    with zipfile.ZipFile(into / f"{about}-py3-none-any.whl", "w") as wheel:
        for at, text in files.items():
            wheel.writestr(at, text)


def _ours(into: Path, version: str) -> None:
    """Writes a wheel of each distribution of this checkout that PyPI gets, as that version."""
    for at in sorted(ROOT.glob("packages/hmz*/pyproject.toml")):
        project = tomllib.loads(at.read_text())["project"]
        wants = [(one, "") for one in project["dependencies"]] + [
            (one, f"; extra == '{extra}'")
            for extra, brings in project.get("optional-dependencies", {}).items()
            for one in brings
        ]
        needs: list[str] = []
        for one, marker in wants:
            if named := re.fullmatch(r"(hmz[a-z-]*)(\[.*\])?", one):
                pin = "" if named[1] == project["name"] else f"=={version}"
                needs.append(f"{one}{pin}{marker}")
            elif marker:  # Of others, which only the name of the extra is wanted of.
                needs.append(f"hmz-flowrt=={version}{marker}")
        _wheel(
            into,
            project["name"],
            version,
            [
                one.name
                for one in sorted((at.parent / "src/hmz").glob("*"))
                if one.name != "__pycache__"
            ],
            needs,
            project.get("scripts", {}).get("hmz", ""),
        )


@pytest.fixture(scope="module")
def index(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The wheels of the releases, and of this checkout as the two after them."""
    at = tmp_path_factory.mktemp("index")
    for version, held in RELEASED.items():
        for name, (parts, needs) in held.items():
            pinned = [
                re.sub(r"^(hmz[a-z-]*(?:\[.*?\])?)", rf"\1=={version}", one)
                for one in needs
            ]
            script = "hmz.cli:main" if name == "hmz" else ""
            _wheel(at, name, version, parts, pinned, script)
    _ours(at, NEW)
    _ours(at, NEWER)
    return at


type Runs = Callable[..., subprocess.CompletedProcess[str]]


@pytest.fixture
def environment(tmp_path: Path) -> Path:
    """An environment with pip in it, and nothing else."""
    at = tmp_path / "env"
    subprocess.run([sys.executable, "-m", "venv", str(at)], check=True, timeout=120)
    return at


@pytest.fixture
def runs(environment: Path, index: Path, tmp_path: Path) -> Runs:
    """Runs a program of the environment, whose pip knows of those wheels alone."""
    env = {
        "HOME": str(tmp_path),
        "PATH": "/usr/bin:/bin",
        "PIP_CONFIG_FILE": os.devnull,
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_FIND_LINKS": str(index),
        "PIP_NO_INDEX": "1",
    }

    def runs(program: str, *argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(environment / "bin" / program), *argv],
            env=env,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    return runs


def _installs(runs: Runs, *argv: str) -> None:
    done = runs("python", "-m", "pip", "install", *argv)
    assert done.returncode == 0, done.stderr


def _lost(environment: Path) -> set[str]:
    """What the distributions of Humanize there say they have, and have not."""
    (packages,) = environment.glob("lib/python*/site-packages")
    return {
        at
        for record in packages.glob("hmz*.dist-info/RECORD")
        for at, *_ in csv.reader(record.read_text().splitlines())
        if not (packages / at).exists()
    }


def _there(environment: Path) -> dict[str, str]:
    """The version of each distribution of Humanize there."""
    (packages,) = environment.glob("lib/python*/site-packages")
    about = (
        one.name.removesuffix(".dist-info") for one in packages.glob("hmz*.dist-info")
    )
    return {
        name.replace("_", "-"): version
        for name, version in (one.split("-") for one in about)
    }


@pytest.mark.parametrize("wanted", ["hmz", "hmz[dsh]", "hmz[tui,web]", "hmz[all]"])
def test_pip_loses_nothing_from_the_beta_on(
    wanted: str, environment: Path, runs: Runs
) -> None:
    _installs(runs, f"{wanted}==0.5.0b1")
    for version in (NEW, NEWER):
        _installs(runs, "--upgrade", f"{wanted}=={version}")
        assert _lost(environment) == set()
        assert runs("hmz").stdout == f"hmz {version}\n"
        there = _there(environment)
        # What had the drivers then is needed by nothing now, and pip leaves it where it is.
        assert there.pop("hmz-daemon") == "0.5.0b1"
        assert there.pop("hmz-core") == "0.5.0b1"
        assert there.pop("hmz-coganchor") == "0.5.0b1"
        assert {"hmz", "hmz-cli", "hmz-drivers", "hmz-flowrt"} <= set(there)
        assert set(there.values()) == {version}


@pytest.mark.parametrize(
    "left", [["hmz-daemon", "hmz-core"], ["hmz-coganchor"]], ids=["daemon", "coganchor"]
)
def test_what_is_left_behind_takes_the_drivers_along_where_it_is_uninstalled(
    left: list[str], environment: Path, runs: Runs
) -> None:
    """It still counts their files its own, so they are to be put back once it is gone."""
    _installs(runs, "hmz==0.5.0b1")
    _installs(runs, "--upgrade", f"hmz=={NEW}")
    gone = runs("python", "-m", "pip", "uninstall", "--yes", *left)
    assert gone.returncode == 0, gone.stderr
    asks = "from hmz.__main__ import lost; print(lost())"
    assert "hmz-drivers==" in runs("python", "-c", asks).stdout
    for one in runs("python", "-c", asks).stdout.strip("[]\n").split(", "):
        _installs(runs, "--force-reinstall", "--no-deps", one.strip("'"))
    assert _lost(environment) == set()
    assert runs("hmz").stdout == f"hmz {NEW}\n"


def test_hmz_says_what_mends_what_pip_lost(environment: Path, runs: Runs) -> None:
    _installs(runs, "hmz==0.4.5")
    _installs(runs, "--upgrade", f"hmz=={NEW}")
    assert "hmz/cli/__init__.py" in _lost(environment)

    said = runs("hmz")
    assert said.returncode == 1
    assert said.stdout == ""
    assert "Traceback" not in said.stderr
    *_, line = said.stderr.splitlines()
    # REQ-CLI-003: a program is told in a document, unless what asks for one is the flow's.
    asked = runs("hmz", "run", "list", "--json")
    assert (asked.returncode, asked.stderr) == (1, "")
    told = json.loads(asked.stdout)["error"]
    assert told["code"] == 0
    assert told["message"].endswith(line)
    assert runs("hmz", "run", "--", "--json").stderr == said.stderr

    program, *argv = shlex.split(line)
    assert program == str(environment / "bin/python")

    mended = runs("python", *argv)
    assert mended.returncode == 0, mended.stderr
    assert _lost(environment) == set()
    assert runs("hmz").stdout == f"hmz {NEW}\n"


@pytest.mark.parametrize(
    ("left", "line"),
    [
        ("pipx_metadata.json", "pipx reinstall hmz"),
        ("uv-receipt.toml", "uv tool upgrade --reinstall hmz"),
    ],
)
def test_what_mends_it_is_what_installed_it(
    left: str, line: str, environment: Path, runs: Runs
) -> None:
    _installs(runs, "hmz==0.4.5")
    _installs(runs, "--upgrade", f"hmz=={NEW}")
    (environment / left).write_text("{}")
    assert runs("hmz").stderr.splitlines()[-1].strip() == line


def test_an_import_that_fails_with_nothing_lost_is_not_hidden(
    environment: Path, runs: Runs
) -> None:
    _installs(runs, f"hmz=={NEW}")
    (packages,) = environment.glob("lib/python*/site-packages")
    (packages / "hmz/cli/__init__.py").write_text("import nothing_of_the_kind\n")
    said = runs("hmz")
    assert said.returncode == 1
    assert "ModuleNotFoundError: No module named 'nothing_of_the_kind'" in said.stderr


def test_what_a_release_left_behind_is_not_missed(
    environment: Path, runs: Runs
) -> None:
    """`hmz-core`, which nothing needs now, is still there and without files it had."""
    _installs(runs, "hmz==0.4.5")
    _installs(runs, "--upgrade", "hmz==0.5.0b1")
    asks = "from hmz.__main__ import lost; print(lost())"
    # Of the release that is there, it is missed.
    assert "hmz-core==0.5.0b1" in runs("python", "-c", asks).stdout
    for version in (NEW, NEWER):
        _installs(runs, "--upgrade", f"hmz=={version}")
        assert "hmz/model/__init__.py" in _lost(environment)
        assert runs("hmz").stdout == f"hmz {version}\n"
        said = runs("python", "-c", asks)
        assert (said.stdout, said.stderr) == ("[]\n", "")


@pytest.mark.parametrize("pip", [True, False], ids=["pip", "uv"])
@pytest.mark.parametrize(
    ("managed", "made", "breaks"),
    [(True, False, True), (True, True, False), (False, False, False)],
    ids=["managed", "environment", "unmanaged"],
)
def test_what_mends_a_managed_python_says_that_it_may(
    managed: bool,
    made: bool,
    breaks: bool,
    pip: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pip and uv both refuse a Python its system manages, but not an environment of it."""
    import importlib.util

    def stdlib(name: str) -> str:
        assert name == "stdlib"
        return str(tmp_path)

    def found(_: str) -> object:
        return object() if pip else None

    if managed:
        (tmp_path / "EXTERNALLY-MANAGED").touch()
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path / "base"))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / ("env" if made else "base")))
    monkeypatch.setattr(sysconfig, "get_path", stdlib)
    monkeypatch.setattr(importlib.util, "find_spec", found)
    line = shlex.split(mends([f"hmz-cli=={NEW}"]))
    assert line[-1] == f"hmz-cli=={NEW}"
    assert ("--break-system-packages" in line) is breaks


def _installed(site: Path, record: str | None) -> None:
    """Puts a distribution's metadata there, with that record of its files, or none."""
    about = site / f"hmz_cli-{NEW}.dist-info"
    about.mkdir(parents=True)
    (about / "METADATA").write_text(f"Name: hmz-cli\nVersion: {NEW}\n")
    if record is not None:
        (about / "RECORD").write_text(record)


@pytest.mark.parametrize(
    ("record", "broken"),
    [
        ("hmz/cli/__init__.py,,\n", [f"hmz-cli=={NEW}"]),
        # As pip writes down what it compiled, which anybody may clear away.
        ("hmz/cli/__pycache__/__init__.cpython-313.pyc,,\n", []),
        # A program a distribution keeps elsewhere than pip does.
        ("../../../bin/hmz,,\n", []),
        # An install from a checkout, whose record has no module.
        (f"_editable.pth,,\nhmz_cli-{NEW}.dist-info/METADATA,,\n", []),
        # And one with no record at all, as Linux distributions leave them.
        (None, []),
    ],
    ids=["lost", "compiled", "program", "editable", "no-record"],
)
def test_only_a_module_that_was_installed_is_missed(
    record: str | None,
    broken: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _installed(tmp_path, record)
    monkeypatch.setattr(sys, "path", [str(tmp_path)])
    assert lost() == broken


def test_nothing_is_missed_in_an_archive(
    index: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "path", [str(index / f"hmz_cli-{NEW}-py3-none-any.whl")])
    assert lost() == []
