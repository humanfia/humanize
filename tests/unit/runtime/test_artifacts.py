"""One run's artifacts: the paths they are registered under and what is read off them."""

from __future__ import annotations

import hashlib
import json
import struct
from typing import TYPE_CHECKING, Any

import pytest

from hmz.runtime import artifacts

if TYPE_CHECKING:
    from pathlib import Path


def png(width: int, height: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x06\x00\x00\x00"
        + b"\x00" * 8
    )


def jpeg(width: int, height: int) -> bytes:
    frame = (
        b"\xff\xc0"
        + struct.pack(">H", 17)
        + b"\x08"
        + struct.pack(">HH", height, width)
        + b"\x03"
        + b"\x00" * 9
    )
    return b"\xff\xd8\xff\xe0\x00\x04\x00\x00" + frame + b"\xff\xd9"


def mp4(timescale: int, duration: int) -> bytes:
    body = (
        b"\x00\x00\x00\x00"
        + b"\x00" * 8
        + struct.pack(">I", timescale)
        + struct.pack(">I", duration)
        + b"\x00" * 80
    )
    header = struct.pack(">I4s", 8 + len(body), b"mvhd")
    ftyp = struct.pack(">I4s", 16, b"ftyp") + b"isom\x00\x00\x02\x00"
    return ftyp + header + body


def test_a_picture_is_described_by_its_header(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(png(320, 180))
    (tmp_path / "b.jpg").write_bytes(jpeg(40, 30))

    picture = artifacts.describe(tmp_path, "a.png")
    photo = artifacts.describe(tmp_path, "b.jpg")

    assert (picture.kind, picture.media) == ("image", "image/png")
    assert picture.preview == {"width": 320, "height": 180}
    assert (photo.kind, photo.media) == ("image", "image/jpeg")
    assert photo.preview == {"width": 40, "height": 30}
    assert picture.sha256 == hashlib.sha256(png(320, 180)).hexdigest()
    assert picture.size == len(png(320, 180))


def test_a_clip_is_described_by_its_container(tmp_path: Path) -> None:
    (tmp_path / "a.mp4").write_bytes(mp4(1000, 2500))

    clip = artifacts.describe(tmp_path, "a.mp4")

    assert (clip.kind, clip.media) == ("video", "video/mp4")
    assert clip.preview == {"duration_ms": 2500}


def test_an_unknown_file_is_other_and_still_checksummed(tmp_path: Path) -> None:
    (tmp_path / "a.bin").write_bytes(b"hello\n")

    held = artifacts.describe(tmp_path, "a.bin")

    assert (held.kind, held.media) == ("other", "application/octet-stream")
    assert held.preview == {}
    assert held.sha256 == hashlib.sha256(b"hello\n").hexdigest()
    assert held.said()["path"] == "a.bin"


def test_a_path_under_the_workspace_is_read_in_posix_form(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "a.png").write_bytes(png(1, 1))

    path, source = artifacts.located(tmp_path, "out/a.png")

    assert path == "out/a.png"
    assert source == (tmp_path / "out" / "a.png").resolve()


@pytest.mark.parametrize(
    "said",
    [
        "",
        "/etc/passwd",
        "C:/x",
        "out\\a.png",
        "out/./a.png",
        "out//a.png",
        "out/../../etc/passwd",
        "out/a.png/",
        "missing.png",
        "out",
    ],
)
def test_a_path_that_is_not_a_file_under_the_workspace_is_refused(
    tmp_path: Path, said: str
) -> None:
    (tmp_path / "out").mkdir()

    with pytest.raises(ValueError, match=r"artifact|workspace"):
        artifacts.located(tmp_path, said)


def test_a_link_that_leaves_the_workspace_is_refused(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-artifact"
    outside.mkdir()
    (outside / "secret.png").write_bytes(png(1, 1))
    (tmp_path / "link.png").symlink_to(outside / "secret.png")

    with pytest.raises(ValueError, match="leaves the workspace"):
        artifacts.located(tmp_path, "link.png")


class Recorder:
    """The record a flow call writes its artifacts in, answered here."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.events: list[dict[str, Any]] = []

    def write(self, event: str, **said: Any) -> None:
        self.events.append({"event": event, **said})


def test_a_registered_artifact_is_written_into_the_record(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "a.png").write_bytes(png(6, 4))
    recorder = Recorder(tmp_path)

    said = artifacts.ArtifactsView(recorder, "studio/render").add("out/a.png")

    assert said["path"] == "out/a.png"
    assert (said["kind"], said["media"]) == ("image", "image/png")
    assert said["preview"] == {"width": 6, "height": 4}
    (event,) = recorder.events
    assert event["event"] == "artifact"
    assert event["flow"] == "studio/render"
    assert event["sha256"] == said["sha256"]


def _epic(tmp_path: Path, events: list[dict[str, Any]]) -> Path:
    workspace = tmp_path / "project"
    workspace.mkdir(exist_ok=True)
    epic = tmp_path / "epics" / "project" / "20261201T000000.000Z-abcdef"
    epic.mkdir(parents=True)
    lines = [json.dumps({"event": "began", "workspace": str(workspace)})]
    lines.extend(
        json.dumps({**one, "at": "2026-12-01T00:00:00.000Z"}) for one in events
    )
    (epic / "epic.jsonl").write_text("".join(f"{one}\n" for one in lines))
    return epic


def test_the_last_registration_of_a_path_wins_and_order_is_first_seen(
    tmp_path: Path,
) -> None:
    epic = _epic(
        tmp_path,
        [
            {"event": "artifact", "path": "a.png", "sha256": "1"},
            {"event": "artifact", "path": "b.png", "sha256": "2"},
            {"event": "artifact", "path": "a.png", "sha256": "3"},
        ],
    )

    held = artifacts.kept(epic)

    assert list(held) == ["a.png", "b.png"]
    assert held["a.png"]["sha256"] == "3"


def test_an_imported_run_reads_artifacts_beside_its_record(tmp_path: Path) -> None:
    epic = _epic(
        tmp_path,
        [{"event": "artifact", "path": "out/a.png", "kind": "image"}],
    )
    (epic / artifacts.ARTIFACTS / "out").mkdir(parents=True)
    picture = png(2, 2)
    (epic / artifacts.ARTIFACTS / "out" / "a.png").write_bytes(picture)
    said = artifacts.kept(epic)["out/a.png"]

    assert artifacts.source_of(epic, said) == (
        epic / artifacts.ARTIFACTS / "out" / "a.png"
    )


def test_only_the_artifacts_still_here_are_offered_for_a_bundle(tmp_path: Path) -> None:
    epic = _epic(
        tmp_path,
        [
            {"event": "artifact", "path": "kept.png"},
            {"event": "artifact", "path": "gone.png"},
        ],
    )
    (epic / artifacts.ARTIFACTS).mkdir()
    (epic / artifacts.ARTIFACTS / "kept.png").write_bytes(png(1, 1))

    assert [one for one, _ in artifacts.iter_files(epic)] == ["kept.png"]


def test_a_text_artifact_is_scrubbed_and_a_picture_is_not(tmp_path: Path) -> None:
    (tmp_path / "a.svg").write_text("<svg/>")
    (tmp_path / "a.png").write_bytes(png(1, 1))

    assert artifacts.scrubbed(tmp_path / "a.svg")
    assert not artifacts.scrubbed(tmp_path / "a.png")
