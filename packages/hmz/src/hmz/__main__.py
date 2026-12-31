"""Entry point for ``hmz`` and ``python -m hmz``.

In the distribution `hmz` itself, which pip upgrades last, after all it depends on: so this is
there even where pip took away files of the others. It takes a release's old distributions away
as it comes to each, and with them what a newer one of another name has put in the same place. And
it leaves `hmz-cli` and `hmz-tui` of 0.5 where they are, which take `hmz.cli` and `hmz.tui` with
them as somebody uninstalls them.
"""

from __future__ import annotations

import sys


def main() -> int:
    """Runs the command line, or says what mends an install that has lost it.

    Returns:
      What the command line exits with; one where files of it are missing.
    """
    try:
        from hmz.cli import main as run

        # Within too: a command imports what it needs as it runs.
        return run()
    except ImportError:
        if not (broken := lost()):
            raise
        _says(
            f"files of {', '.join(broken)} are missing here, as an upgrade can leave it; "
            f"put them back with:\n  {mends(broken)}"
        )
        return 1


def _says(message: str) -> None:
    """Says why nothing was run, as every command of `hmz` does: in a document under `--json`."""
    asked = sys.argv[1:]
    if "--" in asked:
        asked = asked[: asked.index("--")]
    if "--json" in asked:
        import json

        sys.stdout.write(json.dumps({"error": {"code": 0, "message": message}}) + "\n")
    else:
        sys.stderr.write(f"hmz: {message}\n")


def lost() -> list[str]:
    """The distributions of this release that have not every module they were installed with.

    Those of another release than `hmz` are what an upgrade left, as pip leaves whatever is no
    longer needed: their files are another's now or nobody's, and putting them back would put
    old ones over those of this release.

    One that keeps no record of its files, as Linux distributions install them, is not judged,
    nor is what one put outside `hmz/`: whoever packages it may keep a program elsewhere.

    Returns:
      Each as pip is asked for it, `name==version`.
    """
    import csv
    from importlib.metadata import distributions

    ours = [
        (name, one)
        for one in distributions()
        if (name := one.metadata["Name"] or "") == "hmz" or name.startswith("hmz-")
    ]
    # The first, as that is the one imported where there are more.
    release = next((one.version for name, one in ours if name == "hmz"), None)
    found: set[str] = set()
    for name, one in ours:
        if release is not None and one.version != release:
            continue
        # Read rather than asked for: `files` leaves out what is missing.
        for at, *_ in csv.reader((one.read_text("RECORD") or "").splitlines()):
            if (
                at.startswith("hmz/")
                and not at.endswith(".pyc")
                and not one.locate_file(at).exists()
            ):
                found.add(f"{name}=={one.version}")
                break
    return sorted(found)


def mends(broken: list[str]) -> str:
    """The line that puts back what is missing, by whichever installed it.

    Args:
      broken: What :func:`lost` found.
    """
    import importlib.util
    import shlex
    import sysconfig
    from pathlib import Path

    prefix = Path(sys.prefix)
    if (prefix / "uv-receipt.toml").is_file():
        return "uv tool upgrade --reinstall hmz"
    if (prefix / "pipx_metadata.json").is_file():
        return "pipx reinstall hmz"
    if importlib.util.find_spec("pip") is not None:
        line = [sys.executable, "-m", "pip", "install", "--force-reinstall"]
    else:
        line = ["uv", "pip", "install", "--python", sys.executable, "--reinstall"]
    # As pip and uv both ask, where the system manages this Python and no environment is made.
    if (
        sys.prefix == sys.base_prefix
        and Path(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED").is_file()
    ):
        line.append("--break-system-packages")
    return shlex.join([*line, "--no-deps", *broken])


if __name__ == "__main__":
    raise SystemExit(main())
