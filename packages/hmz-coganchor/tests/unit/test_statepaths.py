"""`hmz.coganchor.statepaths`: which files are the agent's own rather than the project's."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import statepaths
from hmz.coganchor.fence import NONE, WRITE, Fence
from hmz.coganchor.statepaths import profile_for, resolve

if TYPE_CHECKING:
    from pathlib import Path


def _program(at: Path, first: str = "#!/bin/sh\n") -> Path:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(first + "exit 0\n", encoding="utf-8")
    at.chmod(0o755)
    return at


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A resolved scratch root with its own `HOME` and an empty `PATH`."""
    held = tmp_path.resolve()
    (held / "home").mkdir()
    monkeypatch.setenv("HOME", str(held / "home"))
    monkeypatch.setenv("PATH", str(held / "empty"))
    return held


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("claude", "claude"),
        ("cursor-agent", "cursor-agent"),
        ("dsh-jsonrpc-agent-darwin-arm64", "dsh"),
        ("/opt/x/dsh-jsonrpc-agent-linux", "dsh"),
    ],
)
def test_profile_for_a_known_agent(name: str, expected: str) -> None:
    found = profile_for(name)
    assert found.name == expected
    assert found.state_paths


def test_profile_for_an_unknown_agent_is_generic() -> None:
    found = profile_for("/somewhere/my-agent")
    assert found == statepaths.AgentProfile(name="my-agent")
    assert found.state_paths == ()


def test_resolve_refuses_no_command() -> None:
    with pytest.raises(ValueError, match="no agent command"):
        resolve([])


@pytest.mark.parametrize("command", ["claude", "/nowhere/claude"])
def test_resolve_refuses_an_agent_that_is_not_there(root: Path, command: str) -> None:
    with pytest.raises(FileNotFoundError, match="not found"):
        resolve([command])


def test_resolve_keeps_the_agents_own_state_and_humanizes_here(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = _program(root / "bin" / "claude")
    monkeypatch.setenv("PATH", str(root / "bin"))

    found = resolve(["claude", "-p", "hi"])

    home = root / "home"
    assert found.profile.name == "claude"
    assert found.program == str(program)
    assert found.argv == [str(program), "-p", "hi"]
    assert found.local_paths == sorted(found.local_paths)
    for kept in (
        ".claude",
        ".claude.json",
        ".hmz",
        ".cache/humanize",
        ".cache/hmz",
        ".config/hmz",
        ".local/share/hmz",
        ".local/state/hmz",
    ):
        assert str(home / kept) in found.local_paths
    assert str(program) in found.local_programs
    assert str(home / ".claude") in found.local_programs
    assert "/bin/sh" in found.local_programs  # the interpreter it names outright


def test_resolve_keeps_humanizes_own_wherever_xdg_moves_it(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _program(root / "bin" / "claude")
    monkeypatch.setenv("PATH", str(root / "bin"))
    for variable, under in (
        ("XDG_CONFIG_HOME", "conf"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
        ("XDG_CACHE_HOME", "cache"),
    ):
        monkeypatch.setenv(variable, str(root / under))

    found = resolve(["claude"])

    for under in ("conf", "data", "state", "cache"):
        assert str(root / under / "hmz") in found.local_paths
    # And the defaults still, where an earlier process may have left something.
    assert str(root / "home" / ".local/state/hmz") in found.local_paths


def test_resolve_ignores_a_relative_xdg_directory(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _program(root / "bin" / "claude")
    monkeypatch.setenv("PATH", str(root / "bin"))
    monkeypatch.setenv("XDG_STATE_HOME", "relative/state")

    found = resolve(["claude"])

    assert not any("relative" in one for one in found.local_paths)


def test_resolve_follows_a_link_to_the_real_program(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = _program(root / "real" / "grok")
    (root / "bin").mkdir()
    (root / "bin" / "grok").symlink_to(real)
    monkeypatch.setenv("PATH", str(root / "bin"))

    found = resolve(["grok"])

    assert found.program == str(real)
    assert found.argv == [str(root / "bin" / "grok")]
    assert {str(real), str(root / "bin" / "grok")} <= set(found.local_programs)


def test_resolve_takes_a_path_as_it_is_written(root: Path) -> None:
    program = _program(root / "elsewhere" / "kimi")
    found = resolve([str(program), "--yolo"])
    assert found.profile.name == "kimi"
    assert found.argv == [str(program), "--yolo"]


def test_an_env_shebang_claims_every_place_the_interpreter_could_be(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _program(root / "bin" / "qwen", "#!/usr/bin/env node\n")
    node = _program(root / "tools" / "node")
    monkeypatch.setenv(
        "PATH", os.pathsep.join([str(root / "bin"), str(root / "tools")])
    )

    found = resolve(["qwen"])

    assert "/usr/bin/env" in found.local_programs
    assert str(root / "bin" / "node") in found.local_programs  # a miss, kept here too
    assert str(node) in found.local_programs


@pytest.mark.parametrize(
    "shebang", ["#!/usr/bin/env -S node --flag\n", "#!/usr/bin/env FOO=1 node\n"]
)
def test_an_env_shebang_reads_past_flags_and_variables(
    root: Path, monkeypatch: pytest.MonkeyPatch, shebang: str
) -> None:
    _program(root / "bin" / "pi", shebang)
    monkeypatch.setenv("PATH", str(root / "bin"))
    assert str(root / "bin" / "node") in resolve(["pi"]).local_programs


def test_an_env_shebang_naming_a_path_keeps_that_path(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _program(root / "bin" / "pi", f"#!/usr/bin/env {root}/opt/node\n")
    monkeypatch.setenv("PATH", str(root / "bin"))
    assert str(root / "opt" / "node") in resolve(["pi"]).local_programs


def test_an_npm_package_keeps_the_programs_beside_its_own(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = root / "lib" / "node_modules" / "@x" / "mimo" / "bin"
    launcher = _program(package / "mimo")
    native = _program(package / ".mimocode")
    (package / "README").write_text("not a program", encoding="utf-8")
    shims = root / "lib" / "node_modules" / ".bin"
    shims.mkdir()
    (shims / "mimo").symlink_to(launcher)
    monkeypatch.setenv("PATH", str(shims))

    found = resolve(["mimo"])

    assert {str(launcher), str(native)} <= set(found.local_programs)
    assert str(package / "README") not in found.local_programs


def test_a_program_outside_a_package_keeps_no_neighbours(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _program(root / "bin" / "pi")
    neighbour = _program(root / "bin" / "other")
    monkeypatch.setenv("PATH", str(root / "bin"))
    assert str(neighbour) not in resolve(["pi"]).local_programs


def test_a_clis_programs_never_hand_over_the_home_it_is_reached_through(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A home that is a link, as hosts that keep homes elsewhere have it, and a CLI loose in it:
    # reading either the link or where it leads would read the whole home.
    real = root / "elsewhere"
    program = _program(real / "cli")
    home = root / "linked"
    home.symlink_to(real)
    loose = _program(root / "loose")
    prefixed = _program(root / "tools" / "bin" / "prefixed")
    (root / "tools" / "lib").mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, (home, root, prefixed.parent))))

    read = statepaths.programs("cli", Fence())

    assert str(program) in read
    assert str(home) not in read
    assert str(real) not in read
    # Nor a directory above it, as the one a program kept loose there sits in; an install
    # prefix beneath that directory is read as ever.
    read = statepaths.programs("loose", Fence())
    assert str(loose) in read
    assert str(root) not in read
    assert str(root / "tools") in statepaths.programs("prefixed", Fence())


def test_what_the_agent_puts_where_its_fence_writes_is_never_read_for_its_cli(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Codex installed with npm, and, in its state, the store its standalone installer would keep
    # releases in: put there by an agent, as a link to what its fence keeps it from.
    program = _program(root / "npm" / "bin" / "codex")
    monkeypatch.setenv("PATH", str(program.parent))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    state = root / "home" / ".codex"
    secret = root / "home" / "secret"
    (secret / "bin").mkdir(parents=True)
    state.mkdir()
    (state / "packages").symlink_to(secret)
    fence = Fence(write=(str(state),))

    read = statepaths.programs("codex", fence)

    assert str(program) in read
    assert not [one for one in read if one.startswith((str(state), str(secret)))]
    # Kept instead, so that no fenced turn changes it again.
    assert str(state / "packages") in statepaths.made("codex")


def test_a_link_on_the_way_to_a_clis_program_in_its_state_is_kept_by_its_name(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A CLI whose installer keeps every version in the CLI's state, with a link to the one that
    # runs, which its command on `PATH` leads through and which no driver names.
    state = root / "home" / ".opencode"
    program = _program(state / "versions" / "1.0.0" / "bin" / "opencode")
    (state / "current").symlink_to(state / "versions" / "1.0.0")
    command = root / "bin" / "opencode"
    command.parent.mkdir()
    command.symlink_to(state / "current" / "bin" / "opencode")
    monkeypatch.setenv("PATH", str(command.parent))
    fence = Fence.of(
        rules=[("/", NONE), (".", WRITE)],
        online=True,
        workdir=root / "work",
        home=root / "home",
    )

    kept = statepaths.held(statepaths.made("opencode"), [state], fence, here=True)

    assert str(state / "current") in kept
    assert str(program) in kept
    assert str(program.parent) in kept
    assert str(state) not in kept
