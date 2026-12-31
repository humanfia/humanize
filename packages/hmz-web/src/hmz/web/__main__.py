"""Entry point of `hmz-web`, and of `python -m hmz.web`."""

from __future__ import annotations

import sys

__all__ = ["main"]

#: What a shell says of a program that an interrupt ended.
_INTERRUPTED = 130


def main() -> int:
    """Runs the command line of `hmz-web`, keeping no core file of itself.

    Returns:
      What it exits with: 130 where an interrupt came before anything was served.
    """
    _uncored()
    from . import run

    try:
        return run(sys.argv[1:])
    except KeyboardInterrupt:
        return _INTERRUPTED


def _uncored() -> None:
    """Keeps this process, and every program it starts, from leaving core files.

    Its core size limit, soft and hard, becomes one byte, or zero where the hard limit already
    is. Where the system refuses, that is said, and nothing else changes.
    """
    if sys.platform == "win32":
        return
    import resource

    try:
        _, hard = resource.getrlimit(resource.RLIMIT_CORE)
        byte = 0 if hard == 0 else 1
        resource.setrlimit(resource.RLIMIT_CORE, (byte, byte))
    except (OSError, ValueError) as why:
        if sys.stderr is not None:
            sys.stderr.write(
                "hmz-web: this process could not be kept from leaving core files: "
                f"{why}\n"
            )


if __name__ == "__main__":
    raise SystemExit(main())
