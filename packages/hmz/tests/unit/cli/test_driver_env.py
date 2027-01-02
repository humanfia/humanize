"""`hmz driver env`: the env drivers listed, one shown, one installed and one removed."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace as Said
from typing import Any
from unittest import mock

import pytest

from hmz.cli import main, tree

ANSWER: dict[str, list[Any]] = {"env_drivers": [], "shadowed": [], "skipped": []}

#: What an install says of what a package may do.
RUNS = (
    "A package may run a command of its own as it is installed or updated, with all your "
    "rights and outside the sandbox. Install only what you trust."
)


@pytest.fixture
def drivers(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """The drivers family of the client the command reaches."""
    client = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    return client.envdrivers


def _one(id_: str, origin: str, **said: Any) -> Said:
    held: dict[str, Any] = {
        "id": id_,
        "name": id_.title(),
        "description": "",
        "origin": origin,
        "at": f"/srv/{id_}",
        "object": "x:Y",
        "env_mixins": (),
        "pool": "none",
        "dependencies": (),
        "installed": None,
        "site": "",
        "ready": True,
    }
    return Said(**(held | said))


def _kept(**said: Any) -> Said:
    held: dict[str, Any] = {
        "drivers": (),
        "shadowed": (),
        "skipped": (),
        "said": "",
        "answer": ANSWER,
    }
    return Said(**(held | said))


def test_the_drivers_are_listed_with_what_hides_and_what_was_skipped(
    drivers: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    drivers.list.return_value = _kept(
        drivers=(
            _one("docker", "builtin"),
            _one("e2b", "user", installed=Said(version="v1.0.0"), ready=False),
        ),
        shadowed=(_one("docker", "user"),),
        skipped=(Said(at="/w/.hmz/envdrivers/x", why="it is not TOML"),),
    )

    assert main(["driver", "env", "list"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Env drivers",
        "  docker  builtin",
        "  e2b     user     v1.0.0  Dependencies not installed yet.",
        "Shadowed",
        "  docker  user  /srv/docker",
        "1 skipped",
        "  /w/.hmz/envdrivers/x  it is not TOML",
    ]
    drivers.list.assert_called_once_with(str(Path.cwd()))


def test_no_drivers_says_so(
    drivers: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    drivers.list.return_value = _kept()

    assert main(["driver", "env", "list"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Env drivers",
        "  No env drivers found.",
    ]


def test_one_driver_is_shown(
    drivers: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    drivers.get.return_value = Said(
        driver=_one(
            "e2b",
            "user",
            description="Sandboxes in the cloud.",
            env_mixins=("image",),
            dependencies=("e2b>=1.5",),
            site="/c/site",
            ready=False,
            installed=Said(version="current", url="/src/e2b"),
        ),
        shadowed=(_one("e2b", "builtin"),),
        answer={},
    )

    assert main(["driver", "env", "show", "e2b"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "e2b  E2B  user",
        "Sandboxes in the cloud.",
        "Folder        /srv/e2b",
        "Object        x:Y",
        "Env mixins    image",
        "Pool          none",
        "Dependencies  e2b>=1.5",
        "Site          /c/site (not installed yet)",
        "Installed     current /src/e2b",
        "Shadowed",
        "  builtin  /srv/e2b",
    ]
    drivers.get.assert_called_once_with("e2b", str(Path.cwd()))


def test_a_path_written_from_here_is_installed_whole(
    drivers: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    drivers.install.return_value = _kept(said="installed toy current")

    assert main(["driver", "env", "install", "./toy"]) == 0
    assert main(["driver", "env", "install", "git+https://example.com/e2b"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "installed toy current",
        "installed toy current",
    ]
    assert drivers.install.call_args_list == [
        mock.call(str(Path("./toy").absolute()), workspace=str(Path.cwd())),
        mock.call("git+https://example.com/e2b", workspace=str(Path.cwd())),
    ]


def test_no_version_is_taken_of_what_is_installed(
    drivers: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """A driver is installed from a folder, an archive or a git URL, and no flowverse."""
    with pytest.raises(SystemExit) as raised:
        main(["driver", "env", "install", "./toy", "--version", "v1"])

    assert raised.value.code == 2
    assert "unrecognized arguments: --version v1" in capsys.readouterr().err
    drivers.install.assert_not_called()


def test_remove_asks_first(
    drivers: mock.Mock,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drivers.remove.return_value = _kept(said="removed e2b", answer={"said": "x"})
    typed = io.StringIO("n\n")
    typed.isatty = lambda: True  # type: ignore[method-assign]
    monkeypatch.setattr("sys.stdin", typed)

    assert main(["driver", "env", "rm", "e2b"]) == 1
    drivers.remove.assert_not_called()

    assert main(["driver", "env", "rm", "e2b", "-y", "--json"]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"said": "x"}
    drivers.remove.assert_called_once_with("e2b", workspace=str(Path.cwd()))


def test_the_help_of_install_says_what_a_package_may_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The help, on standard output, says what installing one gives it."""
    with pytest.raises(SystemExit) as ended:
        main(["driver", "env", "install", "--help"])
    assert ended.value.code == 0
    said = capsys.readouterr()
    assert RUNS in " ".join(said.out.split())
    assert said.err == ""
