"""The `coganchor cog` options, written out from the settings a session runs under.

`coganchor cog` takes the options `hmz internal anchor` always took and reads them into the
same settings; :meth:`~hmz.coganchor.anchor.AnchorConfig.command` says a turn as those options
(:func:`cog`) for the controller to run, so a setting that :func:`cog` does not say is one a
turn silently loses.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

    from .anchor import AnchorConfig

__all__ = ["cog", "forget", "kept", "options"]


def cog(config: AnchorConfig) -> dict[str, Any]:
    """The settings as the cog options the controller is asked to run a turn under.

    Keyed as `coganchor cog`'s options are named, without the leading `--`: each value as
    that option takes it, a repeatable one as a list of them and a flag as a boolean, and
    only where it is not the option's default -- the same settings :func:`options` writes,
    said to the controller instead of on a command line. The secret is itself rather than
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


def options(config: AnchorConfig) -> list[str]:
    """The settings as the options that read back as them, with nothing in front.

    What a harness on another machine is handed: the same options reach it, in front of the
    same subcommand, behind whatever that machine runs Humanize as.

    Args:
      config: The settings to write out.

    Returns:
      One option per setting that is not its default.
    """
    # Joined to their flag rather than following it, so that a setting reading as an option
    # of ours -- a token that happens to start with a dash -- is still its value.
    written = [f"--target={config.target}", f"--net={config.net}"]
    for flag, value in (
        ("--workspace", config.workspace),
        ("--chdir", config.chdir),
        ("--remote-path", config.remote_path),
        ("--shadow", config.shadow),
        # By the file it is kept in, never by itself: a command line is in every user's `ps`.
        ("--token-file", kept(config.token) if config.token is not None else None),
        # Written only where there is one, unlike the two above: each defaults to "" rather
        # than to None, and an empty line would read as a CLI nothing installs.
        ("--installs", config.installs or None),
        ("--fence", config.fence.dumps() if config.fence is not None else None),
        ("--home", config.home.dumps() if config.home is not None else None),
    ):
        if value is not None:
            written.append(f"{flag}={value}")
    # Not written where it is the default, so that the line a harness here is spawned with is
    # the line it always was. A harness elsewhere is the controller's to place: it reads this
    # among the options `turns.start` is handed (:func:`cog`).
    if config.harness != "local":
        written.append(f"--harness={config.harness}")
    for flag, values in (
        ("--local-path", config.local_paths),
        ("--local-exec", config.local_execs),
        ("--net-allow", config.net_allow),
        ("--hush", config.hushes),
    ):
        written += [f"{flag}={value}" for value in values]
    for flag, pairs in (
        ("--redirect", config.redirects),
        ("--project", config.projects),
        ("--bring", config.brings),
    ):
        written += [f"{flag}={one}={other}" for one, other in pairs]
    written += [f"--private={name}" for name in config.private]
    if config.tells:
        written.append(f"--tell={config.tells}")
    if config.force:
        written.append("--force")
    if config.native:
        written.append("--native")
    return written


#: The options :func:`options` may write more than once.
_REPEATED = frozenset(
    {
        "local-path",
        "local-exec",
        "net-allow",
        "hush",
        "redirect",
        "project",
        "bring",
        "private",
    }
)


def cog(config: AnchorConfig) -> dict[str, object]:
    """The settings as the `cog` object of the controller's `turns.start`.

    The same options :func:`options` writes, keyed by their names without the leading `--`:
    a flag given once is its value, one that may be given more than once the list of them,
    and a switch `true`.

    Args:
      config: The settings to run the agent under.

    Returns:
      The object.
    """
    said: dict[str, object] = {}
    repeated: dict[str, list[str]] = {}
    for written in options(config):
        name, eq, value = written[2:].partition("=")
        if name in _REPEATED:
            repeated.setdefault(name, []).append(value)
        else:
            said[name] = value if eq else True
    return said | repeated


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

    from hmz import machine

    return machine() / "tokens" / hashlib.sha256(token.encode()).hexdigest()[:32]
