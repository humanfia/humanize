"""`hmz.sdk`: what a tool outside Humanize reaches it through, each name where it is written."""

from __future__ import annotations

import pytest

import hmz.sdk
import hmz.sdk._internal.model as _hmz_model
import hmz.sdk._internal.model.asks as _hmz_model_asks
import hmz.sdk.accounts
import hmz.sdk.envdrivers
import hmz.sdk.epics
import hmz.sdk.flows
import hmz.sdk.harnessdrivers
import hmz.sdk.nous
import hmz.sdk.running
import hmz.sdk.runtimes


@pytest.mark.parametrize(
    ("name", "layer"),
    [
        ("Accounts", hmz.sdk.accounts),
        ("Ask", _hmz_model_asks),
        ("Epics", hmz.sdk.epics),
        ("NousBook", hmz.sdk.nous),
        ("Flows", hmz.sdk.flows),
        ("Flowverses", hmz.sdk.flows),
        ("Hmz", hmz.sdk.running),
        ("Refused", _hmz_model),
        ("Run", hmz.sdk.running),
        ("Runtimes", hmz.sdk.runtimes),
        ("EnvDrivers", hmz.sdk.envdrivers),
        ("HarnessDrivers", hmz.sdk.harnessdrivers),
    ],
)
def test_each_name_is_the_object_its_layer_holds(name: str, layer: object) -> None:
    assert getattr(hmz.sdk, name) is getattr(layer, name)


def test_all_is_exactly_the_thirteen_names() -> None:
    assert hmz.sdk.__all__ == [
        "Accounts",
        "Ask",
        "EnvDrivers",
        "Epics",
        "Flows",
        "Flowverses",
        "HarnessDrivers",
        "Hmz",
        "Machines",
        "NousBook",
        "Refused",
        "Run",
        "Runtimes",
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
        rel = path.relative_to(root).as_posix()
        source = path.read_text("utf-8")
        # Ensure zero imports or string handoffs to hmz.runtime/hmz.daemon exist in
        # executable code (only `_internal/reach/local.py` may spawn `hmz.daemon.detached`
        # as a separate OS subprocess when auto-starting a local daemon).
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.startswith(("import ", "from ")):
                assert "hmz.runtime" not in stripped, f"{path}: {stripped}"
                assert "hmz.daemon" not in stripped, f"{path}: {stripped}"
            assert '"hmz.runtime' not in stripped, f"{path}: {stripped}"
            assert "'hmz.runtime" not in stripped, f"{path}: {stripped}"
            if rel != "_internal/reach/local.py":
                assert '"hmz.daemon' not in stripped, f"{path}: {stripped}"
                assert "'hmz.daemon" not in stripped, f"{path}: {stripped}"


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
        "Client",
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
