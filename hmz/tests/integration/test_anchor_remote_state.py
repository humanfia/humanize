"""The host probe discovers the current state path without moving an earlier release's data."""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

from hmz.runtime.flowing.environing_ssh import PROBE_SCRIPT, facts_of

if TYPE_CHECKING:
    from pathlib import Path


def test_the_remote_probe_leaves_earlier_envs_and_uses_current_xdg_state(
    tmp_path: Path,
) -> None:
    envs = [tmp_path / name / "envs" for name in (".hmz", "custom")]
    for at in envs:
        at.mkdir(parents=True)
        (at / "file").write_text("kept")

    ran = subprocess.run(
        ["/bin/sh", "-c", PROBE_SCRIPT],
        env={
            "HOME": str(tmp_path),
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "HUMANIZE_HOME": "custom",
            "PATH": os.environ["PATH"],
        },
        cwd="/",
        capture_output=True,
        text=True,
        check=True,
    )
    facts = facts_of(ran.stdout)
    assert facts.state == tmp_path / "state/hmz"
    assert facts.state.joinpath("envs") not in envs
    assert not (tmp_path / "state").exists()
    assert [(at / "file").read_text() for at in envs] == ["kept", "kept"]
