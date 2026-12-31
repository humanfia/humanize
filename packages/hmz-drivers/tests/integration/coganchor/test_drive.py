"""A native turn: the CLI already on the target, driven there by a native cog.

Nothing is traced, so this runs on any machine. Each turn is started as the launch
`AnchorConfig.command` says, a turn of the coganchor controller's exactly as a backend starts
one, and runs on a `local:`
target or on a container reached through the fake `docker` -- both this machine, while the
workspace the CLI is given is the target's own copy.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from hmz.coganchor import AnchorConfig, controller, launch
from hmz.coganchor.fence import AUTO, LANDLOCK, NONE, READ, WRITE, Fence, enforceable
from hmz.coganchor.homes import Virtual
from tests.support.doubles_anchor import Fakes, fakes
from tests.support.homes import setting

#: Long enough for a pipe, a handshake and a shell; short enough that a hang fails.
PATIENCE = 60

#: The workspace as the agent names it, which exists on neither side.
WORKSPACE = "/coganchor-native"


@dataclass(frozen=True)
class Driven:
    """A target directory, and a way to take one turn on it."""

    target: Path
    settings: AnchorConfig

    def run(
        self, *argv: str, stdin: bytes = b"", **settings: object
    ) -> subprocess.CompletedProcess[str]:
        """Runs `argv` as a native turn on the target and waits for it."""
        line = replace(self.settings, **settings).command(argv)
        done = launch.run(
            line, input=stdin, capture_output=True, timeout=PATIENCE, check=False
        )
        return subprocess.CompletedProcess(
            done.args,
            done.returncode,
            done.stdout.decode(errors="replace"),
            done.stderr.decode(errors="replace"),
        )


@pytest.fixture
def driven(tmp_path: Path) -> Driven:
    """A `local:` target holding the project, which the workspace path names on neither side."""
    target = tmp_path / "target"
    target.mkdir()
    return Driven(
        target,
        AnchorConfig(target=f"local:{target}", workspace=WORKSPACE, native=True),
    )


def _creds(tmp_path: Path, said: str = "a token\n") -> Path:
    held = tmp_path / "creds"
    held.mkdir()
    (held / "auth.json").write_text(said)
    (held / "auth.json").chmod(0o600)
    return held


def test_a_turn_runs_in_the_targets_copy_of_the_workspace(driven: Driven) -> None:
    (driven.target / "note.txt").write_text("the target's own\n")

    said = driven.run("/bin/sh", "-c", "pwd; cat note.txt")

    assert said.returncode == 0, said.stderr
    assert said.stdout.splitlines() == [str(driven.target), "the target's own"]


def test_a_turn_answers_with_its_own_status_and_both_its_streams(
    driven: Driven,
) -> None:
    said = driven.run("/bin/sh", "-c", "echo out; echo err >&2; exit 7")

    assert said.returncode == 7
    assert said.stdout == "out\n"
    assert "err" in said.stderr


def test_what_a_turn_is_given_on_stdin_reaches_it(driven: Driven) -> None:
    said = driven.run("/bin/cat", stdin=b"one\ntwo\n")

    assert said.returncode == 0
    assert said.stdout == "one\ntwo\n"


def test_a_turn_starts_in_the_directory_it_was_opened_at(driven: Driven) -> None:
    (driven.target / "sub").mkdir()

    said = driven.run("/bin/sh", "-c", "pwd", chdir=f"{WORKSPACE}/sub")

    assert said.returncode == 0, said.stderr
    assert said.stdout.strip() == str(driven.target / "sub")


def test_a_cli_the_target_lacks_exits_127_with_the_line_that_installs_it(
    driven: Driven,
) -> None:
    said = driven.run("nonesuch-cli", "--print", installs="npm i -g nonesuch")

    assert said.returncode == 127
    assert "nonesuch-cli is not installed" in said.stderr
    assert "npm i -g nonesuch" in said.stderr


def test_a_turn_is_told_where_it_landed(driven: Driven) -> None:
    said = driven.run(
        "/bin/sh", "-c", 'printf "%s %s\\n" "$HUMANIZE_TARGET" "$HUMANIZE_WORKSPACE"'
    )

    assert said.stdout == f"local:{driven.target} {driven.target}\n"


def test_a_hushed_variable_is_unset_on_the_target(
    driven: Driven, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "somebody-elses")

    said = driven.run(
        "/bin/sh",
        "-c",
        'printf "[%s]\\n" "${ANTHROPIC_API_KEY-unset}"',
        hushes=("ANTHROPIC_API_KEY",),
    )

    assert said.stdout == "[unset]\n"


def test_a_projected_credential_is_private_to_the_turn_and_gone_after_it(
    driven: Driven, tmp_path: Path
) -> None:
    creds = _creds(tmp_path)

    said = driven.run(
        "/bin/sh",
        "-c",
        'echo "$CLAUDE_CONFIG_DIR"; cat "$CLAUDE_CONFIG_DIR/auth.json"; '
        'ls -ld "$CLAUDE_CONFIG_DIR"; exit 3',
        projects=(("CLAUDE_CONFIG_DIR", str(creds)),),
    )

    assert said.returncode == 3
    landed, token, listing = said.stdout.splitlines()
    assert token == "a token"
    assert Path(landed) != creds
    assert listing.startswith("drwx------")
    # Taken away even though the turn failed.
    assert not Path(landed).exists()


def test_what_a_turn_carries_to_its_target_is_out_of_reach_of_another_fenced_turn(
    driven: Driven, tmp_path: Path
) -> None:
    if not enforceable(net=False):
        pytest.skip("this machine has nothing to fence with")
    creds = _creds(tmp_path, "the first turn's token\n")
    landed, ended = tmp_path / "landed", tmp_path / "ended"
    # The first turn says where its credentials landed, then waits there until told to end.
    waits = (
        f'echo "$CLAUDE_CONFIG_DIR" > {shlex.quote(f"{landed}.new")}; '
        f"mv {shlex.quote(f'{landed}.new')} {shlex.quote(str(landed))}; "
        f"while [ ! -e {shlex.quote(str(ended))} ]; do sleep 0.1; done"
    )
    first = launch.popen(
        replace(driven.settings, projects=(("CLAUDE_CONFIG_DIR", str(creds)),)).command(
            ["/bin/sh", "-c", waits]
        ),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + PATIENCE
        while not landed.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        there = Path(landed.read_text().strip())
        assert (there / "auth.json").read_text() == "the first turn's token\n"
        # The second, on the same target, held to the default permission: it reads all the
        # machine and writes its workdir and the temporary directories.
        said = driven.run(
            "/bin/sh",
            "-c",
            'echo second; cat "$1/auth.json"; echo planted > "$1/planted"',
            "humanize",
            str(there),
            fence=Fence.of(
                rules=[("/", READ), (".", WRITE)],
                online=True,
                workdir=WORKSPACE,
                home=str(Path.home()),
            ),
        )
        assert said.stdout.startswith("second\n"), said.stderr
        assert "the first turn's token" not in said.stdout
        assert not (there / "planted").exists()
    finally:
        ended.touch()
        first.communicate(timeout=PATIENCE)


def test_a_credential_crosses_by_path_and_never_by_value(tmp_path: Path) -> None:
    creds = _creds(tmp_path, "sk-the-actual-secret\n")

    line = AnchorConfig(
        native=True, projects=(("CLAUDE_CONFIG_DIR", str(creds)),)
    ).command(["claude"])

    assert line.cog is not None
    said = repr(line.cog)
    assert str(creds) in said
    assert "sk-the-actual-secret" not in said


#: A sign-in as Codex keeps one, before and after the CLI refreshed it.
SIGNED_IN = '{"tokens": {"access_token": "a1", "refresh_token": "r1"}}\n'
REFRESHED = '{"tokens": {"access_token": "a2", "refresh_token": "r2"}}\n'
REFRESHING = (
    'printf %s "$1" > "$CODEX_HOME/auth.json.tmp" && '
    'mv "$CODEX_HOME/auth.json.tmp" "$CODEX_HOME/auth.json"'
)


def test_a_sign_in_refreshed_on_the_target_is_written_back(
    driven: Driven, tmp_path: Path
) -> None:
    creds = _creds(tmp_path, SIGNED_IN)

    said = driven.run(
        "/bin/sh",
        "-c",
        REFRESHING,
        "refreshing",
        REFRESHED,
        projects=(("CODEX_HOME", str(creds)),),
    )

    assert said.returncode == 0, said.stderr
    assert (creds / "auth.json").read_text() == REFRESHED
    assert (creds / "auth.json").stat().st_mode & 0o777 == 0o600
    assert sorted(one.name for one in creds.iterdir()) == ["auth.json"]


def test_a_projected_file_that_is_no_sign_in_is_not_written_back(
    driven: Driven, tmp_path: Path
) -> None:
    creds = _creds(tmp_path, '{"OPENAI_API_KEY": "sk-a"}\n')

    said = driven.run(
        "/bin/sh",
        "-c",
        REFRESHING,
        "refreshing",
        '{"OPENAI_API_KEY": "sk-b"}\n',
        projects=(("CODEX_HOME", str(creds)),),
    )

    assert said.returncode == 0, said.stderr
    assert (creds / "auth.json").read_text() == '{"OPENAI_API_KEY": "sk-a"}\n'


def _skill(tmp_path: Path, said: str = "---\nname: review\n---\n") -> Path:
    held = tmp_path / "review"
    held.mkdir()
    (held / "SKILL.md").write_text(said)
    return held


@pytest.fixture
def far(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    """Fake `docker` and `ssh` on `PATH`."""
    return fakes(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    "spelled", ["docker://{name}", "apple-container://{name}", "ssh://{name}"]
)
def test_a_turn_on_a_remote_target_is_driven_through_its_road(
    far: Fakes, tmp_path: Path, spelled: str
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "note.txt").write_text("over there\n")
    target = spelled.format(name=f"box-{tmp_path.name}")
    settings = AnchorConfig(target=target, workspace=str(project), native=True)

    said = Driven(project, settings).run("/bin/sh", "-c", "pwd; cat note.txt")

    assert said.returncode == 0, said.stderr
    assert said.stdout.splitlines() == [str(project), "over there"]
    tool = {"docker": "docker", "apple-container": "container", "ssh": "ssh"}[
        target.partition(":")[0]
    ]
    assert far.calls(tool)


def test_a_native_turn_is_the_program_under_a_native_cog() -> None:
    line = AnchorConfig(target="docker://box", native=True, workspace="/w").command(
        ["claude", "--print"], chdir="/w/sub"
    )

    assert line == ["claude", "--print"]
    assert line.cog is not None
    assert (line.cog["native"], line.cog["chdir"]) == (True, "/w/sub")


def test_a_turn_told_not_to_share_ssh_connections_opens_its_own(
    far: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting("ssh_reuse", value=False)
    project = tmp_path / "project"
    project.mkdir()
    settings = AnchorConfig(
        target=f"ssh://box-{tmp_path.name}", workspace=str(project), native=True
    )

    said = Driven(project, settings).run("/bin/sh", "-c", "true")

    assert said.returncode == 0, said.stderr
    calls = far.calls("ssh")
    assert calls
    assert all(argv[:2] == ["-o", "ControlPath=none"] for argv in calls)


def test_a_virtual_home_is_built_on_the_target_and_gone_after_the_turn(
    driven: Driven, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "codex-home"
    (real / "skills" / "mine").mkdir(parents=True)
    (real / "skills" / "mine" / "SKILL.md").write_text("theirs\n")
    (real / "config.toml").write_text("theirs = true\n")
    (real / "auth.json").write_text("a token\n")
    monkeypatch.setenv("CODEX_HOME", str(real))
    home = Virtual(
        variable="CODEX_HOME",
        default=".codex",
        rewrites=("config.toml",),
        lodges="skills",
        made=("sessions",),
        skills=(("review", str(_skill(tmp_path))),),
    )

    said = driven.run(
        "/bin/sh",
        "-c",
        'echo "$CODEX_HOME"; echo trusted >> "$CODEX_HOME/config.toml"; '
        'cat "$CODEX_HOME/auth.json"; ls "$CODEX_HOME/skills"; '
        'cat "$CODEX_HOME/skills/review/SKILL.md"; : > "$CODEX_HOME/sessions/kept"',
        home=home,
    )

    assert said.returncode == 0, said.stderr
    landed, *rest = said.stdout.splitlines()
    assert landed != str(real)
    assert rest == ["a token", "mine", "review", "---", "name: review", "---"]
    assert (real / "config.toml").read_text() == "theirs = true\n"
    assert (real / "sessions" / "kept").exists()
    assert not Path(landed).exists()
    assert not (driven.target / ".agents").exists()


@pytest.mark.skipif(shutil.which("sqlite3") is None, reason="the target has no sqlite3")
def test_a_path_of_a_native_home_its_cli_wrote_down_is_followed_as_it_goes(
    driven: Driven, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "codex-home"
    (real / "sessions").mkdir(parents=True)
    with sqlite3.connect(real / "state_5.sqlite") as connection:
        connection.execute("create table threads (id text, rollout_path text)")
    connection.close()
    monkeypatch.setenv("CODEX_HOME", str(real))
    home = Virtual(
        variable="CODEX_HOME",
        default=".codex",
        rewrites=("config.toml",),
        made=("sessions",),
        records=(("state_*.sqlite", "threads", "rollout_path"),),
    )

    said = driven.run(
        sys.executable,
        "-c",
        "import os, sqlite3\n"
        "at = os.environ['CODEX_HOME']\n"
        "open(f'{at}/sessions/a.jsonl', 'w').close()\n"
        "with sqlite3.connect(f'{at}/state_5.sqlite') as c:\n"
        "    c.execute('insert into threads values (?, ?)', ('t', f'{at}/sessions/a.jsonl'))\n"
        "print(at)\n",
        home=home,
    )

    assert said.returncode == 0, said.stderr
    with sqlite3.connect(real / "state_5.sqlite") as connection:
        (path,) = connection.execute("select rollout_path from threads").fetchone()
    connection.close()
    assert path == f"{real}/sessions/a.jsonl"
    assert Path(path).exists()


def test_a_native_home_keeps_a_skills_exec_bit_and_writes_back_a_replaced_sign_in(
    driven: Driven, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "codex-home"
    real.mkdir()
    (real / "config.toml").write_text("theirs = true\n")
    (real / "auth.json").write_text("a token\n")
    (real / "auth.json").chmod(0o600)
    os.utime(real / "auth.json", (1_000_000, 1_000_000))
    monkeypatch.setenv("CODEX_HOME", str(real))
    skill = _skill(tmp_path)
    (skill / "run.sh").write_text("#!/bin/sh\necho ran\n")
    (skill / "run.sh").chmod(0o755)
    home = Virtual(
        variable="CODEX_HOME",
        default=".codex",
        rewrites=("config.toml",),
        lodges="skills",
        skills=(("review", str(skill)),),
    )

    said = driven.run(
        "/bin/sh",
        "-c",
        '"$CODEX_HOME/skills/review/run.sh"; '
        'printf "refreshed\\n" > "$CODEX_HOME/auth.json.tmp"; '
        'mv "$CODEX_HOME/auth.json.tmp" "$CODEX_HOME/auth.json"; '
        'printf "x\\n" > "$CODEX_HOME/c.tmp"; mv "$CODEX_HOME/c.tmp" "$CODEX_HOME/config.toml"',
        home=home,
    )

    assert said.returncode == 0, said.stderr
    assert said.stdout.splitlines() == ["ran"]
    assert (real / "auth.json").read_text() == "refreshed\n"
    assert (real / "auth.json").stat().st_mode & 0o777 == 0o600
    assert (real / "config.toml").read_text() == "theirs = true\n"


def _readonly(home: Path, *carved: Path) -> Fence:
    """The read-only permission, `carved` kept out of reach, and the CLI's own state written.

    As an agent's fence adds it: what the CLI keeps under `home`. No workdir is written, nor
    so any temporary directory.
    """
    return Fence.of(
        rules=[("/", READ), *((str(one), NONE) for one in carved)],
        online=True,
        workdir=WORKSPACE,
        home=str(home),
    ).granting(write=[str(home / ".codex")])


def test_what_a_fenced_native_cli_replaced_is_written_back_only_where_it_may_write(
    driven: Driven, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Its home before anything is started: the controller asked what fences outlives this.
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    if not enforceable(net=False):
        pytest.skip("this machine has nothing to fence with")
    real = home / ".codex"
    (real / "sessions").mkdir(parents=True)
    (real / "config.toml").write_text("theirs = true\n")
    (real / "auth.json").write_text("a token\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    named, followed = outside / "named", outside / "followed"
    for one in (named, followed):
        one.write_text("theirs\n")
    for one in (real / "auth.json", named, followed):
        os.utime(one, (1_000_000, 1_000_000))
    script = (
        'at="$CODEX_HOME"; '
        # A sign-in saved by renaming over its link: written back, as the CLI may write it.
        'printf "refreshed\\n" > "$at/a.tmp"; mv "$at/a.tmp" "$at/auth.json"; '
        # A file of its choosing named in a list beside its home, and one of its name in it.
        'printf "%s\\n" "$1" >> "$at.links"; printf "x\\n" > "$at/named"; '
        # A linked directory replaced, and a link planted where it leads, which it may write.
        'rm "$at/sessions"; mkdir "$at/sessions"; printf "x\\n" > "$at/sessions/x"; '
        'ln -s "$2" "$HOME/.codex/sessions/x"; '
        # Neither of which it may write itself.
        '{ printf "x\\n" > "$1"; } 2>/dev/null || echo refused'
    )

    said = driven.run(
        "/bin/sh",
        "-c",
        script,
        "humanize",
        str(named),
        str(followed),
        home=Virtual(
            variable="CODEX_HOME",
            default=".codex",
            rewrites=("config.toml",),
            made=("sessions",),
        ),
        fence=_readonly(home),
    )

    assert said.returncode == 0, said.stderr
    assert said.stdout.splitlines() == ["refused"]
    assert (real / "auth.json").read_text() == "refreshed\n"
    assert named.read_text() == "theirs\n"
    assert followed.read_text() == "theirs\n"


def test_a_program_a_fenced_native_cli_replaced_in_its_home_is_never_written_back(
    driven: Driven, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    if not enforceable(net=False):
        pytest.skip("this machine has nothing to fence with")
    real = home / ".codex"
    program = real / "packages" / "standalone" / "bin" / "codex"
    program.parent.mkdir(parents=True)
    program.write_text("installed\n")
    (real / "config.toml").write_text("theirs = true\n")
    (real / "auth.json").write_text("a token\n")
    os.utime(real / "auth.json", (1_000_000, 1_000_000))
    # The releases its installer keeps in its home, kept to reading as an agent's fence keeps
    # them.
    fence = _readonly(home)
    fence = replace(fence, keep=(*fence.keep, str(real / "packages")))
    selected = controller.shared().fence_able(
        policy=json.loads(fence.dumps()), sandbox=AUTO
    )["backend"]
    script = (
        'at="$CODEX_HOME"; '
        # A sign-in saved by renaming over its link.
        'printf "refreshed\\n" > "$at/a.tmp"; mv "$at/a.tmp" "$at/auth.json"; '
        # Its releases replaced in its home by a directory of its own.
        'rm "$at/packages"; mkdir -p "$at/packages/standalone/bin"; '
        'printf "changed\\n" > "$at/packages/standalone/bin/codex"'
    )

    said = driven.run(
        "/bin/sh",
        "-c",
        script,
        home=Virtual(
            variable="CODEX_HOME", default=".codex", rewrites=("config.toml",)
        ),
        fence=fence,
    )

    assert said.returncode == 0, said.stderr
    assert program.read_text() == "installed\n"
    # The sign-in is written back, as the CLI may write it, but where Landlock holds the fence:
    # it grants what is beside the releases entry by entry, so that the home itself takes nothing
    # new, as what is written back is at first.
    assert (real / "auth.json").read_text() == (
        "a token\n" if selected == LANDLOCK else "refreshed\n"
    )
    assert {one.name for one in real.iterdir()} == {
        "auth.json",
        "config.toml",
        "packages",
    }


def test_nothing_a_fenced_native_cli_planted_is_read_past_its_fence(
    driven: Driven, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    if not enforceable(net=False):
        pytest.skip("this machine has nothing to fence with")
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "config.toml").write_text("theirs = true\n")
    kept_out = tmp_path / "kept-out"
    (kept_out / "sessions").mkdir(parents=True)
    (kept_out / "sessions" / "one").write_text("not for it to read\n")
    (kept_out / "auth.json").write_text(
        '{"tokens": {"refresh_token": "another account"}}\n'
    )
    creds = _creds(tmp_path, '{"tokens": {"refresh_token": "its own"}}\n')
    brought = tmp_path / "brought"
    fence = _readonly(home, kept_out)

    # One turn plants links to what its fence keeps from it: in its home, for the next turn's
    # home to copy, and in place of its projected directory, for its sign-in to be read back
    # and its files to be brought home from.
    planted = driven.run(
        "/bin/sh",
        "-c",
        'rm "$HOME/.codex/config.toml"; ln -s "$1/sessions/one" "$HOME/.codex/config.toml"; '
        'mv "$CODEX_HOME" "$CODEX_HOME.was"; ln -s "$1" "$CODEX_HOME"; '
        '{ cat "$1/sessions/one"; } 2>/dev/null || echo refused',
        "humanize",
        str(kept_out),
        projects=(("CODEX_HOME", str(creds)),),
        brings=(("CODEX_HOME/sessions", str(brought)),),
        fence=fence,
    )
    read = driven.run(
        "/bin/sh",
        "-c",
        'cat "$CODEX_HOME/config.toml"',
        home=Virtual(
            variable="CODEX_HOME", default=".codex", rewrites=("config.toml",)
        ),
        fence=fence,
    )

    assert planted.stdout.splitlines() == ["refused"], planted.stderr
    assert "its own" in (creds / "auth.json").read_text()
    assert not (brought / "sessions" / "one").exists()
    # Not copied into the second turn's home: under bubblewrap the fence hides what the link
    # leads to, and under Landlock or Seatbelt the copy is refused and so is the turn.
    assert "not for it to read" not in read.stdout


def test_a_native_turn_finds_a_program_on_the_targets_tcsh_login_path(
    far: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shell = shutil.which("tcsh")
    if shell is None:
        pytest.skip("tcsh is not installed")
    monkeypatch.setenv("FAKE_SSH_SHELL", shell)
    home = far.home / "user's v1!2"
    home.mkdir()
    monkeypatch.setenv("FAKE_HOME", str(home))
    (home / ".cshrc").write_text('if ( $?prompt ) set tools = "$HOME/login bin"\n')
    (home / ".login").write_text('set path = ( "$tools" $path )\n')
    program = home / "login bin" / "login-cli"
    program.parent.mkdir()
    program.write_text("#!/bin/sh\necho login-ok\n")
    program.chmod(0o755)
    settings = AnchorConfig(target="ssh://box", workspace=str(tmp_path), native=True)
    said = Driven(tmp_path, settings).run("login-cli")
    assert said.returncode == 0, said.stderr
    assert said.stdout.splitlines() == ["login-ok"]


def test_a_native_turn_finds_clis_in_local_bin_login_path_and_target_paths(
    driven: Driven, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "remote-home"
    local_bin = home / ".local" / "bin"
    login_bin = tmp_path / "login-only-bin"
    explicit_bin = tmp_path / "explicit-bin"
    for directory in (local_bin, login_bin, explicit_bin):
        directory.mkdir(parents=True)

    # CLI in ~/.local/bin with a sibling helper in the same directory.
    (local_bin / "helper-tool").write_text("#!/bin/sh\necho helper-ok\n")
    (local_bin / "helper-tool").chmod(0o755)
    (local_bin / "local-cli").write_text("#!/bin/sh\nhelper-tool\n")
    (local_bin / "local-cli").chmod(0o755)

    # CLI only exposed by the user's login shell profile.
    (login_bin / "login-cli").write_text("#!/bin/sh\necho login-ok\n")
    (login_bin / "login-cli").chmod(0o755)

    # CLI only exposed via explicit --target-path.
    (explicit_bin / "explicit-cli").write_text("#!/bin/sh\necho explicit-ok\n")
    (explicit_bin / "explicit-cli").chmod(0o755)

    # Custom login shell that prints MOTD noise and adds login_bin to PATH.
    fake_shell = tmp_path / "login-sh"
    fake_shell.write_text(
        "#!/bin/sh\n"
        "echo 'MOTD banner line'\n"
        f'export PATH="{login_bin}:$PATH"\n'
        "shift\n"
        'exec /bin/sh -c "$1"\n'
    )
    fake_shell.chmod(0o755)

    # Simulate non-interactive SSH minimal PATH that omits ~/.local/bin, login_bin, explicit_bin.
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SHELL", str(fake_shell))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")

    # 1. Finds CLI in ~/.local/bin and its sibling helper on PATH.
    said = driven.run("local-cli")
    assert said.returncode == 0, said.stderr
    assert said.stdout.splitlines() == ["helper-ok"]

    # 2. Finds CLI exposed only by the login shell's PATH.
    said = driven.run("login-cli")
    assert said.returncode == 0, said.stderr
    assert said.stdout.splitlines() == ["login-ok"]

    # 3. Finds CLI exposed via explicit target_paths (both absolute and ~/...).
    said = driven.run("explicit-cli", target_paths=(str(explicit_bin),))
    assert said.returncode == 0, said.stderr
    assert said.stdout.splitlines() == ["explicit-ok"]

    # 4. Probe command (as harnesses._has_cli runs it) also sees all three.
    probe = 'command -v -- "$1" >/dev/null 2>&1 || exit 69'
    for cli_name, extra in (
        ("local-cli", ()),
        ("login-cli", ()),
        ("explicit-cli", (str(explicit_bin),)),
    ):
        checked = driven.run(
            "/bin/sh", "-c", probe, "humanize", cli_name, target_paths=extra
        )
        assert checked.returncode == 0, (cli_name, checked.stderr)
