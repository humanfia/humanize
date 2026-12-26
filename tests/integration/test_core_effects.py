"""What each program does outside itself, read from its source, against its unit's manifest.

A variable of the environment is written down with its name, in the source of a program or in a
shell script it holds, so that every name one asks for is one that
`protocol/<unit>/effects.yaml` declares, and every one it sets is one declared as written. What a
run does is held where each unit runs.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
import yaml

if TYPE_CHECKING:
    from collections.abc import Iterator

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

#: What is a shell's own, and in no environment.
SHELL = {"IFS", "PPID"}

_TEST_BUILD = re.compile(r"#\[cfg\((?:test|all\(test\b.*)\)\]")
_MODULE = re.compile(r"(?:pub(?:\([^)]*\))? )?mod (\w+);")
_ASKED = re.compile(r"\b(?:var|var_os)\(\s*\"([A-Z][A-Z0-9_]*)\"")
_SET = re.compile(
    r"\b(?:set_var|remove_var|env|env_remove|env\w*\s*\.(?:insert|remove))"
    r"\(\s*\"([A-Z][A-Z0-9_]*)\""
)
_NAMED = re.compile(r"const \w+: &str = \"([A-Z][A-Z0-9]*_[A-Z0-9_]+)\"")
_ENVIRON = re.compile(r"(?:os\.)?environ")

#: A word of a shell's, and the names an `export` is given, each with what it is set to or not.
_WORD = r"(?:\"[^\"]*\"|'[^']*'|[^\s;)\"'])*"
_EXPORT = re.compile(rf"\bexport((?:[ \t]+(?:\\\n\s*)?[A-Za-z_]\w*(?:={_WORD})?)+)")
_GIVEN = re.compile(rf"(?:^|\s)([A-Za-z_]\w*)(?:={_WORD})?")
#: What is set for one command, which its name follows.
_BEFORE = re.compile(rf"(?<![\w\"'.-])([A-Z]+_[A-Z0-9_]+)={_WORD}[ \t]+(?=[a-z$A-Z])")
_USED = re.compile(r"\$\{?([A-Z][A-Z0-9_]+)")


class Named(NamedTuple):
    """The variables a source names: those it sets, for itself or what it starts, and all."""

    set: set[str]
    all: set[str]


def _built(source: str) -> tuple[str, set[str]]:
    """Rust source as a build that is no test's has it, and the modules only a test's has.

    Each item a test build alone holds ends where rustfmt puts its end: at the first line as far
    in as it began that ends one. Where that is not so, more is read and not less.
    """
    kept: list[str] = []
    tested: set[str] = set()
    lines = iter(source.splitlines())
    for line in lines:
        if line.lstrip().startswith("//"):
            continue
        if not _TEST_BUILD.match(line.lstrip()):
            kept.append(line)
            continue
        margin = line[: len(line) - len(line.lstrip())]
        beside = _TEST_BUILD.sub("", line, count=1).strip()
        item: str | None = margin + beside if beside else next(lines, None)
        while item is not None:
            said = item[len(margin) :].rstrip() if item.startswith(margin) else ""
            if module := _MODULE.match(said):
                tested.add(module[1])
            if said[:1] not in ("", " ", "#", "/") and said[-1] in ";,}":
                break
            item = next(lines, None)
    return "\n".join(kept), tested


def _named_in_rust(source: str) -> Named:
    """The variables Rust source names, what only a test build holds left out."""
    said, _ = _built(source)
    implied = {name for how, name in IMPLIED.items() if how in said}
    exported = {
        name
        for given in _EXPORT.findall(said)
        for name in _GIVEN.findall(given)
        if name.isupper()
    }
    changed = {*_SET.findall(said), *_BEFORE.findall(said), *exported} - SHELL
    return Named(
        changed, {*changed, *_ASKED.findall(said), *_NAMED.findall(said), *implied}
    )


def _named_in_shell(source: str) -> Named:
    """The variables a script names: what it exports, or sets for a command, and what it uses."""
    said = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("#")
    )
    exported = {
        name for given in _EXPORT.findall(said) for name in _GIVEN.findall(given)
    }
    held = re.findall(r"\b([A-Z]+_[A-Z0-9_]+)=", said)
    changed = {*exported, *held} - SHELL
    return Named(changed, {*changed, *_USED.findall(said)} - SHELL)


def _named_in_python(source: str) -> Named:
    """The variables Python source asks its environment for by name, or sets."""
    changed: set[str] = set()
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        sets = False
        match node:
            case ast.Call(func=ast.Attribute() as func, args=[ast.Constant(value), *_]):
                sets = func.attr in ("pop", "setdefault")
                asked = func.attr == "getenv" or (
                    (sets or func.attr == "get")
                    and _ENVIRON.fullmatch(ast.unparse(func.value)) is not None
                )
            case ast.Subscript(value=of, slice=ast.Constant(value)):
                sets = not isinstance(node.ctx, ast.Load)
                asked = _ENVIRON.fullmatch(ast.unparse(of)) is not None
            case ast.Compare(left=ast.Constant(value), comparators=[of]):
                asked = _ENVIRON.fullmatch(ast.unparse(of)) is not None
            case _:
                continue
        if asked and isinstance(value, str):
            found.add(value)
            if sets:
                changed.add(value)
    return Named(changed, found)


#: What names variables, by how its file is called.
READERS = {
    ".rs": _named_in_rust, ".py": _named_in_python, ".sh": _named_in_shell,
}  # fmt: skip


def _sources(package: str) -> Iterator[Path]:
    """The files a package's programs are built of, without the modules only a test build has."""
    held = sorted((ROOT / "packages" / package / "src").rglob("*"))
    tested: set[Path] = set()
    for path in held:
        if path.suffix == ".rs":
            inside = path.parent
            if path.name not in ("mod.rs", "lib.rs", "main.rs"):
                inside /= path.stem
            for module in _built(path.read_text())[1]:
                tested |= {inside / module, inside / f"{module}.rs"}
    for path in held:
        if path.suffix in READERS and not tested & {path, *path.parents}:
            yield path


def test_the_names_a_source_holds_are_found() -> None:
    rust = """
        // std::env::var("TOLD") is not one.
        #[cfg(test)]
        mod tests;
        #[cfg(test)]
        pub(super) mod doubles;
        const LINK: &str = "HMZ_LINK";
        std::env::var_os("ASKED"); command.env(
            "GIVEN", "1").env_remove("TAKEN");
        #[cfg(test)]
        #[derive(Default)]
        struct Tested {
            held: bool,
        }
        const SCRIPT: &str = "export HELD=1 \\
            KEPT; A_FOR=$x git status; expected [B_NAME=]CLI";
        EnvFilter::try_from_default_env();
        #[cfg(test)] std::env::var("TESTED");
        #[cfg(all(test, unix))]
        fn tried(
            one: &str,
        ) {
            std::env::var("TRIED");
        }
        environment.insert("PUT".into(), one);
    """
    changed = {"GIVEN", "TAKEN", "HELD", "KEPT", "A_FOR", "PUT"}
    assert _named_in_rust(rust) == (
        changed,
        {*changed, "HMZ_LINK", "ASKED", "RUST_LOG"},
    )
    assert _built(rust)[1] == {"tests", "doubles"}
    python = """
import os
os.environ["A"], os.environ.get("B"), os.getenv("C"), "D" in os.environ
{}.get("E"), {}["F"], "G" in {}
os.environ["H"] = os.environ.pop("I")
del os.environ["J"]
"""
    assert _named_in_python(python) == (
        {"H", "I", "J"},
        {"A", "B", "C", "D", "H", "I", "J"},
    )
    shell = """
# export TOLD=1
q=$1; export LC_ALL=C one GIT_PAGER='a b' two
( export RIPGREP_CONFIG_PATH=/dev/stdin; rg )
GIT_DIR="$q" git status; shut='GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL='
while IFS= read -r f; do echo "$HOME/${TMPDIR#/}"; done
"""
    changed = {
        "LC_ALL", "one", "GIT_PAGER", "two", "RIPGREP_CONFIG_PATH", "GIT_DIR",
        "GIT_NO_LAZY_FETCH", "GIT_ALLOW_PROTOCOL",
    }  # fmt: skip
    assert _named_in_shell(shell) == (changed, {*changed, "HOME", "TMPDIR"})


@pytest.mark.parametrize("package", PACKAGES)
def test_a_program_names_no_variable_its_manifest_does_not(package: str) -> None:
    """INV-DAEMON-001 and INV-SDK-001, of the environment."""
    declared: set[str] = set()
    written: set[str] = set()
    for unit in PACKAGES[package]:
        manifest = yaml.safe_load(
            (ROOT / "protocol" / unit / "effects.yaml").read_text()
        )
        written |= {*manifest["env"]["write"]}
        declared |= {*manifest["env"]["read"], *manifest["env"]["write"]}
    undeclared: dict[str, set[str]] = {}
    for path in _sources(package):
        at = path.relative_to(ROOT).as_posix()
        if at in ACCOUNTS:
            continue
        named = READERS[path.suffix](path.read_text())
        for name in named.all - declared - {"CARGO_PKG_VERSION"}:
            undeclared.setdefault(name, set()).add(at)
        for name in named.set & declared - written:
            undeclared.setdefault(f"{name}, set and declared as read alone", set()).add(
                at
            )
    said = "\n".join(
        f"{name}: {', '.join(sorted(at))}" for name, at in undeclared.items()
    )
    assert not undeclared, (
        f"the source of {package} (the programs of protocol/"
        f"{', protocol/'.join(PACKAGES[package])}) reads or sets what none of their "
        f"effects.yaml declares:\n{said}"
    )
