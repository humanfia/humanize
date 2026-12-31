"""``hmz version`` -- print which hmz this is, and what is installed with it."""

from __future__ import annotations

import contextlib
import json
import platform
from importlib.metadata import PackageNotFoundError, distributions
from importlib.metadata import version as pkg_version

from .parsing import Parser

__all__ = ["KNOWN_PACKAGES", "absent", "installed_packages", "version"]

#: Known optional extras and the distributions or importable modules that provide them.
KNOWN_PACKAGES: tuple[str, ...] = (
    "hmz",
    "hmz-flowrt",
    "hmz-cli",
    "hmz-sdk",
    "hmz-tui",
    "hmz-web",
    "hmz-drivers",
)


def absent(missing: ModuleNotFoundError, module: str) -> bool:
    """Whether a module handed off to is not there to import: it, or a package above it.

    One there whose own import fails is that failure, to be raised as it is.
    """
    return missing.name is not None and (
        missing.name == module or module.startswith(f"{missing.name}.")
    )


def installed_packages() -> dict[str, str]:
    """Returns the version of hmz and of each installed hmz-* distribution, by name."""
    found: dict[str, str] = {}
    for name in KNOWN_PACKAGES:
        with contextlib.suppress(PackageNotFoundError):
            found[name] = pkg_version(name)
    for dist in distributions():
        meta_name = dist.metadata.get("Name", "")
        if meta_name and (meta_name.startswith("hmz-") or meta_name == "hmz"):
            found.setdefault(meta_name, dist.version)
    return dict(sorted(found.items()))


def _platform() -> str:
    """What this runs on: the system, its release and the machine, such as `Linux 6.8.0 x86_64`.

    Not `platform.platform`, which runs `uname` to learn more.
    """
    return f"{platform.system()} {platform.release()} {platform.machine()}"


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
        help="print the bare version alone",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="also print the installed hmz- packages, Python and the platform",
    )
    args = parser.parse_args(argv)

    try:
        hmz_ver = pkg_version("hmz")
    except PackageNotFoundError:
        hmz_ver = "0.0.0-dev"

    packages = {
        name: held for name, held in installed_packages().items() if name != "hmz"
    }
    if args.json:
        payload = {
            "version": hmz_ver,
            "python": platform.python_version(),
            "platform": _platform(),
            "packages": packages,
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    if args.quiet:
        print(hmz_ver)
        return 0
    # This line and no more: it is what an older hmz reads of one on another machine.
    print(f"hmz {hmz_ver}")
    if args.verbose:
        said = {name: held for name, held in packages.items() if name in KNOWN_PACKAGES}
        said |= {"Python": platform.python_version(), "platform": _platform()}
        for name, held in said.items():
            print(f"  {name} {held}")
    return 0
