"""A program that writes `settings.toml` while another does: `protocol/cli` and `protocol/sdk`.

What the terminal interface does is in `test_tui_daemons.py`, and the daemon in its own suite.
"""

from __future__ import annotations

import ast
import importlib
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.support.core.constants import Source, read
from tests.support.core.copies import CLIENTS, copies
from tests.support.core.machine import Machine
from tests.support.core.variables import ROOT, built, sources
from tests.support.kept_lock import PATIENCE, Writer

#: What keeps the daemon `box`, by the unit it is of.
KEEPS = {
    "cli": ["-m", "hmz", "remote", "add", "box", "ssh://box"],
    "sdk": [
        "-c",
        "from hmz.sdk import Hmz; Hmz().daemons.write('box', {'routes': ['ssh://box']})",
    ],
}
#: The sources that hold the path of `settings.toml`, and what each does with it. What writes it
#: takes `.settings.toml.lock` first; one that is new here is to be tried with a `Writer` too.
HOLD = {
    **{
        f"packages/{package}/hmz/{name}/_internal/settings.py": (
            "writes in `changes`, under the lock"
        )
        for package, name in (
            ("hmz-drivers/_kit", "coganchor"),
            ("hmz-drivers/_kit", "drivers"),
            # A client without a copy writes by the SDK's.
            *((f"{CLIENTS[client]}/src", client) for client in copies("settings")),
        )
    },
    "packages/hmz-sdk-python/src/hmz/sdk/frontend.py": "says it, in `settings_file`",
    "packages/hmz/src/hmz/cli/_internal/migration/__init__.py": (
        "puts converted settings in place, under the lock: `test_core_migration.py`"
    ),
    "packages/hmz/src/hmz/cli/doctor.py": "names it in what it says",
    **dict.fromkeys(
        (
            "packages/hmz-drivers/_kit/hmz/coganchor/agents/acp.py",
            "packages/hmz-drivers/_kit/hmz/coganchor/machines/store.py",
        ),
        "names it in what it says",
    ),
    "packages/hmz-drivers/_kit/hmz/coganchor/backends.py": "looks whether it changed",
    "packages/hmz-connector/src/paths.rs": "reads it",
    "packages/hmz-daemon/src/harness/composing/guard.rs": "keeps it out of every fence",
    "packages/hmz-daemon/src/places.rs": "writes by `update_settings`, under the lock",
    "packages/hmz-daemon/src/store/migration/plan.rs": "looks for what is to be migrated",
}
#: What binds names to the path of the settings in Rust, several at once too; and what puts a file
#: at one, or takes it away. Not seen where a function is handed the path under a name of its own,
#: as those of `store/machines.rs`, whose `write` takes the lock, and `flow_names/setups.rs` are.
_BOUND = re.compile(r"\blet (?:mut )?(\w+|\([^)=]*\))[^=;]*=([^;{]*);")
_PATH = r"\bsettings_(?:toml|path)\(\)"
_WRITES = (
    r"(?<!machines::)\b(?:atomic_write|write|rename|copy|hard_link|create|remove_file)\([^;{{]*?"
    r"(?:{path}|(?<![\w.\"]){names}(?![\w\"]))"
)
KEPT = [{"name": "box", "routes": ["ssh://box"]}]


def _kept(machine: Machine, unit: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, *KEEPS[unit]],
        env=machine.env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        umask=0o022,
    )


def _ends(process: subprocess.Popen[str]) -> None:
    try:
        _, said = process.communicate(timeout=PATIENCE)
    finally:
        process.kill()
        process.wait()
    assert process.returncode == 0, said


@pytest.mark.parametrize(
    "unit",
    [
        pytest.param("cli", id="REQ-CLI-015"),
        pytest.param("sdk", id="REQ-SDK-009"),
    ],
)
def test_two_programs_that_write_the_settings_at_once_both_do(
    unit: str, tmp_path: Path
) -> None:
    """REQ-CLI-015, REQ-SDK-009: neither writes back what it read before the other wrote."""
    machine = Machine(tmp_path / "home")
    kept = Path(machine.env["XDG_CONFIG_HOME"]) / "hmz"
    with Writer(kept) as writer:
        process = _kept(machine, unit)
        try:
            writer.writes(process.pid, lambda: process.poll() is None)
        finally:
            _ends(process)
    held = tomllib.loads(writer.path.read_text())
    assert (held["details"], held["daemons"]) == (True, KEPT)


@pytest.mark.parametrize(
    "unit",
    [
        pytest.param("cli", id="REQ-CLI-015"),
        pytest.param("sdk", id="REQ-SDK-009"),
    ],
)
def test_the_first_write_of_the_settings_leaves_them_and_their_lock(
    unit: str, tmp_path: Path
) -> None:
    """REQ-CLI-015, REQ-SDK-009: each for this user alone, the lock empty, and nothing else."""
    machine = Machine(tmp_path / "home")
    kept = Path(machine.env["XDG_CONFIG_HOME"]) / "hmz"
    assert not kept.exists()
    _ends(_kept(machine, unit))
    left = {one.name: one.stat() for one in kept.iterdir()}
    assert {name: oct(one.st_mode & 0o7777) for name, one in left.items()} == {
        "settings.toml": "0o600",
        ".settings.toml.lock": "0o600",
    }
    assert left[".settings.toml.lock"].st_size == 0
    assert tomllib.loads((kept / "settings.toml").read_text())["daemons"] == KEPT


@pytest.mark.parametrize("unit", copies("reach/daemons", "cli", "sdk", "tui"))
def test_a_writer_that_has_stopped_is_waited_for_no_longer_than_30_seconds(
    unit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-CLI-015, REQ-SDK-009, REQ-TUI-005: by a clock that goes on as it is slept by."""
    settings: Any = importlib.import_module(f"hmz.{unit}._internal.settings")
    slept: list[float] = []
    clock = SimpleNamespace(monotonic=lambda: sum(slept), sleep=slept.append)
    monkeypatch.setattr(settings, "time", clock)
    registry: Any = importlib.import_module(f"hmz.{unit}._internal.reach.daemons")
    with Writer(settings.where().parent):
        registry.Daemons().write("box", {"routes": ["ssh://box"]})
        assert 29 < sum(slept) <= 30.1
    assert registry.Daemons().find("box") == KEPT[0]


def _holds(path: Path) -> bool:
    """Whether a source makes the path of the settings, or asks the module that does for it."""
    if path.suffix == ".rs":
        return '"settings.toml"' in built(path.read_text())[0]
    return path.suffix == ".py" and _asks(read(path))


def _asks(source: Source) -> bool:
    """Whether a Python source names the file, or the function that gives its path."""
    called = {"settings"}
    for node in source.nodes:
        match node:
            case ast.Constant(value="settings.toml"):
                return True
            case ast.ImportFrom(module=str() as of, names=names):
                if of.split(".")[-1] == "settings" and {"where", "*"} & {
                    one.name for one in names
                }:
                    return True
                called |= {
                    one.asname for one in names if one.name == "settings" and one.asname
                }
            case ast.Import(names=names):
                called |= {
                    one.asname or one.name
                    for one in names
                    if one.name.split(".")[-1] == "settings"
                }
            case _:
                pass
    return any(
        (
            isinstance(node, ast.Attribute)
            and node.attr == "where"
            and ast.unparse(node.value) in called
        )
        # Or by `hmz.sdk.frontend`, whose name for it is no other's.
        or (isinstance(node, ast.Attribute) and node.attr == "settings_file")
        or (
            isinstance(node, ast.ImportFrom)
            and any(one.name == "settings_file" for one in node.names)
        )
        for node in source.nodes
    )


def _writes(source: str) -> bool:
    """Whether Rust source writes at the path of the settings, by that or a name bound to it."""
    names = {
        name
        for bound, to in _BOUND.findall(source)
        if re.search(_PATH, to)
        for name in re.findall(r"\w+", bound)
    }
    held = f"(?:{'|'.join(names)})" if names else "(?!)"
    return bool(re.search(_WRITES.format(path=_PATH, names=held), source))


def test_each_program_that_holds_the_path_of_the_settings_is_known() -> None:
    # What the drivers share, and each of them, are beside each other in one that has no `src`.
    packages = [one.parent.name for one in ROOT.glob("packages/*/src")]
    packages += [one.parent.name for one in ROOT.glob("packages/*/_kit")]
    assert "hmz-drivers" in packages
    held = {
        path.relative_to(ROOT).as_posix(): path
        for package in packages
        for path in sources(package)
        if _holds(path)
    }
    assert {*held} == {*HOLD}
    for at, does in HOLD.items():
        if at.endswith(".py"):
            takes = any(
                isinstance(node, ast.With)
                and any(
                    ast.unparse(one.context_expr).startswith("locked(")
                    for one in node.items
                )
                for node in read(held[at]).nodes
            )
            assert takes == ("under the lock" in does), at


def test_no_rust_source_writes_the_settings_but_by_the_one_that_takes_their_lock() -> (
    None
):
    for said in (
        "std::fs::write(\n    places.settings_toml(), said)",
        "let at = places.settings_toml();\natomic_write(&at, said, 0o600)",
        "let (at, nous) = (places.settings_toml(), 1);\nstd::fs::rename(new, &at)",
        "let at: PathBuf = paths::settings_path();\nFile::create(at)",
    ):
        assert _writes(said), said
    for said in (
        "update_settings(&places.settings_toml(), does)",
        "let at = places.settings_toml();\nupdate_settings(&at, does)",
        "let at = places.state();\natomic_write(&at, said, 0o600)",
        'let at = places.settings_toml();\nwrite(other, "at", one.at)',
    ):
        assert not _writes(said), said
    for package in ("coganchor", "hmz-connector", "hmz-daemon", "hmz-desktop"):
        for path in sources(package):
            if path.suffix == ".rs":
                assert not _writes(built(path.read_text())[0]), path


def test_a_python_source_that_asks_for_the_path_of_the_settings_is_seen() -> None:
    for said in (
        'here / "settings.toml"',
        "from hmz.sdk._internal import settings\nsettings.where()",
        "from hmz.sdk._internal import settings as kept\nkept.where()",
        "import hmz.sdk._internal.settings as kept\nkept.where()",
        "import hmz.sdk._internal.settings\nhmz.sdk._internal.settings.where()",
        "from hmz.sdk._internal.settings import where\nwhere()",
        "from hmz.sdk._internal.settings import where as at\nat()",
        "from hmz.sdk import frontend\nfrontend.settings_file()",
        "from hmz.sdk.frontend import settings_file as at\nat()",
    ):
        assert _asks(Source(said)), said
    for said in (
        "from hmz.sdk._internal import where\nwhere.where()",
        "from hmz.sdk._internal.settings import changes\nchanges()",
        "from hmz.sdk.frontend import change_settings\nchange_settings(does)",
    ):
        assert not _asks(Source(said)), said
