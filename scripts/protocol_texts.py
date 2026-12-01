"""Writes the catalog of texts the protocol holds every interface to: `protocol/texts/<lang>.json`.

Every text the command line, the terminal interface and the page show is kept in `hmz.words`:
the page's, with what each is in every language (`gui/`), and the ones only the command line and
the terminal interface say, in English only (`argon/`). The catalog is one more reading of those:
one file a language, each English text (with its `@@note`) to what is shown in that language --
a string, or for a text that counts an object of CLDR plural categories. A text with no
translation is shown in English, so that is what its value is.

    uv run python scripts/protocol_texts.py            # write
    uv run python scripts/protocol_texts.py --check    # exit 1 where a file is stale

`tests/integration/test_core_protocol_texts.py` holds the catalog to what this writes.
"""

from __future__ import annotations

import json
import re
import sys
from importlib import resources
from pathlib import Path
from typing import Any, cast

from hmz.words import LANGUAGES, texts

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "protocol/texts"

#: What tells two English homographs apart, which is no part of what is shown.
_NOTE = re.compile(r"@@.*$", re.DOTALL)

type Value = str | dict[str, str]


def _read(name: str) -> Any:
    held = resources.files("hmz.words").joinpath(name)
    return json.loads(held.read_text(encoding="utf-8"))


def _page(lang: str) -> dict[str, Value]:
    """The page's texts, and what each is in a language."""
    return cast("dict[str, Value]", _read(f"gui/{lang}.json"))


def _english() -> dict[str, Value]:
    """Each text's English: each area's own with its form for exactly one, then the page's."""
    found: dict[str, Value] = {}
    areas = resources.files("hmz.words").joinpath("argon").iterdir()
    for area in sorted(held.name for held in areas if held.name.endswith(".json")):
        entries = cast("list[dict[str, str]]", _read(f"argon/{area}")["entries"])
        for entry in entries:
            if entry.get("text"):
                other = _NOTE.sub("", entry["text"])
                one = entry.get("one")
                found[entry["text"]] = {"one": one, "other": other} if one else other
    for text, value in _page("en").items():
        if isinstance(value, str):
            found[text] = _NOTE.sub("", value)
        else:
            found[text] = {form: _NOTE.sub("", said) for form, said in value.items()}
    return found


def catalogs() -> dict[str, dict[str, Value]]:
    """Each language's catalog: every text, sorted, to what is shown in that language."""
    english = _english()
    if frozenset(english) != texts():
        raise ValueError("hmz.words.texts() is not what its files hold")
    out: dict[str, dict[str, Value]] = {}
    for lang in LANGUAGES:
        page = _page(lang)
        out[lang] = {
            text: english[text] if lang == "en" else page.get(text, english[text])
            for text in sorted(english)
        }
    return out


def written() -> dict[Path, str]:
    """Each file of the catalog and what it holds."""
    return {
        CATALOG / f"{lang}.json": json.dumps(held, ensure_ascii=False, indent=2) + "\n"
        for lang, held in catalogs().items()
    }


def main(argv: list[str]) -> int:
    """Rewrites the catalog, or with `--check` says whether it would change."""
    stale = [
        path
        for path, body in written().items()
        if not path.is_file() or path.read_text(encoding="utf-8") != body
    ]
    if not stale:
        return 0
    if "--check" in argv:
        for path in stale:
            print(
                f"{path.relative_to(ROOT)} is stale: "
                "run `uv run python scripts/protocol_texts.py`",
                file=sys.stderr,
            )
        return 1
    for path, body in written().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        print(f"{path.relative_to(ROOT)}: written")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
