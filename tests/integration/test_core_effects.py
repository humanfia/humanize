"""What each program does outside itself, read from its source, against its unit's manifest.

A read of the environment is written down with the variable's name, so that every name a source
holds is one that `protocol/<unit>/effects.yaml` declares. What a run does is held where each
unit runs.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]

#: The packages, with the units whose manifests they are held to.
PACKAGES = {
    "hmz-cli": ("cli", "tui", "web"),
    "hmz-coganchor": ("coganchor",),
    "hmz-connector": ("connector",),
    "hmz-daemon": ("daemon",),
    "hmz-drivers": ("envdriver", "harnessdriver"),
    "hmz-flowrt": ("flow",),
    "hmz-sdk-python": ("sdk",),
    "hmz-tui": ("tui",),
    "hmz-web": ("web",),
}

#: The files whose names are those of an agent's own accounts, which a manifest gives as
#: `{account:variables}`.
ACCOUNTS = ("packages/hmz-daemon/src/accounts/profile.rs",)

#: What has a program read a variable its source does not name.
IMPLIED = {"from_default_env": "RUST_LOG", "Builder::from_env": "RUST_LOG"}

_RUST = re.compile(
    r"\b(?:var|var_os|set_var|remove_var|env|env_remove)\(\s*\"([A-Z][A-Z0-9_]*)\""
)
_NAMED = re.compile(r"const \w+: &str = \"((?:HMZ|HUMANIZE|XDG|GIT|SSL)[A-Z0-9_]*)\"")
_ENVIRON = re.compile(r"(?:os\.)?environ")


def _named_in_rust(source: str) -> set[str]:
    """The variables Rust source names, what only a test build holds left out."""
    lines = [
        line
        for line in source.split("#[cfg(test)]", maxsplit=1)[0].splitlines()
        if not line.lstrip().startswith("//")
    ]
    said = "\n".join(lines)
    implied = {name for how, name in IMPLIED.items() if how in said}
    return {*_RUST.findall(said), *_NAMED.findall(said), *implied}


def _named_in_python(source: str) -> set[str]:
    """The variables Python source asks its environment for by name."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        match node:
            case ast.Call(func=ast.Attribute() as func, args=[ast.Constant(value), *_]):
                asked = func.attr == "getenv" or (
                    func.attr in ("get", "pop", "setdefault")
                    and _ENVIRON.fullmatch(ast.unparse(func.value)) is not None
                )
            case ast.Subscript(value=of, slice=ast.Constant(value)):
                asked = _ENVIRON.fullmatch(ast.unparse(of)) is not None
            case ast.Compare(left=ast.Constant(value), comparators=[of]):
                asked = _ENVIRON.fullmatch(ast.unparse(of)) is not None
            case _:
                continue
        if asked and isinstance(value, str):
            found.add(value)
    return found


def test_the_names_a_source_holds_are_found() -> None:
    rust = """
        // std::env::var("TOLD") is not one.
        const LINK: &str = "HMZ_LINK";
        std::env::var_os("ASKED"); command.env(
            "GIVEN", "1").env_remove("TAKEN");
        EnvFilter::try_from_default_env();
        #[cfg(test)] std::env::var("TESTED");
    """
    assert _named_in_rust(rust) == {"HMZ_LINK", "ASKED", "GIVEN", "TAKEN", "RUST_LOG"}
    python = """
import os
os.environ["A"], os.environ.get("B"), os.getenv("C"), "D" in os.environ
{}.get("E"), {}["F"], "G" in {}
"""
    assert _named_in_python(python) == {"A", "B", "C", "D"}


@pytest.mark.parametrize("package", PACKAGES)
def test_a_program_names_no_variable_its_manifest_does_not(package: str) -> None:
    """INV-DAEMON-001 and INV-SDK-001, of the environment."""
    declared: set[str] = set()
    for unit in PACKAGES[package]:
        manifest = yaml.safe_load(
            (ROOT / "protocol" / unit / "effects.yaml").read_text()
        )
        declared |= {*manifest["env"]["read"], *manifest["env"]["write"]}
    named: dict[str, set[str]] = {}
    for path in (ROOT / "packages" / package / "src").rglob("*"):
        at = path.relative_to(ROOT).as_posix()
        if "/tests" in at or path.name in ("tests.rs", "doubles.rs") or at in ACCOUNTS:
            continue
        if path.suffix == ".rs":
            found = _named_in_rust(path.read_text())
        elif path.suffix == ".py":
            found = _named_in_python(path.read_text())
        else:
            continue
        for name in found - declared - {"CARGO_PKG_VERSION"}:
            named.setdefault(name, set()).add(at)
    said = "\n".join(f"{name}: {', '.join(sorted(at))}" for name, at in named.items())
    assert not named, (
        f"the source of {package} (the programs of protocol/"
        f"{', protocol/'.join(PACKAGES[package])}) reads or sets what none of their "
        f"effects.yaml declares:\n{said}"
    )
