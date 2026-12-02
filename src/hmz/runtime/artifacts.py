"""One run's artifacts: what a flow made, recorded as well as written.

An epic records what a run said and did. It does not record the picture a flow rendered, the
video it exported or the model file it wrote, and an archive of the run therefore carries
none of them. An artifact is one of those files: a path a flow registers, kept where the flow
wrote it, named in the run's record with enough about it -- kind, media type, size,
checksum, preview -- for a reader to list it and a bundle to carry it.

The path registered is relative to the workspace, is kept in POSIX form, and MUST stay under
that workspace once every symbolic link is resolved: a path that leaves it, by `..` or by a
link, is refused.
"""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

__all__ = [
    "ARTIFACTS",
    "Artifact",
    "ArtifactsView",
    "events",
    "iter_files",
    "kept",
    "located",
    "scrubbed",
    "source_of",
    "typed",
]

#: Where an imported run keeps the artifacts a bundle carried, beside its record.
ARTIFACTS = "artifacts"

#: The chunk an artifact is read in to be checksummed.
_CHUNK = 1 << 20

#: The kinds a file is classed as, by its extension: an image, a video, a model, or other.
_KINDS: dict[str, tuple[str, str]] = {
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".gif": ("image", "image/gif"),
    ".webp": ("image", "image/webp"),
    ".bmp": ("image", "image/bmp"),
    ".tif": ("image", "image/tiff"),
    ".tiff": ("image", "image/tiff"),
    ".svg": ("image", "image/svg+xml"),
    ".mp4": ("video", "video/mp4"),
    ".m4v": ("video", "video/mp4"),
    ".webm": ("video", "video/webm"),
    ".mov": ("video", "video/quicktime"),
    ".mkv": ("video", "video/x-matroska"),
    ".avi": ("video", "video/x-msvideo"),
    ".glb": ("model", "model/gltf-binary"),
    ".gltf": ("model", "model/gltf+json"),
    ".obj": ("model", "model/obj"),
    ".stl": ("model", "model/stl"),
    ".ply": ("model", "model/ply"),
    ".fbx": ("model", "model/fbx"),
    ".usdz": ("model", "model/vnd.usdz+zip"),
    ".onnx": ("model", "application/onnx"),
    ".safetensors": ("model", "application/x-safetensors"),
}

#: The media a file is kept as where its extension is no kind's.
_MEDIA = "application/octet-stream"

#: What of a file is read to see the size of a picture or the length of a clip.
_HEAD = 1 << 16


def typed(path: str) -> tuple[str, str]:
    """What kind of artifact a file at `path` is, and its media type.

    Args:
      path: The artifact's path inside the run's workspace, or one it was imported as.

    Returns:
      Its kind -- `image`, `video`, `model` or `other` -- and its media type.
    """
    return _KINDS.get(Path(path).suffix.lower(), ("other", _MEDIA))


class Record(Protocol):
    """What an artifact view writes its events through: a run's record or a call's."""

    workspace: Path

    def write(self, event: str, **said: Any) -> None:
        """Append one event to the record this is."""
        ...


@dataclass(frozen=True)
class Artifact:
    """One file a run made: how to find it, and what is worth saying about it.

    Attributes:
      path: The path registered, relative to the workspace and in POSIX form.
      kind: What kind of file it is, by :func:`typed`.
      media: Its media type.
      size: Its length in bytes.
      sha256: The checksum of its bytes, in hexadecimal.
      preview: What can be said of it without opening it as a picture or a clip -- a
        picture's `width` and `height`, a clip's `duration_ms` -- and nothing where nothing
        can.
    """

    path: str
    kind: str
    media: str
    size: int
    sha256: str
    preview: Mapping[str, Any]

    def said(self) -> dict[str, Any]:
        """What the run writes down about it, as the keys of its record event."""
        return {
            "path": self.path,
            "kind": self.kind,
            "media": self.media,
            "size": self.size,
            "sha256": self.sha256,
            "preview": dict(self.preview),
        }


class ArtifactsView:
    """What a flow registers its artifacts with, as its context hands it out."""

    def __init__(self, recorder: Record, flow: str) -> None:
        """A view over the record of one flow call.

        Args:
          recorder: The record the flow call is written in.
          flow: The canonical ref of the flow being called.
        """
        self._recorder = recorder
        self._flow = flow

    def add(
        self, path: str, *, preview: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """Registers a file the flow made as an artifact of this call.

        Args:
          path: Where it is, relative to the run's workspace.
          preview: What else to say about it, beside what is read off it.

        Returns:
          What was written down about it.

        Raises:
          ValueError: If the path is not one under the workspace, or no file is there.
        """
        art = describe(self._recorder.workspace, path, preview=preview)
        said = art.said()
        self._recorder.write("artifact", flow=self._flow, **said)
        return said


def describe(
    workspace: Path, said: str, *, preview: Mapping[str, Any] | None = None
) -> Artifact:
    """Reads one file of a workspace, as an artifact of it.

    Args:
      workspace: The workspace the path is relative to.
      said: The path, as a flow registered it.
      preview: What to say of it beside what is read off it.

    Returns:
      The artifact.

    Raises:
      ValueError: If the path is not one under the workspace, or no file is there.
    """
    path, source = located(workspace, said)
    kind, media = typed(path)
    digest = _sha256(source)
    held = dict(preview or {})
    held.update(measured(source, kind))
    return Artifact(
        path=path,
        kind=kind,
        media=media,
        size=source.stat().st_size,
        sha256=digest,
        preview=held,
    )


#: Bytes needed to read the size a picture's header states.
_PNG_HEAD = 24
_GIF_HEAD = 10
_WEBP_VP8X_HEAD = 30
_WEBP_VP8_HEAD = 30
_WEBP_VP8L_HEAD = 25
_SVG_SIDES = 2
_MOVIE_BODY = 20
_BOX_HEAD = 8
_JPEG_MARK = 0xFF
_JPEG_RST_START = 0xD0
_JPEG_RST_END = 0xD7


def located(workspace: Path, said: str) -> tuple[str, Path]:
    r"""One path as a flow gave it, checked, and where the file really is.

    Args:
      workspace: The workspace the path is relative to.
      said: The path, as it was registered.

    Returns:
      The path in POSIX form, and the file it resolves to.

    Raises:
      ValueError: If the path is absolute, has a `\\`, a NUL, an empty, `.` or `..` part, is
        not under the workspace once every link is resolved, or names no file.
    """
    if not said:
        raise ValueError("an artifact's path is a non-empty string")
    if "\x00" in said:
        raise ValueError("an artifact's path holds a NUL")
    if "\\" in said:
        raise ValueError(f"{said}: an artifact's path uses '/' and not '\\'")
    if said.startswith("/") or (len(said) > 1 and said[1] == ":"):
        raise ValueError(f"{said}: an artifact's path is relative to the workspace")
    parts = said.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"{said}: an artifact's path has no empty, '.', or '..' part")
    candidate = workspace / said
    try:
        real = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as why:
        raise ValueError(f"{said}: no such file in the workspace") from why
    root = workspace.resolve()
    if not real.is_relative_to(root):
        raise ValueError(f"{said}: an artifact's path leaves the workspace")
    if not real.is_file():
        raise ValueError(f"{said}: an artifact is a file")
    return "/".join(parts), real


def _sha256(source: Path) -> str:
    """The checksum of a file's bytes, read a chunk at a time."""
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        while chunk := stream.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def measured(source: Path, kind: str) -> dict[str, Any]:
    """What can be said of a file by looking at it, without drawing or playing it.

    Args:
      source: The file.
      kind: What kind it was classed as.

    Returns:
      A picture's `width` and `height` and a clip's `duration_ms`, where they can be read;
      nothing where they cannot, which is no fault of the artifact.
    """
    try:
        head = source.open("rb").read(_HEAD)
    except OSError:
        return {}
    try:
        if kind == "image":
            return _picture(head, source)
        if kind == "video":
            return _clip(head)
    except (struct.error, ValueError, OSError):
        return {}
    return {}


def _picture(head: bytes, source: Path) -> dict[str, Any]:
    """The width and height of a picture, read off its header."""
    if head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) >= _PNG_HEAD:
        width, height = struct.unpack(">II", head[16:24])
        return {"width": width, "height": height}
    if head.startswith((b"GIF87a", b"GIF89a")) and len(head) >= _GIF_HEAD:
        width, height = struct.unpack("<HH", head[6:10])
        return {"width": width, "height": height}
    if head.startswith(b"\xff\xd8"):
        return _jpeg(head)
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return _webp(head)
    if source.suffix.lower() == ".svg":
        return _svg(head)
    return {}


def _jpeg(head: bytes) -> dict[str, Any]:
    """The size of a JPEG, read off the first frame header."""
    at = 2
    while at + 9 <= len(head):
        if head[at] != _JPEG_MARK:
            at += 1
            continue
        marker = head[at + 1]
        if marker in (0xD8, 0xD9) or _JPEG_RST_START <= marker <= _JPEG_RST_END:
            at += 2
            continue
        length = struct.unpack(">H", head[at + 2 : at + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB):
            height, width = struct.unpack(">HH", head[at + 5 : at + 9])
            return {"width": width, "height": height}
        at += 2 + length
    return {}


def _webp(head: bytes) -> dict[str, Any]:
    """The size of a WebP picture, read off its first chunk."""
    kind = head[12:16]
    if kind == b"VP8X" and len(head) >= _WEBP_VP8X_HEAD:
        width = int.from_bytes(head[24:27], "little") + 1
        height = int.from_bytes(head[27:30], "little") + 1
        return {"width": width, "height": height}
    if kind == b"VP8 " and len(head) >= _WEBP_VP8_HEAD:
        width, height = struct.unpack("<HH", head[26:30])
        return {"width": width & 0x3FFF, "height": height & 0x3FFF}
    if kind == b"VP8L" and len(head) >= _WEBP_VP8L_HEAD:
        bits = int.from_bytes(head[21:25], "little")
        return {"width": (bits & 0x3FFF) + 1, "height": ((bits >> 14) & 0x3FFF) + 1}
    return {}


def _svg(head: bytes) -> dict[str, Any]:
    """The size an SVG names for itself, where it names one in numbers."""
    import re

    found: dict[str, Any] = {}
    for name in ("width", "height"):
        match = re.search(
            rf'\b{name}\s*=\s*"(\d+(?:\.\d+)?)(?:px)?"', head.decode("utf-8", "replace")
        )
        if match:
            found[name] = round(float(match.group(1)))
    return found if len(found) == _SVG_SIDES else {}


def _clip(head: bytes) -> dict[str, Any]:
    """The length of a clip, read off its container where the container says it plainly."""
    if b"ftyp" in head[:16]:
        return _movie(head)
    return {}


def _movie(head: bytes) -> dict[str, Any]:
    """The duration of an MP4, read off its movie header."""
    at = 0
    while at + 8 <= len(head):
        size, kind = struct.unpack(">I4s", head[at : at + 8])
        if kind == b"mvhd":
            body = head[at + 8 : at + min(size, len(head))]
            if len(body) < _MOVIE_BODY:
                return {}
            version = body[0]
            if version == 1:
                timescale = struct.unpack(">I", body[20:24])[0]
                duration = struct.unpack(">Q", body[24:32])[0]
            else:
                timescale = struct.unpack(">I", body[12:16])[0]
                duration = struct.unpack(">I", body[16:20])[0]
            if timescale:
                return {"duration_ms": int(duration * 1000 / timescale)}
            return {}
        if size < _BOX_HEAD:
            return {}
        at += size
    return {}


def events(epic: Path) -> list[dict[str, Any]]:
    """Every artifact one run recorded, in the order they were registered.

    Args:
      epic: The run, by the directory it is written in.

    Returns:
      The artifact events, each with the record it was written in under `record`.
    """
    from hmz.runtime.epic import records

    found: list[dict[str, Any]] = []
    for record in records(epic):
        try:
            stream = record.open("r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with stream:
            for line in stream:
                said = _event(line)
                if said is not None:
                    found.append({**said, "record": record.name})
    return found


def _event(line: str) -> dict[str, Any] | None:
    """One line of a record, where it says an artifact was registered."""
    try:
        said = cast("dict[str, Any]", json.loads(line))
    except ValueError:
        return None
    if said.get("event") != "artifact":
        return None
    return said


def kept(epic: Path) -> dict[str, dict[str, Any]]:
    """Each artifact one run recorded, by its path, the last one registered winning.

    Args:
      epic: The run, by the directory it is written in.

    Returns:
      One entry per path, in the order they were first registered.
    """
    held: dict[str, dict[str, Any]] = {}
    for said in events(epic):
        held[str(said.get("path") or "")] = said
    held.pop("", None)
    return held


def source_of(epic: Path, said: Mapping[str, Any]) -> Path | None:
    """Where an artifact's file is, now that the run is over.

    An imported run keeps the files a bundle carried under `artifacts/`; a run of this
    machine keeps them where the flow wrote them, in its workspace.

    Args:
      epic: The run, by the directory it is written in.
      said: The artifact event.

    Returns:
      The file, or None where it has gone.
    """
    path = str(said.get("path") or "")
    if not path:
        return None
    carried = epic / ARTIFACTS / path
    if carried.is_file():
        return carried
    workspace = workspace_of(epic)
    if workspace is None:
        return None
    candidate = workspace / path
    try:
        real = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    root = workspace.resolve()
    if not real.is_relative_to(root) or not real.is_file():
        return None
    return real


def workspace_of(epic: Path) -> Path | None:
    """Where the run of an epic happened, as its first event says.

    Args:
      epic: The run, by the directory it is written in.

    Returns:
      The workspace, or None where the record does not say, or says what is no path.
    """
    from hmz.runtime.epic import JOURNAL

    record = epic / JOURNAL
    try:
        first = record.open("r", encoding="utf-8", errors="replace").readline()
    except OSError:
        return None
    try:
        said = cast("dict[str, Any]", json.loads(first))
    except ValueError:
        return None
    if said.get("event") != "began":
        return None
    where = said.get("workspace")
    if not isinstance(where, str) or not where:
        return None
    return Path(where)


#: The suffixes whose bytes are text, and so are scrubbed line by line like every other file.
_TEXT = frozenset({".obj", ".gltf", ".mtl", ".svg"})


def scrubbed(source: Path) -> bool:
    """Whether an artifact is text, and so goes through the scrubber as records do.

    Args:
      source: The artifact's file.

    Returns:
      True for a text artifact; false for bytes to carry as they are.
    """
    return source.suffix.lower() in _TEXT


def iter_files(epic: Path) -> Iterator[tuple[str, Path]]:
    """Each artifact one run recorded and still holds, by path and where the file is now.

    Args:
      epic: The run, by the directory it is written in.

    Yields:
      The path it was registered under, and the file, in the order first registered.
    """
    for path, said in kept(epic).items():
        source = source_of(epic, said)
        if source is not None:
            yield path, source
