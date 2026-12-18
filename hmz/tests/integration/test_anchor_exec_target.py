"""An `exec://` target, reached through a prefix of somebody else's, by a real controller.

The prefix is a script of the test's own standing in for whatever a driver would hand over --
a platform's own CLI, a bridge -- which runs the words it is handed on this machine under a home
of its own. Through it the controller asks the far side what it is, ships `coganchor` into that
home's cache, and opens an anchor whose files and commands are then reached as any other's.
"""

from __future__ import annotations

import hashlib
import platform
import shlex
from typing import TYPE_CHECKING
from urllib.parse import quote

import pytest

from hmz.coganchor import binary
from hmz.coganchor.anchor import AnchorConfig
from hmz.coganchor.tailing import road
from hmz.coganchor.transport import Road, Target
from tests.integration.doubles_anchor import controlled, packed, unpacked

if TYPE_CHECKING:
    from pathlib import Path

#: The directory a client names, which the anchor answers from a real one.
VIRTUAL = "/project"

#: How long anything here may take before it is a hang.
PATIENCE = 60


def _prefix(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Writes the prefix script, and says where it is, its far home, and its log."""
    far = tmp_path / "far-home"
    far.mkdir()
    log = tmp_path / "prefix.log"
    prefix = tmp_path / "prefix.sh"
    prefix.write_text(
        "#!/bin/sh\n"
        f'echo "$1" >> {shlex.quote(str(log))}\n'
        "unset XDG_CACHE_HOME\n"
        f'exec env HOME={shlex.quote(str(far))} "$@"\n'
    )
    prefix.chmod(0o755)
    return prefix, far, log


def test_an_anchor_opened_through_an_exec_prefix_serves_files_and_commands(
    tmp_path: Path,
) -> None:
    prefix, far, log = _prefix(tmp_path)
    real = tmp_path / "target"
    real.mkdir()
    target = f"exec://t-{tmp_path.name}?argv={quote(str(prefix), safe='/')}"

    with controlled() as control:
        opened = control.call(
            "anchors.open",
            target=target,
            exports=[{"virtual": VIRTUAL, "real": str(real.resolve())}],
        )
        anchor = opened["anchor"]
        started = control.call(
            "exec.start",
            anchor=anchor,
            argv=["/bin/sh", "-c", 'uname -a; echo "$HOME"'],
            cwd=VIRTUAL,
            env={},
            tty=False,
        )
        control.call("exec.stdin", exec=started["exec"], data="", eof=True)
        exited = control.until("exec.exited", started["sub"], timeout=PATIENCE)
        said = control.said("exec.output", started["sub"])
        control.call(
            "fs.write",
            anchor=anchor,
            path=f"{VIRTUAL}/note.txt",
            offset=0,
            data=packed(b"through the prefix\n"),
        )
        read = control.call(
            "fs.read", anchor=anchor, path=f"{VIRTUAL}/note.txt", offset=0
        )
        control.call("anchors.close", anchor=anchor)

    assert exited.get("exit_code") == 0
    out = said.get(1, b"").decode().splitlines()
    assert out[0].startswith(platform.system())
    # The anchor runs where the prefix put it, and its commands under its environment.
    assert out[1] == str(far)
    assert unpacked(read["data"]) == b"through the prefix\n"
    assert (real / "note.txt").read_bytes() == b"through the prefix\n"
    digest = hashlib.sha256(binary.here().read_bytes()).hexdigest()[:16]
    landed = far / ".cache" / "hmz"
    assert [one.name for one in landed.iterdir()] == [f"coganchor-{digest}"]
    # Probed, shipped to, then started: everything reached it through the prefix.
    assert len(log.read_text().splitlines()) >= 3


@pytest.mark.parametrize(
    ("custom", "shared"),
    [(False, False), (True, False), (True, True)],
    ids=["default", "private", "shared"],
)
def test_a_fenced_target_runs_its_build_and_hides_only_a_private_cache(
    tmp_path: Path, custom: bool, shared: bool
) -> None:
    prefix, far, _ = _prefix(tmp_path)
    target = f"exec://t-{tmp_path.name}?argv={quote(str(prefix), safe='/')}"
    cache = far / ".cache" / "hmz"
    if custom:
        cache = far / "tools" / "builds"
        target += f"&cache={quote(str(cache), safe='/')}"
    cache.mkdir(parents=True)
    cache.chmod(0o770 if shared else 0o700)
    note = cache / "note"
    note.write_text("original\n")
    # Grant a shared directory itself, or a directory containing the private store.
    work = cache if shared else cache.parent
    with controlled() as control:
        if not control.call("targets.check", target=target)["fence"]["fs"]:
            pytest.skip("this target cannot fence a command")
        opened = control.call(
            "anchors.open",
            target=target,
            exports=[{"virtual": VIRTUAL, "real": str(work.resolve())}],
        )
        (build,) = cache.glob("coganchor-*")
        started = control.call(
            "exec.start",
            anchor=opened["anchor"],
            argv=[
                "/bin/sh",
                "-c",
                '"$1" --version || exit 1; cat "$2" || echo hidden; echo changed > "$2" || :',
                "check",
                str(build),
                str(note),
            ],
            cwd=VIRTUAL,
            env={},
            tty=False,
            fence={"rules": [["/", "read"], [".", "write"]], "online": True},
        )
        control.call("exec.stdin", exec=started["exec"], data="", eof=True)
        exited = control.until("exec.exited", started["sub"], timeout=PATIENCE)
        said = control.said("exec.output", started["sub"])
        control.call("anchors.close", anchor=opened["anchor"])

    assert exited.get("exit_code") == 0, said.get(2)
    version, contents = said[1].splitlines()
    assert version.startswith(b"coganchor ")
    assert contents == (b"original" if shared else b"hidden")
    assert note.read_text() == ("changed\n" if shared else "original\n")


def test_the_python_half_reads_an_exec_target_and_runs_down_its_road(
    tmp_path: Path,
) -> None:
    prefix, far, _ = _prefix(tmp_path)
    target = f"exec://t?argv={quote(str(prefix), safe='/')}"

    # A harness on it, whose sessions are tailed down the same road.
    way = road(AnchorConfig(target=target, harness="same"))
    assert way is not None
    assert way == Road.to(Target.parse(target))
    ran = way.run(["/bin/sh", "-c", 'echo "$HOME"'])

    assert ran.returncode == 0
    assert ran.stdout.decode().strip() == str(far)
