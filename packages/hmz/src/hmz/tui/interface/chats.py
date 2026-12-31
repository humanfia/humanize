"""The chat and Ai-chan: a conversation started, followed, carried on and said to.

`/chat` puts this interface's chat back on the screen and `/ai` opens Ai-chan's; `/prefer` says
what `$<name>` means in a chat. What is said is asked of the daemon holding this workspace's chats,
on the one thread that asks, in order; a chat folded away is drawn from what was said in it;
clearing the screen in a chat starts another.
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich.markup import escape
from textual import work

from hmz.sdk import Client
from hmz.sdk.frontend import runs_read as read_back
from hmz.tui.chats import Resumes
from hmz.tui.pick.aichan import AI_NEW, AiChanNew, AiChans, ai_chan, nous_named
from hmz.tui.pick.calls import _OPENS, _UNREACHED, LOCAL_DAEMON, _rpc, remotes
from hmz.tui.pick.runs import ran_of
from hmz.tui.selecting import Transcript
from hmz.tui.words import t

from .hosts import _Hosts
from .prompt import _PREFERS, _SAID, _clipped

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Any

    from hmz.sdk.frontend import Ran
    from hmz.tui.model.chat import Prefer
    from hmz.tui.pick.aichan import AiAsked

__all__ = ["_PATIENCE", "_Chats", "_prefer_of"]


#: How long a request made on the way out is given to be answered: the interface is going,
#: and a host that will not answer is not one to be left behind a frozen screen for.
_PATIENCE = 10.0


#: The calls of the chats that write nothing, which carry no `idem`.
_CHAT_READS = frozenset({"chat.commands", "chat.list", "chat.harness.list"})

#: What marks, in the list of chats, a session a harness had of its own: its id there is this, its
#: harness and its session id.
_HARNESS = "harness:"

#: The calls of the sessions each harness had of its own, which are this machine's.
_HARNESSED = ("chat.harness.list", "chat.harness.adopt")

#: The calls that name a chat as it is written down, by its id and no workspace:
#: this machine's, as the chats `/resume` lists are.
_CHAT_NAMED = frozenset(
    {
        "chat.rename",
        "chat.fork",
        "chat.archive",
        "chat.unarchive",
        "chat.backup",
        "chat.delete",
    }
)


def _prefer_of(kept: Mapping[str, Any]) -> Prefer:
    """What `$<name>` in a chat prefers, as `settings.get` answered: `native` unless `flow`."""
    return "flow" if kept.get("prefer") == "flow" else "native"


def _chats(
    afar: tuple[str, str] | None, method: str, params: dict[str, Any]
) -> dict[str, Any]:
    """Makes one call of the chats a daemon holds, and answers it.

    Over a session of its own rather than the link: a chat is reached by its workspace and
    slot, as `chat.*` takes it, where the link's calls are those of the one epic it attached
    to. This machine's daemon over its socket, or another's over the session it is reached by.

    Args:
      afar: The daemon of another machine and its workspace, or None for this machine's.
      method: `chat.start`, `chat.say`, `chat.commands`, `chat.set`, `chat.stop`,
        `chat.list`, or one that names a chat as it is written down.
      params: What it takes, `workspace` included, and `slot` for a chat going on a host;
        or `chat`, for one that names a chat.

    Returns:
      What it answered.

    Raises:
      Refused: Where it was refused, or the daemon went away meanwhile, saying why.
      LookupError, OSError, RuntimeError: Where the daemon could not be reached.
    """
    import secrets

    idem = None if method in _CHAT_READS else secrets.token_urlsafe(12)
    patience = None if method in _OPENS else _PATIENCE * 3
    reached = Client.local(kind="tui") if afar is None else remotes().client(afar[0])
    with reached as client:
        answered: Any = client.call(method, params, idem=idem, seconds=patience)
    return dict(answered or {})


class _Chats(_Hosts):
    """The chat and Ai-chan conversations."""

    @work
    async def action_ai(self) -> None:
        """Opens the Ai-chan conversations of the daemon and New, which is what `/ai` is.

        A conversation chosen is followed in the log screen; New asks for a conversation's
        scope, nous and preset, and leaves the log screen waiting for the first line said,
        which makes it.
        """
        try:
            listed = await asyncio.to_thread(ai_chan, "list")
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show(f"hmz: /ai: {why}", "red")
            return
        sheet = AiChans(list(listed.get("conversations") or ()))
        picked = await self.push_screen_wait(sheet)
        if (ai := self._ai) is not None and ai["id"] in sheet.forgotten:
            # Gone with its host: this directory's own is followed again.
            self.follows_ai(None)
        if picked is None:
            return
        if picked != AI_NEW:
            one = sheet.conversation(picked)
            if one is not None:
                self.follows_ai(one)
            return
        try:
            nouses = await asyncio.to_thread(nous_named)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show(f"hmz: /ai: {why}", "red")
            return
        # The nous the last conversation was made with, which the daemon wrote down as it
        # made it: the one a new conversation is offered.
        last = (await asyncio.to_thread(self._kept_here)).get("ai_chan")
        asked = await self.push_screen_wait(
            AiChanNew(
                nouses,
                workspace=str(Path.cwd()),
                # The epic going or last on this directory's host, where it follows one of
                # this machine's: a scope names an epic of this daemon.
                epic=self._epic_now if self._ai is None and self._afar is None else "",
                nous=last if isinstance(last, str) else "",
            )
        )
        if asked is None:
            return
        self._ai_new = asked
        self.show(
            f"[dim]Ai-chan: {t('Your next line starts the conversation; `/clear` drops it.')}[/dim]"
        )
        self._draw()

    def ai_followed(self) -> dict[str, Any] | None:
        """The Ai-chan conversation the log follows, as `aichan.list` answers one, or None."""
        return self._ai

    def follows_ai(self, one: Mapping[str, Any] | None) -> None:
        """Follows one Ai-chan conversation in the log, as picking it from `/ai` does.

        Args:
          one: The conversation, as `aichan.list` answers one; or None to leave the one
            followed for this directory's own host, as `/clear` leaves it.
        """
        if one is None:
            self._moves("", None)
        else:
            self._moves(str(one["slot"]), None, ai=dict(one))
        self._draw()

    def chat_followed(self) -> str:
        """The chat on the screen, by its id, or "" where the log is not on one."""
        if not self._on_chat():
            return ""
        return str(self._chat_id or self._chat_now or "")

    def follows_chat(self, chat: str, slot: str | None = None) -> None:
        """Goes to one chat, to carry it on: what `/resume` does with the one picked.

        Args:
          chat: The chat, by its id.
          slot: The host holding it, "" for none; or None to ask this workspace's hosts.
        """
        self._continues(chat, slot)
        self._draw()

    def starts_chat(
        self,
        task: str,
        *,
        agent: str,
        permission: str | None = None,
        worktree: bool | None = None,
        env: str | None = None,
    ) -> None:
        """Starts a new chat of this directory on its first message, and follows it.

        On a host of its own, reached before it is started on, and
        with nothing of the chat that was on the screen.

        Args:
          task: Its first message.
          agent: What answers it, as `-a` spells one.
          permission: What it may touch, as `chat.start` names a mode; the daemon's for None.
          worktree: Whether it works in a worktree of its own.
          env: The environment it works in, as `-e` spells one; the folder itself for None.
        """
        from hmz.sdk.frontend import chat_slot

        self._flow_shown = False
        self._chat_slot = self._chat_id = ""
        self._natives, self._natives_of, self._listed = [], "", False
        self._forgets_prefer()
        if (runs := read_back(agent)) is not None:
            self._chat_runs = runs
        self._moves(chat_slot(), None)
        self._said_by_you(task)
        self._opens_chat(
            task,
            resume=None,
            agent=agent,
            prefer=None,
            permission=permission,
            worktree=worktree,
            env=env or None,
            remember=True,
        )

    @work
    async def _makes_ai(self, asked: AiAsked, task: str) -> None:
        """Makes a new Ai-chan conversation by `aichan.create`, and follows it.

        Args:
          asked: The conversation as `/ai` set it up.
          task: The first line said, which is its first message.
        """
        try:
            made = await asyncio.to_thread(ai_chan, "create", **asked.made(task))
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self.show(f"hmz: /ai: {why}", "red")
            # Still waiting for its first line, which may be said again.
            if self._ai_new is None:
                self._ai_new = asked
                self._draw()
            return
        # The daemon wrote its nous down as the one last used (`ai_chan` of `settings.get`):
        # the next form opens on it.
        one = {
            **asked._asdict(),
            "id": made["id"],
            "workspace": made["workspace"],
            "slot": made["slot"],
        }
        self._moves(str(made["slot"]), None, ai=one)
        self._draw()

    def action_clear(self) -> None:
        """Clears the screen, and in a chat starts another conversation, as Claude Code's does.

        Without ending the one on the screen: it goes on on a host of its own, folds away
        once nobody has looked at it for a while, and is there to be carried on from
        `/resume`. This interface moves to a host of the next conversation's,
        and the line typed after it starts that one.

        Outside a chat there is nothing else for it to clear. A turn carries no context across
        an epic: a flow is handed agents that were made for that run and drops them at the end
        of it, so what is on screen is the whole of what starting over would have thrown away.
        What is running is left running, and what it has done so far is still beside it.

        The screen is one transcript, so what is cleared is that one: clearing every agent's
        would be `/clear` reaching into ones nobody was looking at.
        """
        if self._ai is not None:
            # Left to its host, which folds it away in its own time: this interface follows
            # this directory's own host again.
            self._moves("", None)
            self._draw()
            return
        self._ai_new = None
        if self.chatting():
            self._continuing = None
            # Nor is one still being read, to be gone back to, drawn over the new one.
            self._chat_opens += 1
            # A new chat, with nothing of the last one's: its own host, its own catalogue,
            # its own preference, once the next line starts it.
            self._chat_slot = self._chat_id = ""
            self._natives, self._natives_of, self._listed = [], "", False
            kept = self._kept_here()
            self._forgets_prefer(kept)
            self._chat_runs = self._chat_agent(kept)
            self._reads_agents(kept)
            if self._epic_as or self._slot.startswith("chat:"):
                from hmz.sdk.frontend import chat_slot

                # Off a chat's host though it has told nothing yet: it may be on its way there
                # still, and be put back on the last one's where it is not reached.
                # Which clears the screen, and opens it as it opens.
                self._relinks(chat_slot())
                self._draw()
                return
        kept = self._keeping(self._attached)
        kept.lines.clear()
        # And what it was in the middle of saying, which is gone with the lines it was said
        # against: the next part opens its own.
        kept.packed = False
        self.query_one("#transcript", Transcript).clear()
        self._welcome()  # a cleared screen is a screen just opened, and one opens with this
        self._draw()

    def _chat_asked(
        self, request: dict[str, Any], afar: tuple[str, str] | None = None
    ) -> dict[str, Any]:
        """Asks the daemon holding this workspace's chats one thing, off the screen's thread.

        Args:
          request: The method as `do`, and what it takes but the workspace.
          afar: The daemon of another machine and its workspace whose chat it is, or None for
            this machine's.

        Returns:
          What it answered.
        """
        said = dict(request)
        method = str(said.pop("do"))
        # The chats listed are this machine's, which `/resume` carries on here whatever is
        # followed on another daemon.
        if method in _CHAT_NAMED:
            return _chats(None, method, said)
        if method in ("chat.list", *_HARNESSED):
            afar = None
        workspace = afar[1] if afar is not None else str(Path.cwd())
        return _chats(afar, method, {"workspace": workspace, **said})

    def opens_chat(self, chat: str, slot: str | None = None) -> None:
        """Puts one chat of this directory on the log: what picking it on `/resume` does.

        Args:
          chat: The chat, by its id.
          slot: The host holding it as `chat.list` said it, "" for none; or None to ask the
            hosts of this workspace.
        """
        self._continues(chat, slot)
        self._draw()

    @work
    async def _resumes_chat(self) -> None:
        """Puts up the earlier chats of this directory, newest first, and carries one on.

        As `chat.list` answers them, asked off the screen; the one
        on the screen is among them, ticked as the one already had, so that what the list
        offers of a chat -- renaming, forking, archiving, backing up -- is offered of it too.
        """

        def listed() -> list[dict[str, Any]]:
            found: list[dict[str, Any]] = []
            while True:
                said = self._chat_asked(
                    {"do": "chat.list", "offset": len(found), "limit": 200}
                )
                page = cast("list[dict[str, Any]]", said.get("chats") or [])
                found += page
                if not page or len(found) >= int(said.get("total") or 0):
                    return found

        try:
            chats = await asyncio.to_thread(listed)
        except Exception as why:  # noqa: BLE001 -- a refusal, or no daemon: said either way
            self.show(f"hmz: {why}", "red")
            return
        # Each with the host that holds it, "" for none.
        slots = {str(one.get("id") or ""): str(one.get("slot") or "") for one in chats}
        # After them, where the setting says so, the sessions each harness had of its own.
        outside: list[dict[str, Any]] = []
        # Read afresh: `/settings` writes it for itself, as it does what `$` prefers.
        if (await asyncio.to_thread(self._kept_here)).get("harness_sessions") is True:
            with contextlib.suppress(Exception):
                outside = await asyncio.to_thread(
                    lambda: cast(
                        "list[dict[str, Any]]",
                        self._chat_asked({"do": "chat.harness.list", "limit": 200}).get(
                            "sessions"
                        )
                        or [],
                    )
                )
        if not chats and not outside:
            self.show(
                f"hmz: {t('No chat has been had here, so there is nothing to resume.')}",
                "red",
            )
            return
        # None where it is not on the screen, and is gone back to like any other.
        mine = self.chat_followed()

        def asks(method: str, **said: Any) -> dict[str, Any]:
            return self._chat_asked({"do": method, **said})

        sheet = Resumes(
            chats,
            asks,
            mine,
            # Read-only, so with no menu: one picked goes on as a chat made of a copy of it,
            # where its harness carries a copy on, and is otherwise refused saying so.
            [
                (
                    f"{_HARNESS}{one.get('harness')}:{one.get('id')}",
                    _clipped(" ".join(str(one.get("title") or "").split()), 60)
                    or str(one.get("id") or ""),
                    t(
                        "{harness} session, read-only; a copy goes on as a chat",
                        harness=one.get("harness"),
                    )
                    if one.get("continuable")
                    else t(
                        "{harness} session, read-only; it cannot be continued in a chat",
                        harness=one.get("harness"),
                    ),
                )
                for one in outside
            ],
        )
        picked = await self.push_screen_wait(sheet)
        if self._chat_id and self._chat_id in sheet.gone:
            # This interface's chat was archived or deleted: a new one, as `/clear` starts
            # where it is the one on the screen.
            if self._on_chat():
                self.action_clear()
            else:
                self._chat_slot = self._chat_id = ""
        if picked and picked.startswith(_HARNESS):
            harness, _, session = picked.removeprefix(_HARNESS).partition(":")
            # The daemon's own refusal: said by it for one it does not carry on.
            try:
                made = await asyncio.to_thread(
                    self._chat_asked,
                    {
                        "do": "chat.harness.adopt",
                        "harness": harness,
                        "session": session,
                    },
                )
            except Exception as why:  # noqa: BLE001 -- a refusal, or no daemon: said either way
                self.show(f"hmz: {why}", "red")
                return
            self._continues(str(made.get("chat") or ""), "")
        elif picked and picked != mine:
            # A fork just made is on no host, and is carried on by the next line.
            self._continues(picked, slots.get(picked, ""))

    def _continues(self, chat: str, slot: str | None = None) -> None:
        """Goes back to one chat chosen on `/resume` or by `/chat`, to carry the conversation on.

        To the host holding it where one still is, which is the conversation as it stands,
        read from the top. Otherwise it has folded away -- or ended some other way -- and is
        drawn with what was said in it, and the line typed next carries it on: the same chat,
        on a host of its own, by an agent that remembers what was said in it, which is what
        talking to it again is.

        Args:
          chat: The chat, by its id.
          slot: The host holding it as `chat.list` has just said it, "" for none; or None to
            ask the daemon.
        """
        self._flow_shown = False
        self._chat_opens += 1
        if chat and not slot:
            # One that opens still, which the daemon names no host of yet.
            slot = next((at for at, one in self._opening.items() if one == chat), slot)
        if slot:
            self._goes_to_chat(chat, slot)
        else:
            self._reads_chat(chat, self._chat_opens)

    def _goes_to_chat(self, chat: str, held: str) -> None:
        """Goes to the host holding one chat, which has it as it stands.

        Args:
          chat: The chat, by its id.
          held: The host's slot.
        """
        # On this machine, whose chat it is, whatever is followed on another daemon.
        if (held, None) != (self._slot, self._afar):
            self._forgets_prefer()
            self._moves(held, None, lost=lambda why: self._loses_chat(chat, held, why))
        self._chat_slot, self._chat_id = held, chat

    def _loses_chat(self, chat: str, held: str, why: str) -> None:
        """Reads a chat again whose host was not reached: it may have folded away since.

        A list names each chat's host as it was opened, which goes once nobody has looked at
        the chat for a minute: the screen, cleared for it, is drawn from what was said in it.

        Args:
          chat: The chat, by its id, or "" for one that has none yet.
          held: The slot of the host not reached.
          why: Why it was not.
        """
        if (self._chat_slot, self._chat_id) != (held, chat) or self._flow_shown:
            return
        if not chat:
            self.show(f"hmz: {why}", "red")
            return
        self._chat_opens += 1
        self._reads_chat(chat, self._chat_opens, (held, why))

    @work(group="said", exclusive=True)
    async def _reads_chat(
        self, chat: str, opened: int, lost: tuple[str, str] = ("", "")
    ) -> None:
        """Carries on one chat as the daemon says it now: on its host, or from what was said.

        As `chat.get` answers it, read off the screen's thread: which host holds it, if one
        does; otherwise what it records -- its preference among them -- and then what was
        said in it, read back out of the log its last session kept, which holds the
        conversation whole: carrying a chat on forks the session before it. Gone to only
        while nothing else has been since -- no other chat, and no flow -- and its words
        drawn only while it is still the one to be carried on, not once a line has carried
        it on; by the last reading asked for alone, so that one opened twice over is drawn
        once.

        Args:
          chat: The chat, by its id.
          opened: Which going back to a chat this is, as `_chat_opens` counted it.
          lost: The slot of a host just not reached, and why: said where that one still holds
            the chat, rather than gone to again.
        """
        from hmz.sdk.frontend import chat_slot

        whole: dict[str, Any] | None = None
        with contextlib.suppress(*_UNREACHED):
            whole = await asyncio.to_thread(
                _rpc, LOCAL_DAEMON, "chat.get", {"chat": chat}
            )
        if opened != self._chat_opens or self._flow_shown:
            return
        if whole is None:
            self.show(
                f"hmz: {t('Chat {chat} cannot be read, so it cannot be continued.', chat=chat)}",
                "red",
            )
            return
        if held := str(whole.get("slot") or ""):
            if held == lost[0]:
                self.show(f"hmz: {lost[1]}", "red")
            else:
                self._goes_to_chat(chat, held)
            return
        self._forgets_prefer()
        if (prefer := whole.get("prefer")) in _PREFERS:
            # Its own, as the chat records it, which carrying it on keeps.
            self._prefer, self._prefer_from = prefer, "chat"
        self._moves(chat_slot(), None)
        self._continuing = chat
        self._chat_slot, self._chat_id = "", chat
        ran = ran_of(whole)
        said: list[dict[str, Any]] = []
        with contextlib.suppress(*_UNREACHED):
            traced = await asyncio.to_thread(
                _rpc, LOCAL_DAEMON, "chat.get", {"chat": chat, "trace": True}
            )
            said = cast("list[dict[str, Any]]", traced.get("trace") or [])
        if self._continuing != chat:
            return
        self._draws_said(ran, said)

    def _draws_said(self, ran: Ran, said: list[dict[str, Any]]) -> None:
        """Draws what was said in a chat that has folded away, above what carries it on.

        The last session it opened, of those its trace reads back.

        Args:
          ran: What the chat records.
          said: Its trace, as `chat.get` answers it: each session's actions, by its key.
        """
        by_key = {one["key"]: one["actions"] for one in said}
        last = next(
            (
                by_key[key]
                for one in reversed(ran.sessions)
                if (key := f"{one.backend}:{one.ident}") in by_key
            ),
            (),
        )
        for action in last:
            args = action["args"]
            if action["category"] == "turn":
                self._said_by_you(str(args.get("prompt") or action["name"]))
            elif action["category"] == "message":
                text = escape(str(args.get("text") or action["name"])).splitlines()
                self.show(
                    "\n".join(
                        [
                            f"[green]{_SAID}[/] {(text or [''])[0]}",
                            *(f"  {line}" for line in text[1:]),
                        ]
                    )
                )
        self.show(
            f"[dim]{t('Say something to continue chat {name}.', name=escape(ran.name))}[/dim]"
        )
        self._draw()

    def _forgets_prefer(self, kept: Mapping[str, Any] | None = None) -> None:
        """Drops the preference of the chat left, which is that chat's and no other's.

        The settings' again, until the chat gone to says its own.

        Args:
          kept: What the daemon answered `settings.get` with just now, or None to ask it.
        """
        said = self._kept_here() if kept is None else kept
        self._prefer, self._prefer_from = _prefer_of(said), "settings"
        self._prefer_own = None

    def action_chat(self, argv: Sequence[str] = ()) -> None:
        """Puts this interface's chat back on the screen, which went on while a flow was on it.

        Where its host still holds it, as it stands, read from the top; where it has folded
        away meanwhile, as it was left, the next line said carrying it on; and where it never
        started, as a new chat the next line starts.

        Args:
          argv: Whatever was typed after the command, which is nothing.
        """
        from hmz.sdk.frontend import chat_slot

        if argv:
            self.show(f"hmz: {t('`/chat` takes no arguments.')}", "red")
            self._presses = 0
            return
        if self._chat_slot in self._opening:
            self._continues(self._chat_id, self._chat_slot)
        elif self._chat_id:
            self._continues(self._chat_id)
        else:
            self._flow_shown = False
            self._moves(chat_slot(), None)
        self._draw()

    def action_prefer(self, argv: Sequence[str] = ()) -> None:
        """Says or sets what `$<name>` means in this chat where it names a skill and a flow.

        Alone, the preference and where it comes from; with `native` or `flow`, this chat's
        own from now on, recorded in the chat so that it outlives carrying the chat on.

        Args:
          argv: What was typed after the command: nothing, `native` or `flow`.
        """
        if not argv:
            whose = (
                t("from this chat")
                if self._prefer_from == "chat"
                else t("from the settings file")
            )
            told = t(
                "`$<name>` runs {what} where it names both ({prefer}, {whose}).",
                what=t("the skill") if self._prefer == "native" else t("the flow"),
                prefer=self._prefer,
                whose=whose,
            )
            self.show(f"[dim]{told}[/dim]")
            return
        if len(argv) > 1 or argv[0] not in _PREFERS:
            self.show(f"hmz: {t('`/prefer` takes `native` or `flow`.')}", "red")
            self._presses = 0
            return
        prefer = argv[0]

        def takes(_: object = None) -> None:
            self._prefer, self._prefer_from = prefer, "chat"
            self._says(
                t(
                    "`$<name>` runs {what} where it names both, in this chat.",
                    what=t("the skill") if prefer == "native" else t("the flow"),
                )
            )

        if self._slot.startswith("chat:") and (self._turn or self._starting):
            self._asks("chat.set", takes, slot=self._slot, prefer=prefer)
        else:
            # Not started yet: it is started with it.
            self._prefer_own = prefer
            takes()

    @staticmethod
    def _holding(chat: str) -> str | None:
        """Which host holds one chat, if one does, as the daemon's `chat.get` says it.

        Args:
          chat: The chat, by its id.

        Returns:
          The host's slot, or None where none holds it, or the daemon was not reached.
        """
        try:
            said = _rpc(LOCAL_DAEMON, "chat.get", {"chat": chat})
        except _UNREACHED:
            return None
        return str(said.get("slot") or "") or None

    def _says_to_chat(self, text: str) -> None:
        """Says a line to this interface's chat, putting it on the screen first where it is not.

        As its next turn where a chat is going on the host attached to, or about to; as the
        next turn of the one left going on a host of its own while a flow was on the screen,
        or the turn that carries it on where it has folded away since; and as the first
        message of a new one otherwise. Every line of a chat goes through `chat.say`,
        a question it asked mid-turn being answered by the next
        line said in it.

        Args:
          text: What was said, as it was typed.
        """
        self._flow_shown = False
        if self._chat_looking is not None:
            # Behind a line still waiting on which host holds its chat, in the order typed.
            self._chat_looking.append(text)
            return
        held = (
            self._slot
            if self._slot.startswith("chat:") and (self._starting or self._turn)
            else None
        )
        # Not from an epic followed on another daemon, where this machine's chat is not said to
        # (`_chat_starts`): `/chat` comes back to it.
        left = held is None and self._afar is None and self._continuing is None
        if left and self._chat_slot in self._opening:
            # Opening still, on its host already: said there, once it has started.
            held = self._chat_slot
            self._goes_to_chat(self._chat_id, held)
        elif left and self._chat_id:
            # Its chat went on by itself while a flow was on the screen, or ended under it:
            # back to it where a host still holds it, and carried on where none does. Asked of
            # the daemon off the screen, and the line said once it has answered.
            self._chat_looking = [text]
            self._finds_chat(self._chat_id)
            return
        elif left and self._chat_runs is None and not self._agents_known.is_set():
            # A new one, before it is known which agent there is to talk to.
            self._chat_looking = [text]
            self._waits_for_agents()
            return
        self._says_held(text, held)

    @work(group="holding")
    async def _waits_for_agents(self) -> None:
        """Says what was typed before it was known which agents there are, once it is."""
        await self._agents_known.wait()
        waited, self._chat_looking = self._chat_looking or [], None
        for text in waited:
            self._says_to_chat(text)

    @work(group="holding")
    async def _finds_chat(self, chat: str) -> None:
        """Asks which host holds this interface's chat, then says what waited on the answer.

        The first line said as `_says_to_chat` would have said it to that host, or as the
        turn that carries the chat on where none holds it; each line typed meanwhile after
        it, as it would have been said then.

        Args:
          chat: The chat, by its id.
        """
        from hmz.sdk.frontend import chat_slot

        held = await asyncio.to_thread(self._holding, chat)
        if held is None:
            if self._afar is None:
                # On a host of its own: the one this is on, or is on its way to, had a chat.
                self._relinks(chat_slot())
            self._continuing = chat
            # The line carries it on, which reading it again is not to undo.
            self._chat_opens += 1
        elif held != self._slot:
            self._relinks(held)
        first, *rest = self._chat_looking or [""]
        self._chat_looking = None
        self._says_held(first, held)
        for text in rest:
            self._says_to_chat(text)

    def _says_held(self, text: str, held: str | None) -> None:
        """Says one line to a chat: to the host holding it, or as a turn that starts one.

        Args:
          text: What was said, as it was typed.
          held: The slot of the host holding the chat, or None for none.
        """
        if held is None:
            self._said_by_you(text)
            self._chat_starts(text)
            return
        # Put down as typed, here and now: what the chat's host tells of a line this interface
        # said -- an answer to what the chat waits on, or a word put into its turn -- is not
        # drawn again (`_told`), and a `!` goes to nobody who would say it.
        self._said_by_you(text)
        self._typed.append(text)
        self._asks(
            "chat.say",
            # Never said, so never told of.
            refused=lambda: text in self._typed and self._typed.remove(text),
            slot=held,
            text=text,
        )
