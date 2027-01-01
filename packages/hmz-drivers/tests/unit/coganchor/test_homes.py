"""A CLI's virtual home: copies of what it rewrites, links to the rest, the flow's skills beside."""

from __future__ import annotations

import errno
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor._internal.places import machine
from hmz.coganchor.backends import named
from hmz.coganchor.homes import (
    Home,
    Virtual,
    asked,
    build,
    homing,
    merged,
    merger,
    virtual,
)
from hmz.coganchor.owned import Edits

if TYPE_CHECKING:
    from collections.abc import Callable

CLAUDE = Virtual(
    variable="CLAUDE_CONFIG_DIR",
    default=".claude",
    rewrites=(".claude.json", "settings.json"),
    outside=((".claude.json", ".claude.json"),),
    lodges="skills",
    secures="CLAUDE_SECURESTORAGE_CONFIG_DIR",
    made=("projects", "history.jsonl"),
)


def _user(tmp_path: Path) -> Path:
    """A user's own home with a Claude in it: settings, a sign-in, a skill, a conversation."""
    home = tmp_path / "user"
    real = home / ".claude"
    (real / "skills" / "mine").mkdir(parents=True)
    (real / "skills" / "mine" / "SKILL.md").write_text("theirs\n")
    (real / "skills" / "review").mkdir()
    (real / "skills" / "review" / "SKILL.md").write_text("their review\n")
    (real / "settings.json").write_text('{"theirs": true}\n')
    (real / ".credentials.json").write_text("token\n")
    (real / ".claude.json").write_text('{"inside": true}\n')
    (home / ".claude.json").write_text('{"outside": true}\n')
    return home


@merger
def _settled(
    home: Path,
    said: dict[str, Any],
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> None:
    """A driver's merge: what it says, over the copy of the user's `settings.json`."""
    del readable, writable
    at = home / "settings.json"
    at.write_text(json.dumps(json.loads(at.read_text()) | said))


@merger
def _owned(
    home: Path,
    said: None,
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> None:
    """A driver's merge putting a directory of its own where the user's is linked."""
    del said, readable, writable
    (home / "agents").unlink()
    (home / "agents").mkdir()
    (home / "agents" / "ours.md").write_text("ours\n")


def _flow(tmp_path: Path) -> Path:
    skill = tmp_path / "flow" / "review"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("the flow's review\n")
    return skill


def test_a_home_copies_what_the_cli_rewrites_and_links_the_rest(tmp_path: Path) -> None:
    user = _user(tmp_path)
    home = build(CLAUDE, {"HOME": str(user)}, under=tmp_path)
    real = user / ".claude"

    assert home.real == real
    assert home.at.parent == tmp_path.resolve()
    settings = home.at / "settings.json"
    assert not settings.is_symlink()
    settings.write_text("rewritten\n")
    assert (real / "settings.json").read_text() == '{"theirs": true}\n'
    # Kept outside the home while the variable is unset, and copied from there.
    assert (home.at / ".claude.json").read_text() == '{"outside": true}\n'
    assert (home.at / ".credentials.json").is_symlink()
    assert (home.at / ".credentials.json").resolve() == real / ".credentials.json"
    # Where conversations go is made in the user's home, so what is written there stays.
    assert (real / "projects").is_dir()
    assert (home.at / "projects").resolve() == real / "projects"
    assert (home.at / "history.jsonl").is_symlink()
    (home.at / "history.jsonl").write_text("said\n")
    assert (real / "history.jsonl").read_text() == "said\n"


def test_the_flows_skills_go_beside_the_users_own(tmp_path: Path) -> None:
    user = _user(tmp_path)
    skill = _flow(tmp_path)
    spec = Virtual(
        variable="CLAUDE_CONFIG_DIR",
        default=".claude",
        lodges="skills",
        skills=(("review", str(skill)),),
    )

    home = build(spec, {"HOME": str(user)}, under=tmp_path)

    skills = home.at / "skills"
    assert sorted(one.name for one in skills.iterdir()) == ["mine", "review"]
    assert (skills / "mine" / "SKILL.md").read_text() == "theirs\n"
    assert (skills / "review" / "SKILL.md").read_text() == "the flow's review\n"
    assert (user / ".claude" / "skills" / "review" / "SKILL.md").read_text() == (
        "their review\n"
    )


def test_a_home_variable_the_user_set_is_the_home_and_keeps_the_sign_in(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    real = user / ".claude"
    said = {"HOME": str(user), "CLAUDE_CONFIG_DIR": str(real)}

    home = build(CLAUDE, said, under=tmp_path)

    assert (home.at / ".claude.json").read_text() == '{"inside": true}\n'
    assert home.environ(said) == {
        "HOME": str(user),
        "CLAUDE_CONFIG_DIR": str(home.at),
        "CLAUDE_SECURESTORAGE_CONFIG_DIR": str(real),
    }
    unset = build(CLAUDE, {"HOME": str(user)}, under=tmp_path)
    assert dict(unset.sets)["CLAUDE_SECURESTORAGE_CONFIG_DIR"] == ""


def test_a_sign_in_place_the_user_named_is_left_as_they_named_it(
    tmp_path: Path,
) -> None:
    said = {"HOME": str(_user(tmp_path)), "CLAUDE_SECURESTORAGE_CONFIG_DIR": "/x"}

    home = build(CLAUDE, said, under=tmp_path)

    assert home.environ(said)["CLAUDE_SECURESTORAGE_CONFIG_DIR"] == "/x"


def test_a_copy_is_made_of_what_a_provider_answers_the_path_with(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    account = tmp_path / "account.json"
    account.write_text('{"account": true}\n')
    outside = str(user / ".claude.json")

    home = build(
        CLAUDE,
        {"HOME": str(user)},
        under=tmp_path,
        answered=lambda path: str(account) if path == outside else None,
    )

    assert (home.at / ".claude.json").read_text() == '{"account": true}\n'


def test_dropping_a_home_leaves_the_users_own_whole(tmp_path: Path) -> None:
    user = _user(tmp_path)
    home = build(CLAUDE, {"HOME": str(user)}, under=tmp_path)

    home.drop()

    assert not home.at.exists()
    assert (user / ".claude" / ".credentials.json").read_text() == "token\n"
    assert (user / ".claude" / "skills" / "mine" / "SKILL.md").exists()


def test_private_names_are_neither_linked_nor_made(tmp_path: Path) -> None:
    user = _user(tmp_path)
    (user / ".claude" / "sessions").mkdir()
    spec = Virtual(variable="CLAUDE_CONFIG_DIR", default=".claude", private=("sess*",))

    home = build(spec, {"HOME": str(user)}, under=tmp_path)

    assert not (home.at / "sessions").exists()
    assert (home.at / "settings.json").is_symlink()


def test_a_supervisors_paths_are_said_under_the_home_too(tmp_path: Path) -> None:
    real = tmp_path / "real"
    home = Home(
        at=tmp_path / "virtual",
        real=real,
        sets=(),
        rewrites=(".claude.json",),
    )

    spelled = home.spelled(
        [
            (f"{real}/projects", "/kept/projects"),
            (f"{real}/.claude.json", "/account/.claude.json"),
            ("/elsewhere/x", "/y"),
        ]
    )

    assert spelled == (
        (f"{real}/projects", "/kept/projects"),
        (f"{real}/.claude.json", "/account/.claude.json"),
        ("/elsewhere/x", "/y"),
        (f"{tmp_path}/virtual/projects", "/kept/projects"),
    )


def test_a_virtual_home_reads_back_as_itself() -> None:
    spec = Virtual(
        variable="CODEX_HOME",
        default=".codex",
        rewrites=("config.toml",),
        outside=(("config.toml", ".codex.toml"),),
        lodges="skills",
        private=("state_*.sqlite*",),
        made=("sessions",),
        skills=(("review", "/flow/review"),),
        merges=(merged(_settled, {"effort": "high"}),),
        records=(("state_*.sqlite", "threads", "rollout_path"),),
        keeps="/epic/sessions/codex",
    )

    assert Virtual.loads(spec.dumps()) == spec


@pytest.mark.parametrize(
    ("variable", "rewrites", "skills"),
    [
        ("", (), ()),
        ("A-B", (), ()),
        ("X", ("../out",), ()),
        ("X", (), (("/abs", "/flow"),)),
    ],
)
def test_a_virtual_home_naming_outside_itself_is_refused(
    variable: str, rewrites: tuple[str, ...], skills: tuple[tuple[str, str], ...]
) -> None:
    with pytest.raises(ValueError, match=r"unsupported|needs"):
        Virtual(variable=variable, default=".x", rewrites=rewrites, skills=skills)
    with pytest.raises(ValueError, match="not a virtual home"):
        Virtual.loads("{}")


def test_qwen_grok_pi_and_omp_are_started_in_one_with_their_skills_lodged(
    tmp_path: Path,
) -> None:
    skills = [("review", str(tmp_path))]
    rewritten = {
        "qwen": ("settings.json",),
        "grok": ("config.toml",),
        "pi": ("models.json", "settings.json"),
        "omp": (),
    }
    for cli, rewrites in rewritten.items():
        profile = named(cli)
        assert profile is not None
        made = virtual(profile, skills)
        assert made is not None
        assert made.rewrites == rewrites
        assert made.lodges == "skills"
        assert made.skills == (("review", str(tmp_path)),)


def test_claude_and_codex_are_started_in_one_and_others_are_not(
    tmp_path: Path,
) -> None:
    claude, codex, litellm = named("claude"), named("codex"), named("litellm")
    assert claude is not None
    assert codex is not None
    assert litellm is not None
    skills = [("review", str(tmp_path))]

    made = virtual(claude, skills)
    assert made is not None
    assert made.variable == "CLAUDE_CONFIG_DIR"
    assert ".claude.json" in made.rewrites
    assert made.secures == "CLAUDE_SECURESTORAGE_CONFIG_DIR"
    assert made.skills == (("review", str(tmp_path)),)
    assert "projects" in made.made
    linked = virtual(codex, skills)
    assert linked is not None
    assert linked.records == (("state_*.sqlite", "threads", "rollout_path"),)
    held = virtual(codex, skills, private=True)
    assert held is not None
    assert held.rewrites == ("config.toml",)
    assert "state_*.sqlite*" in held.private
    assert held.made == ()
    # Its databases are the home's own, brought back with what they name.
    assert held.records == ()
    assert virtual(litellm, skills) is None


def test_a_home_that_cannot_be_built_leaves_nothing(tmp_path: Path) -> None:
    user = _user(tmp_path)
    (user / ".claude" / "settings.json").chmod(0)
    if os.access(user / ".claude" / "settings.json", os.R_OK):
        pytest.skip("this user reads everything")
    under = tmp_path / "homes"
    under.mkdir()

    with pytest.raises(OSError, match="ermission"):
        build(CLAUDE, {"HOME": str(user)}, under=under)

    assert list(under.iterdir()) == []


def test_what_the_cli_made_for_the_user_to_keep_is_moved_home_as_it_goes(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    (user / ".claude" / "state_1.sqlite").write_text("theirs\n")
    spec = Virtual(
        variable="CLAUDE_CONFIG_DIR", default=".claude", kept=("state_*.sqlite*",)
    )
    home = build(spec, {"HOME": str(user)}, under=tmp_path)
    (home.at / "state_2.sqlite").write_text("new\n")
    (home.at / "scratch.txt").write_text("the CLI's own\n")

    home.drop()

    assert (user / ".claude" / "state_2.sqlite").read_text() == "new\n"
    assert (user / ".claude" / "state_1.sqlite").read_text() == "theirs\n"
    assert not (user / ".claude" / "scratch.txt").exists()


def test_a_directory_the_cli_rewrites_starts_empty(tmp_path: Path) -> None:
    user = _user(tmp_path)
    (user / ".claude" / "backups").mkdir()
    (user / ".claude" / "backups" / "old.json").write_text("theirs\n")
    spec = Virtual(
        variable="CLAUDE_CONFIG_DIR", default=".claude", rewrites=("backups",)
    )

    home = build(spec, {"HOME": str(user)}, under=tmp_path)

    assert (home.at / "backups").is_dir()
    assert not (home.at / "backups").is_symlink()
    assert list((home.at / "backups").iterdir()) == []


def test_a_projected_account_has_none_of_the_users_credentials_beside_it() -> None:
    claude = named("claude")
    assert claude is not None

    held = virtual(claude, private=True)

    assert held is not None
    assert ".credentials.json" in held.private
    assert ".claude.json" in held.private
    assert ".claude.json" not in held.rewrites
    assert held.kept == ()


def test_a_home_only_a_flag_moves_is_named_on_the_command_line(tmp_path: Path) -> None:
    user = tmp_path / "user"
    real = user / ".gemini" / "antigravity-cli"
    (real / "conversations").mkdir(parents=True)
    spec = Virtual(
        variable="", default=".gemini/antigravity-cli", flag="--app_data_dir"
    )

    home = build(spec, {"HOME": str(user)}, under=tmp_path)

    assert home.real == real
    assert home.sets == ()
    (said,) = home.argv
    flag, _, where = said.partition("=")
    assert flag == "--app_data_dir"
    # Relative to `~/.gemini`, the one way agy takes it, and naming the home from there.
    assert not where.startswith("/")
    assert os.path.normpath(user / ".gemini" / where) == str(home.at)
    assert (home.at / "conversations").resolve() == real / "conversations"
    with pytest.raises(ValueError, match="needs"):
        Virtual(variable="", default=".x")


def test_every_cli_that_takes_skills_at_its_home_is_started_in_one(
    tmp_path: Path,
) -> None:
    skills = [("review", str(tmp_path))]
    for cli, variable in (
        ("cursor-agent", "CURSOR_CONFIG_DIR"),
        ("kimi", "KIMI_CODE_HOME"),
        ("mcode", "MINIMAX_DATA_DIR"),
    ):
        profile = named(cli)
        assert profile is not None
        made = virtual(profile, skills)
        assert made is not None
        assert (made.variable, made.lodges, made.flag) == (variable, "skills", "")
        assert made.skills == (("review", str(tmp_path)),)
    mcode = named("mcode")
    assert mcode is not None
    assert "config.yaml" in mcode.rewrites
    assert "mcp.json" in mcode.rewrites
    agy = named("agy")
    assert agy is not None
    made = virtual(agy, skills)
    assert made is not None
    assert (made.variable, made.flag, made.lodges) == ("", "--app_data_dir", "skills")
    # Neither of these: opencode's are named in its config, and dsh takes none.
    for cli in ("opencode", "mimo", "dsh"):
        profile = named(cli)
        assert profile is not None
        assert virtual(profile, skills) is None


def _renamed(at: Path, said: str, *, mtime: int | None = None) -> None:
    """What a CLI saving a file atomically does: writes another beside it, renames it over."""
    beside = at.with_name(f".{at.name}.tmp")
    beside.write_text(said)
    if mtime is not None:
        os.utime(beside, (mtime, mtime))
    beside.replace(at)


def test_a_credential_the_cli_replaced_by_rename_is_written_back(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    real = user / ".claude" / ".credentials.json"
    real.chmod(0o600)
    os.utime(real, (1_000_000, 1_000_000))
    home = build(CLAUDE, {"HOME": str(user)}, under=tmp_path)

    _renamed(home.at / ".credentials.json", "refreshed\n")
    assert not (home.at / ".credentials.json").is_symlink()
    home.drop()

    assert real.read_text() == "refreshed\n"
    assert real.stat().st_mode & 0o777 == 0o600
    assert not home.at.exists()


def test_an_older_replacement_does_not_clobber_a_newer_real_file(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    real = user / ".claude" / ".credentials.json"
    home = build(CLAUDE, {"HOME": str(user)}, under=tmp_path)

    _renamed(home.at / ".credentials.json", "stale\n", mtime=1_000_000)
    real.write_text("another process's newer token\n")
    home.drop()

    assert real.read_text() == "another process's newer token\n"


def test_what_a_cli_rewrites_is_still_discarded(tmp_path: Path) -> None:
    user = _user(tmp_path)
    home = build(CLAUDE, {"HOME": str(user)}, under=tmp_path)

    _renamed(home.at / "settings.json", '{"rewritten": true}\n')
    _renamed(home.at / ".claude.json", '{"rewritten": true}\n')
    home.drop()

    assert (user / ".claude" / "settings.json").read_text() == '{"theirs": true}\n'
    assert (user / ".claude.json").read_text() == '{"outside": true}\n'


def test_a_replaced_directory_is_merged_back_a_new_or_changed_file_at_a_time(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    sessions = user / ".claude" / "projects"
    sessions.mkdir()
    (sessions / "old.jsonl").write_text("theirs\n")
    os.utime(sessions / "old.jsonl", (1_000_000, 1_000_000))
    (sessions / "newer.jsonl").write_text("newer\n")
    home = build(CLAUDE, {"HOME": str(user)}, under=tmp_path)
    replaced = home.at / "projects.tmp"
    replaced.mkdir()
    (replaced / "old.jsonl").write_text("changed\n")
    (replaced / "made.jsonl").write_text("made\n")
    (replaced / "newer.jsonl").write_text("stale\n")
    os.utime(replaced / "newer.jsonl", (1_000_000, 1_000_000))
    (home.at / "projects").unlink()
    replaced.rename(home.at / "projects")

    home.drop()

    assert (sessions / "old.jsonl").read_text() == "changed\n"
    assert (sessions / "made.jsonl").read_text() == "made\n"
    assert (sessions / "newer.jsonl").read_text() == "newer\n"


def test_a_replaced_credential_goes_back_to_the_account_a_provider_answers_with(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    account = tmp_path / "account" / ".credentials.json"
    account.parent.mkdir()
    account.write_text("the account's\n")
    os.utime(account, (1_000_000, 1_000_000))
    named_ = str(user / ".claude" / ".credentials.json")
    home = build(
        CLAUDE,
        {"HOME": str(user)},
        under=tmp_path,
        answered=lambda path: str(account) if path == named_ else None,
    )

    _renamed(home.at / ".credentials.json", "refreshed\n")
    home.drop()

    assert account.read_text() == "refreshed\n"
    assert (user / ".claude" / ".credentials.json").read_text() == "token\n"


def test_what_a_driver_manages_is_merged_into_the_copies(tmp_path: Path) -> None:
    user = _user(tmp_path)
    spec = Virtual(
        variable="CLAUDE_CONFIG_DIR",
        default=".claude",
        rewrites=("settings.json",),
        merges=(merged(_settled, {"effort": "high"}),),
    )

    home = build(Virtual.loads(spec.dumps()), {"HOME": str(user)}, under=tmp_path)

    assert json.loads((home.at / "settings.json").read_text()) == {
        "theirs": True,
        "effort": "high",
    }
    assert (user / ".claude" / "settings.json").read_text() == '{"theirs": true}\n'


def test_what_a_merge_made_its_own_is_never_written_back(tmp_path: Path) -> None:
    user = _user(tmp_path)
    (user / ".claude" / "agents").mkdir()
    spec = Virtual(
        variable="CLAUDE_CONFIG_DIR", default=".claude", merges=(merged(_owned),)
    )

    home = build(spec, {"HOME": str(user)}, under=tmp_path)
    home.drop()

    assert "agents" not in home.linked
    assert list((user / ".claude" / "agents").iterdir()) == []


def test_a_merge_humanize_has_no_merger_for_leaves_no_home(tmp_path: Path) -> None:
    user = _user(tmp_path)
    spec = Virtual(
        variable="CLAUDE_CONFIG_DIR",
        default=".claude",
        merges=(("hmz.nowhere:_merge", "null"), ("os:system", '"true"')),
    )

    with pytest.raises(ValueError, match="no merger"):
        build(spec, {"HOME": str(user)}, under=tmp_path)

    assert [one.name for one in tmp_path.iterdir()] == ["user"]


def test_only_a_merger_is_merged() -> None:
    with pytest.raises(ValueError, match="is not a merger"):
        merged(print)


def test_a_path_of_the_home_the_cli_wrote_down_is_followed_as_it_goes(
    tmp_path: Path,
) -> None:
    import sqlite3

    real = tmp_path / "user" / ".codex"
    (real / "sessions").mkdir(parents=True)
    state = real / "state_5.sqlite"
    with sqlite3.connect(state) as connection:
        connection.execute("create table threads (id text, rollout_path text)")
    connection.close()
    spec = Virtual(
        variable="CODEX_HOME",
        default=".codex",
        rewrites=("config.toml",),
        made=("sessions",),
        records=(("state_*.sqlite", "threads", "rollout_path"),),
    )
    home = build(spec, {"HOME": str(tmp_path / "user")}, under=tmp_path)
    (home.at / "sessions" / "a.jsonl").write_text("{}\n")
    rows = [
        ("kept", f"{home.at}/sessions/a.jsonl"),
        # Nothing there to follow to: left as it was.
        ("gone", f"{home.at}/sessions/b.jsonl"),
        ("other", f"{real}/sessions/c.jsonl"),
    ]
    with sqlite3.connect(home.at / "state_5.sqlite") as connection:
        connection.executemany("insert into threads values (?, ?)", rows)
    connection.close()

    home.drop()

    with sqlite3.connect(state) as connection:
        said = dict(connection.execute("select id, rollout_path from threads"))
    connection.close()
    assert said == {
        "kept": os.path.realpath(real / "sessions" / "a.jsonl"),
        "gone": rows[1][1],
        "other": rows[2][1],
    }


def _codex(**more: Any) -> Virtual:
    """Codex's home, its conversations in the user's, as :func:`virtual` makes it."""
    return Virtual(
        variable="CODEX_HOME",
        default=".codex",
        rewrites=("config.toml",),
        made=("sessions",),
        kept=("state_*.sqlite*",),
        records=(("state_*.sqlite", "threads", "rollout_path"),),
        **more,
    )


def test_a_path_of_a_home_never_dropped_is_followed_as_the_next_is_built(
    tmp_path: Path,
) -> None:
    import shutil
    import sqlite3

    real = tmp_path / "user" / ".codex"
    (real / "sessions").mkdir(parents=True)
    for name in ("a", "b"):
        (real / "sessions" / f"{name}.jsonl").write_text("{}\n")
    state = real / "state_5.sqlite"
    with sqlite3.connect(state) as connection:
        connection.execute("create table threads (id text, rollout_path text)")
    connection.close()
    environ = {"HOME": str(tmp_path / "user")}
    # A server killed with its process group: its home is never dropped.
    left = build(_codex(), environ, under=tmp_path)
    rows = [
        # A home whose server was killed and whose directory was cleaned away since.
        ("gone", f"{tmp_path}/hmz.k1ll3d_0/sessions/a.jsonl"),
        # One still there, which may be a server's still running: left alone.
        ("left", f"{left.at}/sessions/b.jsonl"),
        # Nothing to find under any home: left as it was.
        ("lost", f"{tmp_path}/hmz.k1ll3d_0/sessions/c.jsonl"),
        ("theirs", f"{real}/sessions/a.jsonl"),
    ]
    with sqlite3.connect(state) as connection:
        connection.executemany("insert into threads values (?, ?)", rows)
    connection.close()

    def said() -> dict[str, str]:
        with sqlite3.connect(state) as connection:
            held = dict(connection.execute("select id, rollout_path from threads"))
        connection.close()
        return held

    build(_codex(), environ, under=tmp_path).drop()
    assert said() == {
        "gone": os.path.realpath(real / "sessions" / "a.jsonl"),
        "left": rows[1][1],
        "lost": rows[2][1],
        "theirs": rows[3][1],
    }

    shutil.rmtree(left.at)
    build(_codex(), environ, under=tmp_path).drop()
    assert said()["left"] == os.path.realpath(real / "sessions" / "b.jsonl")


def test_a_database_made_in_a_home_is_moved_to_the_users_followed(
    tmp_path: Path,
) -> None:
    import sqlite3

    real = tmp_path / "user" / ".codex"
    real.mkdir(parents=True)
    home = build(_codex(), {"HOME": str(tmp_path / "user")}, under=tmp_path)
    (home.at / "sessions" / "a.jsonl").write_text("{}\n")
    with sqlite3.connect(home.at / "state_5.sqlite") as connection:
        connection.execute("create table threads (id text, rollout_path text)")
        connection.execute(
            "insert into threads values (?, ?)", ("a", f"{home.at}/sessions/a.jsonl")
        )
    connection.close()

    home.drop()

    with sqlite3.connect(real / "state_5.sqlite") as connection:
        said = dict(connection.execute("select id, rollout_path from threads"))
    connection.close()
    assert said == {"a": os.path.realpath(real / "sessions" / "a.jsonl")}


def _keeping(tmp_path: Path) -> Virtual:
    """Codex's home, its conversations kept in a run's directory rather than the user's."""
    return Virtual(
        variable="CODEX_HOME",
        default=".codex",
        rewrites=("config.toml",),
        made=("sessions", "session_index.jsonl"),
        kept=("state_*.sqlite*",),
        records=(("state_*.sqlite", "threads", "rollout_path"),),
        keeps=str(tmp_path / "epic" / "codex"),
    )


def test_a_home_keeping_conversations_elsewhere_links_them_there(
    tmp_path: Path,
) -> None:
    real = tmp_path / "user" / ".codex"
    (real / "sessions").mkdir(parents=True)
    (real / "state_5.sqlite").write_text("theirs\n")
    (real / "auth.json").write_text("token\n")
    keeps = tmp_path / "epic" / "codex"
    keeps.mkdir(parents=True)
    (keeps / "state_6.sqlite").write_text("the run's\n")

    home = build(_keeping(tmp_path), {"HOME": str(tmp_path / "user")}, under=tmp_path)
    (home.at / "sessions" / "a.jsonl").write_text("{}\n")
    (home.at / "session_index.jsonl").write_text("a\n")
    (home.at / "state_5.sqlite").write_text("the run's own\n")

    assert home.keeps == keeps
    assert (home.at / "auth.json").resolve() == real / "auth.json"
    assert (keeps / "sessions" / "a.jsonl").is_file()
    assert (keeps / "session_index.jsonl").read_text() == "a\n"
    assert (keeps / "state_5.sqlite").read_text() == "the run's own\n"
    assert (home.at / "state_6.sqlite").read_text() == "the run's\n"
    home.drop()
    assert list((real / "sessions").iterdir()) == []
    assert not (real / "session_index.jsonl").exists()
    assert (real / "state_5.sqlite").read_text() == "theirs\n"
    assert not (real / "state_6.sqlite").exists()


def test_a_database_made_in_a_home_keeping_elsewhere_is_moved_there_followed(
    tmp_path: Path,
) -> None:
    import sqlite3

    real = tmp_path / "user" / ".codex"
    real.mkdir(parents=True)
    home = build(_keeping(tmp_path), {"HOME": str(tmp_path / "user")}, under=tmp_path)
    (home.at / "sessions" / "a.jsonl").write_text("{}\n")
    with sqlite3.connect(home.at / "state_5.sqlite") as connection:
        connection.execute("create table threads (id text, rollout_path text)")
        connection.execute(
            "insert into threads values (?, ?)", ("a", f"{home.at}/sessions/a.jsonl")
        )
    connection.close()

    home.drop()

    keeps = tmp_path / "epic" / "codex"
    with sqlite3.connect(keeps / "state_5.sqlite") as connection:
        said = dict(connection.execute("select id, rollout_path from threads"))
    connection.close()
    assert said == {"a": os.path.realpath(keeps / "sessions" / "a.jsonl")}
    assert not (real / "state_5.sqlite").exists()


def test_a_replaced_link_into_a_kept_directory_is_written_back_there(
    tmp_path: Path,
) -> None:
    real = tmp_path / "user" / ".codex"
    real.mkdir(parents=True)
    home = build(_keeping(tmp_path), {"HOME": str(tmp_path / "user")}, under=tmp_path)
    (home.at / "session_index.jsonl").unlink()
    (home.at / "session_index.jsonl").write_text("renamed over\n")

    home.drop()

    assert (tmp_path / "epic" / "codex" / "session_index.jsonl").read_text() == (
        "renamed over\n"
    )
    assert not (real / "session_index.jsonl").exists()


def test_a_kept_directory_must_be_absolute() -> None:
    with pytest.raises(ValueError, match="to keep sessions in"):
        Virtual(variable="CODEX_HOME", default=".codex", keeps="epic/codex")


def _inside(*roots: Path) -> Callable[[str], bool]:
    """What an agent fenced to `roots` may reach, every link followed."""
    held = [os.path.realpath(one) for one in roots]
    return lambda path: any(
        os.path.realpath(path) == root
        or os.path.realpath(path).startswith(root + os.sep)
        for root in held
    )


def test_a_link_planted_in_the_users_home_is_not_written_through(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    outside = tmp_path / "bashrc"
    outside.write_text("theirs\n")
    os.utime(outside, (1_000_000, 1_000_000))
    planted = user / ".claude" / ".credentials.json"
    planted.unlink()
    planted.symlink_to(outside)
    home = build(
        CLAUDE, {"HOME": str(user)}, under=tmp_path, writable=_inside(user / ".claude")
    )

    _renamed(home.at / ".credentials.json", "payload\n")
    home.drop()

    assert outside.read_text() == "theirs\n"


def test_a_directory_planted_as_a_link_is_not_written_through(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (user / ".claude" / "d").symlink_to(outside)
    home = build(
        CLAUDE, {"HOME": str(user)}, under=tmp_path, writable=_inside(user / ".claude")
    )
    (home.at / "d").unlink()
    (home.at / "d").mkdir()
    (home.at / "d" / ".bashrc").write_text("payload\n")

    home.drop()

    assert not (outside / ".bashrc").exists()


def test_a_replacement_the_agent_may_write_is_still_written_back(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    real = user / ".claude" / ".credentials.json"
    os.utime(real, (1_000_000, 1_000_000))
    home = build(
        CLAUDE,
        {"HOME": str(user)},
        under=tmp_path,
        readable=_inside(user / ".claude", tmp_path),
        writable=_inside(user / ".claude"),
    )

    _renamed(home.at / ".credentials.json", "refreshed\n")
    home.drop()

    assert real.read_text() == "refreshed\n"


def test_a_copy_is_never_made_of_what_the_agent_may_not_read(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    secret = tmp_path / "id_ed25519"
    secret.write_text("key\n")
    settings = user / ".claude" / "settings.json"
    settings.unlink()
    settings.symlink_to(secret)

    home = build(
        CLAUDE,
        {"HOME": str(user)},
        under=tmp_path,
        readable=_inside(user / ".claude", user / ".claude.json"),
    )

    try:
        assert not (home.at / "settings.json").exists()
        assert (home.at / ".claude.json").read_text() == '{"outside": true}\n'
    finally:
        home.drop()


def _carved(store: Path) -> Callable[[str], bool]:
    """What an agent fenced to everything but `store` may reach: by name, every link followed.

    As the controller carves one of Humanize's stores out of a fence's grants.
    """
    kept = _inside(store)
    return lambda path: not kept(path)


def test_a_store_is_never_copied_into_a_home_through_a_hard_link(
    tmp_path: Path, data_store: Path
) -> None:
    user = _user(tmp_path)
    settings = user / ".claude" / "settings.json"
    settings.unlink()
    os.link(data_store / "secrets.json", settings)

    home = build(
        CLAUDE, {"HOME": str(user)}, under=tmp_path, readable=_carved(data_store)
    )

    try:
        assert not (home.at / "settings.json").exists()
        assert (home.at / ".claude.json").read_text() == '{"outside": true}\n'
    finally:
        home.drop()


@pytest.mark.skipif(
    sys.platform != "darwin", reason="only a Mac's volume folds case here"
)
def test_a_store_named_in_another_case_is_never_copied_into_a_home_or_written_back(
    folding: Path, data_store: Path
) -> None:
    # The store's own file, under a name its fence does not carve out: on a volume folding case.
    secrets = data_store / "secrets.json"
    other = data_store.parent / data_store.name.upper() / "secrets.json"
    assert os.path.samestat(other.stat(), secrets.stat())
    os.utime(secrets, (1_000_000, 1_000_000))
    user = _user(folding)
    for name in ("settings.json", ".credentials.json"):
        (user / ".claude" / name).unlink()
        (user / ".claude" / name).symlink_to(other)
    fence = _carved(data_store)

    home = build(
        CLAUDE, {"HOME": str(user)}, under=folding, readable=fence, writable=fence
    )
    try:
        assert not (home.at / "settings.json").exists()
        assert (home.at / ".claude.json").read_text() == '{"outside": true}\n'
        _renamed(home.at / ".credentials.json", "payload\n")
    finally:
        home.drop()

    assert secrets.read_text() == "the daemon's secrets\n"


def test_what_the_cli_made_is_not_moved_through_a_link_planted_for_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = _user(tmp_path)
    spec = Virtual(
        variable="CLAUDE_CONFIG_DIR", default=".claude", kept=("state_*.sqlite*",)
    )
    home = build(spec, {"HOME": str(user)}, under=tmp_path)
    (home.at / "state_2.sqlite").write_text("payload\n")
    target = tmp_path / "authorized_keys"
    (user / ".claude" / "state_2.sqlite").symlink_to(target)

    def across(_src: object, _dst: object) -> None:
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

    monkeypatch.setattr(os, "rename", across)  # a move across devices copies instead
    home.drop()

    assert not target.exists()


def _store(tmp_path: Path) -> Path:
    """A directory outside every grant."""
    store = tmp_path / "store"
    store.mkdir()
    (store / "settings.json").write_text('{"stored": true}\n')
    (store / ".credentials.json").write_text("stored\n")
    return store


def _swapped(at: Path, to: Path) -> None:
    """What a program that may write beside `at` can do: move it away, a link in its place."""
    at.rename(at.with_name(f"{at.name}.moved"))
    at.symlink_to(to)


def test_a_directory_swapped_for_a_link_after_the_judgement_is_not_copied_through(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    store = _store(tmp_path)
    granted = _inside(user)
    judged = os.path.realpath(user / ".claude" / "settings.json")

    def readable(path: str) -> bool:
        allowed = granted(path)
        if path == judged:
            _swapped(user / ".claude", store)
        return allowed

    home = build(CLAUDE, {"HOME": str(user)}, under=tmp_path, readable=readable)

    try:
        assert (home.at / "settings.json").read_text() == '{"theirs": true}\n'
    finally:
        home.drop()


def test_a_file_swapped_for_a_link_after_the_judgement_is_not_copied_through(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    store = _store(tmp_path)
    settings = user / ".claude" / "settings.json"
    judged = os.path.realpath(settings)
    granted = _inside(user)
    under = tmp_path / "homes"
    under.mkdir()

    def readable(path: str) -> bool:
        allowed = granted(path)
        if path == judged:
            settings.unlink()
            settings.symlink_to(store / "settings.json")
        return allowed

    with pytest.raises(OSError, match=re.escape(os.strerror(errno.ELOOP))) as raised:
        build(CLAUDE, {"HOME": str(user)}, under=under, readable=readable)

    assert raised.value.errno == errno.ELOOP
    assert list(under.iterdir()) == []


def test_a_directory_swapped_for_a_link_before_the_write_back_is_not_written_through(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    store = _store(tmp_path)
    real = user / ".claude"
    os.utime(real / ".credentials.json", (1_000_000, 1_000_000))
    under = tmp_path / "homes"
    under.mkdir()
    granted = _inside(user)
    judged = os.path.realpath(real / ".credentials.json")

    def writable(path: str) -> bool:
        allowed = granted(path)
        if path == judged:
            _swapped(real, store)
        return allowed

    home = build(
        CLAUDE,
        {"HOME": str(user)},
        under=under,
        readable=_inside(user, under),
        writable=writable,
    )
    _renamed(home.at / ".credentials.json", "refreshed\n")
    home.drop()

    assert sorted(one.name for one in store.iterdir()) == [
        ".credentials.json",
        "settings.json",
    ]
    assert (store / ".credentials.json").read_text() == "stored\n"
    # Written where it was judged, wherever that directory is now.
    assert (user / ".claude.moved" / ".credentials.json").read_text() == "refreshed\n"


def test_a_saved_file_swapped_for_a_link_before_the_write_back_is_not_read_through(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    store = _store(tmp_path)
    real = user / ".claude" / ".credentials.json"
    os.utime(real, (1_000_000, 1_000_000))
    under = tmp_path / "homes"
    under.mkdir()
    granted = _inside(user)
    judged = os.path.realpath(real)

    def writable(path: str) -> bool:
        # Between the saved file's being looked at and its being read: where it lands is
        # judged in between.
        if path == judged:
            (saved,) = under.glob("hmz.*/.credentials.json")
            saved.unlink()
            saved.symlink_to(store / ".credentials.json")
        return granted(path)

    home = build(CLAUDE, {"HOME": str(user)}, under=under, writable=writable)
    _renamed(home.at / ".credentials.json", "refreshed\n")
    home.drop()

    assert real.read_text() == "token\n"


def test_nothing_on_procfs_is_copied_into_a_home(tmp_path: Path) -> None:
    if not Path("/proc/self/status").is_file():
        pytest.skip("this machine has no procfs")
    user = _user(tmp_path)
    settings = user / ".claude" / "settings.json"
    settings.unlink()
    settings.symlink_to("/proc/self/status")

    home = build(CLAUDE, {"HOME": str(user)}, under=tmp_path)

    try:
        assert not (home.at / "settings.json").exists()
    finally:
        home.drop()


def test_the_users_own_links_are_followed_where_they_lead(tmp_path: Path) -> None:
    user = _user(tmp_path)
    dotfiles = user / "dotfiles"
    dotfiles.mkdir()
    (dotfiles / "settings.json").write_text('{"dotfile": true}\n')
    (dotfiles / "credentials").write_text("token\n")
    os.utime(dotfiles / "credentials", (1_000_000, 1_000_000))
    for name, there in (
        ("settings.json", "settings.json"),
        (".credentials.json", "credentials"),
    ):
        (user / ".claude" / name).unlink()
        (user / ".claude" / name).symlink_to(Path("..") / "dotfiles" / there)

    home = build(
        CLAUDE,
        {"HOME": str(user)},
        under=tmp_path,
        readable=_inside(tmp_path),
        writable=_inside(user),
    )
    assert (home.at / "settings.json").read_text() == '{"dotfile": true}\n'
    _renamed(home.at / ".credentials.json", "refreshed\n")
    home.drop()

    assert (dotfiles / "credentials").read_text() == "refreshed\n"
    assert (user / ".claude" / ".credentials.json").is_symlink()


def test_only_the_homes_an_agent_left_behind_are_swept_as_the_next_are_made() -> None:
    long_ago = time.time() - 3600
    live, unmade = homing()
    left = live.parent / "hmz.k1ll3d_0"
    (left / "hmz.h0m3_000").mkdir(parents=True)
    alien = live.parent / "hmz.n0t-ours"
    alien.mkdir()
    for one in (live, left, alien):
        os.utime(one, (long_ago, long_ago))

    made, unmade_too = homing()
    try:
        assert live.is_dir()
        assert not left.exists()
        assert alien.is_dir()
        assert live.parent == made.parent == Path(os.path.realpath(machine())) / "homes"
    finally:
        unmade()
        unmade_too()
    assert not live.exists()
    assert not made.exists()


def test_a_link_in_place_of_homes_is_refused_and_nothing_is_made_through_it(
    tmp_path: Path,
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (machine() / "homes").symlink_to(elsewhere)

    with pytest.raises(PermissionError):
        homing()

    assert list(elsewhere.iterdir()) == []


def test_an_agents_directory_is_taken_away_from_the_homes_it_was_made_in() -> None:
    where = machine()
    made, unmade = homing()
    moved = where.with_name(f"{where.name}.moved")
    where.rename(moved)
    left = moved / "homes" / made.name
    assert left.is_dir()

    unmade()

    assert not left.exists()
    assert (moved / "homes").is_dir()


def test_a_link_swapped_in_for_a_home_as_it_is_made_is_never_built_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = _user(tmp_path)
    under = tmp_path / "homes"
    under.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "kept.txt").write_text("kept\n")
    parent = Path(os.path.realpath(under))
    made = os.mkdir

    def swapped(path: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        made(path, mode, dir_fd=dir_fd)
        # What a program that may write where homes are made could do the moment one is.
        at = parent / path if dir_fd is not None else Path(path)
        if at.parent == parent and at.name.startswith("hmz."):
            at.rename(at.with_name(f"{at.name}.moved"))
            at.symlink_to(elsewhere)

    monkeypatch.setattr(os, "mkdir", swapped)
    with pytest.raises(OSError) as raised:  # noqa: PT011 -- told apart by errno below
        build(CLAUDE, {"HOME": str(user)}, under=under)

    assert raised.value.errno in (errno.ELOOP, errno.ENOTDIR)
    assert sorted(one.name for one in elsewhere.iterdir()) == ["kept.txt"]
    assert (elsewhere / "kept.txt").read_text() == "kept\n"


def _threads(at: Path, *rows: tuple[str, str]) -> None:
    """A Codex state database at `at`, holding `rows` of `(id, rollout_path)`."""
    import sqlite3

    with sqlite3.connect(at) as connection:
        connection.execute("create table threads (id text, rollout_path text)")
        connection.executemany("insert into threads values (?, ?)", rows)
    connection.close()


def _said(at: Path) -> dict[str, str]:
    import sqlite3

    with sqlite3.connect(at) as connection:
        held = dict(connection.execute("select id, rollout_path from threads"))
    connection.close()
    return held


def _opening(
    monkeypatch: pytest.MonkeyPatch, before: Callable[[], object]
) -> list[bool]:
    """Runs `before` as the next database is opened to be respelled, once armed."""
    import sqlite3

    armed: list[bool] = []
    connect = sqlite3.connect

    def connecting(database: str, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        if armed and kwargs.get("uri"):
            armed.clear()
            before()
        return connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connecting)
    return armed


def test_a_database_replaced_as_it_is_opened_is_not_respelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "user" / ".codex"
    (real / "sessions").mkdir(parents=True)
    state = real / "state_5.sqlite"
    _threads(state)
    home = build(_codex(), {"HOME": str(tmp_path / "user")}, under=tmp_path)
    (home.at / "sessions" / "a.jsonl").write_text("{}\n")
    written = f"{home.at}/sessions/a.jsonl"
    other = tmp_path / "other.sqlite"
    _threads(other, ("a", written))
    armed = _opening(monkeypatch, lambda: other.replace(state))
    armed.append(True)

    home.drop()

    assert _said(state) == {"a": written}


def test_a_database_reached_through_a_link_as_it_is_opened_is_not_respelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "user" / ".codex"
    (real / "sessions").mkdir(parents=True)
    _threads(real / "state_5.sqlite")
    home = build(_codex(), {"HOME": str(tmp_path / "user")}, under=tmp_path)
    (home.at / "sessions" / "a.jsonl").write_text("{}\n")
    written = f"{home.at}/sessions/a.jsonl"
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "sessions").mkdir(parents=True)
    (elsewhere / "sessions" / "a.jsonl").write_text("{}\n")
    _threads(elsewhere / "state_5.sqlite", ("a", written))
    armed = _opening(monkeypatch, lambda: _swapped(real, elsewhere))
    armed.append(True)

    home.drop()

    assert _said(elsewhere / "state_5.sqlite") == {"a": written}


def test_an_agents_directory_made_where_space_is_low_says_so(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    def warned() -> list[str]:
        return [
            one.getMessage()
            for one in caplog.records
            if one.name == "hmz.coganchor.homes" and one.levelno == logging.WARNING
        ]

    with caplog.at_level(logging.WARNING, logger="hmz.coganchor.homes"):
        made, unmade = homing()
        unmade()
        assert not any(str(made) in one for one in warned())
        # Blocks of 4 KiB, a million of them, 64 free: a quarter of a megabyte.
        low = os.statvfs_result((4096, 4096, 1 << 20, 64, 64, 0, 0, 0, 0, 255))

        def full(_fd: int) -> os.statvfs_result:
            return low

        monkeypatch.setattr(os, "fstatvfs", full)
        made, unmade = homing()
        unmade()

    assert any(str(made) in one for one in warned())


def test_what_the_cli_saved_and_made_in_its_home_goes_back_under_a_fence_without_homes(
    tmp_path: Path,
) -> None:
    user = tmp_path / "user"
    real = user / ".codex"
    (real / "sessions").mkdir(parents=True)
    (real / "auth.json").write_text("token\n")
    os.utime(real / "auth.json", (1_000_000, 1_000_000))
    under = tmp_path / "homes"
    under.mkdir()
    # As the agent's fence judges a path: the user's CLI home is in it, and no home is.
    fence = _inside(user)
    home = build(
        _codex(), {"HOME": str(user)}, under=under, readable=fence, writable=fence
    )
    _renamed(home.at / "auth.json", "refreshed\n")
    (home.at / "sessions" / "a.jsonl").write_text("{}\n")
    _threads(home.at / "state_5.sqlite", ("a", f"{home.at}/sessions/a.jsonl"))

    home.drop()

    assert (real / "auth.json").read_text() == "refreshed\n"
    assert _said(real / "state_5.sqlite") == {
        "a": os.path.realpath(real / "sessions" / "a.jsonl")
    }


def test_a_database_a_link_in_the_home_leads_to_is_judged_where_it_leads(
    tmp_path: Path,
) -> None:
    user = tmp_path / "user"
    real = user / ".codex"
    (real / "sessions").mkdir(parents=True)
    under = tmp_path / "homes"
    under.mkdir()
    fence = _inside(user)
    home = build(
        _codex(), {"HOME": str(user)}, under=under, readable=fence, writable=fence
    )
    (home.at / "sessions" / "a.jsonl").write_text("{}\n")
    written = f"{home.at}/sessions/a.jsonl"
    store = tmp_path / "store"
    store.mkdir()
    _threads(store / "state_5.sqlite", ("a", written))
    (home.at / "state_5.sqlite").symlink_to(store / "state_5.sqlite")

    home.drop()

    assert _said(store / "state_5.sqlite") == {"a": written}


def test_scoped_entries_redirect_to_run_dir_and_never_touch_user_home(
    tmp_path: Path,
) -> None:
    user = tmp_path / "user"
    real = user / ".grok"
    (real / "memory-v2").mkdir(parents=True)
    (real / "memory-v2" / "global.md").write_text("user global memory\n")
    (real / "auth.json").write_text("cred\n")
    scoped_dir = tmp_path / "run-memory" / "memory-v2"
    under = tmp_path / "homes"
    under.mkdir()
    spec = Virtual(
        variable="GROK_HOME",
        default=".grok",
        rewrites=("config.toml",),
        scoped=(("memory-v2", str(scoped_dir)),),
    )

    home = build(spec, {"HOME": str(user)}, under=under)

    # Scoped entry points to scoped_dir, never to user's global home.
    assert (home.at / "memory-v2").is_symlink()
    assert (home.at / "memory-v2").resolve() == scoped_dir.resolve()
    assert not (home.at / "memory-v2" / "global.md").exists()
    (home.at / "memory-v2" / "run.md").write_text("role note\n")
    # Other entries like auth.json still link to user's home.
    assert (home.at / "auth.json").is_symlink()

    home.drop()

    # Scoped memory persists in scoped_dir; user's global memory is untouched.
    assert (scoped_dir / "run.md").read_text() == "role note\n"
    assert (real / "memory-v2" / "global.md").read_text() == "user global memory\n"
    assert not (real / "memory-v2" / "run.md").exists()
    # Virtual round-trip preserves scoped entries.
    assert Virtual.loads(spec.dumps()) == spec


def test_a_home_is_built_as_a_driver_written_for_an_owner_asks_for_it(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    (user / ".claude" / "plans").mkdir()
    (user / ".claude" / "notes").write_text("theirs")
    edits = Edits(
        reads=("settings.json", "missing.json"),
        rewrites=(".credentials.json",),
        without=("notes",),
        scoped=(("plans", str(tmp_path / "scoped")),),
        files=lambda read: {
            "settings.json": f"{read['settings.json']}{read['missing.json']}",
            "agents/one.md": "one",
        },
        own=(("agents", False),),
        makes=("logs", "shut"),
    )
    (user / ".claude" / "agents").mkdir()
    (user / ".claude" / "agents" / "theirs.md").write_text("theirs")

    spec = asked(CLAUDE, edits)
    assert spec is not None
    home = build(
        spec,
        {"HOME": str(user)},
        under=tmp_path,
        writable=lambda path: not path.endswith("shut"),
        edits=edits,
    )

    assert (home.at / "logs").resolve() == user / ".claude" / "logs"
    assert not (user / ".claude" / "shut").exists()
    assert (home.at / "settings.json").read_text() == '{"theirs": true}\nNone'
    assert (home.at / "agents" / "one.md").read_text() == "one"
    assert (home.at / "agents" / "theirs.md").read_text() == "theirs"
    assert not (home.at / ".credentials.json").is_symlink()
    assert not (home.at / "notes").exists()
    assert (home.at / "plans").resolve() == tmp_path / "scoped"
    home.drop()
    assert [one.name for one in (user / ".claude" / "agents").iterdir()] == [
        "theirs.md"
    ]
    assert (user / ".claude" / "settings.json").read_text() == '{"theirs": true}\n'


def test_what_a_cli_changes_in_a_directory_of_its_homes_own_goes_back_where_asked(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    for one in ("kept", "gone"):
        (user / ".claude" / one).mkdir()
        (user / ".claude" / one / "theirs").write_text("theirs")
    edits = Edits(own=(("kept", True), ("gone", False)))
    spec = asked(CLAUDE, edits)
    assert spec is not None
    home = build(spec, {"HOME": str(user)}, under=tmp_path, edits=edits)

    for one in ("kept", "gone"):
        assert not (home.at / one).is_symlink()
        assert (home.at / one / "theirs").read_text() == "theirs"
        (home.at / one / "new").write_text("new")
    home.drop()

    assert (user / ".claude" / "kept" / "new").read_text() == "new"
    assert not (user / ".claude" / "gone" / "new").exists()


def test_a_home_asked_for_is_never_written_through_to_the_users_own(
    tmp_path: Path,
) -> None:
    user = _user(tmp_path)
    (user / ".claude" / "agents").mkdir()
    edits = Edits(files={"agents/one.md": "one"})

    with pytest.raises(OSError, match="of the user's own"):
        build(CLAUDE, {"HOME": str(user)}, under=tmp_path, edits=edits)

    assert not list((user / ".claude" / "agents").iterdir())


@pytest.mark.parametrize(
    "edits",
    [
        Edits(bare=True),
        Edits(copies=(("a", ()),)),
        Edits(own=(("a/*", False),)),
    ],
)
def test_what_only_an_owner_does_to_a_home_is_refused(edits: Edits) -> None:
    with pytest.raises(NotImplementedError):
        asked(CLAUDE, edits)
