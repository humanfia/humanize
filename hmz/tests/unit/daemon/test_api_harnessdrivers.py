"""`hmz.daemon.api.harnessdrivers`: every harness driver, where packages are found stood in."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import hmz.coganchor.backends
import hmz.runtime.envdriving
import hmz.runtime.harnessdriving
from hmz.daemon.api import harnessdrivers
from hmz.rpc import Code, RpcError
from hmz.runtime.envdriving import Installed
from hmz.runtime.flowing.manifest import HarnessDriver, Skipped
from hmz.runtime.harnessdriving import Found, Package

#: The OpenRPC document the family is served against.
OPENRPC = Path(__file__).resolve().parents[4] / "prot" / "daemon" / "openrpc.json"

TOY = HarnessDriver.model_validate(
    {
        "format": "0",
        "type": "harness-driver",
        "id": "toy",
        "name": "Toy Code",
        "url": "git+https://me:secret@example.com/toy",
        "dependencies": ["six"],
        "driver": {
            "object": "toy_driver:Toy",
            "aliases": ["toy-code"],
            "agent-mixins": ["fork"],
        },
    }
)


def _package(origin: str = "user", **said: Any) -> Package:
    held: dict[str, Any] = {
        "id": "toy",
        "origin": origin,
        "at": Path("/d/toy"),
        "root": Path("/d/toy"),
        "manifest": TOY,
    }
    return Package(**(held | said))


def _legacy(name: str) -> Any:
    return SimpleNamespace(name=name, aliases=(name, f"{name}-cli"))


def _call(**params: Any) -> Any:
    return SimpleNamespace(params=params)


@pytest.fixture
def found(monkeypatch: pytest.MonkeyPatch) -> list[Found]:
    """What every search finds: the last of the list, set by the test."""
    held = [Found()]
    monkeypatch.setattr(hmz.runtime.harnessdriving, "harnesses", lambda: held[-1])

    def site(_one: object, _under: str = "backends") -> Path:
        return Path("/c/site")

    monkeypatch.setattr(hmz.runtime.envdriving, "site", site)

    def loaded(one: Package) -> object:
        if one.id == "broken":
            raise ImportError("no module named broken_driver")
        return object()

    monkeypatch.setattr(hmz.runtime.harnessdriving, "loaded", loaded)
    monkeypatch.setattr(
        hmz.coganchor.backends, "PROFILES", (_legacy("toy"), _legacy("codex"))
    )
    # The product a legacy harness is shown as, whichever of Humanize's own are packages now.
    monkeypatch.setattr(harnessdrivers, "PRODUCTS", {"codex": "Codex"})
    monkeypatch.setattr("hmz.daemon.api.workspaces.going", list, raising=True)
    return held


def test_the_family_serves_every_method_the_document_lists_for_it() -> None:
    listed = json.loads(OPENRPC.read_text())["methods"]
    assert set(harnessdrivers.METHODS) == {
        one["name"] for one in listed if one["name"].startswith("harnessdrivers.")
    }


def test_every_package_is_listed_without_credentials_then_the_legacy_ones(
    found: list[Found],
) -> None:
    found.append(
        Found(
            (
                _package(
                    installed=Installed(id="toy", url="https://me:pw@example.com/t.tgz")
                ),
            ),
            (_package("builtin"),),
            (Skipped(Path("/w/x"), "it is not TOML"),),
        )
    )

    said = harnessdrivers.METHODS["harnessdrivers.list"](_call())

    one, codex = said["harness_drivers"]
    assert one == {
        "id": "toy",
        "name": "Toy Code",
        "description": "",
        "origin": "user",
        "verse": "",
        "at": "/d/toy",
        "object": "toy_driver:Toy",
        "aliases": ["toy-code"],
        "agent_mixins": ["fork"],
        "reflective": ["cli", "mcp"],
        "environment": True,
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
        "loads": True,
        "error": "",
    }
    # A package answering an id hides the legacy driver of it.
    assert (codex["id"], codex["origin"], codex["name"]) == ("codex", "legacy", "Codex")
    assert codex["aliases"] == ["codex-cli"]
    assert [each["origin"] for each in said["shadowed"]] == ["builtin"]
    assert said["skipped"] == [{"at": "/w/x", "why": "it is not TOML"}]


def test_a_package_that_will_not_load_says_why(found: list[Found]) -> None:
    found.append(Found((_package(id="broken"),)))

    said = harnessdrivers.METHODS["harnessdrivers.list"](_call())

    assert said["harness_drivers"][0]["loads"] is False
    assert (
        said["harness_drivers"][0]["error"]
        == "ImportError: no module named broken_driver"
    )


def test_one_driver_is_got_by_any_name_or_404(found: list[Found]) -> None:
    found.append(Found((_package(),), (_package("builtin"),)))

    said = harnessdrivers.METHODS["harnessdrivers.get"](_call(id="toy-code"))
    assert said["origin"] == "user"
    assert [each["origin"] for each in said["shadowed"]] == ["builtin"]
    legacy = harnessdrivers.METHODS["harnessdrivers.get"](_call(id="codex-cli"))
    assert (legacy["id"], legacy["origin"], legacy["shadowed"]) == (
        "codex",
        "legacy",
        [],
    )
    with pytest.raises(RpcError) as missing:
        harnessdrivers.METHODS["harnessdrivers.get"](_call(id="nope"))
    assert missing.value.code == Code.NOT_FOUND


def test_install_and_remove_answer_what_they_did_and_the_list(
    found: list[Found], monkeypatch: pytest.MonkeyPatch
) -> None:
    installed = _package(installed=Installed(id="toy"))
    asked: list[str] = []

    def install(source: str) -> Package:
        asked.append(source)
        return installed

    monkeypatch.setattr(hmz.runtime.harnessdriving, "install", install)

    def remove(said: str) -> bool:
        return said == "toy"

    monkeypatch.setattr(hmz.runtime.harnessdriving, "remove", remove)
    found.append(Found((installed,)))

    said = harnessdrivers.METHODS["harnessdrivers.install"](_call(source="/s/toy"))

    assert said["said"] == "installed toy"
    assert said["touched"]["id"] == "toy"
    assert [each["id"] for each in said["harness_drivers"]] == ["toy", "codex"]
    assert asked == ["/s/toy"]
    removed = harnessdrivers.METHODS["harnessdrivers.remove"](_call(id="toy"))
    assert (removed["said"], removed["removed"]) == ("removed toy", True)
    kept = harnessdrivers.METHODS["harnessdrivers.remove"](_call(id="other"))
    assert (kept["said"], kept["removed"]) == ("other was not installed", False)


def test_a_change_is_refused_while_an_epic_runs_or_when_it_cannot_be_made(
    found: list[Found], monkeypatch: pytest.MonkeyPatch
) -> None:
    del found

    def install(source: str) -> Package:
        raise ValueError(f"{source} holds no harness driver")

    monkeypatch.setattr(hmz.runtime.harnessdriving, "install", install)
    with pytest.raises(RpcError) as refused:
        harnessdrivers.METHODS["harnessdrivers.install"](_call(source="/x"))
    assert refused.value.code == Code.REFUSED
    assert refused.value.message == "/x holds no harness driver"

    monkeypatch.setattr("hmz.daemon.api.workspaces.going", lambda: ["/w"])
    with pytest.raises(RpcError) as busy:
        harnessdrivers.METHODS["harnessdrivers.remove"](_call(id="toy"))
    assert busy.value.code == Code.CONFLICT
