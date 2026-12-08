"""`settings.*`: what Humanize remembers, read and changed by any client of the daemon.

The same settings the terminal interface's `/settings` reads and writes, through the same
object: what a workspace was last set up to run, which agent a side question goes to,
whether a turn's working is shown, whether Humanize reports its own failures, which notices
the terminal interface tells of and how it looks, the git
repositories epics are backed up to, the listeners the daemon opens and the STUN and TURN
servers both ends of `p2p` use. Nothing signed in
comes out: a backup URL is shown with its credentials struck, and one sent back as it was
shown is kept as it is written; a TURN server's credential is shown as `true`, and one sent
back as `true` is kept the same way.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.model.look import APPEARANCES
from hmz.model.notices import KINDS, preferences
from hmz.model.verses import plain
from hmz.rpc import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from hmz.rpc import Call, Handler

__all__ = ["METHODS", "forget", "listening", "looks", "read", "write"]

#: The schemes a STUN or TURN server's URL is written with.
_ICE = ("stun:", "turn:", "turns:")

#: Where in `settings.toml` the terminal interface's look is kept, and the keys of it.
_LOOK = "tui"
_LOOKS = ("theme", "appearance", "language")


def read(hmz: Any) -> dict[str, Any]:
    """What a client is shown of Humanize's own settings and of one workspace's.

    Args:
      hmz: Humanize, for the workspace.

    Returns:
      `workspace`, `flow`, `chat` (the chat agent remembered there, or ""), `prefer`, `ai_chan`,
      `details`, `harness_sessions`, `every_epic`, `reports`, `notifications`, `look`,
      `flows`, `backup`, `listen` and `ice_servers`, with nothing signed in.
    """
    from hmz.coganchor import settings as kept
    from hmz.runtime.kept import written

    settings, held = hmz.settings, kept.read()
    chat = settings.chat_agent
    return {
        "workspace": str(hmz.workspace),
        "flow": settings.flow,
        "chat": written(chat) if chat is not None else "",
        "prefer": settings.chat_prefer,
        "ai_chan": settings.ai_chan,
        "details": settings.details,
        "harness_sessions": settings.harness_sessions,
        "every_epic": settings.every_epic,
        "reports": settings.enable_sentry,
        "notifications": preferences(held),
        "look": looks(held),
        "flows": sorted(settings.flows()),
        "backup": {
            "targets": [
                {
                    "name": one.name,
                    "url": plain(one.url),
                    "branch": one.branch,
                    "policies": list(one.policies),
                    "every": one.every,
                }
                for one in hmz.backups.targets()
            ],
            "defaults": list(hmz.backups.defaults()),
        },
        "listen": listening(held),
        "ice_servers": [
            one | {"credential": True}
            if isinstance(one.get("credential"), str)
            else one
            for one in _ice_servers(held)
        ],
    }


def write(hmz: Any, said: Mapping[str, Any]) -> dict[str, Any]:
    """Writes what a client sent of the settings, all of it or, where any is refused, none.

    Args:
      hmz: Humanize, for the workspace.
      said: Any of `chat`, `prefer`, `ai_chan`, `details`, `harness_sessions`, `every_epic`,
        `reports`, `notifications`, `look`, `backup`, `listen` and `ice_servers`; anything
        else is not read. `notifications` and `look` change only what they name.

    Returns:
      What :func:`read` answers afterwards.

    Raises:
      RpcError: 400 for a value of another type, a chat agent, a nous, a kind of notice, a
        side or a listener that is not one, a backup target that is not one, or a credential
        still struck.
    """
    from hmz.coganchor import settings as kept
    from hmz.runtime.doing.hosting import assistant

    # All of it read before any of it is written: a request refused changes nothing.
    chat = None
    if "chat" in said:
        try:
            chat = assistant(str(said["chat"] or ""))
        except ValueError as why:
            raise _refused(f"chat is an agent as -a spells one: {why}") from why
    if "prefer" in said and said["prefer"] not in ("native", "flow"):
        raise _refused("prefer is native or flow.")
    if "details" in said and not isinstance(said["details"], bool):
        raise _refused("details is true or false.")
    if "harness_sessions" in said and not isinstance(said["harness_sessions"], bool):
        raise _refused("harness_sessions is true or false.")
    if "reports" in said and not isinstance(said["reports"], bool):
        raise _refused("reports is true or false.")
    if "every_epic" in said and not isinstance(said["every_epic"], bool):
        raise _refused("every_epic is true or false.")
    if "ai_chan" in said:
        _nous(said["ai_chan"])
    held = kept.read()
    machine: dict[str, Any] = {}
    # Each merged into the file as it is under its lock, as it is written: checked now.
    merged: dict[str, Callable[[Mapping[str, Any]], dict[str, Any]]] = {}
    if "notifications" in said:
        merged["notifications"] = partial(_notifications, said["notifications"])
    if "look" in said:
        merged[_LOOK] = partial(_look, said["look"])
    for merge in merged.values():
        merge(held)
    if "listen" in said:
        machine["listen"] = _listen(said["listen"])
    if "ice_servers" in said:
        machine["ice_servers"] = _ice(said["ice_servers"], _ice_servers(held))
    # First of what is written, as it is refused without writing anything.
    if "backup" in said:
        _back_up_to(hmz, said["backup"])
    if machine or merged:

        def change(now: dict[str, Any]) -> None:
            now.update(machine)
            now.update({key: merge(now) for key, merge in merged.items()})

        kept.changes(change)
    if chat is not None:
        hmz.settings.chat_agent = chat
    if "prefer" in said:
        hmz.settings.chat_prefer = said["prefer"]
    if "details" in said:
        hmz.settings.detailing(on=said["details"])
    if "harness_sessions" in said:
        hmz.settings.harness_sessions = said["harness_sessions"]
    if "ai_chan" in said:
        hmz.settings.ai_chan = said["ai_chan"]
    if "reports" in said:
        hmz.settings.answers(enable_sentry=said["reports"])
    if "every_epic" in said:
        hmz.settings.every_epic = said["every_epic"]
    return read(hmz)


def forget(hmz: Any) -> dict[str, Any]:
    """Forgets what one workspace was set up with.

    Returns:
      `forgot`, whether there was anything, beside what :func:`read` answers.
    """
    return {"forgot": hmz.settings.forget()} | read(hmz)


def listening(held: Mapping[str, Any]) -> list[str]:
    """The listeners one reading of the settings file names, as it names them.

    Args:
      held: The file, as `hmz.coganchor.settings.read` reads it.
    """
    said: object = held.get("listen")
    if not isinstance(said, list):
        return []
    return [one for one in cast("list[object]", said) if isinstance(one, str)]


def looks(held: Mapping[str, Any]) -> dict[str, str]:
    """How the terminal interface looks, as one reading of the settings file keeps it.

    Args:
      held: The file, as `hmz.coganchor.settings.read` reads it.

    Returns:
      `theme`, "" where none is kept; `appearance`, `auto` where none is kept or what is
      kept is no side there is; and `language`, "" -- the system's -- where none is kept or
      what is kept is no language there is.
    """
    from hmz.words import LANGUAGES

    said: object = held.get(_LOOK)
    look = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
    theme, appearance, language = (look.get(one) for one in _LOOKS)
    return {
        "theme": theme if isinstance(theme, str) else "",
        "appearance": appearance if appearance in APPEARANCES else "auto",
        "language": language if language in LANGUAGES else "",
    }


def _nous(said: object) -> None:
    """Refuses a nous for Ai-chan that is not one: a nous's name or an agent spec, or ""."""
    from hmz.runtime.flowing import parse_agents

    if not isinstance(said, str):
        raise _refused("ai_chan is a nous or an agent spec.")
    if said:
        try:
            parse_agents([f"ai={said}"])
        except ValueError:
            raise _refused(f"{said} is not a nous or an agent spec.") from None


def _notifications(said: object, held: Mapping[str, Any]) -> dict[str, Any]:
    """Which notifications are wanted once what was sent is taken, the rest as they were."""
    wrong = "notifications is {kinds: {<kind>: boolean}, system: boolean}."
    if not isinstance(said, dict):
        raise _refused(wrong)
    sent = cast("dict[str, Any]", said)
    kinds: object = sent.get("kinds", {})
    if (
        set(sent) - {"kinds", "system"}
        or not isinstance(kinds, dict)
        or not all(
            one in KINDS and isinstance(on, bool)
            for one, on in cast("dict[str, object]", kinds).items()
        )
        or not isinstance(sent.get("system", True), bool)
    ):
        raise _refused(wrong)
    now = preferences(held)
    now["kinds"] |= cast("dict[str, bool]", kinds)
    if "system" in sent:
        now["system"] = sent["system"]
    return now


def _look(said: object, held: Mapping[str, Any]) -> dict[str, Any]:
    """How the terminal interface looks once what was sent is taken, the rest as written.

    Beside whatever else is under the key, which is somebody's: a write of one key leaves
    every other alone.
    """
    wrong = "look is {theme, appearance, language}, each text."
    if not isinstance(said, dict):
        raise _refused(wrong)
    sent = cast("dict[str, Any]", said)
    if set(sent) - set(_LOOKS) or not all(
        isinstance(one, str) for one in sent.values()
    ):
        raise _refused(wrong)
    if sent.get("appearance", "auto") not in APPEARANCES:
        raise _refused(f"appearance is one of {', '.join(APPEARANCES)}.")
    from hmz.words import LANGUAGES

    if sent.get("language", "") not in ("", *LANGUAGES):
        raise _refused(
            f"language is one of {', '.join(LANGUAGES)}, or `` for the system's."
        )
    now: object = held.get(_LOOK)
    return {**(cast("dict[str, Any]", now) if isinstance(now, dict) else {}), **sent}


def _back_up_to(hmz: Any, said: object) -> None:
    """Writes down every backup target and the defaults, or nothing where one is not one."""
    if not isinstance(said, dict):
        raise _refused("backup is an object of targets and defaults.")
    backup = cast("dict[str, Any]", said)
    targets: object = backup.get("targets", [])
    defaults: object = backup.get("defaults", [])
    if not isinstance(targets, list) or not all(
        isinstance(one, dict) for one in cast("list[Any]", targets)
    ):
        raise _refused("backup's targets are a list of objects.")
    if not isinstance(defaults, list):
        raise _refused("backup's defaults are a list of target names.")
    # A URL sent back as it was shown, struck of what was signed into it, is the one written.
    written = {one.name: one.url for one in hmz.backups.targets()}
    kept: list[dict[str, Any]] = []
    for one in cast("list[dict[str, Any]]", targets):
        url = written.get(str(one.get("name")))
        if url is not None and one.get("url") == plain(url):
            kept.append(one | {"url": url})
        elif "***@" in str(one.get("url")):
            raise _refused(f"Type {one.get('name')}'s URL whole, signed in again.")
        else:
            kept.append(one)
    try:
        hmz.settings.back_up_to(kept, [str(one) for one in cast("list[Any]", defaults)])
    except ValueError as why:
        raise _refused(f"{str(why)[:1].upper()}{str(why)[1:]}.") from why


def _listen(said: object) -> list[str]:
    """The listeners sent, each a listener spec: `tcp://<address>:<port>` or `p2p`."""
    from hmz.daemon.listening import spec

    if not isinstance(said, list):
        raise _refused("listen is a list of listener specs.")
    specs = cast("list[object]", said)
    for one in specs:
        try:
            spec(one if isinstance(one, str) else "")
        except ValueError:
            raise _refused(f"{one} is not a listener.") from None
    return cast("list[str]", specs)


def _ice_servers(held: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The STUN and TURN servers one reading of the settings file names, credentials and all."""
    said: object = held.get("ice_servers")
    if not isinstance(said, list):
        return []
    return [
        dict(cast("dict[str, Any]", one))
        for one in cast("list[object]", said)
        if isinstance(one, dict)
    ]


def _ice(said: object, written: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The STUN and TURN servers sent, each credential sent back as `true` the one written."""
    wrong = "ice_servers is a list of {urls, username, credential}."
    if not isinstance(said, list):
        raise _refused(wrong)
    servers: list[dict[str, Any]] = []
    for raw in cast("list[object]", said):
        if not isinstance(raw, dict):
            raise _refused(wrong)
        one = cast("dict[str, Any]", raw)
        urls: object = one.get("urls")
        listed = cast("list[object]", urls) if isinstance(urls, list) else [urls]
        if (
            set(one) - {"urls", "username", "credential"}
            or not listed
            or not all(isinstance(u, str) and u.startswith(_ICE) for u in listed)
            or not isinstance(one.get("username", ""), str)
            or not isinstance(one.get("credential", ""), str | bool)
            or one.get("credential") is False
        ):
            raise _refused(wrong)
        if one.get("credential") is True:
            kept = next(
                (
                    each["credential"]
                    for each in written
                    if (each.get("urls"), each.get("username"))
                    == (urls, one.get("username"))
                    and isinstance(each.get("credential"), str)
                ),
                None,
            )
            if kept is None:
                raise _refused(f"Type the credential of {urls} whole.")
            one = one | {"credential": kept}
        servers.append(dict(one))
    return servers


def _refused(message: str) -> RpcError:
    return RpcError(Code.REFUSED, message)


def _hmz(call: Call, *, made: bool) -> Any:
    """Humanize, for the workspace a call names.

    Args:
      call: The call, which names it or, where it may, leaves it to the user's home.
      made: Whether a directory that is not there may still be named.

    Raises:
      RpcError: 400 for a path that is not whole, and 404 for no directory where there must be
        one.
    """
    from hmz.runtime import Hmz

    said = str(call.params.get("workspace", "~"))
    at = Path(said).expanduser()
    if not at.is_absolute():
        raise _refused(f"Say the workspace as a whole path, not {said}.")
    if not made and not at.is_dir():
        raise RpcError(Code.NOT_FOUND, f"There is no directory {at}.")
    return Hmz(at.resolve())


#: Every method of `settings.*`, by name.
METHODS: Mapping[str, Handler] = {
    "settings.get": lambda call: read(_hmz(call, made=True)),
    "settings.set": lambda call: write(_hmz(call, made=False), call.params),
    "settings.forget": lambda call: forget(_hmz(call, made=True)),
}
