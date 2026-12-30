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
    parted,
    pathed,
    placed,
    plain,
    renamed,
    signed_out,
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
        ("https://h:x,ssh://o/r@v1", "https://h:x,ssh://o/r@v1"),
        ("https://x:t//o:/k@h/r", "https://***@h/r"),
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
        "git+https://me:sesame@example.org/flows#../out",
        "git+https://me:sesame@example.org/flows#a\\b",
        "git+https://me:pass#sesame@example.org/flows",
        "git+https://me:pass/sesame@example.org/flows",
        "git+https://me:sesame/pass@example.org/flows",
        "git+https://me:sesame\u2100@example.org/flows",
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


@pytest.mark.parametrize(
    ("url", "said", "shown"),
    [
        # As ssh says it: decoded, and by no URL.
        ("ssh://u:tok@h/r", "u:tok@h: Permission denied.", "***@h: Permission denied."),
        ("ssh://a%40b:tok@h/r", "a@b:tok@h: no", "***@h: no"),
        ("ssh://:tok@h/r", "fatal: ':tok@h' is no", "fatal: '***@h' is no"),
        ("ssh://a%40b:t%20ok@h/r", "a@b:t ok@h: no", "***@h: no"),
        ("ssh://a%40b:t%40ok@h/r", "a@b:t@ok@h: no", "***@h: no"),
        ("ssh://a%40b:t%C3%A9k@h/r", "a@b:t\\303\\251k@h: no", "***@h: no"),
        ("ssh://a%40b:t%5Ck@h/r", "a@b:t\\\\k@h: no", "***@h: no"),
        # A `/` in it ends the host there.
        (
            "ssh://u:t%2Fok@h/r",
            "ssh: no hostname u:t: unknown",
            "ssh: no hostname ***: unknown",
        ),
        # Of a library that takes the password for the port.
        ("https://u:tok@h/r", "nonnumeric port: 'tok@h'", "nonnumeric port: '***@h'"),
        ("https://u:t%20k@h/r", "'https://u:t%20k@h/r'", "'https://***@h/r'"),
        ("https://tok@h/r", "no password of tok@h", "no password of ***@h"),
        # Of a repository that is not the one asked for, as a setting of git's leads to it.
        ("", "u:tok@h: Permission denied.", "***@h: Permission denied."),
        ("", "fatal: 'u:t@o/k@h:1' is no", "fatal: '***@h:1' is no"),
        # And what signs nothing in stays.
        ("ssh://git@h/r", "git@h: Permission denied.", "git@h: Permission denied."),
        ("ssh://git@h/r", "ask me@h.test at 12:30", "ask me@h.test at 12:30"),
        (
            "https://h/r",
            "git@h:o/r@v1 and https://h/r@v1",
            "git@h:o/r@v1 and https://h/r@v1",
        ),
    ],
)
def test_what_git_said_is_shown_without_what_signs_in(
    url: str, said: str, shown: str
) -> None:
    assert signed_out(said, url) == shown


@pytest.mark.parametrize(
    ("said", "parts"),
    [
        ("https://u:t#k@h/r#x#y", ("https://u:t#k@h/r", "#", "x#y")),
        ("https://h/r#x@y", ("https://h/r", "#", "x@y")),
        ("https://h/r#ssh://u:t#k@h/r", ("https://h/r", "#", "ssh://u:t#k@h/r")),
        ("https://h/r", ("https://h/r", "", "")),
    ],
)
def test_a_url_is_parted_after_what_signs_it_in(
    said: str, parts: tuple[str, str, str]
) -> None:
    assert parted(said) == parts


def test_what_signs_in_is_not_shown_of_a_name_that_is_a_url() -> None:
    with pytest.raises(ValueError, match="is not a flow's name") as failed:
        split("https://me:sesame@example.org/flows")
    assert "sesame" not in str(failed.value)
