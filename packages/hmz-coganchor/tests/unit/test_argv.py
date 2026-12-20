"""The `coganchor cog` options, written out from the settings a session runs under."""

from __future__ import annotations

from pathlib import Path

import pytest

from hmz.coganchor.anchor import AnchorConfig
from hmz.coganchor.argv import cog, forget, kept
from hmz.coganchor.fence import READ, WRITE, Fence
from hmz.coganchor.homes import Virtual

SUPERVISED = AnchorConfig(
    target="ssh://box",
    harness="local",
    workspace="/srv/project",
    chdir="/srv/project/sub",
    remote_path="/data/project",
    shadow="/mirror",
    local_paths=("/srv/project/.venv", "/srv/project/node_modules"),
    local_execs=("/usr/local/bin",),
    private=("ANTHROPIC_API_KEY",),
    redirects=(("/home/me/.claude", "/accounts/one/.claude"),),
    net="remote",
    net_allow=("api.example.com:443",),
    token="-starts-with-a-dash",
    force=True,
)

NATIVE = AnchorConfig(
    target="docker://box",
    native=True,
    hushes=("ANTHROPIC_API_KEY",),
    projects=(("CODEX_HOME", "/accounts/codex"),),
    home=Virtual(
        variable="CODEX_HOME",
        default=".codex",
        rewrites=("config.toml",),
        lodges="skills",
        private=("sessions", "state_*.sqlite*"),
        skills=(("review", "/flows/skills/review"),),
    ),
    brings=(("CODEX_HOME/sessions", "/epic/codex"),),
    tells="/tmp/homes",
    installs="npm install -g some-cli",
)

FENCED = AnchorConfig(
    target="local",
    fence=Fence.of(
        rules=[("~", READ), (".", WRITE)],
        online=False,
        workdir="/srv/project",
        home="/home/me",
        hosts=["api.example.com"],
    ),
)


def test_a_secret_is_kept_in_a_file_only_its_user_reads() -> None:
    held = Path(kept("s3cret"))

    assert "s3cret" not in str(held)
    assert held.read_text() == "s3cret"
    assert held.stat().st_mode & 0o077 == 0
    assert kept("s3cret") == str(held)

    forget("s3cret")

    assert not held.exists()


def test_the_defaults_are_said_to_the_controller_as_the_target_and_net_alone() -> None:
    assert cog(AnchorConfig()) == {"target": "local", "net": "local"}


def test_a_supervised_session_is_said_to_the_controller_option_by_option() -> None:
    assert cog(SUPERVISED) == {
        "target": "ssh://box",
        "net": "remote",
        "workspace": "/srv/project",
        "chdir": "/srv/project/sub",
        "remote-path": "/data/project",
        "shadow": "/mirror",
        "token": "-starts-with-a-dash",
        "local-path": ["/srv/project/.venv", "/srv/project/node_modules"],
        "local-exec": ["/usr/local/bin"],
        "net-allow": ["api.example.com:443"],
        "private": ["ANTHROPIC_API_KEY"],
        "redirect": ["/home/me/.claude=/accounts/one/.claude"],
        "force": True,
    }


def test_a_native_session_is_said_to_the_controller_option_by_option() -> None:
    said = cog(NATIVE)

    assert NATIVE.home is not None
    assert said == {
        "target": "docker://box",
        "net": "local",
        "installs": "npm install -g some-cli",
        "home": NATIVE.home.dumps(),
        "tell": "/tmp/homes",
        "hush": ["ANTHROPIC_API_KEY"],
        "project": ["CODEX_HOME=/accounts/codex"],
        "bring": ["CODEX_HOME/sessions=/epic/codex"],
        "native": True,
    }


def test_a_fence_and_a_harness_elsewhere_are_said_to_the_controller() -> None:
    assert FENCED.fence is not None
    assert cog(FENCED)["fence"] == FENCED.fence.dumps()
    assert cog(AnchorConfig(target="ssh://box", harness="same"))["harness"] == "same"


def test_target_paths_are_validated_and_said_to_the_controller() -> None:
    cfg = AnchorConfig(
        target="ssh://box",
        native=True,
        target_paths=("~/.local/bin", "/opt/tools/bin", "~"),
    )
    assert cog(cfg)["target-path"] == ["~/.local/bin", "/opt/tools/bin", "~"]

    for bad in ("relative/bin", "/a:/b", "/a\nb"):
        with pytest.raises(ValueError, match="unsupported target-path"):
            AnchorConfig(target="ssh://box", native=True, target_paths=(bad,))
