"""`hmz update`: this install moved to the newest release, by whatever installed it.

The releases, the daemon, the installed metadata and every installer run are stand-ins.
"""

from __future__ import annotations

import importlib.metadata
import json
import shutil
import subprocess
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.cli.output
import hmz.cli.update
import hmz.sdk._internal.where as _hmz_where
import hmz.sdk.client
from hmz.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

#: What `hmz` requires, as its installed metadata says.
_REQUIRES = [
    "pyyaml>=6",
    "hmz-daemon",
    "hmz-drivers",
    "hmz-tui ; extra == 'tui'",
    "hmz-drivers[dsh] ; extra == 'dsh'",
    "hmz-drivers[kimi] ; extra == 'kimi'",
    "hmz-drivers[litellm] ; extra == 'litellm'",
    "hmz[tui,dsh,kimi,litellm] ; extra == 'all'",
]

#: And what `hmz-drivers` does, which has what each harness needs.
_THEIRS = {
    "hmz-drivers": [
        "hmz-daemon",
        "pyyaml>=6",
        "python-dotenv>=1 ; extra == 'dsh'",
        "websockets>=15 ; extra == 'kimi'",
        "litellm>=1 ; extra == 'litellm'",
    ],
}


def _released(monkeypatch: pytest.MonkeyPatch, number: str) -> None:
    """The installed metadata saying this is hmz `number`, and anything else as it is."""
    real = importlib.metadata.version

    def version(name: str) -> str:
        return number if name == "hmz" else real(name)

    monkeypatch.setattr(importlib.metadata, "version", version)


def _extras(_: str) -> list[str]:
    return ["all", "dsh", "kimi", "litellm", "tui"]


def _on_path(name: str) -> str | None:
    return f"/bin/{name}"


def _nowhere(_: str) -> None:
    return None


def _pip(_: str) -> object:
    return object()


class _Installed:
    """The installed `hmz`, as `importlib.metadata` reads it."""

    def __init__(self, source: dict[str, Any] | None = None) -> None:
        self.requires = _REQUIRES
        self.metadata = SimpleNamespace(get_all=_extras)
        self._source = source

    def read_text(self, name: str) -> str | None:
        assert name == "direct_url.json"
        return json.dumps(self._source) if self._source else None


class _World:
    """Everything `hmz update` asks, and every line it ran."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, prefix: Path) -> None:
        self.ran: list[list[str]] = []
        self.installed: _Installed | None = _Installed()
        self.there = {"hmz", "hmz-daemon", "hmz-drivers", "pyyaml", "websockets"}
        self.after = "0.3.0"
        self.mends = ""
        self.exits = 0
        #: Why the release that is installed could not fetch its programs, and each time it was
        #: asked to, with what it was told.
        self.unfetched = ""
        self.fetched: list[list[str]] = []
        self.daemon: dict[str, Any] = {}
        self.listening = True
        self.newer: str | OSError = "0.3.0"
        self.asked: list[tuple[str, bool]] = []
        monkeypatch.setattr(sys, "prefix", str(prefix))
        _released(monkeypatch, "0.2.0")
        monkeypatch.setattr(hmz.sdk.client.Client, "local", self.local)
        run = prefix / "run"
        (run / "hmz").mkdir(mode=0o700, parents=True)
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
        monkeypatch.setattr(_hmz_where, "held", self._held)
        monkeypatch.setattr(_hmz_where, "connects", self._connects)
        monkeypatch.setattr(hmz.cli.update, "distribution", self._distribution)
        monkeypatch.setattr(subprocess, "run", self._run)
        monkeypatch.setattr(shutil, "which", _on_path)

    def local(self, *, kind: str, newest: bool = False) -> Any:
        """This machine's daemon, saying hello with the newest release it learned."""
        self.asked.append((kind, newest))
        if isinstance(self.newer, OSError):
            raise self.newer
        client = mock.MagicMock(newer=self.newer)
        client.__enter__.return_value = client
        return client

    def _held(self, _: object) -> dict[str, Any]:
        return self.daemon

    def _connects(self, *_: object) -> Any:
        if not self.listening:
            raise ConnectionRefusedError
        return mock.Mock()

    def _distribution(self, name: str) -> Any:
        from importlib.metadata import PackageNotFoundError

        if name == "hmz" and self.installed is not None:
            return self.installed
        if name != "hmz" and name in self.there:
            return SimpleNamespace(requires=_THEIRS.get(name))
        raise PackageNotFoundError(name)

    def _run(self, line: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        if line[1] == "-Pc" and "programs" in line[2]:
            self.fetched.append(line[3:])
            return subprocess.CompletedProcess(line, 0, self.unfetched, "")
        if line[0] == sys.executable and line[1] == "-Pc":
            return subprocess.CompletedProcess(
                line, 0, f"{self.after}\n{self.mends}", ""
            )
        self.ran.append(line)
        return subprocess.CompletedProcess(line, self.exits)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _World:
    return _World(monkeypatch, tmp_path)


def test_a_uv_tool_is_upgraded_by_uv(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    assert main(["update"]) == 0
    assert world.ran == [["/bin/uv", "tool", "upgrade", "hmz"]]
    assert "Updated hmz to 0.3.0" in capsys.readouterr().out


def test_a_pipx_install_is_upgraded_by_pipx(world: _World, tmp_path: Path) -> None:
    (tmp_path / "pipx_metadata.json").touch()
    assert main(["update"]) == 0
    assert world.ran == [["/bin/pipx", "upgrade", "hmz"]]


def test_an_environment_is_upgraded_with_the_extras_it_has(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", _pip)
    assert main(["update"]) == 0
    assert world.ran == [
        [sys.executable, "-Pm", "pip", "install", "--upgrade", "hmz[kimi]"]
    ]


def test_an_extra_nobody_installed_is_not_brought_by_an_update(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", _pip)
    world.there -= {"websockets"}
    assert main(["update"]) == 0
    assert world.ran == [[sys.executable, "-Pm", "pip", "install", "--upgrade", "hmz"]]


def test_an_environment_without_pip_is_upgraded_by_uv(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", _nowhere)
    world.there |= {"python-dotenv", "litellm"}
    assert main(["update"]) == 0
    assert world.ran == [
        [
            "/bin/uv",
            "pip",
            "install",
            "--python",
            sys.executable,
            "--upgrade",
            "hmz[dsh,kimi,litellm]",
        ]
    ]


def test_the_newest_release_is_left_alone(
    world: _World,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    _released(monkeypatch, "0.3.0")
    assert main(["update"]) == 0
    assert world.ran == []
    assert capsys.readouterr().out == "hmz 0.3.0 is the newest release\n"


@pytest.mark.parametrize(
    "source",
    [
        {"url": "file:///src/humanize", "dir_info": {"editable": True}},
        {"url": "https://github.com/humanfia/humanize", "vcs_info": {}},
    ],
)
def test_an_install_from_a_source_is_that_sources_to_move(
    world: _World, capsys: pytest.CaptureFixture[str], source: dict[str, Any]
) -> None:
    world.installed = _Installed(source)
    assert main(["update"]) == 1
    assert world.ran == []
    assert f"installed from {source['url']}, not PyPI" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("url", "said"),
    [
        (
            "git+https://x-access-token:ghs_abcdefghijkl@github.com/o/r.git@main",
            "git+https://github.com/o/r.git@main",
        ),
        (
            "https://pkgs.example:8443/hmz.whl?private_token=glpat-abc#sha256=00",
            "https://pkgs.example:8443/hmz.whl",
        ),
        ("https://[::1/x", "a URL that could not be read"),
    ],
)
def test_an_install_url_is_said_without_what_was_signed_into_it(
    world: _World, capsys: pytest.CaptureFixture[str], url: str, said: str
) -> None:
    world.installed = _Installed({"url": url, "vcs_info": {}})
    assert main(["update"]) == 1
    err = capsys.readouterr().err
    assert f"installed from {said}, not PyPI" in err
    assert "ghs_" not in err
    assert "glpat" not in err


def test_no_install_at_all_is_refused(
    world: _World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.installed = None
    assert main(["update"]) == 1
    assert "not installed" in capsys.readouterr().err


def test_an_installer_not_on_path_is_said(
    world: _World,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    monkeypatch.setattr(shutil, "which", _nowhere)
    assert main(["update"]) == 1
    assert "uv installed hmz but is not on PATH" in capsys.readouterr().err


def test_the_newest_release_is_the_one_the_daemon_says(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    assert main(["update"]) == 0
    # Learned first where the daemon never did, which no other client waits on.
    assert world.asked == [("cli", True)]
    assert "Updated hmz to 0.3.0" in capsys.readouterr().out


def test_a_daemon_that_knows_of_nothing_newer_changes_nothing(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    world.newer = ""
    assert main(["update"]) == 0
    assert world.ran == []
    assert capsys.readouterr().out == "hmz 0.2.0 is the newest release\n"


def test_a_daemon_unreachable_is_said(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    world.newer = ConnectionRefusedError("no daemon")
    assert main(["update"]) == 3
    assert world.ran == []
    assert capsys.readouterr().err == (
        "hmz update: the controller could not be asked for the newest release: no daemon\n"
    )


def test_an_installer_failing_is_said(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    world.exits = 2
    assert main(["update"]) == 1
    assert "/bin/uv exited 2" in capsys.readouterr().err


def test_an_install_left_behind_is_said(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    world.after = "0.2.0"
    assert main(["update"]) == 1
    assert "left hmz at 0.2.0, not 0.3.0" in capsys.readouterr().err


def test_an_install_with_files_lost_is_said_with_what_mends_it(
    world: _World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.mends = "python -m pip install --force-reinstall --no-deps hmz-cli==0.3.0\n"
    assert main(["update"]) == 1
    said = capsys.readouterr()
    assert "Updated" not in said.out
    assert f"put them back with: {world.mends}" in said.err


@pytest.mark.parametrize("given", [[], ["-q"], ["--json"]])
def test_the_release_installed_fetches_its_programs(
    given: list[str], world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-update(1): after an update, those of the installed release are fetched."""
    (tmp_path / "uv-receipt.toml").touch()
    assert main(["update", *given]) == 0
    assert world.fetched == [["quiet"] if given else []]
    capsys.readouterr()
    world.unfetched = "no such archive\n"
    assert main(["update", *given]) == 1
    said = capsys.readouterr()
    told = "hmz is at 0.3.0 now, but no such archive"
    if "--json" in given:
        assert json.loads(said.out) == {"error": {"code": 0, "message": told}}
    else:
        assert said.err == f"hmz update: {told}\n"


@pytest.mark.parametrize("fault", ["exits", "after", "mends"])
def test_an_update_that_did_not_complete_fetches_nothing(
    fault: str, world: _World, tmp_path: Path
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    setattr(world, fault, 2 if fault == "exits" else "0.2.0")
    assert main(["update"]) == 1
    assert world.fetched == []


def test_the_daemon_running_the_old_release_is_said(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    world.daemon = {"pid": 4242}
    assert main(["update"]) == 0
    assert (
        "keep hmz 0.2.0 until they end; the controller (pid 4242) moves to hmz 0.3.0"
        in capsys.readouterr().out
    )


def test_a_daemon_that_left_its_note_behind_is_not_said_to_run(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    world.daemon = {"pid": 4242}
    world.listening = False
    assert main(["update"]) == 0
    said = capsys.readouterr().out
    assert "Updated hmz to 0.3.0" in said
    assert "4242" not in said


@pytest.mark.parametrize("newer", ["0.3.0", ""], ids=["updated", "current"])
@pytest.mark.parametrize(
    ("left", "pip", "installer"),
    [
        ("uv-receipt.toml", True, "uv tool"),
        ("pipx_metadata.json", True, "pipx"),
        (None, True, "pip"),
        (None, False, "uv pip"),
    ],
)
def test_json_is_what_the_manual_lists(
    left: str | None,
    pip: bool,
    installer: str,
    newer: str,
    world: _World,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """hmz-update(1): one object with `previous`, `current`, `updated` and `installer`."""
    import importlib.util

    if left:
        (tmp_path / left).touch()
    monkeypatch.setattr(importlib.util, "find_spec", _pip if pip else _nowhere)
    world.newer = newer
    world.daemon = {"pid": 4242}
    assert main(["update", "--json"]) == 0
    said = capsys.readouterr()
    assert json.loads(said.out) == {
        "previous": "0.2.0",
        "current": newer or "0.2.0",
        "updated": bool(newer),
        "installer": installer,
    }
    assert said.err == ""


@pytest.mark.parametrize("fault", ["source", "exits", "after", "mends"])
def test_a_refusal_of_its_own_has_the_code_0(
    fault: str, world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz(1): 400 is a line found wrong, and 0 what the command itself refuses."""
    (tmp_path / "uv-receipt.toml").touch()
    if fault == "source":
        world.installed = _Installed({"url": "file:///src/humanize"})
    elif fault == "exits":
        world.exits = 2
    elif fault == "after":
        world.after = "0.2.0"
    else:
        world.mends = "pipx reinstall hmz\n"
    assert main(["update", "--json"]) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["code"] == 0
    assert error["message"]


def test_a_daemon_unreachable_has_the_code_503(
    world: _World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    world.newer = ConnectionRefusedError("no daemon")
    assert main(["update", "--json"]) == 3
    assert json.loads(capsys.readouterr().out)["error"]["code"] == 503


def test_an_interrupt_of_the_installer_ends_it_with_130(
    world: _World,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    monkeypatch.setattr(subprocess, "run", mock.Mock(side_effect=KeyboardInterrupt))
    assert main(["update", "--json"]) == 130
    said = capsys.readouterr()
    assert (said.out, said.err) == ("", "")


def test_help_takes_nothing_else(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["update", "--help"])
    assert raised.value.code == 0
    assert capsys.readouterr().out.startswith("usage: hmz update")


def test_a_spinner_says_the_daemon_is_being_asked_until_it_answers(
    world: _World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "uv-receipt.toml").touch()
    shown: list[str] = []

    def spins(_: object, says: Callable[[], str] | None) -> None:
        shown.append(says() if says else "")

    seen: list[list[str]] = []
    monkeypatch.setattr(hmz.cli.output.Out, "spins", spins)
    asks = world.local
    world.newer = ""

    def local(*, kind: str, newest: bool = False) -> Any:
        seen.append(shown[:])
        return asks(kind=kind, newest=newest)

    monkeypatch.setattr(hmz.sdk.client.Client, "local", local)

    assert main(["update"]) == 0
    assert seen == [["asking the controller for the newest release"]]
    assert shown[-1] == ""
