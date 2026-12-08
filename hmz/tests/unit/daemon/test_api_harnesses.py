"""`hmz.daemon.api.harnesses`: where each harness finds its user's skills, off its profile."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.daemon.api import harnesses

if TYPE_CHECKING:
    from pathlib import Path


def _profile(name: str, home: Path, **globs: tuple[str, ...]) -> Any:
    return SimpleNamespace(
        name=name,
        aliases=(name, f"{name}-code"),
        skills=globs.get("skills", ()),
        config=globs.get("config", ()),
        shared=globs.get("shared", ()),
        directory=lambda: home / f".{name}",
        configuration=lambda: home / ".config",
    )


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with three harnesses known and one of them installed."""
    import hmz.coganchor.backends

    monkeypatch.setenv("HOME", str(tmp_path))
    known = (
        _profile(
            "codex",
            tmp_path,
            skills=("skills/*/SKILL.md", "skills/.system/*.md"),
            shared=(".agents/skills/*/SKILL.md",),
        ),
        _profile("opencode", tmp_path, config=("opencode/skills/*/SKILL.md",)),
        _profile("litellm", tmp_path),
    )
    monkeypatch.setattr(hmz.coganchor.backends, "profiles", lambda: known)

    def program(name: str) -> str | None:
        return "/bin/codex" if name == "codex" else None

    monkeypatch.setattr(hmz.coganchor.backends, "program", program)
    return tmp_path


def test_each_harness_says_its_own_skills_folder_first(home: Path) -> None:
    assert harnesses.skills() == [
        {
            "harness": "codex",
            "aliases": ["codex", "codex-code"],
            "installed": True,
            # A glob that names no skill's `SKILL.md` names no folder of skills.
            "folders": [str(home / ".codex/skills"), str(home / ".agents/skills")],
        },
        {
            "harness": "opencode",
            "aliases": ["opencode", "opencode-code"],
            "installed": False,
            "folders": [str(home / ".config/opencode/skills")],
        },
        {
            "harness": "litellm",
            "aliases": ["litellm", "litellm-code"],
            "installed": False,
            "folders": [],
        },
    ]


def test_the_method_answers_every_harness(home: Path) -> None:
    said = harnesses.METHODS["harnesses.skills"](mock.Mock(params={}))

    assert [one["harness"] for one in said["harnesses"]] == [
        "codex",
        "opencode",
        "litellm",
    ]
