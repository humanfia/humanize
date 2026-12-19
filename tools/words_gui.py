"""Checks the page's catalogs against what the page says: every text, and nothing else.

The page's English is written where it is said, as `t('…')`, and its catalogs are JSON, one a
language under `web/static/i18n`: `en.json` holds every text the page says, as itself or as its
plural forms, and `zh-Hans.json` and `zh-Hant.json` what each is in them. The command line and
the terminal interface read the same files (`hmz.words`), so a text the page says that English
lacks is one they do not know. This says where the catalogs and the page's calls part:
a text said that English lacks, an entry of a catalog no call says, and an English entry that
is not the text itself or its plural forms. An entry whose key begins with `//` is a note.
`hmz/tests/integration/test_core_words.py` fails on anything this finds, and
`web/tests/i18n.test.mjs` holds the Chinese catalogs to the calls too.

    uv run python tools/words_gui.py  # exit 1 where the catalogs and the page part
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "packages/hmz-web-ui/static"
LANGUAGES = ("en", "zh-Hans", "zh-Hant")

#: A call that says a text, up to the quote its first argument opens with.
_SAID = re.compile(r"(?<![\w.$])(?:t|pieces)\(\s*(?=['\"`])")

_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", "'": "'", '"': '"', "`": "`", "\n": ""}


def literal(source: str, at: int) -> tuple[str, int] | None:
    """The JavaScript string opening at `at`, and where it ends; None for a template with holes."""
    quote, out, here = source[at], [], at + 1
    while here < len(source):
        char = source[here]
        if char == "\\":
            follows = source[here + 1]
            if follows == "u":
                out.append(chr(int(source[here + 2 : here + 6], 16)))
                here += 6
                continue
            out.append(_ESCAPES.get(follows, follows))
            here += 2
            continue
        if char == quote:
            return "".join(out), here + 1
        if quote == "`" and source.startswith("${", here):
            return None
        out.append(char)
        here += 1
    return None


def said(source: str) -> list[str]:
    """Every text a script says through `t` or `pieces`, in the order it says them."""
    found = []
    for match in _SAID.finditer(source):
        one = literal(source, match.end())
        if one is not None:
            found.append(one[0])
    return found


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """An object of a catalog, refusing a key written twice, of which JSON keeps the last."""
    held: dict[str, object] = {}
    for key, value in pairs:
        if key in held:
            raise ValueError(f"{key!r} is written twice")
        held[key] = value
    return held


def catalog(language: str) -> dict[str, str | dict[str, str]]:
    """A language's catalog, without its notes; ValueError where a key is written twice."""
    held = json.loads(
        (STATIC / "i18n" / f"{language}.json").read_text(encoding="utf-8"),
        object_pairs_hook=_pairs,
    )
    return {key: value for key, value in held.items() if not key.startswith("//")}


def spoken() -> set[str]:
    """Every text the page's scripts say through `t` or `pieces`."""
    texts: set[str] = set()
    for script in sorted(STATIC.rglob("*.js")):
        if script.relative_to(STATIC).parts[0] in ("vendor", "i18n"):
            continue
        texts.update(said(script.read_text(encoding="utf-8")))
    return texts


def parted() -> list[str]:
    """Where the catalogs and the page's calls part, one line each; none where they agree."""
    texts = spoken()
    held: dict[str, dict[str, str | dict[str, str]]] = {}
    found: list[str] = []
    for language in LANGUAGES:
        try:
            held[language] = catalog(language)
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
        for language in LANGUAGES
        for text in sorted(held[language].keys() - texts)
    ]
    for text, value in sorted(held["en"].items()):
        plain = re.sub(r"@@.*$", "", text, flags=re.DOTALL)
        if isinstance(value, str) and value != plain:
            found.append(f"en.json says {text!r} as {value!r}, not as itself")
        if isinstance(value, dict) and sorted(value) != ["one", "other"]:
            found.append(f"en.json gives {text!r} forms other than one and other")
    return found


def main() -> int:
    """Says where the catalogs and the page part, and exits 1 where they do."""
    found = parted()
    for line in found:
        print(f"web/static/i18n/{line}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
