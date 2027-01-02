"""An older release upgraded in place by pip, which loses what one distribution takes over.

pip installs the distributions of a release one after another, what is depended on first, and
takes the old one of each away as it comes to it. So a file that is another distribution's now is
put there and then taken away with its old owner, unless the old owner is upgraded first: what
takes a file over depends on what had it. From 0.4.5, all of it one distribution that nothing
depends on, no order saves them, and `hmz` says what does. And one that nothing needs any more, as
`hmz-cli`, `hmz-tui`, `hmz-daemon` and `hmz-coganchor` are from 0.6.0 on, is not taken away at all:
what took its files over keeps them, for as long as nobody uninstalls it.

uv takes every old one away before it puts a new one there, so it loses nothing; and it leaves what
nothing needs any more as pip does, but in an environment that is a tool's, which it makes anew.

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
import shutil
import subprocess
import sys
import sysconfig
import tomllib
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from hmz.__main__ import lost, mends
from tests.support.core.published import PUBLISHED

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
#: Found before a test's own `PATH` is set, which has none of what the suite is run with.
UV = shutil.which("uv")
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
        # What it needs of the others it imports as it runs, as the command line does.
        files["hmz/cli/__init__.py"] = (
            "import sys\n"
            "def main():\n"
            "    import hmz.sdk\n"
            "    if sys.argv[1:] == ['tui']:\n"
            "        import hmz.tui\n"
            f"    print('hmz {version}')\n"
        )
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
        if project["name"] not in PUBLISHED:
            continue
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
        held = at.parent / "src"
        parts = [
            one.name
            for one in sorted((held / "hmz").glob("*"))
            if one.name != "__pycache__"
        ]
        assert parts, f"{held} has nothing of {project['name']}"
        _wheel(
            into,
            project["name"],
            version,
            parts,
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


@pytest.fixture(params=["pip", "uv"])
def by(request: pytest.FixtureRequest) -> str:
    """What installs there."""
    if request.param == "uv" and UV is None:
        pytest.skip("uv is not on PATH")
    return request.param


def _made(at: Path, by: str) -> Path:
    """An environment with nothing in it, but pip where that installs there."""
    line = [sys.executable, "-m", "venv", *([] if by == "pip" else ["--without-pip"])]
    subprocess.run([*line, str(at)], check=True, timeout=120)
    return at


@pytest.fixture
def environment(tmp_path: Path) -> Path:
    """An environment with pip in it, and nothing else."""
    return _made(tmp_path / "env", "pip")


def _env(home: Path, index: Path) -> dict[str, str]:
    """An environment whose pip and uv know of the wheels of `index` alone."""
    return {
        "HOME": str(home),
        "PATH": "/usr/bin:/bin",
        "PIP_CONFIG_FILE": os.devnull,
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_FIND_LINKS": str(index),
        "PIP_NO_INDEX": "1",
        "UV_CACHE_DIR": str(home / "uv"),
        "UV_FIND_LINKS": str(index),
        "UV_NO_CONFIG": "1",
        "UV_NO_INDEX": "1",
        "UV_OFFLINE": "1",
        "UV_PYTHON_DOWNLOADS": "never",
        "UV_TOOL_BIN_DIR": str(home / "tools/bin"),
        "UV_TOOL_DIR": str(home / "tools"),
    }


def _ran(line: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        line,
        env=env,
        cwd=env["HOME"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.fixture
def runs(environment: Path, index: Path, tmp_path: Path) -> Runs:
    """Runs a program of the environment, whose pip knows of those wheels alone."""

    def runs(program: str, *argv: str) -> subprocess.CompletedProcess[str]:
        line = [str(environment / "bin" / program), *argv]
        return _ran(line, _env(tmp_path, index))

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


#: What the beta had that nothing needs from 0.6.0 on, and is left where it is.
_LEFT = {"hmz-cli", "hmz-coganchor", "hmz-core", "hmz-daemon"}


class Machine(NamedTuple):
    """An environment that pip or uv installs in."""

    by: str
    environment: Path
    env: dict[str, str]

    def runs(self, program: str, *argv: str) -> subprocess.CompletedProcess[str]:
        """What a program of the environment says."""
        return _ran([str(self.environment / "bin" / program), *argv], self.env)

    def installs(self, *argv: str) -> None:
        self._asks("install", *argv)

    def uninstalls(self, *names: str) -> None:
        self._asks("uninstall", *(["--yes"] if self.by == "pip" else []), *names)

    def _asks(self, doing: str, *argv: str) -> None:
        python = str(self.environment / "bin/python")
        line = [python, "-m", "pip", doing, *argv]
        if self.by == "uv":
            line = [str(UV), "pip", doing, "--python", python, *argv]
        done = _ran(line, self.env)
        assert done.returncode == 0, done.stderr


@pytest.fixture
def machine(by: str, index: Path, tmp_path: Path) -> Machine:
    return Machine(by, _made(tmp_path / "env", by), _env(tmp_path, index))


@pytest.mark.parametrize("wanted", ["hmz", "hmz[web]", "hmz[tui,web]", "hmz[all]"])
def test_nothing_is_lost_from_the_beta_on(wanted: str, machine: Machine) -> None:
    machine.installs(f"{wanted}==0.5.0b1")
    left = _LEFT | (
        {"hmz-tui"} if wanted in ("hmz[tui,web]", "hmz[all]") else set[str]()
    )
    for version in (NEW, NEWER):
        machine.installs("--upgrade", f"{wanted}=={version}")
        assert _lost(machine.environment) == set()
        for line in ([], ["tui"]):
            assert machine.runs("hmz", *line).stdout == f"hmz {version}\n"
        there = _there(machine.environment)
        # What had them then is needed by nothing now, and is left where it is.
        assert {there.pop(one) for one in left} == {"0.5.0b1"}
        assert {"hmz", "hmz-flowrt", "hmz-sdk"} <= set(there)
        assert not {"hmz-cli", "hmz-tui", "hmz-drivers"} & set(there)
        assert set(there.values()) == {version}


@pytest.mark.parametrize(
    ("left", "line"),
    [(["hmz-cli"], []), (["hmz-tui"], ["tui"]), (["hmz-cli", "hmz-tui"], [])],
    ids=" ".join,
)
def test_the_command_line_is_put_back_where_what_is_left_behind_took_it_along(
    left: list[str], line: list[str], machine: Machine
) -> None:
    """What mends it is said, wherever the command line fails."""
    machine.installs("hmz[tui]==0.5.0b1")
    machine.installs("--upgrade", f"hmz[tui]=={NEW}")
    machine.uninstalls(*left)

    said = machine.runs("hmz", *line)
    assert (said.returncode, said.stdout) == (1, "")
    assert said.stderr.startswith(f"hmz: files of hmz=={NEW} are missing here")
    assert "Traceback" not in said.stderr
    program, *argv = shlex.split(said.stderr.splitlines()[-1])
    if machine.by == "uv":
        assert program == "uv"
        program = str(UV)
    mended = _ran([program, *argv], machine.env)
    assert mended.returncode == 0, mended.stderr
    assert _lost(machine.environment) == set()
    assert machine.runs("hmz", *line).stdout == f"hmz {NEW}\n"


@pytest.mark.skipif(UV is None, reason="uv is not on PATH")
@pytest.mark.parametrize("was", ["0.4.5", "0.5.0b1"])
def test_a_tool_of_uv_has_nothing_left_behind(
    was: str, index: Path, tmp_path: Path
) -> None:
    env = _env(tmp_path, index)
    python = ["--python", sys.executable]
    for version in (was, NEW, NEWER):
        done = _ran([str(UV), "tool", "install", *python, f"hmz=={version}"], env)
        assert done.returncode == 0, done.stderr
    environment = tmp_path / "tools/hmz"
    assert _lost(environment) == set()
    there = _there(environment)
    assert set(there) == {"hmz", "hmz-flowrt", "hmz-sdk"}
    assert set(there.values()) == {NEWER}
    for line in ([], ["tui"]):
        ran = _ran([str(tmp_path / "tools/bin/hmz"), *line], env)
        assert ran.stdout == f"hmz {NEWER}\n"


@pytest.mark.skipif(UV is None, reason="uv is not on PATH")
def test_uv_loses_nothing_of_the_one_distribution_there_was(
    index: Path, tmp_path: Path
) -> None:
    machine = Machine("uv", _made(tmp_path / "env", "uv"), _env(tmp_path, index))
    machine.installs("hmz==0.4.5")
    machine.installs("--upgrade", f"hmz=={NEW}")
    assert _lost(machine.environment) == set()
    assert machine.runs("hmz").stdout == f"hmz {NEW}\n"


def test_what_is_left_behind_takes_the_flows_along_where_it_is_uninstalled(
    machine: Machine,
) -> None:
    """It still counts their files its own, so they are to be put back once it is gone."""
    machine.installs("hmz==0.5.0b1")
    machine.installs("--upgrade", f"hmz=={NEW}")
    machine.uninstalls("hmz-daemon", "hmz-core")
    asks = "from hmz.__main__ import lost; print(lost())"
    said = machine.runs("python", "-c", asks).stdout
    assert "hmz-flowrt==" in said
    again = "--force-reinstall" if machine.by == "pip" else "--reinstall"
    for one in said.strip("[]\n").split(", "):
        machine.installs(again, "--no-deps", one.strip("'"))
    assert _lost(machine.environment) == set()
    assert machine.runs("hmz").stdout == f"hmz {NEW}\n"


def test_the_coganchor_that_is_left_behind_takes_nothing_along(
    machine: Machine,
) -> None:
    """No distribution has files of its package any more."""
    machine.installs("hmz==0.5.0b1")
    machine.installs("--upgrade", f"hmz=={NEW}")
    machine.uninstalls("hmz-coganchor")
    assert _lost(machine.environment) == set()
    assert machine.runs("hmz").stdout == f"hmz {NEW}\n"


def test_hmz_says_what_mends_what_pip_lost(environment: Path, runs: Runs) -> None:
    _installs(runs, "hmz==0.4.5")
    _installs(runs, "--upgrade", f"hmz=={NEW}")
    # The command line is there, and what it stands on is not.
    assert "hmz/sdk/__init__.py" in _lost(environment)
    assert "hmz/cli/__init__.py" not in _lost(environment)

    said = runs("hmz")
    assert said.returncode == 1
    assert said.stdout == ""
    assert "Traceback" not in said.stderr
    *_, line = said.stderr.splitlines()
    # A program is told in a document, unless what asks for one is the flow's.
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
    line = shlex.split(mends([f"hmz-sdk=={NEW}"]))
    assert line[-1] == f"hmz-sdk=={NEW}"
    assert ("--break-system-packages" in line) is breaks


def _installed(site: Path, record: str | None) -> None:
    """Puts a distribution's metadata there, with that record of its files, or none."""
    about = site / f"hmz_sdk-{NEW}.dist-info"
    about.mkdir(parents=True)
    (about / "METADATA").write_text(f"Name: hmz-sdk\nVersion: {NEW}\n")
    if record is not None:
        (about / "RECORD").write_text(record)


@pytest.mark.parametrize(
    ("record", "broken"),
    [
        ("hmz/sdk/__init__.py,,\n", [f"hmz-sdk=={NEW}"]),
        # As pip writes down what it compiled, which anybody may clear away.
        ("hmz/sdk/__pycache__/__init__.cpython-313.pyc,,\n", []),
        # A program a distribution keeps elsewhere than pip does.
        ("../../../bin/hmz,,\n", []),
        # An install from a checkout, whose record has no module.
        (f"_editable.pth,,\nhmz_sdk-{NEW}.dist-info/METADATA,,\n", []),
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
    monkeypatch.setattr(sys, "path", [str(index / f"hmz_sdk-{NEW}-py3-none-any.whl")])
    assert lost() == []
