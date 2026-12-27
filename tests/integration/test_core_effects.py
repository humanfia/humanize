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
    from collections.abc import Collection, Iterator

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

#: What a script takes away.
_UNSET = re.compile(r"\bunset(?: -v)?((?: [A-Z][A-Z0-9_]*)+)")

#: What a shell writes itself as it goes to a directory. Until then it may say what whoever started
#: the shell named the directory by.
GONE = {"PWD", "OLDPWD"}

#: The one use of it before that: in the words of a refusal, by which nothing is decided. A shell
#: has set it by itself as it starts.
REFUSED = 'echo "$PWD is not in a git worktree" >&2; exit 3'

_TEST_BUILD = re.compile(r"#\[cfg\((?:test|all\(test\b.*)\)\]")
_REMARK = re.compile(r"\s//.*")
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
#: What a script sets where a command may begin, one after another.
_ASSIGNED = re.compile(
    r"(?:^|[;&|(]|\b(?:then|do|else)\s)[ \t]*"
    rf"((?:[A-Za-z_]\w*={_WORD}[ \t]*)*[A-Z][A-Z0-9_]*=)",
    re.MULTILINE,
)
_USED = re.compile(r"\$\{?([A-Z][A-Z0-9_]+)")

#: A `cd` no subshell, function or condition holds: at the margin.
_GOES = re.compile(r"^cd ", re.MULTILINE)
#: The names in small letters a script uses, and the ways it sets one.
_SMALL = re.compile(r"\$\{?([a-z_]*[a-z]\w*)")
_SETS = re.compile(
    r"(?<![\w$-])(?<!-v )([a-z_]*[a-z]\w*)=|\bfor (\w+)|\bread((?: -r)?(?: \w+)+)"
)

#: A string a Rust source holds, by its name; what it is put together of; and a macro of those.
_TEXT = re.compile(r"\bconst \w+: &(?:'static )?str = ")
_MACRO = re.compile(r"\bmacro_rules! (\w+) \{\s*\(\) => \{")
_PIECE = re.compile(
    r"include_str!\(\"(?P<file>[^\"]+)\"\)|r#\"(?P<raw>.*?)\"#"
    r"|\"(?P<said>(?:[^\"\\]|\\.)*)\"|(?P<macro>\w+)!\(\)|(?P<end>[;}])",
    re.DOTALL,
)


class Piece(NamedTuple):
    """A part of a script: the file it is, where it is one, and what it says."""

    file: Path | None
    said: str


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
            said = item[len(margin) :] if item.startswith(margin) else ""
            said = _REMARK.sub("", said).rstrip()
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


def _uncommented(source: str) -> str:
    return "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("#")
    )


def _set_in(said: str) -> set[str]:
    """The names in small letters a script sets, or reads something into."""
    return {
        name
        for one in _SETS.findall(said)
        for each in one
        for name in each.split()
        if name != "-r"
    }


def _named_in_shell(
    source: str, before: str = "", elsewhere: Collection[str] = ()
) -> Named:
    """The variables a script names: what it exports, or sets for a command, and what it uses.

    One in small letters is not told of where the same script sets it before it exports it: it
    goes from the script to shells of its own, nobody else reads it, and a manifest has no form
    for it. One used that no script sets can only come from outside, and is.

    `PWD` is not told of after a `cd` of the script's own: the shell has written it by then.

    Args:
      source: What the script, or a file of it, says.
      before: What the script says before that file.
      elsewhere: The names in small letters that the scripts beside it set, which the program may
        put together with this one as it runs.
    """
    before, said = _uncommented(before), _uncommented(source).replace(REFUSED, "")
    exported: set[str] = set()
    for one in _EXPORT.finditer(said):
        own = _set_in(f"{before}\n{said[: one.end()]}")
        exported |= {*_GIVEN.findall(one[1])} - own
    held = {
        *re.findall(r"\b([A-Z]+_[A-Z0-9_]+)=", said),
        *(
            name
            for one in _ASSIGNED.findall(said)
            for name in re.findall(r"(?:^|\s)([A-Z][A-Z0-9_]*)=", one)
        ),
        *(name for one in _UNSET.findall(said) for name in one.split()),
    }
    used = {
        one[1]
        for one in _USED.finditer(said)
        if one[1] not in GONE or not _GOES.search(f"{before}\n{said[: one.start()]}")
    }
    unset = {*_SMALL.findall(said)} - _set_in(f"{before}\n{said}") - {*elsewhere}
    changed = {*exported, *held} - SHELL
    return Named(changed, {*changed, *used, *unset} - SHELL)


def _pieces(source: str, at: Path, start: int, made: dict[str, int]) -> Iterator[Piece]:
    """What the string that starts there is put together of, in order."""
    for one in _PIECE.finditer(source, start):
        if one["end"]:
            return
        if one["file"]:
            path = (at.parent / one["file"]).resolve()
            yield Piece(path, path.read_text())
        elif one["macro"]:
            if one["macro"] in made:
                yield from _pieces(source, at, made[one["macro"]], made)
        else:
            yield Piece(None, one["raw"] or one["said"] or "")


def _scripts(source: str, at: Path) -> Iterator[list[Piece]]:
    """The strings a Rust source holds that a file is put into, each by what it is made of."""
    source, _ = _built(source)
    made = {one[1]: one.end() for one in _MACRO.finditer(source)}
    for one in _TEXT.finditer(source):
        pieces = list(_pieces(source, at, one.end(), made))
        if any(piece.file for piece in pieces):
            yield pieces


def _keys(node: ast.expr) -> set[str]:
    """The names a dictionary written out holds."""
    if not isinstance(node, ast.Dict):
        return set()
    return {
        key.value
        for key in node.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }


def _is_environ(node: ast.expr, copies: set[str]) -> bool:
    said = ast.unparse(node)
    return said in copies or _ENVIRON.fullmatch(said) is not None


def _given(node: ast.expr, copies: set[str]) -> set[str] | None:
    """The names a copy of the environment is given as it is made, or None for what is none."""
    match node:
        case ast.Call(func=ast.Name("dict"), args=[of, *_], keywords=keywords):
            within = set[str]() if _is_environ(of, copies) else _given(of, copies)
            if within is not None:
                return within | {one.arg for one in keywords if one.arg}
        case ast.Call(func=ast.Attribute(value=of, attr="copy")):
            return set() if _is_environ(of, copies) else _given(of, copies)
        case ast.Dict(keys=keys, values=values):
            whole = [of for key, of in zip(keys, values, strict=True) if key is None]
            if any(_is_environ(of, copies) for of in whole):
                return _keys(node)
        case ast.BinOp(left=left, op=ast.BitOr(), right=right):
            sides = [
                set[str]() if _is_environ(one, copies) else _given(one, copies)
                for one in (left, right)
            ]
            if sides != [None, None]:
                return {
                    *_keys(left),
                    *_keys(right),
                    *(sides[0] or ()),
                    *(sides[1] or ()),
                }
        case _:
            pass
    return None


def _copies(nodes: list[ast.AST]) -> set[str]:
    """What a source calls its copies of the environment, and the copies of those."""
    made: list[tuple[str, ast.expr]] = []
    for node in nodes:
        match node:
            case ast.Assign(targets=targets, value=of):
                made += [(ast.unparse(target), of) for target in targets]
            case ast.AnnAssign(target=target, value=ast.expr() as of):
                made.append((ast.unparse(target), of))
            case _:
                pass
    copies: set[str] = set()
    while more := {
        name
        for name, of in made
        if name not in copies and _given(of, copies) is not None
    }:
        copies |= more
    return copies


def _named_in_python(source: str) -> Named:
    """The variables Python source asks its environment for by name, or sets.

    A copy of it under a name of its own, as what is started is given one, is followed too.
    """
    changed: set[str] = set()
    found: set[str] = set()
    nodes = [*ast.walk(ast.parse(source))]
    copies = _copies(nodes)
    for node in nodes:
        if isinstance(node, ast.expr):
            changed |= _given(node, copies) or set()
        sets = False
        match node:
            case ast.Call(func=ast.Attribute(value=of, attr="update"), args=given):
                if _is_environ(of, copies):
                    changed |= {name for one in given for name in _keys(one)}
                    changed |= {one.arg for one in node.keywords if one.arg}
                continue
            case ast.AugAssign(target=of, op=ast.BitOr(), value=given):
                if _is_environ(of, copies):
                    changed |= _keys(given)
                continue
            case ast.Call(func=ast.Attribute() as func, args=[ast.Constant(value), *_]):
                sets = func.attr in ("pop", "setdefault")
                asked = func.attr == "getenv" or (
                    (sets or func.attr == "get") and _is_environ(func.value, copies)
                )
            case ast.Subscript(value=of, slice=ast.Constant(value)):
                sets = not isinstance(node.ctx, ast.Load)
                asked = _is_environ(of, copies)
            case ast.Compare(left=ast.Constant(value), comparators=[of]):
                asked = _is_environ(of, copies)
            case _:
                continue
        if asked and isinstance(value, str):
            found.add(value)
            if sets:
                changed.add(value)
    return Named(changed, changed | found)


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


def _named(paths: list[Path]) -> Iterator[tuple[Path, Named]]:
    """The variables each source names: a script's in each string it is put into."""
    texts = {path: path.read_text() for path in paths}
    scripts = [
        (path, pieces)
        for path, text in texts.items()
        if path.suffix == ".rs"
        for pieces in _scripts(text, path)
    ]
    beside: dict[Path, set[str]] = {}
    for path, text in texts.items():
        if path.suffix == ".sh":
            beside.setdefault(path.parent, set()).update(_set_in(_uncommented(text)))
    whole: dict[Path, list[Named]] = {}
    for path, pieces in scripts:
        own = {name for one in pieces for name in _set_in(_uncommented(one.said))}
        for at, piece in enumerate(pieces):
            before = "\n".join(one.said for one in pieces[:at])
            if piece.file:
                near = own | beside.get(piece.file.parent, set())
                found = _named_in_shell(piece.said, before, near)
                whole.setdefault(piece.file, []).append(found)
            else:
                yield path, _named_in_shell(piece.said, before, own)
    for path, text in texts.items():
        if path.suffix == ".sh" and path not in whole:
            whole[path] = [_named_in_shell(text, "", beside[path.parent])]
        for one in whole.get(path) or [READERS[path.suffix](text)]:
            yield path, one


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
        #[cfg(test)]
        use a::b; // for a test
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
env = {**os.environ, "K": "1"}
env["L"] = env.get("M")
other, third = dict(os.environ), {**env}
other = os.environ.copy()
other.setdefault("N", "1")
typed: dict[str, str] = dict(os.environ, O="1")
again = dict(typed)
again["P"] = "1"
os.environ.update({"Q": "1"}, R="1")
os.environ |= {"S": "1"}
start(env=os.environ | {"T": "1"} | {"U": "1"})
none = {"V": "1"} | {"W": "1"}
none["X"] = "1"
"""
    changed = {*"HIJKLNOPQRSTU"}
    assert _named_in_python(python) == (changed, {*changed, "A", "B", "C", "D", "M"})
    shell = """
# export TOLD=1
q=$1; export LC_ALL=C one GIT_PAGER='a b' two
( export RIPGREP_CONFIG_PATH=/dev/stdin; rg )
GIT_DIR="$q" git status; shut='GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL='
while IFS= read -r f; do echo "$TMPDIR/${TMPDIR#/}"; done
TZ=UTC date; at=1 PATH=/x:$q HOME=/ cmd && LANG=C sort --key=KEY=1
unset GIT_OBJECT_DIRECTORY EDITOR
"""
    changed = {
        "LC_ALL", "one", "GIT_PAGER", "two", "RIPGREP_CONFIG_PATH", "GIT_DIR",
        "GIT_NO_LAZY_FETCH", "GIT_ALLOW_PROTOCOL", "TZ", "PATH", "LANG", "HOME",
        "GIT_OBJECT_DIRECTORY", "EDITOR",
    }  # fmt: skip
    assert _named_in_shell(shell) == (changed, {*changed, "TMPDIR"})


def test_a_script_is_let_off_its_own_names_and_what_a_shell_writes() -> None:
    """And no others.

    A small name goes from a script to its own shells, and no manifest has a form for it, but only
    where the script sets it first. `PWD` is the shell's own once the script has gone to a
    directory, but not before, nor where only a subshell or a function goes.
    """
    nothing: tuple[set[str], set[str]] = (set(), set())
    for script in (
        REFUSED,
        "one=1; export one; sh -c 'echo $one'",
        "read -r _ one two <x; export one two=2",
        "for one in a b; do export one; done",
        "for one do echo ${one%/} $1 $#; done",
        'cd -- "$1"\nat=$PWD/$OLDPWD',
    ):
        assert _named_in_shell(script) == nothing, script
    for script, exported, used in (
        ("export one", {"one"}, set[str]()),
        ("export one; one=1", {"one"}, set[str]()),
        ("one_more=1; export one", {"one"}, set[str]()),
        ('echo "$one"', set[str](), {"one"}),
        ("echo ${one:-}\n# one=1", set[str](), {"one"}),
        ("awk -v one=1 '{}'; echo $one", set[str](), {"one"}),
        ("at=$PWD\ncd /", set[str](), {"PWD"}),
        ('echo "$PWD is not in a git worktree"', set[str](), {"PWD"}),
        (f"{REFUSED}; at=$PWD", set[str](), {"PWD"}),
        ("at=$(cd / && pwd)/$PWD", set[str](), {"PWD"}),
        ("goes() {\n  cd /\n}\necho $OLDPWD", set[str](), {"OLDPWD"}),
        ("cd /\nPWD_TOO=1; echo $HOME", {"PWD_TOO"}, {"HOME"}),
    ):
        assert _named_in_shell(script) == (exported, exported | used), script


def test_a_script_is_read_in_each_string_it_is_put_into(tmp_path: Path) -> None:
    one, two = tmp_path / "one.sh", tmp_path / "two.sh"
    one.write_text("echo $PWD $its $no $two\nexport its\n")
    two.write_text("two=1\n")
    source = tmp_path / "source.rs"
    goes = """
macro_rules! goes {
    () => {
        concat!("its=1", r#"
cd /
"#)
    };
}
"""
    whole = 'const WHOLE: &str = concat!(goes!(), include_str!("one.sh"), "own");\n'
    bare = 'const BARE: &str = include_str!("one.sh");\n'
    tested = "#[cfg(test)]\n" + bare
    paths = [one, source, two]
    for text, found in (
        (goes + whole, {"no"}),
        (goes + whole + tested, {"no"}),
        (goes + whole + bare, {"PWD", "its", "no"}),
        (goes + bare, {"PWD", "its", "no"}),
        ("", {"PWD", "its", "no"}),
    ):
        source.write_text(text)
        named = {
            name for path, held in _named(paths) for name in held.all if path == one
        }
        assert named == found, text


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
    for path, named in _named([*_sources(package)]):
        at = path.relative_to(ROOT).as_posix()
        if at in ACCOUNTS:
            continue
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
