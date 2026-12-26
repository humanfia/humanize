"""Entry point for ``hmz`` and ``python -m hmz``.

In the distribution `hmz` itself, which pip upgrades last, after all it depends on: so this is
there even where pip took away files of the others. It takes a release's old distributions away
as it comes to each, and with them what a newer one of another name has put in the same place.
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
    except ImportError:
        if not (broken := lost()):
            raise
        _says(
            f"files of {', '.join(broken)} are missing here, as an upgrade can leave it; "
            f"put them back with:\n  {mends(broken)}"
        )
        return 1
    return run()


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
    """The distributions of Humanize here that have not every module they were installed with.

    One that keeps no record of its files, as Linux distributions install them, is not judged,
    nor is what one put outside `hmz/`: whoever packages it may keep a program elsewhere.

    Returns:
      Each as pip is asked for it, `name==version`.
    """
    import csv
    from importlib.metadata import distributions

    found: set[str] = set()
    for one in distributions():
        name = one.metadata["Name"] or ""
        if name != "hmz" and not name.startswith("hmz-"):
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
    return shlex.join([*line, "--no-deps", *broken])


if __name__ == "__main__":
    raise SystemExit(main())
