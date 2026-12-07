"""Where the page's own files are found: the checkout's `web/static`, else the wheel's copy."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz import page

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _installed(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`hmz/page.py` as if it were under `root/hmz/src`, returning the wheel's copy beside it."""
    module = root / "hmz" / "src" / "hmz" / "page.py"
    module.parent.mkdir(parents=True)
    module.touch()
    monkeypatch.setattr(page, "__file__", str(module))
    return module.parent.resolve() / "web" / "static"


def test_a_checkout_serves_the_page_where_it_is() -> None:
    static = page.static()

    assert static.name == "static"
    assert static.parent.name == "web"
    assert (static / "index.html").is_file()
    assert (static / "vendor" / "codemirror.js").is_file()
    assert (static / "i18n" / "en.json").is_file()


def test_the_checkout_comes_before_a_copy_left_beside_the_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = _installed(tmp_path, monkeypatch)
    copy.mkdir(parents=True)
    (copy / "index.html").write_text("<!doctype html>\n")
    (tmp_path / "web" / "static").mkdir(parents=True)
    (tmp_path / "web" / "static" / "index.html").write_text("<!doctype html>\n")

    assert page.static() == tmp_path.resolve() / "web" / "static"


def test_an_install_reaches_the_copy_it_carries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = _installed(tmp_path, monkeypatch)
    copy.mkdir(parents=True)
    (copy / "index.html").write_text("<!doctype html>\n")

    assert page.static() == copy
