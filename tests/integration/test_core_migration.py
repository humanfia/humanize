"""Consent and recovery for the migration through the CLI entry point."""

from __future__ import annotations

import errno
import fcntl
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from hmz.cli import main
from hmz.cli._internal import migration as migration_of
from hmz.cli._internal.migration import files
from hmz.cli._internal.migration import migrate as migrates
from hmz.sdk import Hmz
from hmz.sdk._internal.model.machines import SPELLING
from hmz.sdk._internal.places import config, data, state
from tests.support import records as epic
from tests.support.kept_lock import Writer

if TYPE_CHECKING:
    from collections.abc import Iterable


class Terminal(io.StringIO):
    """A terminal whose input is the user's answers."""

    def isatty(self) -> bool:
        return True


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    mine = tmp_path / "home"
    mine.mkdir()
    temp = tmp_path / "tmp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setenv("HOME", str(mine))
    for variable in (
        "CI",
        "HUMANIZE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
    ):
        monkeypatch.delenv(variable, raising=False)
    return mine


def put(at: Path, text: str) -> Path:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(text, encoding="utf-8")
    return at


def migration(
    monkeypatch: pytest.MonkeyPatch, answers: str, *argv: str
) -> tuple[int, str]:
    stderr = Terminal()
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdin", Terminal(answers))
        patch.setattr(sys, "stderr", stderr)
        result = main(list(argv) or ["migrate"])
    return result, stderr.getvalue()


def receipt() -> str:
    return json.loads((state() / "migration.json").read_text())["phase"]


def _opens(humanize: object, **said: object) -> int:
    """The interface as opening it leaves it here: closed at once."""
    del humanize, said
    return 0


def test_copy_consent_and_later_cleanup_are_separate(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    old = home / ".hmz"
    settings = put(old / "settings.yaml", "a: 1\ngone: null\n")
    account = put(old / "providers/local/key/provider.json", "{}")
    account.chmod(0o600)
    envs = put(old / "envs/clone/edits", "changes")
    legacy_shadow = put(home / ".cache/humanize/shadows/index", "old mirror registry")
    session = put(home / ".cache/humanize/litellm/sessions/session.jsonl", "{}\n")
    workspace = put(
        Path(tempfile.gettempdir()) / f"humanize-{os.getuid()}/nofolder/old/edits",
        "working files",
    )
    outside = put(tmp_path / "outside", "outside")
    account.with_name("outside").symlink_to(outside)
    copied = data() / "providers/local/key/provider.json"

    result, told = migration(monkeypatch, "yes\nno\n")

    assert result == 0
    assert f"{str(settings)!r} -> {str(config() / 'settings.toml')!r}" in told
    assert f"{settings.stat().st_size} bytes" in told
    assert ", 1 file)" in told
    assert told.index("Migrate now?") < told.index("Delete these earlier paths?")
    assert "every machine sharing these paths" in told
    assert "later to clean up" in told
    assert receipt() == "copied"
    # Written as a write writes it: in the spelling of now.
    assert tomllib.loads((config() / "settings.toml").read_text()) == {
        "a": 1,
        "spelling": SPELLING,
    }
    assert copied.read_text() == account.read_text()
    assert copied.stat().st_mode & 0o777 == 0o600
    assert not copied.with_name("outside").is_symlink()
    assert settings.exists()
    assert legacy_shadow.exists()

    result, told = migration(monkeypatch, "yes\n")

    assert result == 0
    assert "Migration record: copied" in told
    assert "Migrate now?" not in told
    assert receipt() == "cleaned"
    assert not settings.exists()
    assert not legacy_shadow.exists()
    assert account.exists()
    assert envs.exists()
    assert (state() / "litellm/sessions/session.jsonl").read_text() == "{}\n"
    assert not session.exists()
    assert not (home / ".cache/humanize").exists()
    assert workspace.read_text() == "working files"
    assert outside.read_text() == "outside"


def test_settings_another_program_writes_first_are_kept_and_so_are_the_earlier_ones(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-CLI-015: what is converted is put in place only under the lock of the settings.

    A writer that found no file renames its own over whatever is there by then: put there
    meanwhile, the converted settings would be gone, and the earlier ones deleted for them.
    """
    old = put(home / ".hmz/settings.yaml", "a: 1\n")
    failed: list[AssertionError] = []
    ended = threading.Event()
    with Writer(config()) as writer:

        def writes() -> None:
            try:
                writer.writes(os.getpid(), lambda: not ended.is_set())
            except AssertionError as why:
                failed.append(why)

        beside = threading.Thread(target=writes)
        beside.start()
        try:
            result, told = migration(monkeypatch, "yes\nyes\n")
        finally:
            ended.set()
            beside.join()

    assert not failed, failed
    assert result == 0
    assert tomllib.loads(writer.path.read_text()) == {"details": True}
    assert old.read_text() == "a: 1\n"
    assert "already exists" in told


@pytest.mark.parametrize("named", ["machines", "runtimes"])
@pytest.mark.parametrize(
    "now",
    [
        pytest.param("details = true\n", id="of another writer"),
        pytest.param("a = 'half", id="that cannot be read"),
        pytest.param("machines = 1\n", id="that are no settings"),
        pytest.param(
            "[[daemons]]\nname = 'new'\nroutes = ['ssh://new']\n", id="made anew"
        ),
    ],
)
def test_earlier_settings_stay_where_the_new_ones_have_none_of_them(
    home: Path, monkeypatch: pytest.MonkeyPatch, named: str, now: str
) -> None:
    """hmz-migrate(1): sources whose copies disappeared stay in place."""
    old = put(
        home / ".hmz/settings.yaml",
        f"a: 1\n{named}: {{ssh: {{box: {{host: b}}}}}}\n"
        "daemons: [{name: far, routes: ['ssh://far']}]\n",
    )
    assert migration(monkeypatch, "yes\nno\n")[0] == 0
    put(config() / "settings.toml", now)

    _, told = migration(monkeypatch, "yes\n")

    assert old.exists()
    assert f"Kept {str(old)!r}. its verified copy" in told
    assert (config() / "settings.toml").read_text() == now


BOX = "[machines.ssh.box]\nhost = 'c'\nuser = 'me'\n"
GPU = "[machines.ssh.gpu]\nhost = 'g'\n"


@pytest.mark.parametrize("earlier", ["machines", "runtimes", "both"])
@pytest.mark.parametrize(
    ("now", "lost"),
    [
        pytest.param(f"a = 2\nb = 1\n{BOX}{GPU}", "", id="none"),
        pytest.param(f"a = 2\n{BOX}", "machines.ssh.gpu", id="a machine"),
        pytest.param(
            f"[a]\nis = 1\n{BOX}[runtimes.ssh.gpu]\nhost = 'g'\n", "", id="moved"
        ),
        pytest.param("a = 1\n", "machines", id="the machines"),
        pytest.param(GPU, "a, machines.ssh.box", id="two"),
    ],
)
def test_settings_gone_since_they_were_converted_are_named_before_the_earlier_ones_go(
    home: Path, monkeypatch: pytest.MonkeyPatch, earlier: str, now: str, lost: str
) -> None:
    """One may be taken out on purpose, and one may be lost: who is asked can tell.

    A write of the settings leaves `runtimes` under `machines`, and an empty table out.
    """
    box, gpu = "{ssh: {box: {host: b}}}", "{ssh: {gpu: {host: g}}}"
    machines = {
        "both": f"machines: {box}\nruntimes: {gpu}\n",
    }.get(earlier, f"{earlier}: {{ssh: {{box: {{host: b}}, gpu: {{host: g}}}}}}\n")
    old = put(home / ".hmz/settings.yaml", f"a: 1\ngone: null\nnone: {{}}\n{machines}")
    assert migration(monkeypatch, "yes\nno\n")[0] == 0
    put(config() / "settings.toml", now)

    _, told = migration(monkeypatch, "no\n")

    said = f"cleanup deletes for good: {lost}."
    assert (said in told) is bool(lost)
    assert ("no longer has" in told) is bool(lost)
    assert old.exists()

    migration(monkeypatch, "yes\n")

    assert not old.exists()
    assert (config() / "settings.toml").read_text() == now


def test_an_entry_of_a_list_gone_since_is_named_by_its_name(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The saved daemons and the backup targets are lists of tables with a name each.

    One whose routes are written otherwise by now is there, and a list of values is one value.
    """
    old = put(
        home / ".hmz/settings.yaml",
        "daemons: [{name: a, routes: ['ssh://a']}, {name: b, routes: ['ssh://b']}]\n"
        "backup: {targets: [{name: one, path: /one}]}\nfallbacks: [x, y]\n",
    )
    assert migration(monkeypatch, "yes\nno\n")[0] == 0
    put(
        config() / "settings.toml",
        "fallbacks = ['z']\n[[daemons]]\nname = 'b'\nroutes = ['ssh://me@b']\n",
    )

    _, told = migration(monkeypatch, "yes\n")

    assert "cleanup deletes for good: daemons.a, backup." in told
    assert not old.exists()


@pytest.mark.parametrize(
    "now",
    [
        pytest.param("details = true\n", id="some"),
        pytest.param("other = 1\n", id="all"),
        pytest.param("details = 'half", id="unreadable"),
    ],
)
def test_settings_that_go_while_the_question_is_open_keep_the_earlier_ones(
    home: Path, monkeypatch: pytest.MonkeyPatch, now: str
) -> None:
    old = put(home / ".hmz/settings.yaml", "details: true\nname: me\n")
    assert migration(monkeypatch, "yes\nno\n")[0] == 0
    said: list[str] = []

    def ask(question: str) -> bool:
        put(config() / "settings.toml", now)
        return "Delete" in question

    migrates(explicit=True, ask=ask, say=said.append)

    told = "\n".join(said)
    assert "no longer has" not in told
    assert old.exists()
    assert f"Kept {str(old)!r}. its verified copy is not all there any more, or" in told


def test_settings_are_not_put_in_place_while_another_program_holds_them(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-CLI-015: one that stopped with them half-written is not written past.

    What it goes on to write would take the place of the converted ones, and the earlier ones
    may be deleted by then.
    """
    old = put(home / ".hmz/settings.yaml", "a: 1\n")
    account = put(home / ".hmz/providers/one/key", "k")
    monkeypatch.setattr("hmz.sdk._internal.settings._PATIENCE", 0.05)
    with Writer(config()) as writer:
        result, told = migration(monkeypatch, "yes\nyes\n")

        assert result == 1
        assert "another program" in told
        assert str(writer.path) in told
        assert "Another Humanize migration" not in told
        assert receipt() == "copying"
        assert not writer.path.exists()
        assert old.exists()
        assert account.exists()

    result, told = migration(monkeypatch, "yes\n")

    assert result == 0
    assert tomllib.loads((config() / "settings.toml").read_text())["a"] == 1
    assert (data() / "providers/one/key").read_text() == "k"
    assert not (home / ".hmz").exists()
    assert not [*config().glob(".hmz-migrate-*"), *data().glob(".hmz-migrate-*")]


class Interface:
    """What opens instead of the terminal interface, which counts how often it did."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.opened = 0
        self._patch = monkeypatch
        monkeypatch.setattr("hmz.cli.opens", self._opens)

    def _opens(self, humanize: object, **said: object) -> int:
        self.opened += 1
        return _opens(humanize, **said)

    def starts(self, answers: str = "") -> tuple[int, str]:
        return migration(self._patch, answers, "tui")


def left_over() -> list[Path]:
    """What a migration makes for its own use, wherever it keeps something."""
    return [
        one
        for root in (config(), data(), state())
        for pattern in (".hmz-migrate-*", ".migration.json.*")
        for one in root.rglob(pattern)
    ]


def test_the_interface_does_not_open_over_settings_still_to_be_put_in_place(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It would make settings of its own there, which no migration replaces.

    Not at the next start either, until a migration has put them there.
    """
    put(home / ".hmz/settings.yaml", "a: 1\n")
    interface = Interface(monkeypatch)
    with monkeypatch.context() as patch, Writer(config()):
        patch.setattr("hmz.sdk._internal.settings._PATIENCE", 0.05)
        result, told = interface.starts("y\n")
    assert result == 1
    assert "another program" in told
    assert receipt() == "copying"

    result, told = interface.starts()

    assert (result, interface.opened) == (1, 0)
    assert "`hmz migrate`" in told
    assert migration(monkeypatch, "no\n")[0] == 0
    assert interface.starts() == (0, "")
    assert interface.opened == 1
    assert tomllib.loads((config() / "settings.toml").read_text())["a"] == 1


def test_the_interface_does_not_open_after_copying_was_interrupted(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(home / ".hmz/settings.yaml", "a: 1\n")
    interface = Interface(monkeypatch)

    def interrupt(*_: object, **__: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("hmz.cli._internal.migration._prepare", interrupt)
        assert interface.starts("y\n")[0] == 130

    result, told = interface.starts()

    assert (result, interface.opened) == (1, 0)
    assert "`hmz migrate`" in told


@pytest.mark.parametrize("declined", [False, True])
@pytest.mark.parametrize("earlier", ["settings.yaml", "providers/one/key"])
def test_the_interface_does_not_open_while_another_migration_has_settings_to_convert(
    home: Path, monkeypatch: pytest.MonkeyPatch, earlier: str, declined: bool
) -> None:
    """Whose user may have declined one before, and think better of it now."""
    put(home / ".hmz" / earlier, "a: 1\n")
    interface = Interface(monkeypatch)
    if declined:
        assert migration(monkeypatch, "n\n")[0] == 0
    monkeypatch.setattr("hmz.cli._internal.migration._PATIENCE", 0.05)
    state().mkdir(parents=True, exist_ok=True)
    with (state() / ".migration.lock").open("w") as at:
        fcntl.flock(at, fcntl.LOCK_EX)
        result, told = interface.starts("y\n")

    opens = earlier != "settings.yaml"
    assert ("nother Humanize migration" in told) == (not (opens and declined))
    assert (result, interface.opened) == ((0, 1) if opens else (1, 0))

    assert interface.starts("n\n")[0] == 0
    assert receipt() == "declined"
    assert interface.opened == 1 + opens


PHASES = ("none", "checked", "found", "declined", "copying", "copied", "cleaned")
#: What a start has: a terminal, one with `CI` set, or a stream that is none.
PLACES = ("terminal", "ci", "stdin", "stderr")


def recorded(phase: str, target: Path) -> None:
    """Writes the record of a migration that has come so far, of the settings alone."""
    if phase == "none":
        return
    old = Path.home() / ".hmz"
    item = {"source": f"{old}/settings.yaml", "target": str(target)}
    items = {
        "copying": [{**item, "action": "settings"}],
        "copied": [{**item, "action": "keep", "reason": "copy_failed"}],
    }
    items["cleaned"] = items["copied"]
    record = {
        "version": 1,
        "phase": "pending" if phase in ("checked", "found") else phase,
        "found": phase == "found",
        "checked_homes": [str(old)],
        "transaction": "0" * 32 if phase in items else "",
        "items": items.get(phase, []),
    }
    put(state() / "migration.json", json.dumps(record)).chmod(0o600)


def starts_in(
    place: str, monkeypatch: pytest.MonkeyPatch, answers: str
) -> tuple[int, str]:
    stderr = io.StringIO() if place == "stderr" else Terminal()
    with monkeypatch.context() as patch:
        if place == "ci":
            patch.setenv("CI", "1")
        stdin = io.StringIO if place == "stdin" else Terminal
        patch.setattr(sys, "stdin", stdin(answers))
        patch.setattr(sys, "stderr", stderr)
        return main(["tui"]), stderr.getvalue()


@pytest.mark.parametrize("there", ["earlier", "both", "neither"])
@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("phase", PHASES)
def test_the_interface_opens_wherever_no_migration_has_settings_to_put_in_place(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
    place: str,
    held: bool,
    there: str,
) -> None:
    """And nowhere else, by how far one has come and whether one is running.

    Args:
      home: The user's.
      monkeypatch: What sets the start.
      phase: How far the recorded one has come.
      place: What the start has.
      held: Whether one is running.
      there: Which settings there are: the earlier ones, those of now too, or neither.
    """
    put(home / ".hmz/providers/one/key", "k")
    if there != "neither":
        put(home / ".hmz/settings.yaml", "a: 1\n")
    if there == "both":
        put(config() / "settings.toml", "b = 1\n")
    recorded(phase, config() / "settings.toml")
    interface = Interface(monkeypatch)
    monkeypatch.setattr("hmz.cli._internal.migration._PATIENCE", 0)
    state().mkdir(parents=True, exist_ok=True)
    with (state() / ".migration.lock").open("w") as at:
        if held:
            fcntl.flock(at, fcntl.LOCK_EX)
        result, told = starts_in(place, monkeypatch, "n\n")

    # What was staged of settings that are gone since is still to be put in place.
    shut = there != "both" and phase == "copying"
    if there == "earlier" and held:
        shut = phase not in ("copied", "cleaned")
    assert (result, interface.opened) == ((1, 0) if shut else (0, 1))
    if shut:
        assert "still to be put in place" in told
        assert "`hmz migrate`" in told
        assert ("unset `CI`" in told) == (place != "terminal")


@pytest.mark.parametrize("place", PLACES)
def test_the_interface_opens_once_a_running_migration_has_put_the_settings_in_place(
    home: Path, monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    """Which goes on to ask of the cleanup, as long as nobody answers."""
    put(home / ".hmz/settings.yaml", "a: 1\n")
    interface = Interface(monkeypatch)
    state().mkdir(parents=True)
    now = [0.0]

    def places(slept: float) -> None:
        now[0] += slept
        put(config() / "settings.toml", "a = 1\n")

    clock = SimpleNamespace(monotonic=lambda: now[0], sleep=places)
    monkeypatch.setattr("hmz.cli._internal.migration.time", clock)
    with (state() / ".migration.lock").open("w") as at:
        fcntl.flock(at, fcntl.LOCK_EX)
        assert starts_in(place, monkeypatch, "")[0] == 0

    assert interface.opened == 1


@pytest.mark.parametrize("released", [False, True])
@pytest.mark.parametrize("phase", ["none", "found", "declined"])
@pytest.mark.parametrize("place", PLACES)
def test_the_interface_stays_shut_where_a_migration_is_agreed_to_as_it_waits(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    place: str,
    phase: str,
    released: bool,
) -> None:
    """Whether that one goes on, or was interrupted and has let the lock go by then."""
    put(home / ".hmz/settings.yaml", "a: 1\n")
    recorded(phase, config() / "settings.toml")
    interface = Interface(monkeypatch)
    state().mkdir(parents=True, exist_ok=True)
    now = [0.0]
    with (state() / ".migration.lock").open("w") as at:
        fcntl.flock(at, fcntl.LOCK_EX)

        def agrees(slept: float) -> None:
            now[0] += slept
            recorded("copying", config() / "settings.toml")
            if released:
                fcntl.flock(at, fcntl.LOCK_UN)

        clock = SimpleNamespace(monotonic=lambda: now[0], sleep=agrees)
        monkeypatch.setattr("hmz.cli._internal.migration.time", clock)
        result, told = starts_in(place, monkeypatch, "")

    assert (result, interface.opened) == (1, 0)
    assert "still to be put in place" in told


#: What stops a migration at a start after the user agreed, by what is patched and how often it
#: goes well before; then whether that start opens the interface, and whether the next one does.
STOPS = {
    "the first save": ("_save", 0, False, True),
    "the save of the copies": ("_save", 1, False, False),
    "the last save": ("_save", 2, True, True),
    "a copy": ("_transform", 0, True, True),
    "the move": ("_publish_one", 0, True, True),
}


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("why", [errno.ENOSPC, errno.EIO, errno.EACCES])
@pytest.mark.parametrize("stop", STOPS)
def test_a_migration_that_fails_once_agreed_to_keeps_the_interface_shut(
    home: Path, monkeypatch: pytest.MonkeyPatch, stop: str, why: int, place: str
) -> None:
    """Unless the settings are in place, or set aside for good and recorded so."""
    settings = put(home / ".hmz/settings.yaml", "a: 1\n")
    interface = Interface(monkeypatch)
    name, well, opens, opens_next = STOPS[stop]
    called: Any = getattr(migration_of, name)
    left = [well]

    def fails(*given: Any) -> None:
        left[0] -= 1
        if left[0] < 0:
            raise OSError(why, os.strerror(why))
        called(*given)

    with monkeypatch.context() as patch:
        patch.setattr(migration_of, name, fails)
        result, told = interface.starts("y\nn\n")

    assert os.strerror(why) in told
    assert (result, interface.opened) == ((0, 1) if opens else (1, 0))
    assert settings.exists()

    result, told = starts_in(place, monkeypatch, "n\n")

    assert result == (0 if opens_next else 1)
    assert interface.opened == opens + opens_next


@pytest.mark.parametrize("place", PLACES)
def test_a_state_directory_that_cannot_be_used_keeps_no_interface_shut(
    home: Path, monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    """Nobody can have agreed to a migration there."""
    put(home / ".hmz/settings.yaml", "a: 1\n")
    interface = Interface(monkeypatch)
    for said in ("", "{"):
        put(state() / "migration.json", said)
        assert starts_in(place, monkeypatch, "y\n")[0] == 0
    (state() / "migration.json").unlink()
    (state() / ".migration.lock").symlink_to(home / "elsewhere")
    assert starts_in(place, monkeypatch, "y\n")[0] == 0
    assert interface.opened == 3


def test_two_interfaces_that_start_at_once_both_open(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one waits for the other to have looked for earlier homes."""
    put(home / ".hmz/settings.yaml", "a: 1\n")
    interface = Interface(monkeypatch)
    state().mkdir(parents=True)
    with (state() / ".migration.lock").open("w") as at:
        fcntl.flock(at, fcntl.LOCK_EX)

        def ends(_: float) -> None:
            fcntl.flock(at, fcntl.LOCK_UN)

        monkeypatch.setattr("hmz.cli._internal.migration.time.sleep", ends)
        result, told = interface.starts("n\n")

    assert (result, interface.opened) == (0, 1)
    assert "Migrate now?" in told


def test_an_interrupted_copy_of_runs_alone_keeps_no_interface_shut(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(home / ".hmz/providers/one/key", "k")
    interface = Interface(monkeypatch)

    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("hmz.cli._internal.migration._prepare", interrupt)
        assert interface.starts("y\n")[0] == 130

    assert interface.starts() == (0, "")
    assert interface.opened == 1


def test_what_a_killed_migration_left_is_taken_away_by_the_next(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Halves of files too, whose names no plan holds."""
    put(home / ".hmz/settings.yaml", "a: 1\n")
    put(home / ".hmz/providers/one/key", "k")
    with monkeypatch.context() as patch:

        def interrupt(*_: object) -> None:
            raise KeyboardInterrupt

        patch.setattr("hmz.cli._internal.migration._publish", interrupt)
        assert migration(patch, "yes\n")[0] == 130
    for one in left_over():
        put(one / ".settings.toml.0123abcd.new", "a = ")
        put(one / "half/key", "k").parent.chmod(0o500)
    put(state() / ".migration.json.0123abcd.new", "{")
    assert len(left_over()) == 3

    assert migration(monkeypatch, "no\n")[0] == 0

    assert not left_over()
    assert (data() / "providers/one/key").read_text() == "k"


@pytest.mark.parametrize("killed", ["", "before it is moved", "once it is moved"])
def test_a_directory_nobody_may_write_in_is_copied_as_it_is(
    home: Path, monkeypatch: pytest.MonkeyPatch, killed: str
) -> None:
    kept = put(home / ".hmz/ai/one", "1").parent
    kept.chmod(0o555)
    renames = os.rename

    def interrupt(*given: Any, **more: Any) -> None:
        if killed == "once it is moved":
            renames(*given, **more)
        raise KeyboardInterrupt

    try:
        if killed:
            with monkeypatch.context() as patch:
                patch.setattr(os, "rename", interrupt)
                assert migration(patch, "yes\n")[0] == 130
        assert migration(monkeypatch, "no\n" if killed else "yes\nno\n")[0] == 0
        assert (data() / "ai/one").read_text() == "1"
        assert (data() / "ai").stat().st_mode & 0o777 == 0o555
        assert not left_over()
    finally:
        kept.chmod(0o755)
        (data() / "ai").chmod(0o755)


def test_a_chat_among_the_epics_that_nobody_may_write_in_is_copied(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    began = {"event": "began", "kind": "chat", "workspace": str(home)}
    name = "20260101T000000.000Z-123abc"
    kept = put(home / ".hmz/epics/w" / name / epic.JOURNAL, json.dumps(began)).parent
    kept.chmod(0o555)
    copied = data() / "chats/w" / name
    try:
        assert migration(monkeypatch, "yes\nno\n")[0] == 0
        assert (copied / epic.CHATTED).is_file()
        assert copied.stat().st_mode & 0o777 == 0o555
    finally:
        kept.chmod(0o755)
        copied.chmod(0o755)


@pytest.mark.parametrize("instead", ["link", "file"])
def test_what_stands_where_an_original_was_gives_its_copy_no_mode(
    home: Path, monkeypatch: pytest.MonkeyPatch, instead: str
) -> None:
    kept = put(home / ".hmz/providers/one", "1").parent
    kept.chmod(0o700)
    with monkeypatch.context() as patch:

        def interrupt(*_: object) -> None:
            raise KeyboardInterrupt

        patch.setattr(migration_of, "_publish", interrupt)
        assert migration(patch, "yes\n")[0] == 130
    kept.rename(home / "elsewhere")
    if instead == "link":
        kept.symlink_to(home / "elsewhere")
    else:
        put(kept, "").chmod(0o600)

    assert migration(monkeypatch, "no\n")[0] == 0

    assert (data() / "providers").stat().st_mode & 0o7777 == 0o700


@pytest.mark.parametrize("within", ["ai", "ai/deep", "."])
def test_an_original_that_cannot_be_deleted_stays_whole_and_is_not_offered(
    home: Path, monkeypatch: pytest.MonkeyPatch, within: str
) -> None:
    """Another one that can be is, and the directory that prevents it is named."""
    old = home / ".hmz"
    put(old / "ai/deep/one", "1")
    put(old / "ai/two", "2")
    history = put(home / ".cache/humanize/litellm/one", "past\n")
    closed = old / within
    closed.chmod(0o555)
    try:
        assert migration(monkeypatch, "yes\nno\n")[0] == 0
        result, told = migration(monkeypatch, "yes\n")

        assert result == 0
        offered = told[told.index("can be removed:") : told.index("Cleanup also")]
        assert str(old / "ai") not in offered
        assert str(history.parent) in offered
        assert f"nobody may write in {str(closed)!r}" in told
        assert "by hand" in told
        assert (old / "ai/deep/one").read_text() == "1"
        assert (old / "ai/two").read_text() == "2"
        assert closed.stat().st_mode & 0o777 == 0o555
        assert not history.exists()
        assert "Migration complete" not in told
        assert receipt() == "copied"
    finally:
        for one in (
            old / "ai/deep",
            old / "ai",
            old,
            data() / "ai",
            data() / "ai/deep",
        ):
            one.chmod(0o755)


def test_an_original_that_can_be_deleted_later_is_offered_then(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where it is only the directory it is in that nobody may write in, as on a read-only mount."""
    old = home / ".hmz"
    account = put(old / "providers/one", "1")
    old.chmod(0o555)
    try:
        for answers in ("yes\n", "", "yes\n"):
            result, told = migration(monkeypatch, answers)
            assert result == 0
            assert "Delete these earlier paths?" not in told
            assert "Migration complete" not in told
            assert told.index("Stop the earlier release") < told.index("by hand")
            assert f"nobody may write in {str(old)!r}" in told
            assert receipt() == "copied"
            assert account.read_text() == "1"
    finally:
        old.chmod(0o755)

    result, told = migration(monkeypatch, "yes\n")

    assert result == 0
    assert "Delete these earlier paths?" in told
    assert "Migration complete" in told
    assert not old.exists()
    assert (data() / "providers/one").read_text() == "1"
    assert receipt() == "cleaned"


def test_earlier_settings_that_cannot_be_deleted_are_offered_later_though_some_are_gone_since(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And those are named before the advice to delete the earlier ones by hand."""
    settings = put(home / ".hmz/settings.yaml", "a: 1\nb: 2\n")
    settings.parent.chmod(0o555)
    try:
        assert migration(monkeypatch, "yes\n")[0] == 0
        put(config() / "settings.toml", "a = 1\n")
        _, told = migration(monkeypatch, "")
    finally:
        settings.parent.chmod(0o755)
    assert told.index("deletes for good: b.") < told.index("by hand")
    assert receipt() == "copied"

    _, told = migration(monkeypatch, "yes\n")

    assert "deletes for good: b." in told
    assert not settings.exists()
    assert receipt() == "cleaned"


def test_an_original_deleted_by_hand_ends_the_migration(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = home / ".hmz"
    put(old / "providers/one", "1")
    old.chmod(0o555)
    try:
        assert migration(monkeypatch, "yes\n")[0] == 0
    finally:
        old.chmod(0o755)
    shutil.rmtree(old)

    result, told = migration(monkeypatch, "")

    assert result == 0
    assert "Migration complete" in told
    assert receipt() == "cleaned"


@pytest.mark.parametrize("since", ["copy gone", "original changed"])
def test_an_original_that_holds_what_no_copy_does_is_not_said_to_be_deleted_by_hand(
    home: Path, monkeypatch: pytest.MonkeyPatch, since: str
) -> None:
    kept = put(home / ".hmz/ai/deep/one", "1").parent
    put(home / ".hmz/history.jsonl", "past\n")
    kept.chmod(0o555)
    copied = data() / "ai"
    try:
        assert migration(monkeypatch, "yes\nno\n")[0] == 0
        if since == "copy gone":
            copied.rename(home / "elsewhere")
        else:
            put(kept.parent / "two", "2")
        _, told = migration(monkeypatch, "yes\n")
    finally:
        kept.chmod(0o755)
        for one in (copied / "deep", home / "elsewhere/deep"):
            if one.exists():
                one.chmod(0o755)

    assert (kept / "one").read_text() == "1"
    assert "by hand" not in told
    assert ("not all there any more" in told) == (since == "copy gone")
    assert ("changed since it was verified" in told) != (since == "copy gone")


@pytest.mark.parametrize("some", [False, True])
def test_a_deletion_that_fails_says_whether_some_of_the_original_is_gone(
    home: Path, monkeypatch: pytest.MonkeyPatch, some: bool
) -> None:
    kept = put(home / ".hmz/providers/one", "1").parent
    put(kept / "two", "2")

    def fails(*_: object, **__: object) -> None:
        if some:
            (kept / "one").unlink()
        raise OSError(errno.EIO, "Input/output error")

    assert migration(monkeypatch, "yes\nno\n")[0] == 0
    with monkeypatch.context() as patch:
        patch.setattr(shutil, "rmtree", fails)
        _, told = migration(patch, "yes\n")

    assert ("original partly removed" in told) == some
    assert ("source could not be removed" in told) != some


@pytest.mark.parametrize("named", ["..", "sub/..", "link/.."])
def test_an_earlier_home_named_by_the_directory_above_is_found(
    home: Path, monkeypatch: pytest.MonkeyPatch, named: str
) -> None:
    """A link is followed first, as the system does."""
    old = home / "earlier"
    put(old / "providers/one/key", "k")
    (old / "sub").mkdir()
    (home / "here").mkdir()
    (home / "here/link").symlink_to(old / "sub")
    monkeypatch.chdir({"..": old / "sub", "sub/..": old}.get(named, home / "here"))
    monkeypatch.setenv("HUMANIZE_HOME", named)

    assert migration(monkeypatch, "yes\nno\n")[0] == 0

    assert (data() / "providers/one/key").read_text() == "k"


@pytest.mark.parametrize("at", ["epics/w", "epics", ".hmz"])
def test_directories_that_an_interrupted_cleanup_emptied_go_with_the_next(
    home: Path, monkeypatch: pytest.MonkeyPatch, at: str
) -> None:
    began = {"event": "began", "kind": "flow", "flow": "f", "workspace": str(home)}
    name = "20260101T000000.000Z-123abc"
    put(home / ".hmz/epics/w" / name / epic.JOURNAL, json.dumps(began) + "\n")
    assert migration(monkeypatch, "yes\nno\n")[0] == 0
    removes = os.rmdir

    def interrupt(path: str, *, dir_fd: int | None = None) -> None:
        if path == Path(at).name:
            raise KeyboardInterrupt
        removes(path, dir_fd=dir_fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "rmdir", interrupt)
        assert migration(patch, "yes\n")[0] == 130
    assert (home / ".hmz").exists()

    assert migration(monkeypatch, "yes\n")[0] == 0

    assert not (home / ".hmz").exists()
    assert receipt() == "cleaned"


def test_settings_are_converted_where_the_file_system_has_no_locks(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(home / ".hmz/settings.yaml", "a: 1\n")
    taken = fcntl.flock
    lock = config() / ".settings.toml.lock"

    def refuses(fd: int, how: int) -> None:
        if lock.exists() and os.fstat(fd).st_ino == lock.stat().st_ino:
            raise OSError(errno.ENOLCK, "no locks")
        taken(fd, how)

    monkeypatch.setattr(fcntl, "flock", refuses)

    assert migration(monkeypatch, "yes\nno\n")[0] == 0

    assert (config() / "settings.toml").exists()


def test_declining_the_automatic_offer_gives_one_hint(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = put(home / ".hmz/settings.yaml", "a: 1\n")
    monkeypatch.setattr("hmz.cli.opens", _opens)
    with monkeypatch.context() as patch:
        stderr = Terminal()
        patch.setattr(sys, "stdin", Terminal("n\n"))
        patch.setattr(sys, "stderr", stderr)
        assert main(["tui"]) == 0
        assert stderr.getvalue().count("Run `hmz migrate`") == 1
        assert receipt() == "declined"
        stderr.seek(0)
        stderr.truncate()
        assert main(["tui"]) == 0
        assert stderr.getvalue() == ""
    assert old.is_file()
    assert not (config() / "settings.toml").exists()

    result, told = migration(monkeypatch, "y\nn\n")
    assert result == 0
    assert "Migrate now?" in told
    assert receipt() == "copied"


@pytest.mark.parametrize("conflict", [False, True])
def test_interrupt_keeps_a_verified_file_staged_until_copy_resumes(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    conflict: bool,
) -> None:
    old = home / ".hmz"
    put(old / "history.jsonl", "past\n")
    first = put(old / "providers/a/one", "first")
    second = put(old / "providers/a/two", "second")
    writes = files.write_whole

    def interrupt(
        at: Path, said: str | bytes | Iterable[bytes], *, mode: int | None = None
    ) -> None:
        if at.name == second.name:
            raise KeyboardInterrupt
        writes(at, said, mode=mode)

    with monkeypatch.context() as patch:
        patch.setattr(files, "write_whole", interrupt)
        result, told = migration(patch, "y\n")
    assert result == 130
    assert "Migration interrupted" in told
    assert receipt() == "copying"
    assert not (data() / "providers").exists()
    staged = next(data().glob(".hmz-migrate-*/providers/a/one"))
    held = staged.stat().st_ino
    if conflict:
        put(data() / "providers/current", "current")

    result, told = migration(monkeypatch, "n\n")

    assert result == 0
    assert "Migration record: copying" in told
    assert receipt() == "copied"
    copied = data() / "providers/a"
    if conflict:
        assert "already exists" in told
        assert (data() / "providers/current").read_text() == "current"
        assert not copied.exists()
    else:
        assert (copied / first.name).stat().st_ino == held
        assert (copied / second.name).read_text() == second.read_text()
        assert not (data() / "providers").is_symlink()
    assert first.is_file()
    assert (state() / "history.jsonl").read_text() == "past\n"


def test_destination_appearing_after_publication_was_interrupted(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = home / ".hmz"
    put(old / "ai/notes", "earlier notes")
    put(old / "history.jsonl", "past\n")
    providers = put(old / "providers/account", "earlier account")
    put(old / "web-port", "8000")
    link = os.link

    def interrupt(
        src: str,
        dst: str,
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> None:
        if dst == "history.jsonl":
            raise KeyboardInterrupt
        link(
            src,
            dst,
            src_dir_fd=src_dir_fd,
            dst_dir_fd=dst_dir_fd,
            follow_symlinks=follow_symlinks,
        )

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", interrupt)
        assert migration(patch, "y\n")[0] == 130

    assert receipt() == "copying"
    published = data() / "ai"
    inode = published.stat().st_ino
    assert not (data() / "providers").exists()
    current = put(data() / "providers/current", "current account")

    result, told = migration(monkeypatch, "n\n")

    assert result == 0
    assert receipt() == "copied"
    assert "already exists" in told
    assert published.stat().st_ino == inode
    assert (published / "notes").read_text() == "earlier notes"
    assert current.read_text() == "current account"
    assert providers.read_text() == "earlier account"
    assert not (current.parent / providers.name).exists()
    assert (state() / "history.jsonl").read_text() == "past\n"
    assert (state() / "web-port").read_text() == "8000"


def test_noninteractive_migrate_reports_once_and_never_takes_piped_consent(
    home: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = put(home / ".hmz/settings.yaml", "a: 1\n")
    monkeypatch.setattr(sys, "stdin", io.StringIO("yes\nyes\n"))
    assert main(["migrate"]) == 0
    seen = capsys.readouterr()
    assert seen.out == ""
    assert "Earlier Humanize paths" in seen.err
    assert "Migrate now?" not in seen.err
    assert receipt() == "pending"
    assert main(["migrate"]) == 0
    assert capsys.readouterr().err == "Migration record: pending.\n"
    assert old.exists()
    assert not (config() / "settings.toml").exists()


def test_migrate_with_nobody_to_ask_cannot_go_on_while_another_holds_the_lock(
    home: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    put(home / ".hmz/settings.yaml", "a: 1\n")
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    monkeypatch.setattr("hmz.cli.opens", _opens)
    lock = state() / ".migration.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert main(["migrate"]) == 1
        assert capsys.readouterr().err == (
            "hmz migrate: Another Humanize migration is running.\n"
        )
        # The one that is running has settings to convert, whose place an interface would take.
        assert main(["tui"]) == 1
        assert "unset `CI`" in capsys.readouterr().err
    # Once a check has been written down, status is still not read past the lock, nor is a
    # receipt that cannot be read.
    assert main(["migrate"]) == 0
    assert receipt() == "pending"
    capsys.readouterr()
    written = state() / "migration.json"
    for kept in (written.read_text(), ""):
        written.write_text(kept)
        with lock.open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            assert main(["migrate"]) == 1
            assert capsys.readouterr().err == (
                "hmz migrate: Another Humanize migration is running.\n"
            )


def test_migrate_with_nobody_to_ask_that_cannot_take_the_lock_says_so(
    home: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    put(home / ".hmz/settings.yaml", "a: 1\n")
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    monkeypatch.setattr("hmz.cli.opens", _opens)
    assert main(["migrate"]) == 0
    assert receipt() == "pending"
    capsys.readouterr()
    # A lock nobody can open, whoever runs this: a directory in its place.
    lock = state() / ".migration.lock"
    lock.unlink()
    lock.mkdir()

    assert main(["migrate"]) == 1
    told = capsys.readouterr().err
    assert told.startswith("hmz migrate: ")
    assert told.endswith("Run `hmz migrate` to continue later.\n")
    # Nothing is asked of the lock before the interface where the check is written down.
    assert main(["tui"]) == 0
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("terminal", [False, True])
def test_paths_the_plan_keeps_do_not_trigger_migration(
    home: Path, monkeypatch: pytest.MonkeyPatch, terminal: bool
) -> None:
    workspace = put(
        Path(tempfile.gettempdir()) / f"humanize-{os.getuid()}/nofolder/old/edits",
        "working files",
    )
    old = put(home / ".hmz/history.jsonl", "old prompt\n")
    current = put(state() / "history.jsonl", "current prompt\n")
    tty = Terminal()
    monkeypatch.setattr(
        sys, "stdin", Terminal("yes\n") if terminal else io.StringIO("yes\n")
    )
    monkeypatch.setattr(sys, "stderr", tty)
    monkeypatch.setattr("hmz.cli.opens", _opens)

    assert main(["tui"] if terminal else ["migrate"]) == 0

    assert tty.getvalue() == ("" if terminal else "Migration record: pending.\n")
    assert not json.loads((state() / "migration.json").read_text()).get("found", False)
    assert workspace.read_text() == "working files"
    assert old.read_text() == "old prompt\n"
    assert current.read_text() == "current prompt\n"


def test_empty_fence_reservations_do_not_offer_a_migration(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    old = home / "earlier"
    monkeypatch.setenv("HUMANIZE_HOME", str(old))
    legacy = home / ".cache/humanize"
    for path in (old, home / ".hmz", legacy / "litellm", legacy / "shadows"):
        path.mkdir(parents=True)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert main(["migrate"]) == 0
    assert "Earlier Humanize paths" not in capsys.readouterr().err
    assert migration(monkeypatch, "yes\nyes\n")[0] == 0
    assert not (state() / "litellm").exists()
    assert (legacy / "shadows").is_dir()


def test_no_earlier_paths_are_checked_once(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert main(["migrate"]) == 0
    assert receipt() == "pending"
    capsys.readouterr()

    # Normal startup uses the completed check. An explicit invocation can discover
    # paths that became visible since then.
    put(home / ".hmz/settings.yaml", "a: 1\n")
    monkeypatch.setattr("hmz.cli.opens", _opens)
    with monkeypatch.context() as patch:
        tty = Terminal()
        patch.setattr(sys, "stdin", Terminal("yes\n"))
        patch.setattr(sys, "stderr", tty)
        assert main(["tui"]) == 0
        assert tty.getvalue() == ""
    assert not (config() / "settings.toml").exists()


@pytest.mark.parametrize("notice_first", [False, True])
def test_a_new_humanize_home_reopens_the_automatic_check(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    notice_first: bool,
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("yes\n"))
    assert main(["migrate"]) == 0
    assert "Earlier Humanize paths" not in capsys.readouterr().err

    old = home / "earlier"
    provider = put(old / "providers/local/account", "kept")
    monkeypatch.chdir(home)
    monkeypatch.setenv("HUMANIZE_HOME", "earlier")
    if notice_first:
        assert main(["migrate"]) == 0
        told = capsys.readouterr().err
        assert "Earlier Humanize paths were found" in told
        assert "Migrate now?" not in told
        assert main(["migrate"]) == 0
        assert capsys.readouterr().err == "Migration record: pending.\n"
        assert not (data() / "providers").exists()

    monkeypatch.setattr("hmz.cli.opens", _opens)
    with monkeypatch.context() as patch:
        tty = Terminal()
        patch.setattr(sys, "stdin", Terminal("yes\nno\n"))
        patch.setattr(sys, "stderr", tty)
        assert main(["tui"]) == 0

    assert str(old / "providers") in tty.getvalue()
    assert "Migrate now?" in tty.getvalue()
    assert receipt() == "copied"
    assert (data() / "providers/local/account").read_text() == provider.read_text()


def test_invalid_settings_and_unreadable_kept_tree_leave_other_files_eligible(
    home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = put(home / ".hmz/settings.yaml", "unclosed: [")
    locked = home / ".hmz/envs/locked"
    locked.mkdir(parents=True)
    old_cache = tmp_path / "cache"
    session = put(old_cache / "humanize/litellm/sessions/example", "session")
    (home / ".cache").symlink_to(old_cache, target_is_directory=True)
    locked.chmod(0)
    try:
        result, said = migration(monkeypatch, "yes\nyes\n")
    finally:
        locked.chmod(0o700)

    assert result == 0
    assert receipt() == "cleaned"
    assert "settings could not be converted" in said
    assert "worktrees and machine-specific environments" in said
    assert settings.exists()
    assert locked.exists()
    assert (state() / "litellm/sessions/example").read_text() == "session"
    assert not session.exists()
    assert not (old_cache / "humanize").exists()


def test_cleanup_accepts_a_destination_the_current_release_changed(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = put(home / ".hmz/history.jsonl", "old prompt\n")
    assert migration(monkeypatch, "yes\nno\n")[0] == 0
    current = state() / original.name
    with current.open("a") as writing:
        writing.write("new prompt\n")

    assert migration(monkeypatch, "yes\n")[0] == 0

    assert receipt() == "cleaned"
    assert not original.exists()
    assert current.read_text() == "old prompt\nnew prompt\n"


def test_interrupted_cleanup_reports_removed_originals_and_the_remainder(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = home / ".hmz"
    history = put(old / "history.jsonl", "past\n")
    first = put(old / "providers/first", "first")
    second = put(old / "providers/second", "second")
    assert migration(monkeypatch, "yes\nno\n")[0] == 0

    def interrupt(path: str, *, dir_fd: int | None = None) -> None:
        assert dir_fd is not None
        assert path == "providers"
        first.unlink()
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "rmtree", interrupt)
        assert migration(patch, "yes\n")[0] == 130

    assert receipt() == "copied"
    assert not history.exists()
    assert not first.exists()
    assert second.exists()

    result, told = migration(monkeypatch, "yes\n")

    assert result == 0
    assert "original partly removed. Delete the remainder by hand" in told
    assert "source changed since it was verified" not in told
    assert receipt() == "cleaned"
    assert second.exists()
    assert (data() / "providers/first").read_text() == "first"

    _, status = migration(monkeypatch, "")
    assert (
        f"{str(history)!r} -> {str(state() / history.name)!r} - original removed"
        in status
    )


def _historical(copied: Path) -> bool:
    """Whether a record says migration copied it as history."""
    return any(one["event"] == "migrated" for one in epic.lines(copied))


def test_copied_flow_with_an_existing_project_cannot_resume(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = home / "project"
    workspace.mkdir()
    workspace_runs = epic.under(workspace)
    name = "20260101T000000.000Z-123abc"
    old = home / ".hmz/epics" / workspace_runs.name / name
    began = {
        "event": "began",
        "kind": "flow",
        "flow": "sample",
        "workspace": str(workspace),
    }
    ended = {"event": "ended", "how": "stopped"}
    put(old / epic.JOURNAL, json.dumps(began) + "\n" + json.dumps(ended) + "\n").chmod(
        0o400
    )
    journal = put(
        old / epic.RESUME,
        '{"t":"journal","v":1}\n'
        '{"t":"call","id":1,"parent":0,"digest":"d","seq":0,"ref":"sample"}\n',
    )
    work = put(home / ".hmz/envs/project/clones/sample/work", "edited in the old run")
    # The same record, written here rather than copied, is one a run picks up.
    own = workspace_runs / name.replace("123abc", "456def")
    shutil.copytree(old, own)
    assert Hmz(workspace).epics.picks_up(own.name)
    shutil.rmtree(own)

    result, told = migration(monkeypatch, "yes\nno\n")

    assert result == 0
    assert "1 run," in told
    copied = workspace_runs / name
    assert (copied / epic.JOURNAL).stat().st_mode & 0o777 == 0o400
    assert (copied / epic.RESUME).read_text() == journal.read_text()
    assert work.read_text() == "edited in the old run"
    assert _historical(copied)
    kept = Hmz(workspace).epics
    assert "copied as history" in kept.foreign(copied.name)
    assert not kept.picks_up(copied.name)


@pytest.mark.parametrize("retained", [False, True])
def test_legacy_chat_is_copied_as_history_without_exposing_the_old_workdir(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    retained: bool,
) -> None:
    workspace = home / "project"
    workspace.mkdir()
    old = epic.under(workspace) / "20260101T000000.000Z-123abc"
    began = {
        "event": "began",
        "kind": "chat",
        "task": "old words",
        "workspace": str(workspace),
        "workdir": str(home / ".hmz/envs/old-tree" if retained else workspace),
    }
    record = put(old / epic.JOURNAL, json.dumps(began) + "\n")

    result, told = migration(monkeypatch, "y\nn\n")

    assert result == 0
    assert "copy chats" in told
    assert record.is_file()
    (copied,) = epic.chats(workspace)
    assert copied.name == old.name
    ran = epic.read(copied)
    assert ran is not None
    assert ran.task == "old words"
    assert _historical(copied) == retained
