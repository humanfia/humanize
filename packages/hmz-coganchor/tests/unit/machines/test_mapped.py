from __future__ import annotations

import errno
from typing import Any

import pytest

from hmz.coganchor import AnchorConfig
from hmz.coganchor._internal.rpc.errors import Code, RpcError
from hmz.coganchor.machines import Mapped, Ran
from tests.support.coganchor.doubles_controller import Far, controlled, refused

WORKSPACE = "/srv/w"


@pytest.fixture
def far(monkeypatch: pytest.MonkeyPatch) -> Far:
    held = controlled(monkeypatch)
    held.dirs |= {"/srv", WORKSPACE}
    return held


@pytest.fixture
def mapped(far: Far) -> Mapped:
    return Mapped(AnchorConfig(target="ssh://box", workspace=WORKSPACE, token="tok"))


# ------------------------------------------------------------------------------- Ran


@pytest.mark.parametrize(("status", "ok"), [(0, True), (1, False), (130, False)])
def test_a_command_succeeded_when_it_stopped_on_nothing(status: int, ok: bool) -> None:
    ran = Ran(argv=("true",), status=status, output="said")

    assert ran.ok is ok
    assert str(ran) == "said"


# ---------------------------------------------------------------------------- opening


def test_nothing_connects_until_something_is_asked(far: Far, mapped: Mapped) -> None:
    assert far.opened == []

    assert mapped.workspace == WORKSPACE
    assert mapped.workspace == WORKSPACE
    assert far.opened == [
        ("ssh://box", [{"virtual": WORKSPACE, "real": WORKSPACE}], "tok")
    ]


def test_an_anchor_that_would_not_open_lets_go_and_opens_again(
    far: Far, mapped: Mapped
) -> None:
    far.refuses = RpcError(Code.UPSTREAM, "refused")

    with pytest.raises(OSError, match="refused"):
        mapped.read_text("a")
    assert far.sessions == 1

    far.refuses = None
    far.files[f"{WORKSPACE}/a"] = b"x"
    assert mapped.read_text("a") == "x"
    assert len(far.opened) == 2


def test_closing_lets_go_once_however_often_it_is_asked(
    far: Far, mapped: Mapped
) -> None:
    with mapped as held:
        assert held.workspace == WORKSPACE
    mapped.close()

    assert far.closed == ["a1"]
    assert far.sessions == 1


def test_closing_what_never_opened_does_nothing(far: Far, mapped: Mapped) -> None:
    mapped.close()

    assert far.opened == []


# ------------------------------------------------------------------------------ files


def test_a_relative_path_is_under_the_workspace_and_an_absolute_one_is_itself(
    far: Far, mapped: Mapped
) -> None:
    far.files[f"{WORKSPACE}/src/a.py"] = b"print()\n"
    far.files["/etc/hosts"] = "hé".encode()

    assert mapped.read_text("src/../src/a.py") == "print()\n"
    assert mapped.read_bytes("/etc/hosts") == "hé".encode()
    assert mapped.read_text("/etc/hosts", encoding="latin-1") == "hÃ©"


def test_a_file_that_is_not_there_cannot_be_read(far: Far, mapped: Mapped) -> None:
    with pytest.raises(OSError, match="missing") as missing:
        mapped.read_text("missing")

    assert missing.value.errno == errno.ENOENT


def test_a_file_written_lands_on_the_machine_with_its_mode(
    far: Far, mapped: Mapped
) -> None:
    mapped.write_text("out.txt", "hi", mode=0o600)
    mapped.write_bytes("/tmp/raw", b"\x00")

    assert far.files == {f"{WORKSPACE}/out.txt": b"hi", "/tmp/raw": b"\x00"}
    assert far.modes == {f"{WORKSPACE}/out.txt": 0o600}


def test_a_listing_is_the_names_in_it(far: Far, mapped: Mapped) -> None:
    far.files[f"{WORKSPACE}/a"] = b""
    far.dirs.add(f"{WORKSPACE}/b")

    assert mapped.listdir() == ["a", "b"]
    assert list(mapped) == ["a", "b"]
    assert mapped.listdir("b") == []


@pytest.mark.parametrize(
    ("path", "there"),
    [("dir", True), ("file", True), ("missing", False)],
)
def test_something_is_there_unless_the_machine_says_nothing_is(
    far: Far, mapped: Mapped, path: str, there: bool
) -> None:
    far.dirs.add(f"{WORKSPACE}/dir")
    far.files[f"{WORKSPACE}/file"] = b""

    assert mapped.exists(path) is there


def test_a_machine_that_cannot_be_reached_is_not_an_answer(
    far: Far, mapped: Mapped
) -> None:
    far.refuses = RpcError(Code.UPSTREAM, "down")

    with pytest.raises(OSError, match="down"):
        mapped.exists("anything")


def test_directories_are_made_and_files_taken_away(far: Far, mapped: Mapped) -> None:
    far.files[f"{WORKSPACE}/old"] = b""

    mapped.mkdir("a/b")
    mapped.mkdir("/abs", parents=False)
    mapped.remove("old")

    assert far.made == [(f"{WORKSPACE}/a/b", True), ("/abs", False)]
    assert far.files == {}


# -------------------------------------------------------------------------------- run


def test_a_command_is_run_in_the_workspace_with_nothing_inherited(
    far: Far, mapped: Mapped
) -> None:
    far.answer = lambda argv, cwd: ([(1, b"out "), (2, b"err\n")], {"exit_code": 3})

    ran = mapped.run("git status --short")

    assert ran == Ran(argv=("git", "status", "--short"), status=3, output="out err\n")
    (started,) = far.execs
    assert (started.argv, started.cwd, started.env) == (
        ["git", "status", "--short"],
        WORKSPACE,
        {},
    )
    assert started.eof


def test_a_command_runs_where_and_with_what_it_was_told(
    far: Far, mapped: Mapped
) -> None:
    mapped.run(["ls", "-l"], cwd="sub", env={"A": "1"})

    (started,) = far.execs
    assert (started.argv, started.cwd, started.env) == (
        ["ls", "-l"],
        f"{WORKSPACE}/sub",
        {"A": "1"},
    )


@pytest.mark.parametrize(
    ("exited", "status"),
    [({"signal": 9}, 137), ({}, 128)],
)
def test_a_command_that_did_not_say_how_it_ended_did_not_succeed(
    far: Far, mapped: Mapped, exited: dict[str, Any], status: int
) -> None:
    far.answer = lambda argv, cwd: ([], exited)

    assert mapped.run(["x"]).status == status


def test_a_command_that_could_not_be_started_raises(far: Far, mapped: Mapped) -> None:
    far.answer = lambda argv, cwd: refused(errno.ENOENT, "nope")

    with pytest.raises(OSError, match="nope"):
        mapped.run(["nope"])


def test_a_session_that_died_before_stdin_closed_is_left_to_say_so(
    far: Far, mapped: Mapped
) -> None:
    far.stdin_fails = True

    assert mapped.run(["true"]).ok


@pytest.mark.parametrize("argv", ["", "   ", []])
def test_a_command_is_at_least_a_program(
    far: Far, mapped: Mapped, argv: str | list[str]
) -> None:
    with pytest.raises(ValueError, match="at least a program"):
        mapped.run(argv)


def test_output_that_is_not_text_is_replaced_rather_than_raised(
    far: Far, mapped: Mapped
) -> None:
    far.answer = lambda argv, cwd: ([(1, b"\xff\xfe ok")], {"exit_code": 0})

    assert mapped.run(["cat"]).output.endswith(" ok")
