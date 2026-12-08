"""`hmz.daemon.api.backends`: the env backends, with where they are found stood in for."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from hmz.daemon.api import backends
from hmz.rpc import Code, RpcError
from hmz.runtime import backending
from hmz.runtime.backending import Backend, Found, Installed
from hmz.runtime.flowing.manifest import EnvBackend, Skipped

#: The OpenRPC document the family is served against.
OPENRPC = Path(__file__).resolve().parents[4] / "prot" / "daemon" / "openrpc.json"

TOY = EnvBackend.model_validate(
    {
        "format": "0",
        "type": "env-backend",
        "id": "toy",
        "name": "Toy",
        "url": "git+https://me:secret@example.com/toy",
        "dependencies": ["six"],
        "backend": {"object": "toy:Toy", "env-mixins": ["gpu"], "pool": "compute"},
    }
)


def _backend(origin: str = "user", **said: Any) -> Backend:
    held: dict[str, Any] = {
        "id": "toy",
        "origin": origin,
        "at": Path("/d/toy"),
        "root": Path("/d/toy"),
        "manifest": TOY,
    }
    return Backend(**(held | said))


def _call(**params: Any) -> Any:
    return SimpleNamespace(params=params)


@pytest.fixture
def found(monkeypatch: pytest.MonkeyPatch) -> list[Found]:
    """What every search finds: the last of the list, set by the test."""
    held = [Found()]
    monkeypatch.setattr(backending, "backends", lambda: held[-1])

    def site(_one: Backend) -> Path:
        return Path("/c/site")

    monkeypatch.setattr(backending, "site", site)
    monkeypatch.setattr("hmz.daemon.api.workspaces.going", list, raising=True)
    return held


def test_the_family_serves_every_method_the_document_lists_for_it() -> None:
    listed = json.loads(OPENRPC.read_text())["methods"]
    assert set(backends.METHODS) == {
        one["name"] for one in listed if one["name"].startswith("backends.")
    }


def test_every_backend_is_listed_without_credentials(found: list[Found]) -> None:
    found.append(
        Found(
            (
                _backend(
                    installed=Installed(id="toy", url="https://me:pw@example.com/t.tgz")
                ),
            ),
            (_backend("builtin"),),
            (Skipped(Path("/w/x"), "it is not TOML"),),
        )
    )

    said = backends.METHODS["backends.list"](_call())

    (one,) = said["backends"]
    assert one == {
        "id": "toy",
        "name": "Toy",
        "description": "",
        "origin": "user",
        "verse": "",
        "at": "/d/toy",
        "object": "toy:Toy",
        "env_mixins": ["gpu"],
        "pool": "compute",
        "here_default": False,
        "dependencies": ["six"],
        "requires_python": "",
        "url": "git+https://***@example.com/toy",
        "installed": {
            "version": "current",
            "commit": "",
            "url": "https://***@example.com/t.tgz",
            "path": "",
        },
        "site": "/c/site",
        "ready": False,
    }
    assert [each["origin"] for each in said["shadowed"]] == ["builtin"]
    assert said["skipped"] == [{"at": "/w/x", "why": "it is not TOML"}]


def test_one_backend_is_got_with_what_it_hides_or_404(found: list[Found]) -> None:
    found.append(Found((_backend(),), (_backend("builtin"),)))

    said = backends.METHODS["backends.get"](_call(id="toy"))

    assert said["origin"] == "user"
    assert [each["origin"] for each in said["shadowed"]] == ["builtin"]
    with pytest.raises(RpcError) as missing:
        backends.METHODS["backends.get"](_call(id="nope"))
    assert missing.value.code == Code.NOT_FOUND


def test_install_and_remove_answer_what_they_did_and_the_list(
    found: list[Found], monkeypatch: pytest.MonkeyPatch
) -> None:
    installed = _backend(
        "flowverse", verse="team", installed=Installed(id="toy", version="v1")
    )
    asked: list[tuple[str, str]] = []

    def install(source: str, version: str = "") -> Backend:
        asked.append((source, version))
        return installed

    monkeypatch.setattr(backending, "install", install)

    def remove(said: str) -> bool:
        return said == "toy"

    monkeypatch.setattr(backending, "remove", remove)
    found.append(Found((installed,)))

    said = backends.METHODS["backends.install"](_call(source="@team/toy", version="v1"))

    assert said["said"] == "installed @team/toy v1"
    assert said["touched"]["verse"] == "team"
    assert [each["id"] for each in said["backends"]] == ["toy"]
    assert asked == [("@team/toy", "v1")]
    removed = backends.METHODS["backends.remove"](_call(id="toy"))
    assert (removed["said"], removed["removed"]) == ("removed toy", True)
    kept = backends.METHODS["backends.remove"](_call(id="other"))
    assert (kept["said"], kept["removed"]) == ("other was not installed", False)


def test_a_change_is_refused_while_an_epic_runs_or_when_it_cannot_be_made(
    found: list[Found], monkeypatch: pytest.MonkeyPatch
) -> None:
    del found

    def install(source: str, version: str = "") -> Backend:
        raise ValueError(f"{source} holds no env backend")

    monkeypatch.setattr(backending, "install", install)
    with pytest.raises(RpcError) as refused:
        backends.METHODS["backends.install"](_call(source="/x"))
    assert refused.value.code == Code.REFUSED
    assert refused.value.message == "/x holds no env backend"

    monkeypatch.setattr("hmz.daemon.api.workspaces.going", lambda: ["/w"])
    with pytest.raises(RpcError) as busy:
        backends.METHODS["backends.remove"](_call(id="toy"))
    assert busy.value.code == Code.CONFLICT
