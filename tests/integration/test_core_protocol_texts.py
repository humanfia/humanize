"""The catalog of texts in `protocol/texts/` is every text hmz shows, in every language it has.

`scripts/protocol_texts.py` writes the catalog from `hmz.words`, and it is held here to be what
that writes now: a text added, changed or translated without the catalog is an interface that
shows what the protocol does not. A translation says what its English says, so it puts a value at
every `{name}` the English has and at no other.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from hmz import words

if TYPE_CHECKING:
    from types import ModuleType

    import pytest

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "protocol" / "texts"

_NAME = re.compile(r"\{(\w+)\}")
_NOTE = re.compile(r"@@.*$", re.DOTALL)

#: The CLDR plural categories a value can be written for.
_FORMS = {"zero", "one", "two", "few", "many", "other"}


def _script() -> ModuleType:
    at = ROOT / "scripts" / "protocol_texts.py"
    spec = importlib.util.spec_from_file_location("protocol_texts", at)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _catalog(lang: str) -> dict[str, str | dict[str, str]]:
    return json.loads((CATALOG / f"{lang}.json").read_text(encoding="utf-8"))


def test_the_catalog_is_what_the_script_writes_now() -> None:
    script = _script()

    for path, body in script.written().items():
        assert path.read_text(encoding="utf-8") == body, (
            f"{path.relative_to(ROOT)} is stale: run `uv run python scripts/protocol_texts.py`"
        )
    assert script.main(["--check"]) == 0


def test_the_languages_are_exactly_hmzs() -> None:
    assert sorted(path.stem for path in CATALOG.glob("*.json")) == sorted(
        words.LANGUAGES
    )


def test_every_text_has_a_value_in_every_language() -> None:
    every = words.texts()
    for lang in words.LANGUAGES:
        held = _catalog(lang)
        assert set(held) == every, lang
        assert list(held) == sorted(held), lang
        for text, value in held.items():
            if isinstance(value, str):
                assert value, (lang, text)
            else:
                assert "other" in value, (lang, text)
                assert set(value) <= _FORMS, (lang, text)
                assert all(value.values()), (lang, text)


def test_a_translation_has_the_names_its_english_has() -> None:
    for lang in words.LANGUAGES:
        for text, value in _catalog(lang).items():
            names = set(_NAME.findall(_NOTE.sub("", text)))
            for form in [value] if isinstance(value, str) else value.values():
                assert set(_NAME.findall(form)) == names, (lang, text, form)


def test_a_stale_catalog_is_said_and_left_alone_under_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _script()
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "CATALOG", tmp_path / "protocol" / "texts")

    assert script.main(["--check"]) == 1
    assert "is stale" in capsys.readouterr().err
    assert not (tmp_path / "protocol").exists()

    assert script.main([]) == 0
    assert script.main(["--check"]) == 0
