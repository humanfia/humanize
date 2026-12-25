"""The methods this machine's daemon serves itself: sessions, secrets, hosts, epics, chats.

Each is a handler of `hmz.rpc`, given the call and answering its result or raising
:class:`hmz.rpc.RpcError`. The other families -- settings, epics
written down, flows and the rest -- are each a module of :mod:`hmz.daemon.api`, which names its
own in `METHODS`; every one is found here and served beside these. A method the OpenRPC
document lists that nothing serves is answered -32601, as `hmz.rpc` answers it. The calls to an
epic's environments are each carried to the host, as the calls to an epic are.
"""

from __future__ import annotations

import contextlib
import importlib
import logging
import os
import pkgutil
import socket
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.daemon._internal import where
from hmz.daemon._internal.model.epics import AN_ATTEMPT, ATTEMPT
from hmz.daemon.carrying import RELEASE
from hmz.daemon.reach import KIND

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from hmz.daemon._internal.rpc import Call, Handler
    from hmz.daemon.hosts import Hosted, Subscription
    from hmz.daemon.routing import Router
    from hmz.daemon.sessions import Session

__all__ = ["ENV", "EPIC", "families", "methods"]

_log = logging.getLogger(__name__)

#: Every call to an epic, by what follows `epic.`.
EPIC = (
    "start",
    "say",
    "unsay",
    "answer",
    # A read, carrying no `idem`: the HTML of a face a question names.
    "face",
    "stop",
    "force",
    "afk",
    "claim",
    "release",
    "board",
    "aside",
    "unaside",
    "status",
    "detach",
    "quit",
)

#: Every call to an epic's environments, by what follows `env.`.
ENV = (
    "list",
    "stat",
    "read",
    "find",
    "search",
    "write",
    "mkdir",
    "rename",
    "remove",
    "term.open",
    "term.input",
    "term.resize",
    "term.ack",
    "term.close",
    "term.list",
    "git.status",
    "git.diff",
    "git.log",
    "git.stage",
    "git.unstage",
    "git.discard",
    "git.commit",
    "git.snapshots",
    "git.rewind",
)

#: The calls a session over an untrusted carrier makes only where `envs.paired_terminals` is on,
#: and what they are refused with otherwise.
_TERMINAL = ("env.term.open", "env.term.input")
_NO_TERMINALS = (
    "Terminals are off for sessions authenticated by a secret; "
    "turn on envs.paired_terminals."
)

#: Why a session over a listener manages no secret.
_SECRETS_TRUSTED = "Secrets are managed over a trusted route."

#: What a flow runner says it is in `session.hello`.
RUNNER = "runner"

#: Why a session that is no runner's on this daemon's socket is refused `runners.hello`.
_RUNNERS_LOCAL = "Only a runner on this daemon's own socket says hello as a runner."


#: The states of a host whose chat is going.
_GOING = ("running", "stopping")

#: How long, in seconds, a chat ended to be deleted is waited for.
_ENDING = 10.0

#: Why a chat whose host folded it away takes nothing more.
_FOLDED = "this chat has folded away; carry it on with chat.start"


#: The first protocol whose runners say what each start they take is called. Its runners also
#: pick an epic up once, exclusively and strictly, which the ones before 4.4 did not.
_NAMING = (4, 5)

#: The first protocol whose runners hold strict cost caps as this daemon does: `"accounted"`
#: among them, a value that is none of true, false or `"accounted"` as exact, and Claude
#: Code's turns classified by how each of its processes is billed, a subscription that
#: includes its use alone exact. A runner before 4.10 reads the first two as off, and one
#: before this by an older rule, so while this machine holds finite cost limits strictly at
#: all, it is refused a start.
_STRICTNESS = (4, 13)


def _names_starts(said: Mapping[str, Any]) -> None:
    """Refuses a start to a host whose runner cannot carry it out as this daemon says it will.

    A runner that cannot say what each start it takes is called; and, while this machine holds
    finite cost limits strictly, one that cannot hold them as its epic runs.

    Args:
      said: What the host's runner said of itself; a host of this process says nothing.

    Raises:
      RpcError: 409 for such a runner.
    """
    from semver import Version

    from hmz.runtime.runner import strictness

    spoken = str(said.get("protocol") or "")
    if not spoken:
        return
    try:
        version = Version.parse(spoken)
    except ValueError:
        version = None
    if version is None or (version.major, version.minor) < _NAMING:
        raise _refused(
            409,
            f"This host's runner speaks protocol {spoken}, which cannot say what a start "
            "is called: stop the host, and start the epic again.",
        )
    if (version.major, version.minor) < _STRICTNESS and strictness().on:
        raise _refused(
            409,
            f"This host's runner speaks protocol {spoken}, which cannot hold strict cost "
            "caps: stop the host, and start the epic again.",
        )


def _refused(code: int, message: str, data: dict[str, Any] | None = None) -> Exception:
    from hmz.daemon._internal.rpc import RpcError

    return RpcError(code, message, data)


def _host_refused(answer: Mapping[str, Any]) -> Exception:
    """A call to an epic the host refused: with the code and data it says, 409 without."""
    code = answer.get("code")
    data = answer.get("data")
    return _refused(
        code if isinstance(code, int) else 409,
        str(answer.get("why") or "refused"),
        cast("dict[str, Any]", data) if isinstance(data, dict) else None,
    )


def _unanswered(call: Call, said: dict[str, Any]) -> None:
    """Sends nothing: what a call made here, rather than over a session, answers."""
    del call, said


def workspace(said: object, *, made: bool = False) -> str:
    """A `workspace` parameter, as the daemon knows a workspace.

    Args:
      said: As the call says it, `~` and all.
      made: Whether a directory that is not there may still be named: the call looks up a
        host already held, whose directory may have been removed under it.

    Raises:
      RpcError: 400 for a path that is not absolute, 404 for one naming no directory.
    """
    path = Path(str(said)).expanduser()
    if not path.is_absolute():
        raise _refused(400, f"Say the workspace as a whole path, not {said}.")
    if not made and not path.is_dir():
        if not where.owned_folderless(where.workspace(path)):
            raise _refused(404, f"There is no directory {path}.")
        # The machine cleans its temporary directory: a folderless workspace is made again.
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return where.workspace(path)


def slot(said: object, *, new: bool = False) -> str:
    """A `slot` parameter: `chat:` or `exec:` alone too where `new`.

    Raises:
      RpcError: 400 for one that is not a slot.
    """
    if said is None or said == "":
        return ""
    if new and said in ("chat:", "exec:"):
        return cast("str", said)
    try:
        return where.slot(said)
    except ValueError:
        raise _refused(400, f"{said} is not a slot.") from None


def _none_held(workspace: str, slot: str) -> Exception:
    return _refused(
        404, f"no runs are held in {workspace}" + (f" for {slot}" if slot else "")
    )


class _Methods:
    """The handlers of the daemon's own methods, over the daemon they serve.

    Args:
      router: The daemon.
      families: The methods of :mod:`hmz.daemon.api`, of which `epic.start` checks and
        writes down an epic as `flows.check` and `flows.setup` do.
    """

    def __init__(self, router: Router, families: Mapping[str, Handler]) -> None:
        self._router = router
        self._families = families
        #: Held, one of each chat, while that chat is carried on, so that two who ask at
        #: once are answered the one host.
        self._carrying: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
        self._carried = threading.Lock()

    # -- sessions and secrets

    def hello(self, call: Call) -> dict[str, Any]:
        from hmz.daemon._internal.rpc import PROTOCOL, admit

        router = self._router
        session = router.session(call)
        admit(str(call.params["protocol"]))
        client = cast("dict[str, Any]", call.params["client"])
        name, kind = client.get("name"), client.get("kind")
        if not isinstance(name, str) or not isinstance(kind, str):
            raise _refused(-32602, "session.hello takes client as {name, kind}.")
        # Ai-chan says hello on her scoped link alone, and is named for her conversation.
        if session.reach is not None and kind != KIND:
            raise _refused(403, "This link is Ai-chan's.")
        if session.reach is None and kind == KIND:
            raise _refused(403, "Only Ai-chan says hello as ai-chan.")
        if kind == RUNNER and not _local(session):
            raise _refused(403, _RUNNERS_LOCAL)
        if session.reach is not None:
            name = f"Ai-chan#{session.reach.id}"
        session.name, session.kind = name, kind
        return {
            "version": RELEASE,
            "protocol": PROTOCOL,
            "machine": socket.gethostname().split(".")[0],
            "wsl": os.environ.get("WSL_DISTRO_NAME") or None,
            "newer": _newer(learning=call.params.get("newest") is True),
            "device": session.device,
            "daemon": where.daemon_id(),
        }

    def runners_hello(self, call: Call) -> dict[str, Any]:
        """Takes the session on as the link of the runner that said it.

        Raises:
          RpcError: 403 off a session that is not a runner's on this daemon's socket; 409 where
            another runner holds that workspace and slot here already, or the runner speaks
            another protocol.
        """
        from hmz.daemon._internal.rpc import PROTOCOL

        session = self._router.session(call)
        if session.kind != RUNNER or not _local(session):
            raise _refused(403, _RUNNERS_LOCAL)
        said = str(call.params["protocol"])
        if said.split(".", maxsplit=1)[0] != PROTOCOL.split(".")[0]:
            raise _refused(409, f"This daemon speaks protocol {PROTOCOL}, not {said}.")
        self._router.runs(call)
        return {}

    def _secrets(self, call: Call, change: str) -> Any:
        """Generates, rotates or revokes the secret a call names, off a trusted session alone.

        The sessions of a name rotated or revoked are closed as the daemon is told of it.

        Raises:
          RpcError: 403 off an untrusted session; 400, 404 and 409 as the secrets refuse the
            name; 503 where they cannot be read or written.
        """
        from hmz.daemon._internal.trust.secrets import SecretError

        self._trusted(call)
        try:
            return getattr(self._router.secrets, change)(str(call.params.get("name")))
        except SecretError as why:
            raise _refused(why.code, str(why)) from None
        except (OSError, ValueError) as why:
            raise _refused(503, f"The secrets could not be written: {why}") from None

    def _trusted(self, call: Call) -> None:
        if not self._router.session(call).trusted:
            raise _refused(403, _SECRETS_TRUSTED)

    def secrets_list(self, call: Call) -> list[dict[str, Any]]:
        self._trusted(call)
        return [
            {"name": one["name"], "created": one["created"], "used": one["used"]}
            for one in self._router.secrets.list()
        ]

    def secrets_generate(self, call: Call) -> dict[str, Any]:
        secret = self._secrets(call, "generate")
        return {"name": call.params["name"], "secret": str(secret)}

    def secrets_rotate(self, call: Call) -> dict[str, Any]:
        secret = self._secrets(call, "rotate")
        return {"name": call.params["name"], "secret": str(secret)}

    def secrets_revoke(self, call: Call) -> dict[str, Any]:
        self._secrets(call, "revoke")
        return {}

    # -- hosts

    def hosts_list(self, call: Call) -> dict[str, Any]:
        del call
        return {"held": [one.listed for one in self._router.hosts.listed()]}

    def hosts_running(self, call: Call) -> dict[str, Any]:
        del call
        running: list[dict[str, Any]] = []
        for hosted in self._router.hosts.listed():
            status = hosted.status()
            if status.get("state") not in ("running", "stopping"):
                continue
            pending = cast("list[dict[str, Any]]", status.get("pending") or [])
            running.append(
                {
                    key: status.get(key)
                    for key in ("state", "run", "flow", "epic", "chat", "task", "turn")
                    if key in status
                }
                | {
                    "kind": status.get("epic_kind") or "",
                    "workspace": hosted.workspace,
                    "slot": hosted.slot,
                    "asking": [
                        f"{status.get('run')}:{one['question']}" for one in pending
                    ],
                }
            )
        return {"running": running}

    def hosts_open(self, call: Call) -> dict[str, Any]:
        hosted = self._router.hosts.opened(
            workspace(call.params["workspace"]), slot(call.params.get("slot"), new=True)
        )
        return {**hosted.keys, "slot": hosted.slot}

    def _held(self, call: Call) -> Hosted:
        named = workspace(call.params["workspace"], made=True)
        slotted = slot(call.params.get("slot"))
        hosted = self._router.hosts.get(named, slotted)
        if hosted is None:
            raise _none_held(named, slotted)
        return hosted

    def hosts_status(self, call: Call) -> dict[str, Any]:
        return self._held(call).status()

    def hosts_detach(self, call: Call) -> dict[str, Any]:
        return {"let_go": self._held(call).detach_all()}

    def hosts_stop(self, call: Call) -> dict[str, Any]:
        hosted = self._held(call)
        call.answer({})
        hosted.stop()
        return {}

    # -- epics

    def attach(self, call: Call) -> dict[str, Any]:
        from hmz.daemon._internal.rpc import RpcError
        from hmz.daemon.hosts import CLOSED, Subscription

        router = self._router
        session = router.session(call)
        params = call.params
        if params.get("scratch"):
            named = where.nofolder()
        elif "workspace" in params:
            # A host already held is attached to whatever became of its directory; one
            # is started only in a directory that is there.
            named = workspace(params["workspace"], made=True)
            if router.hosts.get(named, slot(params.get("slot"), new=True)) is None:
                named = workspace(params["workspace"])
        else:
            raise _refused(-32602, "epic.attach needs workspace.")
        slotted = slot(params.get("slot"), new=True)
        since = params.get("since")
        attempt = params.get("attempt")
        if attempt is not None and not (
            isinstance(attempt, str) and ATTEMPT.fullmatch(attempt)
        ):
            raise _refused(400, AN_ATTEMPT)
        if attempt is not None and slotted.startswith(("chat:", "ai:")):
            raise _refused(409, "a start is reserved on a host of flows")
        if (
            isinstance(attempt, str)
            and (other := where.named_for(attempt))
            and other != where.daemon_id()
        ):
            # Found by its name only where it was made for: never taken here, and no host
            # opened for it.
            raise _refused(409, f"{attempt} names another daemon ({other}).")
        while True:
            hosted = router.hosts.opened(named, slotted)
            sub = Subscription(
                session, session.named(), hosted, figures=params.get("figures") is True
            )
            with session.lock:
                session.subs[sub.sub] = sub
            try:
                sub.client = hosted.attach(
                    sub,
                    replay=params.get("replay", True) is not False,
                    since=cast("dict[str, Any]", since)
                    if isinstance(since, dict)
                    else None,
                )
            except BaseException as why:
                with session.lock:
                    session.subs.pop(sub.sub, None)
                # Her host going as it is attached to is gone once its link has closed, and
                # is then started again.
                if (
                    slotted.startswith("ai:")
                    and isinstance(why, RpcError)
                    and why.message == CLOSED
                    and router.hosts.outwaited(hosted)
                ):
                    continue
                raise
            break
        if sub.gone:
            # Ended as it attached -- the session fell behind before the host named its
            # client -- so nothing let the host's frontend go yet.
            hosted.detach(sub.client)
        if session.closed:
            sub.dropped()
            raise _refused(409, "the frontend went while it was saying hello")
        if isinstance(attempt, str):
            try:
                self._reserves(hosted, attempt, sub)
            except BaseException:
                sub.dropped()
                raise
        result = {
            "sub": sub.sub,
            "client": sub.client,
            "workspace": hosted.workspace,
            "slot": hosted.slot,
        }
        call.answer(result)
        sub.opened()
        return result

    def _reserves(self, hosted: Hosted, attempt: str, sub: Subscription) -> None:
        """Reserves a start of an epic for the subscription that is to ask it.

        Raises:
          RpcError: 409 for a name started or reserved already.
        """
        runs = importlib.import_module("hmz.daemon.api.runs")
        if why := runs.elsewhere(hosted):
            # Its epic would be written where this daemon never finds it: never absent.
            raise _refused(409, why)
        self._router.hosts.reserve(hosted.workspace, attempt, sub)
        # Looked for once reserved, not before: a start of that name handed to its host
        # meanwhile, its reservation let go, is among that host's starting by then, or its
        # epic in place. A refusal ends the subscription, and the reservation with it.
        if why := runs.taken(hosted.workspace, attempt):
            raise _refused(409, why)
        sub.attempt = attempt

    # -- chats

    def _chatted(
        self, call: Call, hosted: Hosted, said: dict[str, Any]
    ) -> dict[str, Any]:
        """What the chat a host holds answers, refused as the host refuses it.

        Raises:
          RpcError: With the code and the words the host refused it with, 409 where it says
            no code.
        """
        session = self._router.session(call)
        answer = hosted.chat({**said, "by": session.name or f"somebody@{session.kind}"})
        if not answer.get("ok"):
            raise _host_refused(answer)
        return {
            k: v for k, v in answer.items() if k not in ("ok", "why", "code", "data")
        }

    def _chat_held(self, call: Call) -> Hosted:
        """The host of the chat a call names.

        An Ai-chan conversation is a chat too, on its `ai:` slot.

        Raises:
          RpcError: 400 for a slot that is not a chat's, 404 where no host holds it, and
            409 where its chat has folded away and its host gone with it.
        """
        named = workspace(call.params["workspace"], made=True)
        slotted = slot(call.params.get("slot"))
        if not slotted.startswith(("chat:", "ai:")):
            raise _refused(400, f"{slotted or '(the workspace)'} is not a chat slot.")
        hosted = self._router.hosts.get(named, slotted)
        if hosted is None and self._router.hosts.gone(named, slotted):
            raise _refused(409, _FOLDED)
        if hosted is None:
            raise _none_held(named, slotted)
        return hosted

    def chat_start(self, call: Call) -> dict[str, Any]:
        """Starts a chat on a chat host, or carries one on there.

        What the host would refuse it for before it starts anything is refused here first, so
        that no host is started for a chat that cannot be.
        """
        from hmz.runtime import Hmz
        from hmz.runtime.doing.hosting import chat_checked
        from hmz.runtime.epic import historical

        params = call.params
        named = workspace(params["workspace"])
        given = params.get("slot") or "chat:"
        if not (isinstance(given, str) and given.startswith("chat:")):
            raise _refused(400, f"{given} is not a chat slot.")
        slotted = slot(given, new=True)
        checked = chat_checked(Hmz(Path(named)), params)
        if not checked["ok"]:
            data = checked.get("data")
            raise _refused(
                int(checked["code"]),
                str(checked["why"]),
                cast("dict[str, Any]", data) if isinstance(data, dict) else None,
            )
        # An Ai-chan conversation is carried on by attaching to its slot, and is none of a
        # workspace's chats.
        carried = checked["resume"]
        resumed = Path(carried or "").name
        if carried and historical(Path(carried)):
            raise _refused(
                400,
                f"{resumed} worked in an earlier directory left in place by hmz migrate",
            )
        if resumed in self._router.links.kept.epics():
            raise _refused(404, f"{resumed} is not a chat of {named}.")
        if not resumed:
            return self._chat_started(call, named, slotted, checked, resumed)
        with self._carried:
            carrying = self._carrying[resumed]
        # Carried on by one caller at a time, so that two who ask at once are answered the
        # one host.
        with carrying:
            holding = self._holding(resumed)
            if holding is not None and checked["task"]:
                # Said to the host standing by with it, nothing said yet, as its first turn;
                # one of another agent ends as it was first.
                first = {key: checked[key] for key in ("agent", "prefer", "permission")}
                # Where it is carried on, before anything is said there.
                self._moved_first(call, holding, checked["env"], first)
                said = {"do": "say", "text": checked["task"], "first": first}
                if not self._chatted(call, holding[0], said).get("ended"):
                    return {"slot": holding[0].slot, "chat": resumed}
                self._let_go(resumed)
            elif holding is not None:
                # Nothing to say, and somewhere to be: the host that holds it is moved there, never
                # answered as though it were.
                self._moved_first(call, holding, checked["env"])
                return {"slot": holding[0].slot, "chat": resumed}
            return self._chat_started(call, named, slotted, checked, resumed)

    def _moved_first(
        self,
        call: Call,
        holding: tuple[Hosted, dict[str, Any]],
        env: str,
        first: dict[str, Any] | None = None,
    ) -> None:
        """Moves the chat a host holds to the env a `chat.start` names, where it is not there.

        Told what the chat is carried on with, set once it has moved, where something is said:
        by another agent the host does not move it, the chat being carried on by another host;
        by its own, its assistant is to be held there to the permission said.

        Raises:
          RpcError: As `chat.move` is refused, the chat left where it was.
        """
        if env and env != holding[1].get("env"):
            order: dict[str, Any] = {"do": "move", "env": env}
            if first is not None:
                order["first"] = first
            self._chatted(call, holding[0], order)

    def _let_go(self, chat: str) -> None:
        """Waits a while for the host that held a chat to have ended."""
        ended = time.monotonic() + _ENDING
        while self._holding(chat) is not None and time.monotonic() < ended:
            time.sleep(0.05)

    def _holding(self, chat: str) -> tuple[Hosted, dict[str, Any]] | None:
        """The host going with a chat, by the chat's name, and how it stands; else None."""
        for hosted in self._router.hosts.listed():
            if not hosted.slot.startswith("chat:"):
                continue
            with contextlib.suppress(Exception):
                status = hosted.status()
                if status.get("chat") == chat and status.get("state") in _GOING:
                    return hosted, status
        return None

    def chat_delete(self, call: Call) -> dict[str, Any]:
        """Deletes a chat, ending first the host that holds it between turns (4.25.7.6).

        Ended as an empty next message ends it, and waited for a while; one with a turn
        open is left, and refused as the family refuses it.
        """
        name = str(call.params.get("chat"))
        holding = self._holding(name)
        if holding is not None and holding[1].get("turn") == "done":
            with contextlib.suppress(Exception):
                holding[0].chat({"do": "say", "text": ""})
            self._let_go(name)
        return self._families["chat.delete"](call)

    def chat_agent(self, call: Call) -> dict[str, Any]:
        """Carries a chat on with another model or effort, held or not.

        Asked of the host that holds it, which takes it up ahead of the chat's next turn;
        written in its record by the family where none does, which answers its row either
        way, one caller at a time with those who carry it on.
        """
        name = str(call.params.get("chat"))
        with self._carried:
            carrying = self._carrying[name]
        with carrying:
            holding = self._holding(name)
            if holding is not None:
                agent = str(call.params.get("agent") or "")
                self._chatted(call, holding[0], {"do": "agent", "agent": agent})
            return self._families["chat.agent"](call)

    def _chat_started(
        self,
        call: Call,
        named: str,
        slotted: str,
        checked: Mapping[str, Any],
        resumed: str,
    ) -> dict[str, Any]:
        """Starts a chat checked on a host of its own, and answers its slot and its name."""
        params = call.params
        hosted = self._router.hosts.opened(named, slotted)
        started = self._chatted(
            call,
            hosted,
            {
                "do": "start",
                "agent": checked["agent"],
                "task": checked["task"],
                "resume": resumed or None,
                "prefer": checked["prefer"],
                "permission": checked["permission"],
                "worktree": checked["worktree"],
                "env": checked["env"],
                "remember": params.get("remember") is True,
            },
        )
        return {"slot": hosted.slot, "chat": str(started.get("chat") or "")}

    def chat_say(self, call: Call) -> dict[str, Any]:
        """Says one line to a chat."""
        text = call.params.get("text")
        if not isinstance(text, str):
            raise _refused(-32602, "chat.say takes text.")
        self._chatted(call, self._chat_held(call), {"do": "say", "text": text})
        return {}

    def chat_commands(self, call: Call) -> dict[str, Any]:
        """What a line of a chat can start with, and its preference."""
        return self._chatted(call, self._chat_held(call), {"do": "commands"})

    def chat_set(self, call: Call) -> dict[str, Any]:
        """Sets a chat's own preference, its permission, or both."""
        from hmz.runtime.doing.hosting import chat_set_refused

        said = {
            key: call.params.get(key)
            for key in ("prefer", "permission")
            if call.params.get(key) is not None
        }
        refused = chat_set_refused(said)
        if refused:
            raise _refused(400, refused)
        self._chatted(call, self._chat_held(call), {"do": "set", **said})
        return {}

    def chat_move(self, call: Call) -> dict[str, Any]:
        """Moves a chat to another env, between turns."""
        from hmz.runtime.chatting import env_spec

        try:
            env = env_spec(call.params.get("env"))
        except ValueError as why:
            raise _refused(400, str(why)) from why
        return self._chatted(call, self._chat_held(call), {"do": "move", "env": env})

    def chat_stop(self, call: Call) -> dict[str, Any]:
        """Stops a chat's open turn, leaving the chat between turns."""
        self._chatted(call, self._chat_held(call), {"do": "stop"})
        return {}

    def epic(self, do: str) -> Handler:
        """The handler of one call to an epic, which the host attached carries out."""

        def asks(call: Call) -> dict[str, Any]:
            sub = self.subscription(call)
            said = {k: v for k, v in call.params.items() if k not in ("sub", "idem")}
            if do != "start":
                return self._asked(sub, do, said)
            if sub.hosted.slot.startswith("chat:"):
                # Before the flow is looked for: a chat host starts no flow of any name.
                raise _refused(409, "a chat is started with chat.start")
            # What the start is called is the one its frontend attached with, and once.
            said.pop("attempt", None)
            attempt, sub.attempt = sub.attempt, ""
            workspace_ = sub.hosted.workspace
            with (
                self._router.hosts.handing(workspace_, attempt, sub)
                if attempt
                else contextlib.nullcontext()
            ):
                # A host of an earlier release is refused every start alike, once the start
                # is checked (Hosted.check_start).
                if not sub.hosted.older:
                    _names_starts(sub.hosted.said)
                remembers = self._checks(call, workspace_, said)
                answer = self._asked(
                    sub, do, {**said, **({"attempt": attempt} if attempt else {})}
                )
            if remembers is not None:
                remembers()
            return answer | {"slot": sub.hosted.slot, "workspace": workspace_}

        return asks

    def _asked(
        self, sub: Subscription, do: str, said: dict[str, Any]
    ) -> dict[str, Any]:
        """Asks the host attached what one frontend asked, answering as it answered.

        Raises:
          RpcError: As the host refused it.
        """
        answer = sub.hosted.ask(sub.client, {"do": do, **said})
        if not answer.get("ok"):
            raise _host_refused(answer)
        return {k: v for k, v in answer.items() if k != "ok"}

    def env(self, do: str) -> Handler:
        """The handler of one call to an environment, which the host attached carries out.

        The host is asked `do`, the method's whole name. A session
        over an untrusted carrier opens a terminal, or types into one, only where
        `envs.paired_terminals` is on.
        """
        gated = do in _TERMINAL

        def asks(call: Call) -> dict[str, Any]:
            sub = self.subscription(call)
            if gated and not sub.session.trusted and not _paired_terminals():
                raise _refused(409, _NO_TERMINALS)
            said = {k: v for k, v in call.params.items() if k not in ("sub", "idem")}
            answer = sub.hosted.ask(sub.client, {"do": do, **said})
            if not answer.get("ok"):
                raise _refused(409, str(answer.get("why") or "refused"))
            return {k: v for k, v in answer.items() if k != "ok"}

        return asks

    def _checks(
        self, call: Call, workspace: str, said: dict[str, Any]
    ) -> Callable[[], None] | None:
        """Checks an epic to start as `flows.check` and, where asked, `flows.setup` do.

        Before the host is asked to start it. A start
        naming no flow is left to the host to refuse, and one of a flow fetched from another
        machine to the host to check once fetched, which a check reaches no machine to do.

        Returns:
          What writes the set-up down where it is to be remembered, for once the host has
          taken the start, so that a start it refuses leaves the set-up there was; else None.

        Raises:
          RpcError: 409, with what `flows.check` or `flows.setup` refused it with.
        """
        from hmz.daemon._internal.model import SpecError
        from hmz.daemon._internal.rpc import Call, Code, RpcError
        from hmz.runtime import Hmz
        from hmz.runtime.flowing.specs import parse_envs

        raw_flow_env = said.get("flow_env")
        if raw_flow_env is not None:
            if not isinstance(raw_flow_env, str):
                raise _refused(400, "flow_env must be a string.")
            if raw_flow_env:
                try:
                    parse_envs([f"flow_env={raw_flow_env}"])
                except SpecError as why:
                    raise _refused(400, str(why)) from why

        flow = said.get("flow")
        if not isinstance(flow, str) or not flow:
            return None
        try:
            if not flow.startswith("git+"):
                self._families["flows.check"](
                    Call(
                        call.peer,
                        "flows.check",
                        {**said, "workspace": workspace},
                        None,
                        _unanswered,
                    )
                )
            if said.get("remember") is True:
                # Found as the families are, above this layer.
                flows = importlib.import_module("hmz.daemon.api.flows")
                return flows.remembers(Hmz(Path(workspace)), said)
        except RpcError as why:
            # A record that cannot be read now is said as such: unknown, not refused.
            if why.code == Code.UNAVAILABLE:
                raise
            raise _refused(409, why.message, why.data) from why
        return None

    def subscription(self, call: Call) -> Subscription:
        """The epic subscription a call names on its session.

        Raises:
          RpcError: 410 where none of that name is open.
        """
        named = str(call.params.get("sub"))
        session = self._router.session(call)
        with session.lock:
            sub = session.subs.get(named)
        if sub is None or sub.gone:
            raise _refused(410, f"There is no subscription {named}.")
        return sub

    def methods(self) -> dict[str, Handler]:
        """Every method served here, by name."""
        from hmz.daemon.asides import Asides

        asides = Asides(self._router)
        # Found as the families are, above this layer; served over this daemon.
        aichan = importlib.import_module("hmz.daemon.api.aichan")
        return {
            **aichan.served(self._router),
            "session.hello": self.hello,
            "secrets.list": self.secrets_list,
            "secrets.generate": self.secrets_generate,
            "secrets.rotate": self.secrets_rotate,
            "secrets.revoke": self.secrets_revoke,
            "hosts.list": self.hosts_list,
            "hosts.running": self.hosts_running,
            "hosts.open": self.hosts_open,
            "hosts.status": self.hosts_status,
            "hosts.detach": self.hosts_detach,
            "hosts.stop": self.hosts_stop,
            "runners.hello": self.runners_hello,
            "epic.attach": self.attach,
            **{f"epic.{do}": self.epic(do) for do in EPIC},
            **{f"env.{do}": self.env(f"env.{do}") for do in ENV},
            "btw.list": asides.listed,
            "btw.ask": asides.ask,
            "btw.leave": asides.leave,
            "chat.start": self.chat_start,
            "chat.say": self.chat_say,
            "chat.commands": self.chat_commands,
            "chat.set": self.chat_set,
            "chat.move": self.chat_move,
            "chat.stop": self.chat_stop,
            "chat.delete": self.chat_delete,
            "chat.agent": self.chat_agent,
        }


def _local(session: Session) -> bool:
    """Whether a session came in on this daemon's own socket, which only its user reaches."""
    return session.trusted and session.reach is None and session.device == "local"


def methods(router: Router, families: Mapping[str, Handler]) -> dict[str, Handler]:
    """The daemon's own methods, over the daemon that serves them and the other families."""
    return _Methods(router, families).methods()


def families() -> dict[str, Handler]:
    """The methods every module of :mod:`hmz.daemon.api` names in `METHODS`.

    A module that cannot be imported is written to the daemon's log and served without. The
    package is found by its name: the families are a layer above this one, which names them
    only through what they register.
    """
    api = importlib.import_module("hmz.daemon.api")

    found: dict[str, Handler] = {}
    for one in pkgutil.iter_modules(api.__path__, f"{api.__name__}."):
        try:
            module = importlib.import_module(one.name)
        except Exception:  # noqa: BLE001 -- one family that fails keeps no other from serving
            _log.exception("%s could not be imported", one.name)
            continue
        named = cast("Mapping[str, Handler]", getattr(module, "METHODS", {}))
        found.update(named)
    return found


def _paired_terminals() -> bool:
    """Whether the setting `envs.paired_terminals` is on."""
    from hmz.daemon._internal import settings

    envs: object = settings.read().get("envs")
    if not isinstance(envs, dict):
        return False
    return cast("dict[str, object]", envs).get("paired_terminals") is True


#: How long a hello waits for the first asking of the newest release, where none was kept.
_LEARNING = 5.0

#: That first asking, once begun: every hello after it waits on the same one, or not at all.
_learning: threading.Thread | None = None
_LEARNS = threading.Lock()


def _newer(*, learning: bool = False) -> str:
    """A newer release of hmz, as the daemon last learned it, or "".

    Args:
      learning: Whether a client asked for it to be learned first (`newest`): where it never
        was -- a daemon of a machine nothing was kept on -- it is asked once for the process,
        and the hello waits on that asking a few seconds at most, "" otherwise saying this is
        the newest release, which nobody asked. Every other hello is answered at once.
    """
    global _learning  # noqa: PLW0603 -- one asking per process, held beside it
    with contextlib.suppress(Exception):
        from hmz.coganchor import releases

        if learning and releases.latest() is None:
            with _LEARNS:
                if _learning is None:
                    _learning = threading.Thread(
                        target=releases.refresh,
                        kwargs={"wait": True},
                        daemon=True,
                        name="humanize-releases-hello",
                    )
                    _learning.start()
                asking = _learning
            asking.join(_LEARNING)
        return releases.newer() or ""
    return ""
