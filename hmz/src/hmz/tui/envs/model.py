"""What the panels of an environment read: its panels, the environments' tree, and a change.

Pure: the panels an environment's capabilities give it, the environments as a tree by role, the
language a file is coloured as, a change as a unified diff, the changed files as a source-control
view groups them, and the sizes and encodings a file crosses the link in.
"""

from __future__ import annotations

import base64
import difflib
import posixpath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Any

__all__ = [
    "CHUNK",
    "LARGE",
    "PANELS",
    "_CONFLICTS",
    "_DOT",
    "_STAGED",
    "_decoded",
    "_encoded",
    "_sized",
    "default_panel",
    "grouped",
    "language_of",
    "panels_of",
    "tree",
    "unified",
    "used",
]


#: Each page an environment can have, in the order `tab` steps through them, and the
#: capabilities of which any one gives it: what the driver can really do, whatever the flow
#: declared.
PANELS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("files", "Files", ("files",)),
    ("changes", "Changes", ("git", "git_worktree")),
    ("shell", "Terminal", ("shell",)),
    ("snapshots", "Snapshots", ("rewind",)),
)

#: How much of a file one `env.read` asks for, which is the most the host gives at once.
CHUNK = 1024 * 1024

#: How large a file is still edited here; a larger one is not opened in the editor.
LARGE = 5 * 1024 * 1024


#: The dot the parts of a line are separated by.
_DOT = " · "


#: The extensions, and the whole names, each language the editor colours is known by.
_LANGUAGES = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".json": "json",
    ".md": "markdown",
    ".markdown": "markdown",
    ".rs": "rust",
    ".go": "go",
    ".java": "java",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".sql": "sql",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".xml": "xml",
    ".svg": "xml",
    ".sh": "bash",
    ".bash": "bash",
    ".zsh": "bash",
}
_NAMED = {".bashrc": "bash", ".zshrc": "bash", ".profile": "bash", "uv.lock": "toml"}


def panels_of(env: Mapping[str, Any]) -> list[str]:
    """The panels one environment has, in order, as its capabilities give them.

    Args:
      env: The environment, as the `envs` snapshot describes it.

    Returns:
      Each page's name: `files`, `changes`, `shell` and `snapshots`, those it has.
    """
    caps = set(env.get("caps") or ())
    return [name for name, _, gates in PANELS if caps.intersection(gates)]


def default_panel(env: Mapping[str, Any]) -> str:
    """The panel one environment opens on: the first whose capability the flow declared.

    Args:
      env: The environment, as the `envs` snapshot describes it.

    Returns:
      That panel's name, or `files` where the flow declared none of them.
    """
    declared = set(env.get("declared") or ())
    has = set(panels_of(env))
    for name, _, gates in PANELS:
        if name in has and declared.intersection(gates):
            return name
    return "files"


def tree(envs: Sequence[Mapping[str, Any]]) -> list[tuple[int, Mapping[str, Any]]]:
    """The environments as a tree: by role, each derived one under the one it came from.

    Args:
      envs: The environments, as the `envs` snapshot lists them.

    Returns:
      Each environment and how deep it is, in the order to list them: the roles as they
      first appear, and under each environment the ones derived from it.
    """
    ids = {str(one.get("id")) for one in envs}
    under: dict[str, list[Mapping[str, Any]]] = {}
    roots: dict[str, list[Mapping[str, Any]]] = {}
    for one in envs:
        parent = one.get("parent")
        if parent is not None and str(parent) in ids:
            under.setdefault(str(parent), []).append(one)
        else:
            roots.setdefault(str(one.get("role") or ""), []).append(one)
    laid: list[tuple[int, Mapping[str, Any]]] = []

    def lays(one: Mapping[str, Any], depth: int) -> None:
        laid.append((depth, one))
        for child in under.get(str(one.get("id")), []):
            lays(child, depth + 1)

    for group in roots.values():
        for one in group:
            lays(one, 0)
    return laid


def language_of(path: str, available: Sequence[str] = ()) -> str | None:
    """The language the editor colours a file as, by its name.

    Args:
      path: The file.
      available: The languages the editor has, or empty for any it could have.

    Returns:
      The language, or None for a file it has none for.
    """
    name = posixpath.basename(path)
    found = _NAMED.get(name) or _LANGUAGES.get(posixpath.splitext(name)[1].lower())
    if found is None or (available and found not in available):
        return None
    return found


def unified(old: bytes | None, new: bytes | None, path: str) -> str:
    """One file's change, as a unified diff of what it was and what it is.

    Args:
      old: What it was, or None where it was not there.
      new: What it is, or None where it is gone.
      path: The file, as the diff names it.

    Returns:
      The diff, "" where the two are the same.
    """

    def lines(data: bytes | None) -> list[str]:
        if data is None:
            return []
        said = data.decode("utf-8", "replace").splitlines(keepends=True)
        if said and not said[-1].endswith("\n"):
            said[-1] += "\n"
        return said

    return "".join(
        difflib.unified_diff(
            lines(old),
            lines(new),
            "/dev/null" if old is None else f"a/{path}",
            "/dev/null" if new is None else f"b/{path}",
        )
    )


#: The groups the changes are listed in, in order.
_CONFLICTS, _STAGED = "Merge Changes", "Staged Changes"
_GROUPS = (_CONFLICTS, _STAGED, "Changes", "Untracked")


def grouped(
    files: Sequence[Mapping[str, Any]],
) -> list[tuple[str, list[Mapping[str, Any]]]]:
    """The changed files as a source-control view groups them.

    A file changed in the index and again in the worktree is in both staged and not, as
    it is in a source-control view: the two are two different diffs.

    Args:
      files: The files `env.git.status` lists.

    Returns:
      Each group that has any -- Merge Changes (the conflicts), Staged Changes, Changes,
      Untracked -- and its files.
    """
    groups: dict[str, list[Mapping[str, Any]]] = {name: [] for name in _GROUPS}
    for one in files:
        state = one.get("state")
        if state == "conflict":
            groups[_CONFLICTS].append(one)
        elif state == "untracked":
            groups["Untracked"].append(one)
        else:
            if str(one.get("index") or ".") not in ".?":
                groups[_STAGED].append(one)
            if str(one.get("worktree") or ".") not in ".?":
                groups["Changes"].append(one)
    return [(name, held) for name, held in groups.items() if held]


def used(record: Mapping[str, Any], envs: Sequence[Mapping[str, Any]] = ()) -> str:
    """One `env_used` record, as the dim line the transcript draws it as.

    Args:
      record: The record.
      envs: The environments, which the one used is named by its role among.

    Returns:
      The line: who did what, to what, where.
    """
    env = str(record.get("env") or "")
    named = next(
        (
            str(one.get("chain") or one.get("role"))
            for one in envs
            if one.get("id") == env
        ),
        env,
    )
    path = str(record.get("path") or "")
    by = str(record.get("by") or "somebody")
    return f"{by} {record.get('what') or 'used'}{f' {path}' if path else ''} in {named}"


#: A kibibyte.
_KIB = 1024


def _sized(size: int) -> str:
    """A size, as a listing of files says it."""
    if size < _KIB:
        return f"{size} B"
    amount, unit = float(size) / _KIB, "KiB"
    for larger in ("MiB", "GiB"):
        if amount < _KIB:
            break
        amount, unit = amount / _KIB, larger
    return f"{amount:.1f} {unit}"


def _encoded(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decoded(said: object) -> bytes:
    return base64.b64decode(str(said or ""))
