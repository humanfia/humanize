"""What the command line and the terminal interface say is the page's, or written for them.

Three things hold `hmz.words` to its word: the page's catalogs it reads hold the page's texts
now, every text a command declares is one of them, and every text the new parts of the two
interfaces say through `t` is one of them -- so that no sentence is written where it is said.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.cli import tree
from hmz.cli._internal import words
from hmz.tui import shell
from hmz.tui.app import commands as said_at_the_prompt

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parents[2]
_WEB_STATIC = ROOT / "packages/hmz-web/src/hmz/web/static"
_WEB_LANGUAGES = ("en", "zh-Hans", "zh-Hant")
_WEB_SAID = re.compile(r"(?<![\w.$])(?:t|pieces)\(\s*(?=['\"`])")
_JS_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", "'": "'", '"': '"', "`": "`", "\n": ""}

#: What is written to the rule that every text is one of `hmz.words`: the commands that are
#: declarations, and the shell of the terminal interface with its views.
SAID_THROUGH_T = (
    "packages/hmz-cli/src/hmz/cli/tree.py",
    "packages/hmz-cli/src/hmz/cli/commands",
    "packages/hmz-tui/src/hmz/tui/shell.py",
    "packages/hmz-tui/src/hmz/tui/views",
    "packages/hmz-tui/src/hmz/tui/settings.py",
    "packages/hmz-tui/src/hmz/tui/usage.py",
    "packages/hmz-tui/src/hmz/tui/flows",
    "packages/hmz-tui/src/hmz/tui/stored.py",
    "packages/hmz-tui/src/hmz/tui/dropdown.py",
    "packages/hmz-tui/src/hmz/tui/selecting.py",
    "packages/hmz-tui/src/hmz/tui/chats.py",
    "packages/hmz-tui/src/hmz/tui/complete.py",
    "packages/hmz-tui/src/hmz/tui/asking.py",
    "packages/hmz-tui/src/hmz/tui/epic.py",
    "packages/hmz-tui/src/hmz/tui/app.py",
    "packages/hmz-tui/src/hmz/tui/interface",
    "packages/hmz-tui/src/hmz/tui/pick",
    "packages/hmz-tui/src/hmz/tui/envs",
    "packages/hmz-tui/src/hmz/tui/monitoring",
    "packages/hmz-tui/src/hmz/tui/exomyth",
)

#: What is held to more than that: no literal text reaches the screen of these but through
#: `t`. A file is added here once every text of it is said so.
WRITTEN_NOWHERE = ("packages/hmz-tui/src/hmz/tui/pick",)

#: The literals that are data and no text: a command's name, the prefix a failure is told
#: with, the start of a name made of an id.
PLAIN = frozenset({"/epics", "Ai-chan#", "hmz:", "ssh/"})

#: What carries a text to the screen, and which of its arguments are the texts: the widgets
#: and what a sheet says its rows, buttons, keys and refusals with.
_CARRIES = {
    "Label": (0,),
    "Static": (0,),
    "Option": (0,),
    "Text": (0,),
    "Button": (0,),
    "update": (0,),
    "notify": (0,),
    "Question": (1, 2),
    "Action": (1, 2),
    "Key": (1,),
    "Value": (1, 2),
    "Drop": (0,),
    "switched": (0, 2),
    "Dropdown": (0,),
    "ValueError": (0,),
    "OSError": (0,),
    "bad": (0,),
    "iffy": (0,),
    "escape": (0,),
    "append": (0,),
    "_tell": (1,),
}

#: The names a sheet keeps a text under until it is drawn.
_HELD = frozenset(
    {
        "asked",
        "about",
        "adds",
        "again",
        "ESC",
        "HEADED",
        "DONE",
        "KIND",
        "CHECKS",
        "ABOUT",
        "_wrong",
        "_said",
        "_noted",
        "said",
        "held",
    }
)

#: The methods a sheet answers a text from; `rows` answers each row as what it is kept under,
#: then what it says.
_SAYS = frozenset({"nothing", "note", "done_about", "means", "rows", "worded", "crumb"})

_MARKUP = re.compile(r"\[/?[^\]]*\]")
_WORD = re.compile(r"[A-Za-z]{2}")


def _js_literal(source: str, at: int) -> tuple[str, int] | None:
    """The JavaScript string opening at `at`, and where it ends; None for a template with holes."""
    quote, here = source[at], at + 1
    out: list[str] = []
    while here < len(source):
        char = source[here]
        if char == "\\":
            follows = source[here + 1]
            if follows == "u":
                out.append(chr(int(source[here + 2 : here + 6], 16)))
                here += 6
                continue
            out.append(_JS_ESCAPES.get(follows, follows))
            here += 2
            continue
        if char == quote:
            return "".join(out), here + 1
        if quote == "`" and source.startswith("${", here):
            return None
        out.append(char)
        here += 1
    return None


def _js_said(source: str) -> list[str]:
    """Every text a script says through `t` or `pieces`, in the order it says them."""
    found: list[str] = []
    for match in _WEB_SAID.finditer(source):
        one = _js_literal(source, match.end())
        if one is not None:
            found.append(one[0])
    return found


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """An object of a catalog, refusing a key written twice, of which JSON keeps the last."""
    held: dict[str, object] = {}
    for key, value in pairs:
        if key in held:
            raise ValueError(f"{key!r} is written twice")
        held[key] = value
    return held


def _web_catalog(language: str) -> dict[str, str | dict[str, str]]:
    """A language's catalog, without its notes; ValueError where a key is written twice."""
    held = json.loads(
        (_WEB_STATIC / "i18n" / f"{language}.json").read_text(encoding="utf-8"),
        object_pairs_hook=_unique_pairs,
    )
    return {key: value for key, value in held.items() if not key.startswith("//")}


def _web_spoken() -> set[str]:
    """Every text the page's scripts say through `t` or `pieces`."""
    texts: set[str] = set()
    for script in sorted(_WEB_STATIC.rglob("*.js")):
        if script.relative_to(_WEB_STATIC).parts[0] in ("vendor", "i18n"):
            continue
        texts.update(_js_said(script.read_text(encoding="utf-8")))
    return texts


def _web_catalogs_parted() -> list[str]:
    """Where the catalogs and the page's calls part, one line each; none where they agree."""
    texts = _web_spoken()
    held: dict[str, dict[str, str | dict[str, str]]] = {}
    found: list[str] = []
    for language in _WEB_LANGUAGES:
        try:
            held[language] = _web_catalog(language)
        except ValueError as twice:
            found.append(f"{language}.json: {twice}")
    if found:
        return found
    found += [
        f"en.json lacks {text!r}, which the page says"
        for text in sorted(texts - held["en"].keys())
    ]
    found += [
        f"{language}.json holds {text!r}, which no call says"
        for language in _WEB_LANGUAGES
        for text in sorted(held[language].keys() - texts)
    ]
    for text, value in sorted(held["en"].items()):
        plain = re.sub(r"@@.*$", "", text, flags=re.DOTALL)
        if isinstance(value, str) and value != plain:
            found.append(f"en.json says {text!r} as {value!r}, not as itself")
        if isinstance(value, dict) and sorted(value) != ["one", "other"]:
            found.append(f"en.json gives {text!r} forms other than one and other")
    return found


def test_the_pages_catalogs_hold_every_text_it_says_and_nothing_else() -> None:
    parted = _web_catalogs_parted()

    assert not parted, "\n".join(parted)


def _declared() -> Iterator[tuple[str, str]]:
    for name, command in tree.commands().items():
        for text in command.texts():
            yield name, text
    for status in tree.EXITS:
        yield "every command", status.says
    for arg in tree.COMMON:
        yield "every command", arg.says
    for name, view in shell.views().items():
        for text in (view.title, view.hint, *(does for _, does in view.keys)):
            if text:
                yield name, text
    for command in said_at_the_prompt():
        yield f"/{command.name}", command.about


def test_every_text_a_command_or_a_view_declares_is_one_of_the_words() -> None:
    unknown = sorted(
        {f"{where}: {text!r}" for where, text in _declared() if not words.known(text)}
    )

    assert not unknown, (
        "texts written where they are said -- take the page's own, or add them to "
        "packages/hmz-cli/src/hmz/cli/_internal/words/argon/ "
        "(and keep daemon/tui copies in sync):\n" + "\n".join(unknown)
    )


def _files(under: str) -> list[Path]:
    """The Python files a path of the tree names: itself, or every one under a directory."""
    at = ROOT / under
    return sorted(at.rglob("*.py")) if at.is_dir() else [at]


def _through_t() -> Iterator[tuple[str, int, str]]:
    for under in SAID_THROUGH_T:
        for source in _files(under):
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "t"
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    yield str(source.relative_to(ROOT)), node.lineno, node.args[0].value


def test_every_text_said_through_t_is_one_of_the_words() -> None:
    unknown = [
        f"{source}:{line}: {text!r}"
        for source, line, text in _through_t()
        if not words.known(text)
    ]

    assert not unknown, "\n".join(unknown)


def _literals(node: ast.expr, *, row: bool = False) -> Iterator[tuple[int, str]]:
    """The literals a value is made of, and their lines: not what a call makes of them."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.lineno, node.value
    elif isinstance(node, ast.JoinedStr):
        for part in node.values:
            yield from _literals(part)
    elif isinstance(node, ast.IfExp):
        yield from _literals(node.body, row=row)
        yield from _literals(node.orelse, row=row)
    elif isinstance(node, ast.BoolOp):
        for value in node.values:
            yield from _literals(value, row=row)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        yield from _literals(node.left, row=row)
        yield from _literals(node.right, row=row)
    elif isinstance(node, (ast.Tuple, ast.List)):
        # The first of a row is what it is kept under, which is no text.
        skipped = 1 if row and isinstance(node, ast.Tuple) else 0
        for one in node.elts[skipped:]:
            yield from _literals(one, row=row)
    elif isinstance(node, ast.Starred):
        yield from _literals(node.value, row=row)
    elif isinstance(node, (ast.ListComp, ast.GeneratorExp)):
        yield from _literals(node.elt, row=row)


def _shown(tree: ast.AST) -> Iterator[tuple[int, str]]:
    """Every literal of a file that reaches the screen without `t`, and its line."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            called = node.func
            name = (
                called.attr
                if isinstance(called, ast.Attribute)
                else called.id
                if isinstance(called, ast.Name)
                else ""
            )
            for at in _CARRIES.get(name, ()):
                if at < len(node.args):
                    yield from _literals(node.args[at])
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = {
                one.attr
                if isinstance(one, ast.Attribute)
                else one.id
                if isinstance(one, ast.Name)
                else ""
                for one in targets
            }
            if node.value is not None and names & _HELD:
                yield from _literals(node.value)
        elif isinstance(node, ast.FunctionDef) and node.name in _SAYS:
            for inner in ast.walk(node):
                if isinstance(inner, ast.Return) and inner.value is not None:
                    yield from _literals(inner.value, row=node.name == "rows")


def test_no_text_is_written_where_it_is_shown() -> None:
    written = sorted(
        {
            f"{source.relative_to(ROOT)}:{line}: {said!r}"
            for under in WRITTEN_NOWHERE
            for source in _files(under)
            for line, text in _shown(ast.parse(source.read_text(encoding="utf-8")))
            if _WORD.search(said := _MARKUP.sub("", text).strip()) and said not in PLAIN
        }
    )

    assert not written, (
        "texts written where they are shown -- say them through `t`, or name them in "
        "PLAIN where they are data:\n" + "\n".join(written)
    )


@pytest.mark.parametrize("language", ["zh-Hans", "zh-Hant"])
def test_every_text_of_the_page_is_said_in_each_of_its_languages(language: str) -> None:
    words.speak(language)
    try:
        assert words.t("Cancel") == "取消"
        assert words.t("{n} sessions", n=2) != "2 sessions"
    finally:
        words.speak("en")


#: The part of the terminal interface every text of which is said in each language: the
#: runtimes and env drivers of `/settings`, drawn from each driver's schema.
_SAID_IN_EVERY_LANGUAGE = (
    "packages/hmz-tui/src/hmz/tui/pick/runtimes.py",
    "packages/hmz-tui/src/hmz/tui/pick/placing.py",
    "packages/hmz-tui/src/hmz/tui/pick/envdrivers.py",
    "packages/hmz-tui/src/hmz/tui/pick/machines.py",
)

#: The languages besides English, as an area's text carries each beside it.
_OTHERS = frozenset(words.LANGUAGES) - {"en"}


def _areas() -> dict[str, dict[str, str]]:
    import json

    return {
        entry["text"]: entry
        for held in sorted(
            (ROOT / "packages/hmz-cli/src/hmz/cli/_internal/words/argon").glob("*.json")
        )
        for entry in json.loads(held.read_text(encoding="utf-8"))["entries"]
    }


def test_an_areas_text_said_in_another_language_is_said_in_each() -> None:
    half = sorted(
        repr(text)
        for text, entry in _areas().items()
        if _OTHERS & set(entry) and not set(entry) >= _OTHERS
    )

    assert not half, "\n".join(half)


def test_every_text_of_the_runtimes_pages_is_said_in_each_language() -> None:
    import json

    page = {
        lang: json.loads(
            (
                ROOT / "packages/hmz-web/src/hmz/web/static/i18n" / f"{lang}.json"
            ).read_text(encoding="utf-8")
        )
        for lang in _OTHERS
    }
    areas = _areas()
    english = sorted(
        f"{lang}: {text!r}"
        for under in _SAID_IN_EVERY_LANGUAGE
        for node in ast.walk(ast.parse((ROOT / under).read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "t"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(text := node.args[0].value, str)
        for lang in _OTHERS
        if text not in page[lang] and lang not in areas.get(text, {})
    )

    assert not english, "\n".join(english)
