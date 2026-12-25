"""The paths and target facts every side of an anchor reads alike."""

from __future__ import annotations

from typing import Any

import pytest

from hmz.coganchor.paths import (
    CASE_INSENSITIVE,
    PLATFORMS,
    hello_capabilities,
    hello_fences,
    path_key,
    path_spellings,
    path_within,
    rewrite_path_prefix,
    spelled_twice,
)


def test_the_names_are_what_every_side_agrees_on() -> None:
    assert frozenset({"darwin", "linux"}) == PLATFORMS
    assert frozenset({"darwin"}) == CASE_INSENSITIVE


@pytest.mark.parametrize(
    ("path", "names"),
    [
        ("/srv/w", ("/srv/w",)),
        ("/tmp/w", ("/tmp/w", "/private/tmp/w")),
        ("/private/var/x", ("/private/var/x", "/var/x")),
    ],
)
def test_a_path_is_spelled_every_way_its_directory_answers_to(
    path: str, names: tuple[str, ...]
) -> None:
    assert path_spellings(path) == names


@pytest.mark.parametrize(
    ("said", "names"),
    [
        ({"platform": "linux"}, {"linux"}),
        ({"platform": "darwin"}, {"darwin"}),
        ({"platform": "win32"}, set[str]()),
        ({}, set[str]()),
    ],
)
def test_the_handshake_names_only_platforms_known_here(
    said: dict[str, Any], names: set[str]
) -> None:
    assert hello_capabilities(said) == names


@pytest.mark.parametrize(
    ("said", "net", "able"),
    [
        ({}, False, False),
        ({"fence": "yes"}, False, False),
        ({"fence": {"fs": True}}, False, True),
        ({"fence": {"fs": True}}, True, False),
        ({"fence": {"fs": True, "net": True}}, True, True),
        ({"fence": {"fs": False, "net": True}}, False, False),
        ({"fence": {"fs": 1}}, False, False),
    ],
)
def test_a_target_fences_only_what_it_said_it_could(
    said: dict[str, Any], net: bool, able: bool
) -> None:
    assert hello_fences(said, net=net) is able


@pytest.mark.parametrize(
    ("path", "fold", "key"),
    [
        ("/private/tmp/x", False, "/tmp/x"),
        ("/private/var", False, "/var"),
        ("/private/etc/hosts", False, "/etc/hosts"),
        ("/private/various", False, "/private/various"),
        ("/PRIVATE/tmp", False, "/PRIVATE/tmp"),
        ("/private", False, "/private"),
        ("/srv/private/tmp", False, "/srv/private/tmp"),
        ("/Users/Me", True, "/users/me"),
        ("/private/tmp/A", True, "/tmp/a"),
    ],
)
def test_a_path_key_folds_the_aliases_a_mac_has(
    path: str, fold: bool, key: str
) -> None:
    assert path_key(path, fold_case=fold) == key


@pytest.mark.parametrize(
    ("path", "root", "fold", "below"),
    [
        ("/w/a/b", "/w", False, "a/b"),
        ("/w", "/w", False, ""),
        ("/w/", "/w/", False, ""),
        ("/wide", "/w", False, None),
        ("/x/w", "/w", False, None),
        ("/anything/at/all", "/", False, "anything/at/all"),
        ("/private/tmp/w/f", "/tmp/w", False, "f"),
        ("/tmp/w/f", "/private/tmp/w", False, "f"),
        ("/W/Sub/File", "/w", True, "Sub/File"),
        ("/W/f", "/w", False, None),
        ("/STRASSE/f", "/straße", True, None),
    ],
)
def test_a_path_within_a_root_is_cut_as_it_was_spelled(
    path: str, root: str, fold: bool, below: str | None
) -> None:
    assert path_within(path, root, fold_case=fold) == below


@pytest.mark.parametrize(
    ("root", "twice"),
    [
        ("/srv/work", False),
        ("/tmp/work", True),
        ("/private/var/x", True),
        ("/", True),
        ("/private", True),
        ("/private/other", False),
    ],
)
def test_a_root_is_spelled_twice_where_a_mac_aliases_it(root: str, twice: bool) -> None:
    assert spelled_twice(root) is twice


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("cat /w/f", "cat /real/f"),
        ("/w", "/real"),
        ("cd '/w'", "cd '/real'"),
        ("--dir=/w/x", "--dir=/real/x"),
        ("a:/w;b", "a:/real;b"),
        ("echo hello/w/x", "echo hello/w/x"),
        ("--flag=/wide", "--flag=/wide"),
        ("/w/a /w/b", "/real/a /real/b"),
        ("nothing here", "nothing here"),
    ],
)
def test_a_prefix_is_rewritten_only_where_it_names_a_path(
    text: str, expected: str
) -> None:
    assert rewrite_path_prefix(text, "/w", "/real") == expected


def test_a_prefix_is_matched_by_case_only_when_asked() -> None:
    assert rewrite_path_prefix("ls /W/f", "/w", "/real") == "ls /W/f"
    assert (
        rewrite_path_prefix("ls /W/f", "/w", "/real", insensitive=True) == "ls /real/f"
    )


def test_a_replacement_is_taken_literally() -> None:
    assert rewrite_path_prefix("/w/f", "/w", r"C:\real\1") == r"C:\real\1/f"


def test_an_identity_rewrite_changes_nothing() -> None:
    assert rewrite_path_prefix("/w/f", "/w", "/w") == "/w/f"
