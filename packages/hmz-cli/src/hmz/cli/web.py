"""``hmz web`` -- `hmz-web` under the name it had before it was a program of its own.

The line is `hmz-web`'s to read and to serve. What is of `hmz` alone is having the programs of
its release there first, and saying what to install where `hmz-web` is not here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

__all__ = ["web"]

#: What `hmz-web` ships, handed off to by name.
_PAGE = "hmz.web"


def _page() -> ModuleType | None:
    """What `hmz-web` ships, reached by name: None where it is not installed."""
    import importlib

    try:
        return importlib.import_module(_PAGE)
    except ModuleNotFoundError as missing:
        from hmz.sdk.running import absent

        if not absent(missing, _PAGE):
            raise
        return None


def _brings(quiet: bool) -> None:  # noqa: FBT001 -- as `hmz-web` calls it
    """Has the `hmz-daemon` of this release there, where none runs.

    Raises:
      ConnectionError: If it is not there and could not be fetched.
    """
    from . import programs

    try:
        programs.brings(quiet=quiet)
    except programs.Unfetched as why:
        raise ConnectionError(str(why)) from why


def web(argv: list[str]) -> int:
    """Serves the web interface until it is interrupted, terminated or hung up on.

    Args:
      argv: What followed the command name.

    Returns:
      What `hmz-web` ends with; four where it is not installed.
    """
    page = _page()
    if page is None:
        from .parsing import Parser
        from .tree import missing_plugin

        # Its help is there all the same, though not its options, which are `hmz-web`'s to say.
        Parser(
            prog="hmz web",
            usage="hmz web [-h] ...",
            allow_abbrev=False,
            description="Serve the web interface on loopback until interrupted.",
            epilog="Its options are those of hmz-web, which is not installed; "
            "install with: uv tool install 'hmz[web]'",
        ).parse_known_args(argv)
        return missing_plugin("web", "hmz-web", "web")
    return page.run(argv, prog="hmz web", brings=_brings)
