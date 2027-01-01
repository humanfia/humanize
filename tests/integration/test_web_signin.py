"""The page's table of sign-in descriptions against what the harnesses give.

`accounts.list` answers each way of signing in, and each thing it asks for, with an English
`about`; the page says each in its own language out of a table keyed by that English
(`web/static/views/settings/signin.js`). A description
the table lacks would be said in English on a Chinese page, and one no harness gives is dead
weight in three catalogs: both fail here.
"""

import re

from hmz.harnessdrivers._engine import backends
from hmz.web import site

_ROW = re.compile(
    r"^  \['((?:[^'\\]|\\.)*)', t\('((?:[^'\\]|\\.)*)'\)\],$", re.MULTILINE
)


def _given() -> set[str]:
    """Every description a harness gives."""
    found: set[str] = set()
    for profile in backends.profiles():
        for way in profile.ways:
            for said in (way.about, *(one.about for one in way.asks)):
                if said:
                    found.add(said)
    return found


def test_the_page_says_every_sign_in_description_the_harnesses_give() -> None:
    source = (site.static() / "views" / "settings" / "signin.js").read_text(
        encoding="utf-8"
    )
    rows = _ROW.findall(source)

    # Each keyed by the text it says.
    assert rows
    assert all(key == said for key, said in rows)
    assert {key.replace("\\'", "'") for key, _ in rows} == _given()
