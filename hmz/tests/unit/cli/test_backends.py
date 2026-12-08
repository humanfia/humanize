"""`hmz backends`: the env backends listed, one shown, one installed and one removed."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace as Said
from typing import Any
from unittest import mock

import pytest

from hmz.cli import main, tree

ANSWER: dict[str, list[Any]] = {"backends": [], "shadowed": [], "skipped": []}


@pytest.fixture
def backends(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """The backends family of the client the command reaches."""
    client = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    return client.backends


def _one(id_: str, origin: str, **said: Any) -> Said:
    held: dict[str, Any] = {
        "id": id_,
        "name": id_.title(),
        "description": "",
        "origin": origin,
        "verse": "",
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
        "backends": (),
        "shadowed": (),
        "skipped": (),
        "said": "",
        "answer": ANSWER,
    }
    return Said(**(held | said))


def test_the_backends_are_listed_with_what_hides_and_what_was_skipped(
    backends: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    backends.list.return_value = _kept(
        backends=(
            _one("docker", "builtin"),
            _one(
                "e2b",
                "flowverse",
                verse="team",
                installed=Said(version="v1.0.0"),
                ready=False,
            ),
        ),
        shadowed=(_one("docker", "user"),),
        skipped=(Said(at="/w/.hmz/backends/x", why="it is not TOML"),),
    )

    assert main(["backends", "list"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Env backends",
        "  docker  builtin",
        "  e2b     flowverse @team  v1.0.0  Dependencies not installed yet.",
        "Shadowed",
        "  docker  user  /srv/docker",
        "1 skipped",
        "  /w/.hmz/backends/x  it is not TOML",
    ]
    backends.list.assert_called_once_with(str(Path.cwd()))


def test_no_backends_says_so(
    backends: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    backends.list.return_value = _kept()

    assert main(["backends", "list"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Env backends",
        "  No env backends found.",
    ]


def test_one_backend_is_shown(
    backends: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    backends.get.return_value = Said(
        backend=_one(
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

    assert main(["backends", "show", "e2b"]) == 0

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
    backends.get.assert_called_once_with("e2b", str(Path.cwd()))


def test_a_path_written_from_here_is_installed_whole(
    backends: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    backends.install.return_value = _kept(said="installed toy current")

    assert main(["backends", "install", "./toy"]) == 0
    assert main(["backends", "install", "@team/e2b", "--version", "v1"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "installed toy current",
        "installed toy current",
    ]
    assert backends.install.call_args_list == [
        mock.call(str(Path("./toy").absolute()), None, workspace=str(Path.cwd())),
        mock.call("@team/e2b", "v1", workspace=str(Path.cwd())),
    ]


def test_remove_asks_first(
    backends: mock.Mock,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backends.remove.return_value = _kept(said="removed e2b", answer={"said": "x"})
    typed = io.StringIO("n\n")
    typed.isatty = lambda: True  # type: ignore[method-assign]
    monkeypatch.setattr("sys.stdin", typed)

    assert main(["backends", "remove", "e2b"]) == 1
    backends.remove.assert_not_called()

    assert main(["backends", "remove", "e2b", "-y", "--json"]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"said": "x"}
    backends.remove.assert_called_once_with("e2b", workspace=str(Path.cwd()))
