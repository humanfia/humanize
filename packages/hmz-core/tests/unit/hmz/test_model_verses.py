"""`hmz.model.verses`: what a flow is called, and what the places flows come from are called."""

from __future__ import annotations

from pathlib import Path

import pytest

from hmz.model.verses import (
    LOCAL,
    MINE,
    OFFICIAL,
    USER,
    called,
    git_parts,
    pathed,
    placed,
    plain,
    renamed,
    split,
    tilded,
)

#: The flowverses there are, for :func:`renamed`: the three always there, and one added.
THERE = (OFFICIAL, LOCAL, USER, "theirs")


def test_your_own_places_are_listed_nearest_first() -> None:
    assert MINE == (LOCAL, USER)


@pytest.mark.parametrize(
    ("said", "expected"),
    [("./x", True), ("/x", True), ("~/x", True), ("x", False), ("@local/x", False)],
)
def test_pathed_tells_a_path_from_a_name(said: str, *, expected: bool) -> None:
    assert pathed(said) is expected


@pytest.mark.parametrize(
    ("flow", "expected"),
    [
        ("./review:main", True),
        ("~/flows/review", True),
        ("git+https://example.org/flows", True),
        ("https://example.org/flows#review", True),
        ("goal", False),
        ("review:main", False),
        ("@local/review:main", False),
        ("flows/review", False),
    ],
)
def test_placed_tells_a_flow_given_by_where_it_is_from_one_offered(
    flow: str, *, expected: bool
) -> None:
    assert placed(flow) is expected


@pytest.mark.parametrize(
    ("verse", "flow", "expected"),
    [
        (OFFICIAL, "aot", "aot"),
        (OFFICIAL, "alice/kernel", "alice/kernel"),
        (LOCAL, "x", "@local/x"),
        ("theirs", "alice/kernel:sub", "@theirs/alice/kernel:sub"),
    ],
)
def test_called_names_a_flow_after_its_flowverse(
    verse: str, flow: str, expected: str
) -> None:
    assert called(verse, flow) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("aot", (OFFICIAL, "aot")),
        ("@local/x", (LOCAL, "x")),
        ("@theirs/kernel", ("theirs", "kernel")),
    ],
)
def test_split_reads_a_flows_name(name: str, expected: tuple[str, str]) -> None:
    assert split(name) == expected


def test_split_takes_no_owner() -> None:
    for name in ("alice/kernel", "@theirs/alice/kernel", "@local/a/b"):
        with pytest.raises(ValueError, match="is not a flow's name"):
            split(name)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "@/x",
        "@local/a/b",
        "a/b",
        "@theirs/a/b",
        "a//b",
        ".hidden",
        "@-bad/x",
        "@user/a/b",
    ],
)
def test_split_refuses_what_is_no_name(name: str) -> None:
    with pytest.raises(ValueError, match="is not a flow's name"):
        split(name)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://x-access-token:secret@github.com/o/r", "https://***@github.com/o/r"),
        ("https://github.com/o/r", "https://github.com/o/r"),
        ("ssh://git@host/r", "ssh://***@host/r"),
        ("o/r", "o/r"),
        ("https://me:p@secret@host/r@v1", "https://***@host/r@v1"),
        (
            "'https://a@h/r'\nand 'https://b@h/r'",
            "'https://***@h/r'\nand 'https://***@h/r'",
        ),
        ("no 'https://h'\na@h/r", "no 'https://h'\na@h/r"),
    ],
)
def test_plain_takes_what_was_signed_into_a_url_out(url: str, expected: str) -> None:
    assert plain(url) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("local/x", "@local/x"),
        ("user/x:sub", "@user/x:sub"),
        ("official/x", "x"),
        ("theirs/x", "@theirs/x"),
        ("nowhere/x", "nowhere/x"),
        ("@local/x", "@local/x"),
        ("x", "x"),
        ("local/a/b", "local/a/b"),
        ("./local/x", "./local/x"),
    ],
)
def test_renamed_says_an_old_name_as_names_are_said_now(
    name: str, expected: str
) -> None:
    assert renamed(name, THERE) == expected


@pytest.mark.parametrize(
    ("at", "home", "expected"),
    [
        (Path("/home/me/kept/hmz/flows"), Path("/home/me"), "~/kept/hmz/flows"),
        (Path("/home/me"), Path("/home/me"), "/home/me"),
        (Path("/srv/flows"), Path("/home/me"), "/srv/flows"),
        (Path("/home/me/flows"), Path("~"), "/home/me/flows"),
    ],
)
def test_tilded_writes_a_path_under_the_home_directory_from_a_tilde(
    at: Path, home: Path, expected: str
) -> None:
    assert tilded(at, home) == expected


@pytest.mark.parametrize("ref", ["-f", "--force", "--force/x"])
def test_a_ref_git_would_read_as_an_option_is_refused(ref: str) -> None:
    with pytest.raises(ValueError, match="an option of git"):
        git_parts(f"git+https://example.org/flows@{ref}#review")


def test_a_refused_ref_says_nothing_of_what_was_signed_into_the_url() -> None:
    with pytest.raises(ValueError, match="an option of git") as refused:
        git_parts("git+https://me:sesame@example.org/flows@-f")
    assert "sesame" not in str(refused.value)


@pytest.mark.parametrize(
    "said",
    [
        "git+ftp://me:sesame@example.org/flows",
        "git+https://me:sesame@example.org/",
        "git+https://me:sesame@example.org/flows@",
    ],
)
def test_what_signs_in_is_not_shown_of_a_repository_written_wrong(said: str) -> None:
    with pytest.raises(ValueError, match=r"\*\*\*@example.org/") as failed:
        git_parts(said)
    assert "sesame" not in str(failed.value)


def test_a_ref_may_hold_a_dash_anywhere_else() -> None:
    assert git_parts("git+https://example.org/flows@feat/-x-#review") == (
        "https://example.org/flows",
        "feat/-x-",
        "review",
    )
