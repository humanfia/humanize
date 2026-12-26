"""``hmz version`` -- print hmz version, installed packages, and runtime info."""

from __future__ import annotations

import contextlib
import json
import platform
import shutil
import subprocess
from importlib.metadata import PackageNotFoundError, distributions
from importlib.metadata import version as pkg_version

from .parsing import Parser

__all__ = ["KNOWN_PACKAGES", "installed_packages", "version"]

#: Known optional extras and the distributions or importable modules that provide them.
KNOWN_PACKAGES: tuple[str, ...] = (
    "hmz",
    "hmz-flowrt",
    "hmz-cli",
    "hmz-sdk",
    "hmz-daemon",
    "hmz-tui",
    "hmz-web",
    "hmz-coganchor",
    "hmz-drivers",
)


def installed_packages() -> dict[str, str]:
    """Returns installed hmz-* and coganchor package versions keyed by distribution name."""
    found: dict[str, str] = {}
    for name in KNOWN_PACKAGES:
        with contextlib.suppress(PackageNotFoundError):
            found[name] = pkg_version(name)
    for dist in distributions():
        meta_name = dist.metadata.get("Name", "")
        if meta_name and (
            meta_name.startswith("hmz-") or meta_name in ("hmz", "coganchor")
        ):
            found.setdefault(meta_name, dist.version)
    return dict(sorted(found.items()))


def _coganchor_version() -> str | None:
    """Returns the coganchor binary version if present on PATH, else None."""
    binary = shutil.which("coganchor")
    if not binary:
        return None
    try:
        ran = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if ran.returncode != 0:
        return None
    return (ran.stdout or ran.stderr).strip() or None


def version(argv: list[str]) -> int:
    """Runs ``hmz version``."""
    parser = Parser(
        prog="hmz version",
        allow_abbrev=False,
        description="Print version and build information for hmz and installed plugins.",
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of text"
    )
    parser.add_argument(
        "--no-color", action="store_true", help="print without terminal colours"
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="suppress non-essential diagnostic messages",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="write additional diagnostic messages",
    )
    args = parser.parse_args(argv)

    try:
        hmz_ver = pkg_version("hmz")
    except PackageNotFoundError:
        hmz_ver = "0.0.0-dev"

    packages = installed_packages()
    coganchor = _coganchor_version()
    from hmz.cli._internal.reach import connector as connector_bin

    connector_ver = connector_bin.version()
    py_ver = platform.python_version()

    if args.json:
        payload: dict[str, object] = {
            "version": hmz_ver,
            "python": py_ver,
            "packages": packages,
        }
        if coganchor is not None:
            payload["coganchor"] = coganchor
        if connector_ver is not None:
            payload["hmz-connector"] = connector_ver
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    print(f"hmz {hmz_ver} (Python {py_ver})")
    if packages:
        for name, ver in packages.items():
            if name != "hmz":
                print(f"  {name}: {ver}")
    if coganchor is not None:
        print(f"  coganchor: {coganchor}")
    if connector_ver is not None:
        print(f"  hmz-connector: {connector_ver}")
    return 0
