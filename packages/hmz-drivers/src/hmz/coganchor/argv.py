"""The `coganchor cog` options, said from the settings a session runs under.

:meth:`~hmz.coganchor.anchor.AnchorConfig.command` says a turn as those options (:func:`cog`)
for the controller to run, so a setting that :func:`cog` does not say is one a turn silently
loses.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

    from .anchor import AnchorConfig

__all__ = ["cog", "forget", "kept"]


def cog(config: AnchorConfig) -> dict[str, Any]:
    """The settings as the cog options the controller is asked to run a turn under.

    Keyed as `coganchor cog`'s options are named, without the leading `--`: each value as
    that option takes it, a repeatable one as a list of them and a flag as a boolean, and
    only where it is not the option's default. The secret is itself rather than
    a file holding it: the controller is reached over a socket only this user may open,
    where nothing of it is in anybody's `ps`.

    Args:
      config: The settings to run the agent under.

    Returns:
      The options.
    """
    said: dict[str, Any] = {"target": config.target, "net": config.net}
    said |= {
        key: value
        for key, value in (
            ("workspace", config.workspace),
            ("chdir", config.chdir),
            ("remote-path", config.remote_path),
            ("shadow", config.shadow),
            ("token", config.token),
            ("installs", config.installs or None),
            ("fence", config.fence.dumps() if config.fence is not None else None),
            ("home", config.home.dumps() if config.home is not None else None),
            ("tell", config.tells or None),
        )
        if value is not None
    }
    if config.harness != "local":
        said["harness"] = config.harness
    for key, values in (
        ("local-path", config.local_paths),
        ("local-exec", config.local_execs),
        ("net-allow", config.net_allow),
        ("hush", config.hushes),
        ("private", config.private),
        ("path", config.paths),
        ("target-path", config.target_paths),
    ):
        if values:
            said[key] = list(values)
    for key, pairs in (
        ("redirect", config.redirects),
        ("project", config.projects),
        ("bring", config.brings),
    ):
        if pairs:
            said[key] = [f"{one}={other}" for one, other in pairs]
    if config.force:
        said["force"] = True
    if config.native:
        said["native"] = True
    return said


def kept(token: str) -> str:
    """The file a secret is kept in for a command line to name, written where it is not yet.

    Among what is this machine's and this user's alone, named by the secret's digest -- so a
    secret written down once is the same file however many lines name it -- and readable by
    nobody else from the instant it exists.

    Args:
      token: The secret.

    Returns:
      The file's path.
    """
    import os

    at = _keeping(token)
    if not at.exists():
        at.parent.mkdir(mode=0o700, exist_ok=True)
        staged = at.with_name(f".{at.name}.{os.getpid()}")
        made = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(made, token.encode())
        finally:
            os.close(made)
        staged.replace(at)
    return str(at)


def forget(token: str) -> None:
    """Removes the file a secret was kept in, for one nothing will be asked for again."""
    _keeping(token).unlink(missing_ok=True)


def _keeping(token: str) -> Path:
    """Where :func:`kept` keeps a secret, whether or not it is there yet."""
    import hashlib

    from hmz.coganchor._internal.places import machine

    return machine() / "tokens" / hashlib.sha256(token.encode()).hexdigest()[:32]
