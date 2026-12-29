"""`hmz driver harness`: the drivers listed, one shown, one installed and one removed."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace as Said
from typing import Any
from unittest import mock

import pytest

from hmz.cli import main, tree

ANSWER: dict[str, list[Any]] = {"harness_drivers": [], "shadowed": [], "skipped": []}

#: What an install says of what a package may do.
RUNS = (
    "A package may run a command of its own as it is installed or updated, with all your "
    "rights and outside the sandbox. Install only what you trust."
)


@pytest.fixture
def drivers(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """The harness drivers family of the client the command reaches."""
    client = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    return client.harnessdrivers


def _one(id_: str, origin: str, **said: Any) -> Said:
    held: dict[str, Any] = {
        "id": id_,
        "name": id_.title(),
        "description": "",
        "origin": origin,
        "verse": "",
        "at": f"/srv/{id_}",
        "object": "x:Y",
        "aliases": (),
        "agent_mixins": (),
        "reflective": ("cli", "mcp"),
        "environment": True,
        "dependencies": (),
        "installed": None,
        "site": "",
        "ready": True,
        "loads": True,
        "error": "",
    }
    return Said(**(held | said))


def _kept(**said: Any) -> Said:
    held: dict[str, Any] = {
        "harness_drivers": (),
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
        harness_drivers=(
            _one("toy", "user", installed=Said(version="current"), ready=False),
            _one("bad", "local", loads=False, error="ImportError: no"),
            _one("codex", "legacy", at="", object=""),
        ),
        shadowed=(_one("toy", "builtin"),),
        skipped=(Said(at="/w/.hmz/harnessdrivers/x", why="it is not TOML"),),
    )

    assert main(["driver", "harness", "list"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Harness drivers",
        "  toy    Toy    user    current  Dependencies not installed yet.",
        "  bad    Bad    local            Does not load: ImportError: no",
        "  codex  Codex  legacy",
        "Shadowed",
        "  toy  builtin  /srv/toy",
        "1 skipped",
        "  /w/.hmz/harnessdrivers/x  it is not TOML",
    ]
    drivers.list.assert_called_once_with(str(Path.cwd()))


def test_no_drivers_says_so(
    drivers: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    drivers.list.return_value = _kept()

    assert main(["driver", "harness", "list"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Harness drivers",
        "  No harness drivers found.",
    ]


def test_one_driver_is_shown(
    drivers: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    drivers.get.return_value = Said(
        driver=_one(
            "toy",
            "user",
            description="A stand-in.",
            aliases=("toy-code",),
            agent_mixins=("fork",),
            dependencies=("six",),
            site="/c/site",
            ready=False,
            installed=Said(version="current", url="/src/toy"),
        ),
        shadowed=(_one("toy", "builtin"),),
        answer={},
    )

    assert main(["driver", "harness", "show", "toy"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "toy  Toy  user",
        "A stand-in.",
        "Folder            /srv/toy",
        "Object            x:Y",
        "Aliases           toy-code",
        "Agent mixins      fork",
        "Reflective tools  cli, mcp",
        "Environment       Yes",
        "Dependencies      six",
        "Site              /c/site (not installed yet)",
        "Installed         current /src/toy",
        "Shadowed",
        "  builtin  /srv/toy",
    ]
    drivers.get.assert_called_once_with("toy", str(Path.cwd()))


def test_a_path_written_from_here_is_installed_whole(
    drivers: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    drivers.install.return_value = _kept(said="installed toy")

    assert main(["driver", "harness", "install", "./toy"]) == 0
    assert main(["driver", "harness", "install", "git+https://example.com/toy"]) == 0

    assert capsys.readouterr().out.splitlines() == ["installed toy", "installed toy"]
    assert drivers.install.call_args_list == [
        mock.call(str(Path("./toy").absolute()), workspace=str(Path.cwd())),
        mock.call("git+https://example.com/toy", workspace=str(Path.cwd())),
    ]


def test_remove_asks_first(
    drivers: mock.Mock,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drivers.remove.return_value = _kept(said="removed toy", answer={"said": "x"})
    typed = io.StringIO("n\n")
    typed.isatty = lambda: True  # type: ignore[method-assign]
    monkeypatch.setattr("sys.stdin", typed)

    assert main(["driver", "harness", "rm", "toy"]) == 1
    drivers.remove.assert_not_called()

    assert main(["driver", "harness", "rm", "toy", "-y", "--json"]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"said": "x"}
    drivers.remove.assert_called_once_with("toy", workspace=str(Path.cwd()))


def test_the_help_of_install_says_what_a_package_may_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REQ-CLI-001: the help, on standard output, says what installing one gives it."""
    with pytest.raises(SystemExit) as ended:
        main(["driver", "harness", "install", "--help"])
    assert ended.value.code == 0
    said = capsys.readouterr()
    assert RUNS in " ".join(said.out.split())
    assert said.err == ""
