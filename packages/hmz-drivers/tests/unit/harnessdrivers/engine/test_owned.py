"""`hmz.harnessdrivers._engine.owned`: programs that the owner of a driver process starts for it."""

from __future__ import annotations

import errno
import os
import random
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.drivers._internal.fence import stores
from hmz.drivers._internal.model.accounts import Provider
from hmz.drivers._internal.places import data
from hmz.harnessdrivers._engine import owned, providers
from hmz.harnessdrivers._engine.launch import Launch, popen, run, signalled
from hmz.harnessdrivers._engine.owned import (
    Edits,
    Missing,
    Needs,
    Owner,
    Permit,
    Process,
    Refused,
    Start,
)
from hmz.harnessdrivers._engine.skills import Loaded
from tests.support.harness.doubles_core import Scripted

from ....support.owner_here import Here

if TYPE_CHECKING:
    from collections.abc import Iterator

#: What is taken of a stream nobody reads before the program is held up.
KEPT = 1 << 20


@pytest.fixture
def here(tmp_path: Path) -> Here:
    return Here(tmp_path)


@pytest.fixture
def bound(here: Here) -> Iterator[Here]:
    was = owned.bind(here.owner)
    yield here
    owned.bind(was)


def shell(here: Here, script: str) -> Launch:
    return Launch(["sh", "-c", script], owned=here.session().start({}))


# --------------------------------------------------------------------------------- held to


def test_a_permit_answers_by_the_last_rule_that_holds_a_path() -> None:
    permit = Permit(
        rules=(
            ("/", "read"),
            ("/w", "write"),
            ("/w/keep", "read"),
            ("/w/none", "none"),
        ),
        cwd="/w",
        online=False,
        fenced=True,
    )
    assert permit.reads("/etc/passwd")
    assert not permit.writes("/etc/passwd")
    assert permit.writes("/w")
    assert permit.writes("new")
    assert permit.writes("/w/keeper")
    assert not permit.writes("keep/x")
    assert permit.reads("keep/x")
    assert not permit.reads("none")
    assert not permit.writes("../x")
    assert not permit.reads("keep/../none/x")


def test_a_permit_grants_nothing_no_rule_names_and_all_where_nothing_holds() -> None:
    held = Permit(rules=(("/w", "write"),), cwd="/w", online=False, fenced=True)
    assert not held.reads("/etc")
    free = Permit(rules=(), cwd="/w", online=True, fenced=False)
    assert free.writes("/etc")


def agent(here: Here, *rules: tuple[str, str]) -> Any:
    made = Scripted()
    made.owned = here.session(rules=(("/", "read"), *rules))
    return made


def test_what_is_done_in_a_clis_place_follows_links_as_its_fence_does(
    here: Here,
) -> None:
    work, real = here.at / "work", here.at / "real"
    (real / "in").mkdir(parents=True)
    (here.at / "link").symlink_to(real)
    (work / "out").symlink_to(real)
    held = agent(
        here,
        (str(here.at), "read"),
        (str(work), "write"),
        (str(here.at / "link"), "none"),
    )
    reads, writes = held.permits(write=False), held.permits(write=True)
    assert writes(str(work / "new"))
    # Not beside them: under `/dev/shm`, a device any fence leaves open, all is written.
    assert not writes("/new")
    for one in (real, here.at / "link", work / "out"):
        assert not reads(str(one / "in"))
    with pytest.raises(PermissionError):
        held.give(here.at / "link" / "in", here.at / "copied")


def test_what_a_cli_of_another_machine_touches_is_judged_by_its_names(
    here: Here,
) -> None:
    held = agent(here)
    rules = (("/", "read"), ("/srv/work", "write"), ("/srv/work/keep", "read"))
    held.owned = here.session(rules=rules, where="there", cwd="/srv/work", given=None)
    writes = held.permits(write=True)
    assert writes("/srv/work/a.py")
    assert not writes("/srv/work/keep/a.py")
    assert not writes("/srv/other")
    assert held.permits(write=False)("/srv/other")


def test_a_store_inside_what_is_copied_for_a_cli_is_left_out(here: Here) -> None:
    store = data()
    (store / "providers").mkdir(parents=True, exist_ok=True)
    (store / "providers" / "key").write_text("key\n")
    skill = store.parent
    (skill / "SKILL.md").write_text("---\nname: shared\n---\n")
    held = agent(here, (str(here.at / "work"), "write"))

    held.give(skill, here.at / "given")

    assert (here.at / "given" / "SKILL.md").is_file()
    assert not (here.at / "given" / store.name).exists()


def test_nothing_of_humanizes_own_is_read_in_a_clis_place(here: Here) -> None:
    held = agent(here, (str(here.at / "work"), "write"))
    kept = [one for one in stores() if not one.startswith(str(here.at))]
    assert kept
    for one in kept:
        assert not held.permits(write=False)(f"{one}/x"), one
    (here.at / "skill").mkdir()
    (here.at / "skill" / "SKILL.md").write_text("x")
    held.give(here.at / "skill", here.at / "copied")
    assert (here.at / "copied" / "SKILL.md").read_text() == "x"


def test_a_skill_of_a_flow_that_humanize_keeps_is_given_and_nothing_beside_it(
    here: Here,
) -> None:
    """Which its owner's fence lets the CLI read; and no more where it is a link by then."""
    skill = here.at / "store" / "skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("x")
    held = agent(here, (str(here.at / "store"), "none"))
    with pytest.raises(PermissionError):
        held.give(skill, here.at / "copied")

    held.loads([Loaded("skill", skill, "this flow")])
    held.give(skill, here.at / "copied")

    assert (here.at / "copied" / "SKILL.md").read_text() == "x"
    assert not held.permits(write=False)(str(here.at / "store" / "accounts"))
    assert not held.permits(write=True)(str(skill / "SKILL.md"))


@pytest.mark.parametrize("where", ["here", "there"])
def test_no_copy_is_kept_through_a_link_that_a_held_program_may_have_made(
    here: Here, where: str
) -> None:
    kept, outside = here.at / "sessions" / "scripted", here.at / "outside"
    for one in (kept, outside):
        one.mkdir(parents=True)
    made = Scripted(backend="claude")
    made.owned = here.session(
        rules=(("/", "read"), (str(here.at / "work"), "write")),
        kept=str(kept),
        where=where,
    )
    session = made.new(str(here.at / "work"))
    session.names("told")
    (kept / "projects" / "-it").mkdir(parents=True)
    (kept / "projects" / "-it" / "told.jsonl").write_text("{}\n")
    session.keep(kept / ".kept" / "one")
    assert list((kept / ".kept" / "one").rglob("*.jsonl"))
    shutil.rmtree(kept / ".kept")
    (kept / ".kept").symlink_to(outside)
    with pytest.raises(PermissionError, match="a link"):
        session.keep(kept / ".kept" / "two")
    assert not list(outside.iterdir())


# ------------------------------------------------------------------------------ what is said


def test_a_program_goes_without_a_fence_only_where_its_driver_says_so(
    here: Here,
) -> None:
    chosen = here.session(native=True)
    assert "native" not in chosen.start({}).said(["cli"], None, None)
    assert chosen.start({}, native=True).said(["cli"], None, None)["native"] is True


def test_what_a_program_needs_is_a_plain_mapping(here: Here) -> None:
    def said(needs: Any) -> Any:
        start = here.session().start({}, needs=needs)
        return start.said(["cli"], None, None).get("needs")

    assert said({"listen": [8080], "hosts": ("a.example",), "read": []}) == {
        "listen": [8080],
        "hosts": ["a.example"],
    }
    assert said({}) is None
    with pytest.raises(TypeError, match="reads"):
        said({"reads": ["/x"]})
    # Each letter of which would be a path, `/` among them.
    with pytest.raises(TypeError, match="read"):
        said({"read": "/x"})


def test_only_what_differs_of_an_environment_is_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "environ", {"HOME": "/h", "PATH": "/bin", "KEY": "mine"})
    start = Start(owner=_nobody(), session="s", settled={"KEY": "accounts"})
    env = {"HOME": "/h", "KEY": "accounts", "NEW": "", "PATH": "/other"}
    said = start.said(["cli"], env, None)
    assert said == {
        "argv": ["cli"],
        "session_id": "s",
        "env": {"NEW": "", "PATH": "/other"},
    }
    said = start.said(["cli"], {"PATH": "/bin"}, None)
    assert "env" not in said
    assert sorted(said["unset"]) == ["HOME", "KEY"]
    assert start.said(["cli"], None, None) == {"argv": ["cli"], "session_id": "s"}


def test_what_its_placement_says_is_said_again_or_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Under what is said here, its owner sets all that: also where this process has the same."""
    monkeypatch.setattr(os, "environ", {"KEY": "mine", "GONE": "x", "ALIKE": "a"})
    placed = {"KEY": "theirs", "URL": "theirs", "ALIKE": "a", "NEW": "n", "OFF": None}
    start = Start(owner=_nobody(), session="s", placed=placed)
    env = {"KEY": "mine", "GONE": "x", "ALIKE": "a", "NEW": "n"}
    said = start.said(["cli"], env, None)
    assert said["env"] == {"KEY": "mine", "ALIKE": "a", "NEW": "n"}
    # But what its owner takes away by itself.
    assert said["unset"] == ["URL"]
    # All of it stands where nothing else is said.
    assert start.said(["cli"], None, None) == {"argv": ["cli"], "session_id": "s"}


def test_a_program_of_a_session_is_not_said_to_be_without_what_its_placement_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its owner takes that away before it says the home, which said again would go as well."""
    monkeypatch.setattr(os, "environ", {"PATH": "/bin", "KEY": "mine", "OLD": "1"})
    placed = {"KEY": None, "CLI_HOME": None, "SAID": "theirs"}
    start = Start(owner=_nobody(), session="s", placed=placed)

    said = start.said(["cli"], {"PATH": "/bin"}, None)
    assert sorted(said["unset"]) == ["OLD", "SAID"]
    said = start.said(["cli"], {"PATH": "/bin", "KEY": "mine"}, None)
    assert said["env"] == {"KEY": "mine"}

    alone = Start(owner=_nobody(), placed=placed)
    said = alone.said(["cli"], {"PATH": "/bin"}, None)
    assert sorted(said["unset"]) == ["CLI_HOME", "KEY", "OLD", "SAID"]


def test_what_a_program_is_started_with_besides_is_said_where_it_says_something() -> (
    None
):
    start = Start(
        owner=_nobody(),
        session="s",
        cwd="/w",
        home="h1",
        needs=Needs(read=("/r",), listen=(80,)),
        answered=(("/a", "/b"),),
        native=True,
        callbacks=False,
    )
    assert start.said(["cli"], None, "/w") == {
        "argv": ["cli"],
        "session_id": "s",
        "callbacks": False,
        "home": "h1",
        "needs": {"read": ["/r"], "listen": [80]},
        "answered": [["/a", "/b"]],
        "native": True,
    }
    assert start.said(["cli"], None, "/x")["cwd"] == "/x"
    alone = Start(owner=_nobody())
    assert alone.said(["cli"], None, None) == {"argv": ["cli"], "account": None}


def test_a_program_of_no_session_is_started_under_its_account(
    bound: Here, tmp_path: Path
) -> None:
    account = Provider(
        cli="cli", name="work", way="env", env={"KEY": "x"}, args=("-a",), made="then"
    )
    providers.lend(account, tmp_path)
    start = owned.unsessioned(account)
    assert start is not None
    assert start.owner is bound.owner
    assert start.account == {
        "cli": "cli",
        "name": "work",
        "way": "env",
        "env": {"KEY": "x"},
        "args": ["-a"],
        "made": "then",
        "directory": str(tmp_path),
    }


def _nobody() -> Owner:
    def asks(method: str, given_up: Any = None, /, **params: Any) -> dict[str, Any]:
        raise AssertionError(f"{method} was asked: {params}")

    return Owner(asks)


# ------------------------------------------------------------------------- programs, started


def test_a_program_is_started_read_and_written_as_one_of_ones_own(here: Here) -> None:
    with popen(
        shell(here, 'read -r x; echo "got $x"; echo bad >&2; exit 3'),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        bufsize=1,
    ) as started:
        assert isinstance(started, Process)
        out, err = started.communicate("wörd\n", timeout=30)
    assert (out, err, started.returncode) == ("got wörd\n", "bad\n", 3)
    (asked,) = here.of("process.start")
    assert asked["session_id"] == "s1"


def test_communicating_runs_out_though_nothing_reads_what_it_is_told(
    here: Here,
) -> None:
    started = popen(
        shell(here, "printf 'so far'; exec sleep 30"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    # More than any pipe holds.
    with pytest.raises(subprocess.TimeoutExpired) as expired:
        started.communicate(b"x" * (4 * KEPT), timeout=1)
    assert expired.value.output == b"so far"
    started.kill()
    started.wait(30)


def test_communicating_with_a_program_that_ended_returns_its_output(here: Here) -> None:
    started = popen(
        shell(here, "echo done"), stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    assert started.wait(30) == 0
    assert started.communicate(b"ignored", timeout=30)[0] == b"done\n"


def test_input_it_cannot_be_given_is_said_and_ends_it(here: Here) -> None:
    started = popen(
        shell(here, "cat; echo over"), stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    with pytest.raises(TypeError):
        started.communicate("text for bytes", timeout=30)
    assert started.returncode == 0


def test_input_that_is_not_given_is_at_its_end(here: Here) -> None:
    started = popen(
        shell(here, "cat; echo over"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    assert started.stdout is not None
    assert started.stdin is None
    assert started.stderr is None
    assert started.stdout.read() == b"over\n"
    assert here.of("process.start")[0]["input"] is False


def test_what_is_written_to_a_program_that_ended_breaks_the_pipe(here: Here) -> None:
    started = popen(shell(here, "exit 0"), stdin=subprocess.PIPE, encoding="utf-8")
    started.wait(30)
    assert started.stdin is not None
    started.stdin.write("x")
    with pytest.raises(BrokenPipeError):
        started.stdin.flush()


def test_a_program_there_is_none_of_is_not_found(here: Here) -> None:
    start = here.session().start({})
    with pytest.raises(FileNotFoundError) as told:
        popen(Launch(["no-such-cli"], owned=start))
    assert isinstance(told.value, Missing)
    assert told.value.errno == errno.ENOENT
    assert told.value.filename == "no-such-cli"
    with pytest.raises(FileNotFoundError):
        run(Launch(["no-such-cli"], owned=start))


def test_a_program_is_run_to_its_end(here: Here) -> None:
    ran = run(
        shell(here, "cat; printf 'a\\r\\nb'; exit 2"),
        input="in ",
        capture_output=True,
        text=True,
    )
    assert (ran.stdout, ran.returncode) == ("in a\nb", 2)
    with pytest.raises(subprocess.TimeoutExpired):
        run(shell(here, "sleep 30"), timeout=0.2)
    with pytest.raises(subprocess.CalledProcessError):
        run(shell(here, "exit 1"), check=True)


def test_every_program_goes_to_an_owner_that_is_bound(bound: Here) -> None:
    ran = run(["sh", "-c", "echo x"], capture_output=True, text=True)
    assert ran.stdout == "x\n"
    assert bound.of("process.run")[0]["account"] is None
    started = popen(["true"])
    assert isinstance(started, Process)
    assert started.wait(30) == 0


# ---------------------------------------------------------------------------- what they say


class _Told:
    """A program that does nothing but say what a test has it say."""

    def __init__(self, **streams: Any) -> None:
        def asks(method: str, given_up: Any = None, /, **params: Any) -> dict[str, Any]:
            del given_up
            self.asked.append((method, params))
            if method == "process.start":
                return {"process": "p", "pid": None, "holder": None}
            return {"code": 0, "signal": None}

        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.owner = Owner(asks)
        self.taken: list[int] = []
        self.unknown = 0
        self.sent = 0
        self.process = self.owner.starts(Start(owner=self.owner), ["cli"], **streams)

    def says(self, data: bytes, stream: str = "stdout") -> None:
        nth, self.sent = self.sent, self.sent + 1

        def unknown() -> None:
            self.unknown += 1

        self.owner.output("p", stream, data, lambda: self.taken.append(nth), unknown)

    def ends(self, code: int | None = 0, by: int | None = None) -> None:
        self.owner.exited("p", code, by, lambda: None, lambda: None)


def _cut(rng: random.Random, data: bytes, most: int) -> list[bytes]:
    pieces: list[bytes] = []
    at = 0
    while at < len(data):
        size = rng.randint(1, most)
        pieces.append(data[at : at + size])
        at += size
    return pieces


@pytest.mark.parametrize("seed", range(120))
def test_lines_are_whole_and_in_order_however_they_were_cut(seed: int) -> None:
    """Each stream, in the pieces and between the reads chance has it."""
    rng = random.Random(seed)  # noqa: S311 -- the same pieces every run
    alphabet = "aZ é日🜁\t"
    lines = {
        name: [
            "".join(rng.choices(alphabet, k=rng.randint(0, 90))) + "\n"
            for _ in range(rng.randint(0, 40))
        ]
        for name in ("stdout", "stderr")
    }
    told = _Told(
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="strict",
    )
    most = rng.choice((1, 3, 50, 4000))
    left = {
        name: _cut(rng, "".join(said).encode(), most) for name, said in lines.items()
    }

    def says() -> None:
        while any(left.values()):
            name = rng.choice([one for one, pieces in left.items() if pieces])
            told.says(left[name].pop(0), name)
            if rng.random() < 0.05:
                time.sleep(0.0005)
        told.ends()

    speaks = threading.Thread(target=says)
    speaks.start()
    process = told.process
    assert process.stdout is not None
    assert process.stderr is not None
    assert list(process.stdout) == lines["stdout"]
    assert list(process.stderr) == lines["stderr"]
    speaks.join()
    assert sorted(told.taken) == list(range(told.sent))
    assert process.wait() == 0


@pytest.mark.parametrize("seed", range(100))
def test_what_nobody_reads_holds_its_program_up_and_is_lost_no_byte_of(
    seed: int,
) -> None:
    """What is not read is not acknowledged past what a reader is spared."""
    rng = random.Random(seed)  # noqa: S311 -- the same sizes every run
    told = _Told(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    whole = b""
    unread = 0
    stdout: Any = told.process.stdout
    for _ in range(rng.randint(5, 40)):
        if rng.random() < 0.7:
            piece = bytes([rng.randrange(256)]) * rng.randint(1, 262_144)
            told.says(piece)
            whole += piece
            unread += len(piece)
        elif unread:
            size = min(unread, rng.randint(1, 1 << 19))
            assert stdout.raw.read(size) == whole[len(whole) - unread :][:size]
            unread -= size
        waits = told.sent - len(told.taken)
        assert bool(waits) == (unread > KEPT) or waits == 0
        assert told.taken == sorted(told.taken)
    told.ends()
    assert stdout.read() == whole[len(whole) - unread :]
    assert told.taken == list(range(told.sent))


def test_a_line_is_as_long_as_it_is() -> None:
    """Longer than a line of the wire may be, 16 MiB."""
    told = _Told(stdout=subprocess.PIPE, encoding="utf-8")
    line = "é" * (12 << 20)

    def says() -> None:
        for piece in _cut(random.Random(1), f"{line}\n".encode(), 262_144):  # noqa: S311
            told.says(piece)
        told.ends()

    threading.Thread(target=says).start()
    assert told.process.stdout is not None
    assert told.process.stdout.readline() == f"{line}\n"


def test_a_program_being_ended_is_held_up_by_no_reader() -> None:
    told = _Told(stdout=subprocess.PIPE)
    for _ in range(8):
        told.says(b"x" * 262_144)
    assert len(told.taken) < told.sent
    told.process.stops(1)
    assert len(told.taken) == told.sent
    told.says(b"last")
    assert len(told.taken) == told.sent
    told.ends()
    assert told.process.stdout is not None
    assert told.process.stdout.read().endswith(b"last")


def test_a_stream_that_was_closed_is_drained() -> None:
    told = _Told(stdout=subprocess.PIPE)
    assert told.process.stdout is not None
    told.process.stdout.close()
    for _ in range(20):
        told.says(b"x" * 262_144)
    assert len(told.taken) == 20


def test_what_comes_before_the_start_is_answered_is_kept() -> None:
    answers: list[str] = []

    def asks(method: str, given_up: Any = None, /, **params: Any) -> dict[str, Any]:
        del method, given_up, params
        for id_ in ("p", "other"):
            owner.output(
                id_,
                "stdout",
                b"early\n",
                lambda id_=id_: answers.append(f"{id_} taken"),
                lambda id_=id_: answers.append(f"{id_} unknown"),
            )
        owner.exited("p", 0, None, lambda: answers.append("p ended"), lambda: None)
        return {"process": "p", "pid": 1, "holder": None}

    owner = Owner(asks)
    process = owner.starts(Start(owner=owner), ["cli"])
    assert process.stdout is not None
    assert process.stdout.read() == b"early\n"
    assert process.wait(1) == 0
    # The other's nobody started here, which its owner is told as soon as that is sure.
    assert answers == ["p taken", "p ended", "other unknown"]
    owner.output("p", "stdout", b"x", lambda: None, lambda: answers.append("late"))
    assert answers[-1] == "late"


# ----------------------------------------------------------------------------- how they end


@pytest.mark.parametrize(
    ("code", "by", "status"), [(3, None, 3), (None, 9, -9), (None, None, 255)]
)
def test_how_it_ended_is_as_popen_has_it(
    code: int | None, by: int | None, status: int
) -> None:
    told = _Told()
    assert told.process.poll() is None
    with pytest.raises(subprocess.TimeoutExpired):
        told.process.wait(0.01)
    told.ends(code, by)
    assert told.process.wait() == status


def test_a_signal_is_the_programs_and_an_end_is_all_of_its(here: Here) -> None:
    started = popen(
        shell(here, "trap 'echo usr' USR1; echo up; while :; do sleep 0.05; done"),
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    assert started.stdout is not None
    assert started.stdout.readline() == "up\n"
    started.send_signal(signal.SIGUSR1)
    assert started.stdout.readline() == "usr\n"
    signalled(started, signal.SIGKILL)
    assert started.wait(30) == -signal.SIGKILL
    assert [one.get("to") for one in here.of("process.signal")] == [None, "tree"]
    started.terminate()
    assert len(here.of("process.signal")) == 2


def test_a_program_whose_start_is_answered_as_its_owner_goes_has_ended() -> None:
    def asks(method: str, given_up: Any = None, /, **params: Any) -> dict[str, Any]:
        del method, given_up, params
        owner.lost()
        return {"process": "p", "pid": None}

    owner = Owner(asks)
    made = owner.starts(
        Start(owner=owner), ["cli"], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    assert made.wait(5) == 255
    assert made.stdout is not None
    assert made.stdout.read() == b""


def test_an_owner_that_is_gone_has_ended_them_all(here: Here) -> None:
    started = popen(shell(here, "sleep 30"), stdout=subprocess.PIPE, encoding="utf-8")
    assert isinstance(started, Process)
    here.owner.lost()
    assert started.stdout is not None
    assert started.stdout.read() == ""
    assert started.wait(1) == 255
    here.programs.last().ran.kill()


# --------------------------------------------------------------------------------- its homes


def test_a_home_is_built_written_and_closed_once_after_its_process(here: Here) -> None:
    users = here.at / "home" / ".switched"
    users.mkdir(parents=True)
    (users / "config.json").write_text("mine")
    session = here.session()
    edits = Edits(
        reads=("config.json", "none"),
        files=lambda read: {"config.json": f"{read['config.json']} {read['none']}"},
        own=(("logs", True),),
    )
    home = session.houses(edits)
    assert here.of("home.open") == [
        {"session_id": "s1", "reads": ["config.json", "none"]}
    ]
    assert here.of("home.write") == [
        {
            "home": home.id,
            "files": [{"path": "config.json", "text": "mine None"}],
            "own": [{"path": "logs", "back": True}],
        }
    ]
    started = popen(Launch(["sleep", "30"], owned=session.start({}, home=home.id)))
    home.drop()
    assert started.wait(1) != 0
    home.drop()
    home.forgets()
    assert len(here.of("home.close")) == 1


@pytest.mark.parametrize("by", ["drop", "forgets"])
def test_what_is_to_be_done_as_a_home_closes_is_done_once_its_process_ended(
    here: Here, by: str
) -> None:
    (here.at / "home" / ".switched").mkdir(parents=True)
    session = here.session()
    home = session.houses(Edits())
    assert home.at is not None
    # Nothing is in it until a program is started there.
    assert list(Path(home.at).iterdir()) == []
    started = popen(Launch(["sleep", "30"], owned=session.start({}, home=home.id)))
    seen: list[tuple[bool, bool, int]] = []

    def ends() -> None:
        closed = len(here.of("home.close"))
        seen.append((started.poll() is None, Path(str(home.at)).is_dir(), closed))
        raise OSError("which keeps no home")

    home.ending(ends)
    if by == "drop":
        with pytest.raises(OSError, match="which keeps no home"):
            home.drop()
    else:
        home.forgets()
    until = time.monotonic() + 10
    while not here.programs.closed:
        assert time.monotonic() < until
        time.sleep(0.01)
    assert seen == [(False, True, 0)]


def test_a_home_nothing_is_written_in_is_only_opened(here: Here) -> None:
    home = here.session().houses(Edits())
    assert not here.of("home.write")
    home.forgets()
    until = time.monotonic() + 10
    while not here.programs.closed:
        assert time.monotonic() < until
        time.sleep(0.01)


def test_a_home_that_cannot_be_written_is_closed(here: Here) -> None:
    def fails(read: Any) -> dict[str, str]:
        raise ValueError(f"unreadable: {read}")

    with pytest.raises(ValueError, match="unreadable"):
        here.session().houses(Edits(files=fails))
    assert len(here.programs.closed) == 1


def test_a_refusal_says_its_kind(here: Here) -> None:
    here.on["home.open"] = lambda _asked: {
        "error": {"message": "none", "data": {"kind": "UnsupportedOperation"}}
    }
    with pytest.raises(Refused) as told:
        here.session().houses(Edits())
    assert told.value.kind == "UnsupportedOperation"


def test_a_process_let_go_of_is_ended_by_another_thread(here: Here) -> None:
    started = popen(shell(here, "sleep 30"))
    assert isinstance(started, Process)
    started.forgets()
    assert started.wait(30) != 0


def test_a_process_that_takes_a_moment_to_stop_says_what_it_ended_with(
    here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    def nobody(*_: object) -> None:
        """Waits for no program: whoever did might have its status before the stop does."""

    monkeypatch.setattr(here.programs, "_waits", nobody)
    script = "trap 'sleep 0.3; exit 3' TERM; echo up; while :; do sleep 0.05; done"
    started = popen(shell(here, script), stdout=subprocess.PIPE, encoding="utf-8")
    assert isinstance(started, Process)
    assert started.stdout is not None
    assert started.stdout.readline() == "up\n"
    assert started.stops(10) == 3


def test_output_that_goes_nowhere_is_taken() -> None:
    told = _Told(stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert told.process.stdout is None
    told.says(b"x")
    assert told.taken == [0]


def test_output_goes_to_a_file_it_is_given(tmp_path: Path) -> None:
    with (tmp_path / "said").open("wb") as said:
        told = _Told(stdout=said, stderr=subprocess.STDOUT)
    told.says(b"one ")
    told.says(b"two", "stderr")
    told.ends()
    until = time.monotonic() + 10
    while (tmp_path / "said").read_bytes() != b"one two":
        assert time.monotonic() < until
        time.sleep(0.01)
