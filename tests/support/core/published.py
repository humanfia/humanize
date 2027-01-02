"""What of the repository's Python packages a release puts on PyPI, by what each says of itself."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]

#: What PyPI refuses an upload by, and so says that a package is for a checkout alone.
PRIVATE = "Private :: Do Not Upload"

#: The project of each `pyproject.toml` of the repository's packages.
PROJECTS: list[dict[str, Any]] = [
    tomllib.loads(one.read_text())["project"]
    for one in sorted((ROOT / "packages").glob("*/pyproject.toml"))
]

#: Those of them on PyPI, by name.
PUBLISHED: dict[str, dict[str, Any]] = {
    one["name"]: one for one in PROJECTS if PRIVATE not in one.get("classifiers", [])
}
