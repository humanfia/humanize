"""The files a flow registers: names, bytes, limits, catalog status, and verified reads."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

import pytest

from hmz.runtime import artifacts

if TYPE_CHECKING:
    from pathlib import Path

_AT = "2026-01-01T00:00:00Z"


def _epic(tmp_path: Path) -> Path:
    epic = tmp_path / "epic-1"
    epic.mkdir()
    began = {"event": "began", "at": _AT, "flow": "focus"}
    (epic / "epic.jsonl").write_text(json.dumps(began) + "\n")
    return epic


def _line(kept: artifacts.Artifact) -> dict[str, Any]:
    return {
        "event": "artifact",
        "at": _AT,
        "name": kept.name,
        "size": kept.size,
        "digest": kept.digest,
    }


def _register(
    epic: Path, name: str, data: bytes, *, path: Path | None = None
) -> artifacts.Artifact:
    at = path if path is not None else epic / "epic.jsonl"

    def record(kept: artifacts.Artifact) -> None:
        with at.open("a", encoding="utf-8") as out:
            out.write(json.dumps(_line(kept)) + "\n")

    return artifacts.stored(epic, name, data, record=record)


def test_the_same_bytes_are_kept_once_but_remembered_twice(tmp_path: Path) -> None:
    epic = _epic(tmp_path)
    one = _register(epic, "chart.png", b"same bytes")
    two = _register(epic, "chart-copy.png", b"same bytes")

    assert one.digest == two.digest
    assert len(list((epic / "artifacts").iterdir())) == 1
    assert [kept.name for kept in artifacts.listed(epic)] == [
        "chart.png",
        "chart-copy.png",
    ]


def test_the_limit_is_on_registrations_not_on_blobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    epic = _epic(tmp_path)
    monkeypatch.setattr(artifacts, "MAX_COUNT", 1)
    _register(epic, "one.txt", b"same bytes")
    with pytest.raises(artifacts.ArtifactRefused):
        _register(epic, "two.txt", b"same bytes")


def test_the_total_counts_bytes_once_no_matter_how_often_they_are_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    epic = _epic(tmp_path)
    monkeypatch.setattr(artifacts, "MAX_TOTAL", 3)
    _register(epic, "a.txt", b"abc")
    _register(epic, "b.txt", b"abc")
    with pytest.raises(artifacts.ArtifactRefused):
        _register(epic, "c.txt", b"d")


def test_one_file_is_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    epic = _epic(tmp_path)
    monkeypatch.setattr(artifacts, "MAX_BYTES", 3)
    with pytest.raises(artifacts.ArtifactRefused):
        _register(epic, "big.bin", b"four")


def test_a_name_is_a_name_and_not_a_path() -> None:
    assert artifacts.named("  plots/throughput.png  ") == "plots/throughput.png"
    assert artifacts.named("report.csv") == "report.csv"
    for bad in (
        "",
        "   ",
        ".",
        "..",
        "../escape",
        "/absolute",
        "line\nbreak",
        "tab\there",
        "del\x7fhere",
        "escape\x1b[31m",
        "right-to-left\u202e",
        "next\x85line",
    ):
        with pytest.raises(artifacts.ArtifactRefused):
            artifacts.named(bad)
    with pytest.raises(artifacts.ArtifactRefused):
        artifacts.named(3)  # type: ignore[arg-type]  # pyright: ignore[reportArgumentType]
    with pytest.raises(artifacts.ArtifactRefused):
        artifacts.named("x" * 256)


def test_a_called_flows_records_are_listed_after_the_runs_own(tmp_path: Path) -> None:
    epic = _epic(tmp_path)
    _register(epic, "run.bin", b"the run")
    child = epic / "epic.inner_ab12.jsonl"
    child.write_text(json.dumps({"event": "began", "at": _AT, "flow": "inner"}) + "\n")
    _register(epic, "inner.bin", b"the call", path=child)

    assert [kept.name for kept in artifacts.listed(epic)] == ["run.bin", "inner.bin"]


def test_a_record_that_disagrees_on_a_size_is_refused(tmp_path: Path) -> None:
    epic = _epic(tmp_path)
    data = b"three bytes"
    digest = hashlib.sha256(data).hexdigest()
    with (epic / "epic.jsonl").open("a", encoding="utf-8") as out:
        out.write(
            json.dumps(
                {
                    "event": "artifact",
                    "at": _AT,
                    "name": "said.bin",
                    "size": len(data) + 1,
                    "digest": digest,
                }
            )
            + "\n"
        )
    with pytest.raises(artifacts.ArtifactRefused):
        artifacts.stored(epic, "said.bin", data)


def test_catalog_and_verified_check_containment_digest_size_and_omission(
    tmp_path: Path,
) -> None:
    epic = _epic(tmp_path)
    kept = _register(epic, "plots/chart.png", b"\x89PNG\r\n\x1a\nfake")

    entries = artifacts.catalog(epic)
    assert len(entries) == 1
    assert entries[0].available is True
    assert entries[0].status == "present"
    assert entries[0].as_dict()["type"] == "image/png"

    path, size, names = artifacts.verified(epic, kept.digest)
    assert path == (epic / "artifacts" / kept.digest).resolve()
    assert size == kept.size
    assert names == ["plots/chart.png"]

    # Bad digest format is refused
    with pytest.raises(artifacts.ArtifactRefused):
        artifacts.verified(epic, "../etc/passwd")
    # Unregistered valid digest is FileNotFoundError
    with pytest.raises(FileNotFoundError):
        artifacts.verified(epic, "0" * 64)

    # Tampered bytes fail verification
    (epic / "artifacts" / kept.digest).write_bytes(b"\x89PNG\r\n\x1a\nxxxx")
    assert artifacts.catalog(epic)[0].status == "damaged"
    with pytest.raises(ValueError, match="digest mismatch"):
        artifacts.verified(epic, kept.digest)

    # Symlink outside artifacts/ is refused
    outside = tmp_path / "secret.bin"
    outside.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (epic / "artifacts" / kept.digest).unlink()
    (epic / "artifacts" / kept.digest).symlink_to(outside)
    assert artifacts.catalog(epic)[0].status == "damaged"
    with pytest.raises(ValueError, match="outside artifacts directory"):
        artifacts.verified(epic, kept.digest)

    # Missing blob without manifest reports missing; with manifest excluding it reports omitted
    (epic / "artifacts" / kept.digest).unlink()
    assert artifacts.catalog(epic)[0].status == "missing"
    with pytest.raises(FileNotFoundError):
        artifacts.verified(epic, kept.digest)

    (epic / "manifest.json").write_text(
        json.dumps(
            {
                "artifacts": {
                    "records": [
                        {"name": kept.name, "size": kept.size, "digest": kept.digest}
                    ],
                    "carried": [],
                    "omitted": [],
                }
            }
        )
    )
    omitted_entry = artifacts.catalog(epic)[0]
    assert omitted_entry.available is False
    assert omitted_entry.status == "omitted"
    assert omitted_entry.reason == "excluded"


def test_media_type_allows_safe_types_and_forces_octet_stream_for_active_types() -> (
    None
):
    assert artifacts.media_type("plots/chart.png") == "image/png"
    assert artifacts.media_type("report.txt") == "text/plain; charset=utf-8"
    assert artifacts.media_type("summary.json") == "text/plain; charset=utf-8"
    assert artifacts.media_type("page.html") == "application/octet-stream"
    assert artifacts.media_type("vector.svg") == "application/octet-stream"
    assert artifacts.media_type("archive.bin") == "application/octet-stream"
