"""The variables of the environment that a source names: Rust, Python, and a shell's scripts.

Read from the text, by what names one there. Not seen, and so to be looked at by hand:

- in Rust, a name put together as it runs (`format!`), handed on by an argument, looked for among
  all the variables by how it begins, in an array that is neither a constant nor gone over by a
  `for`, or given to `envs` other than written out there; `$PWD` in a script that is no constant;
  and that one named by a constant or in an array is set, and not only asked for;
- in Python, one looked for among all the variables, one handed on in keywords (`**more`), and one
  asked of an environment that a function is handed under a name no copy has.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from tests.support.core.constants import Source, Untold, read, taken_in

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Mapping

ROOT = Path(__file__).resolve().parents[3]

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
_NAMED = re.compile(
    r"\b(?:const|static) \w+: &(?:'static )?str =\s*\"([A-Z][A-Z0-9_]*)\""
)
#: The names written out in an array of a source's own, one a loop goes over, or one of pairs.
_ARRAY = re.compile(
    r"\b(?:const|static) \w+: &?(?:'static )?\[&(?:'static )?str(?:; \w+)?\] =\s*&?\[([^\]]*)\]"
    r"|\bfor \w+ in &?\[([^\]]*)\]"
)
_PAIRS = re.compile(r"\benvs\(\s*&?\[(.*?)\]\s*\)", re.DOTALL)
#: A name within one of those. One that ends in `_` is the beginning of several.
_ITEM = re.compile(r"\"([A-Z][A-Z0-9_]*[A-Z0-9])\"")
_ENVIRON = re.compile(r"(?:os\.)?environ")
#: What a source calls its copies of the environment, each with the function that makes it.
type Copies = set[tuple[str, ast.AST]]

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


def built(source: str) -> tuple[str, set[str]]:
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


def named_in_rust(source: str) -> Named:
    """The variables Rust source names, what only a test build holds left out."""
    said, _ = built(source)
    implied = {name for how, name in IMPLIED.items() if how in said}
    exported = {
        name
        for given in _EXPORT.findall(said)
        for name in _GIVEN.findall(given)
        if name.isupper()
    }
    given = {name for one in _PAIRS.findall(said) for name in _ITEM.findall(one)}
    changed = {*_SET.findall(said), *_BEFORE.findall(said), *exported, *given} - SHELL
    listed = {
        name
        for one in _ARRAY.findall(said)
        for held in one
        for name in _ITEM.findall(held)
    }
    used = {*_USED.findall(said)} - SHELL - GONE
    asked = {*_ASKED.findall(said), *_NAMED.findall(said), *implied}
    return Named(changed, {*changed, *asked, *listed, *used})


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


def named_in_shell(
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
    """The constants of a Rust source that are scripts, each by what it is made of.

    One is a script that a file is put into, or that uses a variable.
    """
    source, _ = built(source)
    made = {one[1]: one.end() for one in _MACRO.finditer(source)}
    for one in _TEXT.finditer(source):
        pieces = list(_pieces(source, at, one.end(), made))
        if any(piece.file or _USED.search(piece.said) for piece in pieces):
            yield pieces


def _told(source: Source, key: ast.expr) -> set[str]:
    """What a key says, or in angle brackets the expression that no source tells of."""
    try:
        return source.says(key)
    except Untold:
        return {f"<{ast.unparse(key)}>"}


def _keys(source: Source, node: ast.expr) -> set[str]:
    """The names a dictionary written out holds."""
    if not isinstance(node, ast.Dict):
        return set()
    return {name for key in node.keys if key for name in _told(source, key)}


def _is_environ(source: Source, node: ast.expr, copies: Copies) -> bool:
    """Whether it is the environment or a copy of it.

    One handed in under the name of a copy is taken for that copy, but where it is typed as
    holding anything: an environment holds text.
    """
    said = ast.unparse(node)
    if _ENVIRON.fullmatch(said):
        return True
    if said not in {name for name, _ in copies}:
        return False
    for scope in source.within(node) if isinstance(node, ast.Name) else ():
        if (taken := taken_in(scope).get(said)) is not None:
            return not (taken.annotation and "Any" in ast.unparse(taken.annotation))
        if source.stores(scope, said):
            return (said, scope) in copies
    return True


def _given(source: Source, node: ast.expr, copies: Copies) -> set[str] | None:
    """The names a copy of the environment is given as it is made, or None for what is none."""
    match node:
        case ast.Call(func=ast.Name("dict"), args=[of, *_], keywords=keywords):
            within = (
                set[str]()
                if _is_environ(source, of, copies)
                else _given(source, of, copies)
            )
            if within is not None:
                return within | {one.arg for one in keywords if one.arg}
        case ast.Call(func=ast.Attribute(value=of, attr="copy")):
            return (
                set() if _is_environ(source, of, copies) else _given(source, of, copies)
            )
        case ast.Dict(keys=keys, values=values):
            whole = [of for key, of in zip(keys, values, strict=True) if key is None]
            if any(_is_environ(source, of, copies) for of in whole):
                return _keys(source, node)
        case ast.DictComp(generators=[one, *_]):
            match one.iter:
                case ast.Call(func=ast.Attribute(value=of, attr="items")):
                    return set() if _is_environ(source, of, copies) else None
                case _:
                    pass
        case ast.BinOp(left=left, op=ast.BitOr(), right=right):
            sides = [
                set[str]()
                if _is_environ(source, one, copies)
                else _given(source, one, copies)
                for one in (left, right)
            ]
            if sides != [None, None]:
                return {
                    *_keys(source, left),
                    *_keys(source, right),
                    *(sides[0] or ()),
                    *(sides[1] or ()),
                }
        case _:
            pass
    return None


def _copies(source: Source) -> Copies:
    """What a source calls its copies of the environment, and the copies of those."""
    made: list[tuple[ast.expr, ast.expr]] = []
    for node in source.nodes:
        match node:
            case ast.Assign(targets=targets, value=of):
                made += [(target, of) for target in targets]
            case ast.AnnAssign(target=target, value=ast.expr() as of):
                made.append((target, of))
            case _:
                pass
    copies: Copies = set()
    while (
        more := {
            (ast.unparse(target), source.within(target)[0])
            for target, of in made
            if _given(source, of, copies) is not None
        }
        - copies
    ):
        copies |= more
    return copies


def named_in_python(source: Source, handed: Collection[str] = ()) -> Named:
    """The variables a Python source asks its environment for by name, or sets.

    A copy of it under a name of its own, as what is started is given one, is followed too. A key
    the source does not tell is named by its expression, in angle brackets.

    Args:
      source: The source.
      handed: The functions in it whose environment is no process's own, which are passed over.
    """
    changed: set[str] = set()
    found: set[str] = set()
    copies = _copies(source)
    for node in source.nodes:
        if handed and {*handed} & {
            getattr(scope, "name", None) for scope in source.within(node)
        }:
            continue
        if isinstance(node, ast.expr):
            changed |= _given(source, node, copies) or set()
        sets = False
        match node:
            case ast.Call(func=ast.Attribute(value=of, attr="update"), args=given):
                if _is_environ(source, of, copies):
                    changed |= {name for one in given for name in _keys(source, one)}
                    changed |= {one.arg for one in node.keywords if one.arg}
                continue
            case ast.AugAssign(target=of, op=ast.BitOr(), value=given):
                if _is_environ(source, of, copies):
                    changed |= _keys(source, given)
                continue
            case ast.Call(func=ast.Name("getenv"), args=[key, *_]):
                asked = True
            case ast.Call(func=ast.Attribute() as func, args=[key, *_]):
                sets = func.attr in ("pop", "setdefault")
                asked = func.attr == "getenv" or (
                    (sets or func.attr == "get")
                    and _is_environ(source, func.value, copies)
                )
            case ast.Subscript(value=of, slice=key):
                sets = not isinstance(node.ctx, ast.Load)
                asked = _is_environ(source, of, copies)
            case ast.Compare(left=key, ops=[ast.In() | ast.NotIn()], comparators=[of]):
                asked = _is_environ(source, of, copies)
            case _:
                continue
        if asked:
            found |= _told(source, key)
            if sets:
                changed |= _told(source, key)
    return Named(changed, changed | found)


#: What names variables, by how its file is called.
READERS: dict[str, Callable[[str, Path], Named]] = {
    ".rs": lambda text, _: named_in_rust(text),
    ".py": lambda _, path: named_in_python(read(path)),
    ".sh": lambda text, _: named_in_shell(text),
}


def sources(package: str) -> Iterator[Path]:
    """The files a package's programs are built of, without the modules only a test build has."""
    held = sorted((ROOT / "packages" / package / "src").rglob("*"))
    tested: set[Path] = set()
    for path in held:
        if path.suffix == ".rs":
            inside = path.parent
            if path.name not in ("mod.rs", "lib.rs", "main.rs"):
                inside /= path.stem
            for module in built(path.read_text())[1]:
                tested |= {inside / module, inside / f"{module}.rs"}
    for path in held:
        if path.suffix in READERS and not tested & {path, *path.parents}:
            yield path


def named(
    paths: list[Path], handed: Mapping[Path, Collection[str]] | None = None
) -> Iterator[tuple[Path, Named]]:
    """The variables each source names: a script's in each string it is put into.

    Args:
      paths: The sources.
      handed: The functions of each whose environment is no process's own, which are passed over.
    """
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

    def there(within: Path) -> set[str]:
        """What the scripts of a module set, and those of the module it is a part of."""
        return beside.get(within, set()) | beside.get(within.parent, set())

    whole: dict[Path, list[Named]] = {}
    for path, pieces in scripts:
        own = {name for one in pieces for name in _set_in(_uncommented(one.said))}
        for at, piece in enumerate(pieces):
            before = "\n".join(one.said for one in pieces[:at])
            if piece.file:
                near = own | there(piece.file.parent)
                found = named_in_shell(piece.said, before, near)
                whole.setdefault(piece.file, []).append(found)
            else:
                yield path, named_in_shell(piece.said, before, own)
    for path, text in texts.items():
        if path.suffix == ".sh" and path not in whole:
            whole[path] = [named_in_shell(text, "", there(path.parent))]
        if passed := (handed or {}).get(path):
            yield path, named_in_python(read(path), passed)
            continue
        for one in whole.get(path) or [READERS[path.suffix](text, path)]:
            yield path, one
