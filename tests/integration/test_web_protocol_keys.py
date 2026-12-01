"""The keys `protocol/web/keys.yaml` lists are those the page's key handlers bind, and no others.

The page is read as source, with no browser. It keeps no one registry of keys: each context of
the file is handled by `keydown` handlers of its own, which `_HANDLERS` names by their file and
the text that opens them. That mapping is this test's assumption about the page's source. Each
handler's body, its braces matched, binds the keys it compares `event.key` with (`=== '<key>'`,
`.toLowerCase() === '<key>'`, `'<keys>'.includes(key)`, `/^[1-9]$/.test(event.key)`), the
names of an object indexed by `[event.key]` or tested by `key in <TABLE>`, and the letter of an
`event.code === 'Key<letter>'`. The keys a context's handlers bind MUST be the keys its entries
list, their modifiers left out: which modifiers a key is held with is not read here.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "hmz" / "web" / "static"
KEYS = ROOT / "protocol" / "web" / "keys.yaml"

#: Each context's handlers: a file, and the text the handler's body opens with.
_HANDLERS: dict[str, list[tuple[str, str]]] = {
    "page": [("app.js", "document.addEventListener('keydown', (event) => {")],
    "sidebar splitter": [("sidebar.js", "el.addEventListener('keydown', (event) => {")],
    "menu": [
        ("layers.js", "'keydown',\n    (event) => {"),
        ("layers.js", "function rove(event) {"),
    ],
    "text box": [("composer.js", "text.addEventListener('keydown', (event) => {")],
    "title field": [
        ("chat-actions.js", "field.addEventListener('keydown', (event) => {")
    ],
    "question": [("asking/card.js", "node.addEventListener('keydown', (event) => {")],
    "question choice": [
        ("asking/form.js", "group.addEventListener('keydown', (event) => {")
    ],
    "nous menu": [("chips/steps.js", "node.addEventListener('keydown', (event) => {")],
    "search": [("search-model.js", "where, empty = false) {")],
    "exomyth timeline": [("views/exomyth/timeline.js", "function down(event) {")],
    "exomyth find": [
        ("views/exomyth/view.js", "function keyed(event) {"),
        ("views/exomyth/view.js", "finding.addEventListener('keydown', (event) => {"),
    ],
    "exomyth flame": [("views/exomyth/flame.js", "function keyed(event) {")],
    "aichan drawer": [
        ("views/aichan.js", "panel.node.addEventListener('keydown', (event) => {")
    ],
    "files": [("views/envs/files.js", "function keyed(event) {")],
    "commit message": [
        ("views/envs/changes.js", "message.addEventListener('keydown', (event) => {")
    ],
    "diff": [("views/envs/changes.js", "function keyed(event) {")],
}

#: The KeyboardEvent.key values of more than one character a handler names, by their lower case.
_NAMED = {
    name.lower(): name
    for name in (
        "Enter", "Escape", "Tab", "Home", "End", "PageUp", "PageDown", "Backspace", "Delete",
        "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "ContextMenu",
        *(f"F{n}" for n in range(1, 13)),
    )
}  # fmt: skip

_COMPARED = re.compile(r"\bkey\s*[!=]==?\s*'([^']+)'")
_LOWERED = re.compile(r"\bkey\.toLowerCase\(\)\s*[!=]==?\s*'([^']+)'")
_AMONG = re.compile(r"'(\w+)'\.includes\(key\)")
_INDEXED = re.compile(r"\{([^{}]*)\}\[event\.key\]")
_IN = re.compile(r"\bkey in ([A-Z_]+)\b")
_CODE = re.compile(r"\bcode\s*===?\s*'Key([A-Z])'")
_DIGITS = "/^[1-9]$/.test(event.key)"


@cache
def _entries() -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", yaml.safe_load(KEYS.read_text())["keys"])


@cache
def _contexts() -> dict[str, str]:
    return cast("dict[str, str]", yaml.safe_load(KEYS.read_text())["contexts"])


def _body(source: str, opening: str) -> str:
    """The text from `opening` to the brace that closes the first one at or after it."""
    start = source.index(opening)
    at = source.index("{", start)
    depth = 0
    for end in range(at, len(source)):
        depth += {"{": 1, "}": -1}.get(source[end], 0)
        if depth == 0:
            return source[start : end + 1]
    raise AssertionError(opening)


def _bound(source: str, body: str) -> set[str]:
    """The keys a handler's body binds, as KeyboardEvent.key values."""
    found: set[str] = set(_COMPARED.findall(body)) | set(_LOWERED.findall(body))
    found |= {char for among in _AMONG.findall(body) for char in among}
    for table in _INDEXED.findall(body):
        found |= set(re.findall(r"(\w+):", table))
    for name in _IN.findall(body):
        table = re.search(rf"const {name} = \{{([^}}]*)\}}", source)
        assert table is not None, name
        found |= set(re.findall(r"(\w+):", table[1]))
    found |= {letter.lower() for letter in _CODE.findall(body)}
    if _DIGITS in body:
        found |= {str(n) for n in range(1, 10)}
    return {_NAMED.get(key.lower(), key) if len(key) > 1 else key for key in found}


def _base(combination: str) -> str:
    """A key of the file without the modifiers it is held with."""
    return combination.rsplit("+", 1)[-1] if len(combination) > 1 else combination


def test_every_entry_is_of_a_context_and_names_a_clause() -> None:
    web = (ROOT / "protocol" / "web" / "web.md").read_text()
    for entry in _entries():
        assert set(entry) == {"id", "context", "keys", "action"}, entry
        assert entry["context"] in _contexts(), entry
        assert f"**{entry['id']}**" in web, entry["id"]
        assert entry["keys"], entry
        assert entry["action"], entry
        for key in entry["keys"]:
            *held, _ = key.split("+") if len(key) > 1 else [key]
            order = ["Meta", "Control", "Alt", "Shift"]
            assert all(one in order for one in held), key
            assert held == sorted(held, key=order.index), key


def test_every_context_has_its_handlers_named() -> None:
    assert set(_HANDLERS) == set(_contexts())


@pytest.mark.parametrize("context", sorted(_HANDLERS))
def test_a_context_binds_the_keys_it_lists_and_no_others(context: str) -> None:
    bound: set[str] = set()
    for name, opening in _HANDLERS[context]:
        source = (STATIC / name).read_text()
        bound |= _bound(source, _body(source, opening))
    listed = {
        _base(key)
        for entry in _entries()
        if entry["context"] == context
        for key in entry["keys"]
    }
    assert listed == bound
