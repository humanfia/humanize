"""`hmz.sdk`: what a tool outside Humanize reaches it through, each name where it is written."""

from __future__ import annotations

import pytest

import hmz.sdk
import hmz.sdk._internal.model as _hmz_model
import hmz.sdk._internal.model.asks as _hmz_model_asks
import hmz.sdk._internal.reach.routes as _hmz_reach_routes
import hmz.sdk.accounts
import hmz.sdk.client
import hmz.sdk.envdrivers
import hmz.sdk.epics
import hmz.sdk.flows
import hmz.sdk.harnessdrivers
import hmz.sdk.nous
import hmz.sdk.programs
import hmz.sdk.running
import hmz.sdk.runtimes


@pytest.mark.parametrize(
    ("name", "layer"),
    [
        ("Accounts", hmz.sdk.accounts),
        ("Ask", _hmz_model_asks),
        ("Client", hmz.sdk.client),
        ("Epics", hmz.sdk.epics),
        ("NousBook", hmz.sdk.nous),
        ("Flows", hmz.sdk.flows),
        ("Flowverses", hmz.sdk.flows),
        ("Hmz", hmz.sdk.running),
        ("Refused", _hmz_model),
        ("Remotes", hmz.sdk.client),
        ("Route", _hmz_reach_routes),
        ("Run", hmz.sdk.running),
        ("Runtimes", hmz.sdk.runtimes),
        ("EnvDrivers", hmz.sdk.envdrivers),
        ("HarnessDrivers", hmz.sdk.harnessdrivers),
        ("Channel", hmz.sdk.programs),
        ("Programs", hmz.sdk.programs),
        ("ProvisionError", hmz.sdk.programs),
        ("Unfetched", hmz.sdk.programs),
        ("Unreachable", hmz.sdk.programs),
        ("Unsupported", hmz.sdk.programs),
        ("Untrusted", hmz.sdk.programs),
    ],
)
def test_each_name_is_the_object_its_layer_holds(name: str, layer: object) -> None:
    assert getattr(hmz.sdk, name) is getattr(layer, name)


def test_all_is_exactly_the_names_of_the_contract() -> None:
    assert hmz.sdk.__all__ == [
        "Accounts",
        "Ask",
        "Channel",
        "Client",
        "EnvDrivers",
        "Epics",
        "Flows",
        "Flowverses",
        "HarnessDrivers",
        "Hmz",
        "Machines",
        "NousBook",
        "Programs",
        "ProvisionError",
        "Refused",
        "Remotes",
        "Route",
        "Run",
        "Runtimes",
        "Unfetched",
        "Unreachable",
        "Unsupported",
        "Untrusted",
    ]


def test_the_sdk_offers_no_fakes() -> None:
    with pytest.raises(AttributeError, match="no attribute 'fakes'"):
        getattr(hmz.sdk, "fakes")  # noqa: B009
    with pytest.raises(ModuleNotFoundError):
        __import__("hmz.sdk.fakes")
    with pytest.raises(ModuleNotFoundError):
        __import__("hmz.sdk.faking")


def test_the_sdk_has_no_daemon_or_runtime_references() -> None:
    from pathlib import Path

    root = Path(hmz.sdk.__file__).parent
    for path in sorted(root.rglob("*.py")):
        for line in path.read_text("utf-8").splitlines():
            # Neither imported, named to be started, nor pointed at from a docstring.
            assert "hmz.runtime" not in line, f"{path}: {line}"
            # What macOS calls the daemon's login service is no module.
            said = line.replace("ai.humanfia.hmz.daemon.plist", "")
            assert "hmz.daemon" not in said, f"{path}: {line}"


def test_the_sdk_offers_no_host() -> None:
    assert not hasattr(hmz.sdk.Hmz, "host")
    with pytest.raises(AttributeError):
        getattr(hmz.sdk, "Host")  # noqa: B009


def test_everything_in_all_is_there() -> None:
    assert sorted(hmz.sdk.__all__) == hmz.sdk.__all__
    for name in hmz.sdk.__all__:
        assert getattr(hmz.sdk, name) is not None


def test_from_import_takes_every_name() -> None:
    namespace: dict[str, object] = {}
    exec("from hmz.sdk import *", namespace)  # noqa: S102
    assert set(hmz.sdk.__all__) <= set(namespace)


@pytest.mark.parametrize(
    "name",
    [
        "Nothing",
        "_WRITTEN_NOT",
        "daemons_",
        "Host",
        "Daemons",
        "Daemon",
        "Link",
    ],
)
def test_a_name_nobody_has_is_an_attribute_error(name: str) -> None:
    with pytest.raises(AttributeError, match=f"no attribute {name!r}"):
        getattr(hmz.sdk, name)


# REQ-SDK-003
def test_req_sdk_003_sdk_is_standalone_with_zero_internal_hmz_dependencies() -> None:
    """REQ-SDK-003: hmz-sdk has zero hmz-* package dependencies and never imports hmz.flows."""
    import ast
    import tomllib
    from pathlib import Path

    pkg_root = Path(hmz.sdk.__file__).resolve().parents[3]
    pyproject = tomllib.loads((pkg_root / "pyproject.toml").read_text("utf-8"))
    deps = pyproject.get("project", {}).get("dependencies", [])
    assert not any(str(dep).startswith("hmz") for dep in deps), deps

    src_root = Path(hmz.sdk.__file__).resolve().parent
    for path in sorted(src_root.rglob("*.py")):
        tree = ast.parse(path.read_text("utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module == "hmz" or node.module.startswith("hmz."):
                    assert node.module == "hmz.sdk" or node.module.startswith(
                        "hmz.sdk."
                    ), f"{path}: forbidden cross-package import {node.module}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "hmz" or alias.name.startswith("hmz."):
                        assert alias.name == "hmz.sdk" or alias.name.startswith(
                            "hmz.sdk."
                        ), f"{path}: forbidden cross-package import {alias.name}"
