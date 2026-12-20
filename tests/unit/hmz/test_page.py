"""Where the page's own files are found: the checkout's `web/static`, else the wheel's copy."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz import page

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _installed(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`hmz/page.py` under `root/packages/hmz-core/src`, returning the wheel's copy."""
    module = root / "packages" / "hmz-core" / "src" / "hmz" / "page.py"
    module.parent.mkdir(parents=True)
    module.touch()
    monkeypatch.setattr(page, "__file__", str(module))
    return module.parent.resolve() / "web" / "static"


def test_a_checkout_serves_the_page_where_it_is() -> None:
    static = page.static()

    assert static.name == "static"
    assert static.parent.name in {"web", "hmz-web-ui"}
    assert (static / "index.html").is_file()
    assert (static / "vendor" / "codemirror.js").is_file()
    assert (static / "i18n" / "en.json").is_file()


def test_the_checkout_comes_before_a_copy_left_beside_the_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = _installed(tmp_path, monkeypatch)
    copy.mkdir(parents=True)
    (copy / "index.html").write_text("<!doctype html>\n")
    (tmp_path / "packages" / "hmz-web-ui" / "static").mkdir(parents=True)
    (tmp_path / "packages" / "hmz-web-ui" / "static" / "index.html").write_text(
        "<!doctype html>\n"
    )

    assert page.static() == tmp_path.resolve() / "packages" / "hmz-web-ui" / "static"


def test_an_install_reaches_the_copy_it_carries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = _installed(tmp_path, monkeypatch)
    copy.mkdir(parents=True)
    (copy / "index.html").write_text("<!doctype html>\n")

    assert page.static() == copy
