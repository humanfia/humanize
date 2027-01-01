"""The front door of `hmz.coganchor`: the version it says it is."""

from __future__ import annotations

import importlib.metadata

import pytest

import hmz.coganchor


def test_the_version_is_the_installed_one() -> None:
    assert hmz.coganchor.__version__ == importlib.metadata.version("hmz")


def test_the_version_is_unknown_where_nothing_is_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    # Set and taken away again through the monkeypatch, so that whatever was read here is
    # gone by the next test and the real version is read again.
    monkeypatch.setattr(hmz.coganchor, "__version__", "held", raising=False)
    monkeypatch.delattr(hmz.coganchor, "__version__")
    monkeypatch.setattr(importlib.metadata, "version", missing)
    assert hmz.coganchor.__version__ == "unknown"


def test_a_name_it_does_not_offer_is_an_attribute_error() -> None:
    with pytest.raises(AttributeError, match="no attribute 'nothing'"):
        _ = hmz.coganchor.nothing
