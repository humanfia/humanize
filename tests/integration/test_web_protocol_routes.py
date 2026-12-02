"""The addresses `protocol/web/routes.yaml` lists are those the page routes, and no others.

The page is read as source, with no browser. Its router is two static tables in `app.js`,
`VIEWS` and `DIALOGS`, keyed by an address's first part, and `loader` there routes two addresses
of two parts to a module of their own. What follows the first part is read by the view's
module: the parts of an epic by `modeOf` in `views/epic.js`, a page of a dialog by the `PAGES`
table of `views/settings.js` and `views/workspace.js`, and a query by `query.get('<name>')`,
or `said('<name>')` within Search's `chosenOf`. `_READERS` names, for each view of the file,
the modules that read its query: that mapping is this test's assumption about the page's source.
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
ROUTES = ROOT / "protocol" / "web" / "routes.yaml"

#: The modules that read the query of each view of routes.yaml, by the view's name.
_READERS = {
    "new chat": ["views/newchat.js"],
    "new epic": ["views/new.js"],
    "chat": [],
    "epic going": ["views/epic.js"],
    "epic": [],
    "Exomyth": ["views/exomyth/view.js"],
    "import": ["views/import.js"],
    "Environments": ["views/envs.js"],
    "flows": ["views/flows.js"],
    "harness session": ["views/harness.js"],
    "search": ["search-model.js"],
    "download": ["views/download.js"],
    "settings": ["views/settings/usage.js"],
    "workspace settings": ["views/workspace.js", "views/settings/usage.js"],
    "delete chat": [],
    "stop host": ["views/hoststop.js"],
}

_EXPRESSION = re.compile(r"\{([+#./;?&]?)([^}]*)\}")


@cache
def _file() -> dict[str, Any]:
    return cast("dict[str, Any]", yaml.safe_load(ROUTES.read_text()))


def _routes() -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", _file()["routes"])


def _source(name: str) -> str:
    return (STATIC / name).read_text()


def _table(source: str, name: str) -> dict[str, str]:
    """A table `const <name> = { key: () => import('<module>'), ... }`, key to module."""
    found = re.search(rf"const {name} = \{{(.*?)\n\}}", source, re.DOTALL)
    assert found is not None, name
    return dict(re.findall(r"(\w+): \(\) => import\('\./([^']+)'\)", found[1]))


def _variables(template: str) -> tuple[list[str], list[str]]:
    """A template's variables: those of its path, and those of its query."""
    path: list[str] = []
    query: list[str] = []
    for operator, names in _EXPRESSION.findall(template):
        (query if operator == "?" else path).extend(names.split(","))
    return path, query


def _parts(template: str) -> list[str]:
    """A template's path, its parts each a literal or `{}` for a variable."""
    path = _EXPRESSION.sub(
        lambda m: "/{}" if m[1] == "/" else "{}" if m[1] != "?" else "", template
    )
    return [part for part in path.split("/") if part]


def test_every_route_names_its_parameters_and_no_others() -> None:
    for route in [*_routes(), _file()["prefix"]]:
        path, query = _variables(route["template"])
        parameters = route["parameters"]
        assert sorted(parameters) == sorted(path + query), route["template"]
        for name, said in parameters.items():
            assert said["type"] in {"string", "path", "integer", "enum"}, name
            assert ("values" in said) == (said["type"] == "enum"), name
            assert said["required"] in {True, False}, name
            assert said["meaning"], name


def test_the_first_parts_are_the_routers_tables() -> None:
    app = _source("app.js")
    views, dialogs = _table(app, "VIEWS"), _table(app, "DIALOGS")
    kinds: dict[str, set[str]] = {}
    for route in _routes():
        parts = _parts(route["template"])
        if parts:
            kinds.setdefault(parts[0], set()).add(route["kind"])
    assert set(kinds) == set(views) | set(dialogs)
    for first, kind in kinds.items():
        assert kind == {"dialog" if first in dialogs else "view"}, first


def test_the_addresses_of_two_parts_loader_routes_alone_are_listed() -> None:
    special = re.findall(
        r"if \(parts\[0\] === '(\w+)' && parts\[1\] === '(\w+)'(?: && parts\.length === 2)?\)",
        _source("app.js"),
    )
    assert special
    listed = {tuple(_parts(r["template"])) for r in _routes()}
    for pair in special:
        assert pair in listed, pair


def test_an_address_that_names_no_view_opens_a_new_chat() -> None:
    # Section 3.4.2.1.1: the router's last resort is the new chat, as `""` is.
    app = _source("app.js")
    assert "return VIEWS[parts[0]] || CHAT" in app
    assert "const named = known ? parts : ['new', 'chat']" in app
    assert next(r for r in _routes() if r["template"] == "")["view"] == "new chat"


def test_the_parts_under_an_epic_are_those_it_reads() -> None:
    epic = _source("views/epic.js")
    read = set(re.findall(r"parts\[2\] === '(\w+)'", epic))
    assert read == {"exomyth", "sessions", "agents", "logs"}
    listed = {
        parts[2]
        for r in _routes()
        if len(parts := _parts(r["template"])) > 2 and parts[0] == "epics"
    }
    assert listed == read
    # An epic's log of every session is moved to the epic (Section 3.4.2.5).
    assert "parts[2] === 'logs' && !parts[3]" in _source("app.js")
    assert any(m["template"] == "/epics/{name}/logs" for m in _file()["moved"])


@pytest.mark.parametrize(
    ("first", "module"),
    [("settings", "views/settings.js"), ("workspace", "views/workspace.js")],
)
def test_the_pages_of_a_dialog_are_its_table(first: str, module: str) -> None:
    pages = set(re.findall(r"^  ([\w-]+): \{", _source(module), re.MULTILINE))
    route = next(
        r
        for r in _routes()
        if _parts(r["template"])[:2] == [first, "{}"] and "page" in r["parameters"]
    )
    assert set(route["parameters"]["page"]["values"]) == pages


def test_the_pages_moved_out_of_settings_are_listed() -> None:
    found = re.search(r"const FOLDERS = \{(.*?)\}", _source("api.js"))
    assert found is not None
    folders = dict(re.findall(r"'?([\w-]+)'?: '(\w+)'", found[1]))
    moved = {
        _parts(m["template"])[1]: _parts(m["to"])[1]
        for m in _file()["moved"]
        if m["template"].startswith("/settings/")
    }
    assert moved == folders


def test_a_daemon_named_by_the_query_is_moved_to_the_prefix() -> None:
    assert "said.get('daemon')" in _source("api.js")
    assert any(
        m["to"].startswith(_file()["prefix"]["template"]) for m in _file()["moved"]
    )


@pytest.mark.parametrize("view", sorted(_READERS))
def test_the_query_of_a_view_is_what_its_modules_read(view: str) -> None:
    listed = {
        name
        for r in _routes()
        if r["view"] == view
        for name in _variables(r["template"])[1]
    }
    read: set[str] = set()
    for module in _READERS[view]:
        source = _source(module)
        read |= set(re.findall(r"query\.get\('(\w+)'\)", source))
        # Search reads its query through `said`, within `chosenOf` alone.
        chosen = re.search(
            r"export function chosenOf\(query\) \{(.*?)\n\}", source, re.DOTALL
        )
        if chosen is not None:
            read |= set(re.findall(r"said\('(\w+)'\)", chosen[1]))
    assert listed == read


def test_every_view_of_the_file_has_its_readers_named() -> None:
    assert {r["view"] for r in _routes()} == set(_READERS)
