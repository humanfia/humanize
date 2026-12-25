"""`/ai`'s sheets: Ai-chan's conversations, and the form a new one is asked on."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, NamedTuple, cast

from rich.markup import escape
from textual import on, work
from textual.widgets import Label, OptionList

from hmz.tui import humanfia
from hmz.tui._internal.words import t

from .calls import LOCAL_DAEMON, _rpc
from .form import _STEPS, _WRITES, Form, Question
from .marks import _DOT
from .runs import _homed
from .sheet import Action, Picks, Popup, _popup

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Any, ClassVar

    from textual.app import App

__all__ = [
    "AI_MARKS",
    "AI_NEW",
    "AiAsked",
    "AiChanNew",
    "AiChans",
    "AiForgets",
    "AiMarks",
    "AiRenames",
    "ai_chan",
    "ai_scope",
    "nous_named",
]


#: The first row of `/ai`, which makes a conversation rather than carrying one on.
AI_NEW = "new"

#: What an Ai-chan conversation may reach, widest first, and what it may change there.
_AI_SCOPES = ("daemon", "workspace", "epic")
_AI_PRESETS = ("read-only", "danger-full-access")

#: The rows of the form a new conversation is asked on, in the order they are asked.
_AI_SCOPE, _AI_NOUS, _AI_PRESET = "scope", "nous", "preset"

#: How each state of a conversation is said on its row.
_AI_STATES = {
    "running": t("typing…"),
    "waiting": t("between turns"),
    "folded": t("folded away"),
}


class AiMarks:
    """What this interface keeps of her conversations: the pinned, the unread, what was read.

    Kept here and nowhere else, as the web page keeps its own in the browser: pinning a
    conversation or marking it unread changes how this interface lists it, and nothing about
    the conversation.
    """

    def __init__(self) -> None:
        """Starts with nothing pinned and nothing read."""
        #: The ids pinned, which are listed first.
        self.pinned: set[int] = set()
        #: The ids marked unread by hand, until each is opened.
        self.unread: set[int] = set()
        #: Up to when each conversation was read, by id, as its `updated` said it then.
        self.seen: dict[int, str] = {}
        #: The id of the conversation on the screen, which is read as it is said in, or None.
        self.following: int | None = None

    def reads(self, one: Mapping[str, Any]) -> None:
        """Takes a conversation as read up to what was last said in it."""
        number = int(one["id"])
        self.unread.discard(number)
        self.seen[number] = str(one.get("updated") or "")

    def follows(self, one: Mapping[str, Any] | None) -> None:
        """Takes one conversation as the one on the screen, or none of them for None."""
        self.following = None if one is None else int(one["id"])
        if one is not None:
            self.reads(one)

    def is_unread(self, one: Mapping[str, Any]) -> bool:
        """Whether one is unread here: marked so, or said in since it was last read."""
        number = int(one["id"])
        if number == self.following:
            self.seen[number] = str(one.get("updated") or "")
            return False
        if number in self.unread:
            return True
        seen = self.seen.get(number)
        return seen is not None and str(one.get("updated") or "") > seen

    def ordered(self, listed: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """The conversations as they are listed: the pinned first, then the latest said in."""

        def when(one: Mapping[str, Any]) -> tuple[str, int]:
            return str(one.get("updated") or one.get("created") or ""), int(one["id"])

        latest = sorted((dict(one) for one in listed), key=when, reverse=True)
        return sorted(latest, key=lambda one: int(one["id"]) not in self.pinned)


#: What this interface keeps of the conversations of this machine's daemon.
AI_MARKS = AiMarks()


def ai_chan(method: str, **params: Any) -> Any:
    """One `aichan.*` call of this machine's daemon, answered.

    Args:
      method: `list`, `create` or `forget`.
      **params: What it takes.

    Returns:
      What the daemon answered.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it,
        saying why.
    """
    return _rpc(LOCAL_DAEMON, f"aichan.{method}", params, writes=method != "list")


def nous_named() -> list[str]:
    """Every nous this machine's daemon has, by name, as `nous.list` answers them.

    Returns:
      The names, in the order written down.

    Raises:
      LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused it,
        saying why.
    """
    listed = _rpc(LOCAL_DAEMON, "nous.list")
    return [str(one["name"]) for one in listed.get("nous") or ()]


def ai_scope(one: Mapping[str, Any], *, short: bool = False) -> str:
    """What one Ai-chan conversation may reach, as a row and the status line say it.

    Args:
      one: The conversation, as `aichan.list` answers it.
      short: Whether to name a workspace by its last part alone, as the status line does,
        which a whole path would push off the screen.

    Returns:
      `daemon`, `workspace <dir>` or `epic <name>`.
    """
    scope = str(one.get("scope") or "")
    if scope == "epic":
        return f"epic {one.get('epic') or ''}"
    if scope == "workspace":
        there = str(one.get("workspace") or "")
        named = (
            there.rstrip("/").rsplit("/", 1)[-1] or there if short else _homed(there)
        )
        return f"workspace {named}"
    return scope


def _ai_row(one: Mapping[str, Any]) -> str:
    """What one conversation is, beside its title: scope, nous, permission and how it stands."""
    state = str(one.get("state") or "")
    return _DOT.join(
        [
            ai_scope(one),
            str(one.get("nous") or ""),
            str(one.get("preset") or ""),
            t(_AI_STATES[state]) if state in _AI_STATES else state,
        ]
    )


class AiChans(Picks):
    """`/ai`: a new Ai-chan conversation, and every one the daemon holds.

    The pinned first, then the latest said in, as the web page's drawer lists them. Enter on
    one follows it in the log screen; `m` on one offers what the drawer's menu does --
    renaming it, pinning it, marking it read or unread, and deleting it after asking. Read
    once as the menu opens, and again after a conversation is renamed or deleted.
    """

    asked = t("Ai-chan")
    about = t(
        "Ask Ai-chan what your epics did, have her steer a session, or run something "
        "for you."
    )

    def __init__(
        self,
        conversations: Sequence[Mapping[str, Any]],
        marks: AiMarks | None = None,
    ) -> None:
        """Lists the conversations `aichan.list` answered.

        Args:
          conversations: Each, as it answered.
          marks: Which of them are pinned and which unread; this interface's own for None.
        """
        super().__init__(AI_NEW)
        self._marks = AI_MARKS if marks is None else marks
        self._conversations = self._marks.ordered(conversations)
        self._said = ""
        #: What became of the last thing done from the menu.
        self._done = ""
        #: The ids of the conversations forgotten from here.
        self.forgotten: set[int] = set()

    def conversation(self, picked: str) -> dict[str, Any] | None:
        """One conversation listed now, by the id the menu answered with.

        Args:
          picked: The id, as the menu answered it.

        Returns:
          The conversation, as `aichan.list` answered it, or None for none of them.
        """
        return next(
            (one for one in self._conversations if str(one["id"]) == picked), None
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """New, then each conversation by its id."""
        return [
            (
                AI_NEW,
                t("New conversation"),
                t("a conversation with a scope, nous and permissions of its own"),
            ),
            *(
                (
                    str(one["id"]),
                    (
                        f"{humanfia.SQUARE} "
                        if int(one["id"]) in self._marks.pinned
                        else ""
                    )
                    + f"Ai-chan#{one['id']}{_DOT}{one.get('title') or ''}",
                    _ai_row(one),
                )
                for one in self._conversations
            ),
        ]

    def unread(self, answer: str) -> bool:
        """Whether a conversation was said in since it was read here, or is marked unread."""
        one = self.conversation(answer)
        return one is not None and self._marks.is_unread(one)

    def nothing(self) -> str:
        """What went wrong with the last thing done, what it did, or that there are none."""
        if self._said:
            return f"[$error]{escape(self._said)}[/]"
        if self._done:
            return escape(self._done)
        return "" if self._conversations else t("No conversations yet")

    def menu(self) -> tuple[str, list[Action]] | None:
        """What the drawer's menu does to the conversation under the cursor."""
        one = self.conversation(self.under())
        if one is None:
            return None
        number = int(one["id"])
        pinned = number in self._marks.pinned
        unread = self._marks.is_unread(one)
        return (
            f"Ai-chan#{number}",
            [
                Action(
                    "rename",
                    t("Rename"),
                    t("gives the conversation another title"),
                    partial(self._renames, one),
                ),
                Action(
                    "pin",
                    t("Unpin") if pinned else t("Pin"),
                    t("lists the conversation by when it was last said in again")
                    if pinned
                    else t(
                        "keeps the conversation at the top of the list on this machine"
                    ),
                    partial(self._pins, number, on=not pinned),
                ),
                Action(
                    "read",
                    t("Mark as read") if unread else t("Mark as unread"),
                    t("takes the unread dot off it")
                    if unread
                    else t("dots the conversation until it is opened"),
                    partial(self._reads, one, read=unread),
                ),
                Action(
                    "forget",
                    t("Delete"),
                    t(
                        "deletes the conversation and its scratch directory, "
                        "after asking"
                    ),
                    partial(self._forgets, number),
                    variant="error",
                ),
            ],
        )

    def _redrawn(self, done: str = "", wrong: str = "") -> None:
        """Draws the list again, saying what the last thing done came to."""
        self._done, self._said = done, wrong
        self._conversations = self._marks.ordered(self._conversations)
        self._rows = None
        self._fill()

    def _pins(self, number: int, *, on: bool) -> None:
        """Pins one conversation to the top of this interface's list, or lets it go."""
        (self._marks.pinned.add if on else self._marks.pinned.discard)(number)
        self._redrawn(t("Pinned") if on else "")

    def _reads(self, one: Mapping[str, Any], *, read: bool) -> None:
        """Marks one conversation read up to now, or unread until it is opened."""
        if read:
            self._marks.reads(one)
        else:
            self._marks.unread.add(int(one["id"]))
        self._redrawn()

    def _showing(self) -> App[None]:
        return cast(
            "App[None]",
            self.app,  # pyright: ignore[reportUnknownMemberType]
        )

    @work
    async def _renames(self, one: dict[str, Any]) -> None:
        """Asks what one conversation is to be called, and renames it by `aichan.rename`.

        Args:
          one: The conversation.
        """
        import asyncio

        title = await self._showing().push_screen_wait(
            AiRenames(str(one.get("title") or ""))
        )
        if not title:
            return
        try:
            await asyncio.to_thread(ai_chan, "rename", id=int(one["id"]), title=title)
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._redrawn(wrong=str(why))
            return
        one["title"] = title
        self._redrawn(t("Renamed"))

    @work
    async def _forgets(self, number: int) -> None:
        """Asks whether to delete one conversation, and forgets it by `aichan.forget`.

        Args:
          number: Its id.
        """
        import asyncio

        if await self._showing().push_screen_wait(AiForgets(number)) != "yes":
            return
        try:
            await asyncio.to_thread(ai_chan, "forget", id=number)
            self.forgotten.add(number)
            listed = await asyncio.to_thread(ai_chan, "list")
        except (LookupError, OSError, RuntimeError, ValueError) as why:
            self._redrawn(wrong=str(why))
            return
        self._marks.pinned.discard(number)
        self._marks.unread.discard(number)
        self._conversations = [dict(one) for one in listed["conversations"]]
        self._redrawn(t("Deleted"))

    @on(OptionList.OptionSelected)
    def _opened(self, event: OptionList.OptionSelected) -> None:
        """Takes the conversation picked as read: it is about to be on the screen."""
        one = self.conversation(str(event.option.id).removeprefix("="))
        if one is not None:
            self._marks.follows(one)


class AiForgets(Popup):
    """Whether to delete one Ai-chan conversation, which cannot be carried on after."""

    CSS = _popup("AiForgets")

    PRIMARY: ClassVar = "yes"

    def __init__(self, number: int) -> None:
        """Initializes the question.

        Args:
          number: The conversation's id.
        """
        super().__init__()
        self.asked = f"Ai-chan#{number}{_DOT}{t('Delete this conversation?')}"
        self.about = t(
            "This removes the conversation and its scratch directory, and it "
            "cannot be carried on afterwards."
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """Keeping it, which the keys open on, or deleting it."""
        return [
            ("no", t("Cancel"), t("keeps the conversation")),
            ("yes", t("Delete"), t("deletes the conversation now")),
        ]


class AiRenames(Form[str]):
    """What an Ai-chan conversation is to be called: one written row, opening on its title."""

    def __init__(self, title: str) -> None:
        """Opens on the title the conversation has.

        Args:
          title: It.
        """
        super().__init__()
        self._typed_in = {"title": title}
        self._fresh = {"title"}

    def asked(self) -> list[Question]:
        """The title."""
        return [
            Question(
                "title",
                t("New name"),
                t("what the conversation is listed by"),
                needed=not self._typed_in.get("title", "").strip(),
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("renames the conversation")

    def _ask(self) -> None:
        """Says what this is for."""
        self.query_one("#asked", Label).update(t("Rename conversation"))
        self.query_one("#about", Label).update(
            t(
                "A conversation is listed by its title, which is the start of "
                "the first thing said in it until it is given another."
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the title, once it says something."""
        title = " ".join(self._typed_in.get("title", "").split())
        if not title:
            self._wrong = t("This needs a title.")
            self._fill()
            return
        self.dismiss(title)


class AiAsked(NamedTuple):
    """A new Ai-chan conversation as the form of `/ai` set it up, waiting for its task.

    Attributes:
      scope: `daemon`, `workspace` or `epic`.
      workspace: The workspace of a `workspace` or `epic` scope, else "".
      epic: The epic of an `epic` scope, else "".
      nous: What Ai-chan thinks with: a nous's name or an agent spec.
      preset: `read-only` or `danger-full-access`.
    """

    scope: str
    workspace: str
    epic: str
    nous: str
    preset: str

    def made(self, task: str) -> dict[str, Any]:
        """What `aichan.create` takes for this conversation, `task` its first message.

        Args:
          task: The first line said.

        Returns:
          The params.
        """
        return {
            "scope": self.scope,
            **({"workspace": self.workspace} if self.scope != "daemon" else {}),
            **({"epic": self.epic} if self.scope == "epic" else {}),
            "nous": self.nous,
            "preset": self.preset,
            "task": task,
        }


class AiChanNew(Form[AiAsked]):
    """A new Ai-chan conversation: its scope, its nous and its preset.

    Asked in order, each with its default; the task is the first line said once the form is done.
    """

    def __init__(
        self, nouses: Sequence[str], *, workspace: str, epic: str, nous: str
    ) -> None:
        """Opens on the defaults.

        Args:
          nouses: Every nous, by name, as `nous.list` answers them.
          workspace: The workspace this interface follows.
          epic: The epic going or last on the host this interface follows, or "" for none.
          nous: The nous the last conversation was made with, the `ai_chan` setting, or ""
            where none was made yet.
        """
        super().__init__()
        self._workspace, self._epic = workspace, epic
        self._typed_in = {
            _AI_SCOPE: "epic" if epic else "workspace",
            _AI_NOUS: nous,
            _AI_PRESET: _AI_PRESETS[0],
        }
        self._nouses = list(nouses)
        if nous and nous not in self._nouses:
            self._nouses.insert(0, nous)

    def asked(self) -> list[Question]:
        """The scope, the nous and the preset."""
        typed = self._typed_in
        return [
            Question(
                _AI_SCOPE, t("Scope"), self.means(_AI_SCOPE, typed[_AI_SCOPE]), _STEPS
            ),
            Question(
                _AI_NOUS,
                t("Nous"),
                t("Pick a nous for Ai-chan.")
                if self._nouses
                else t(
                    "what Ai-chan thinks with, written the way `-a` spells an agent"
                ),
                _STEPS if self._nouses else _WRITES,
                needed=not typed[_AI_NOUS].strip(),
            ),
            Question(
                _AI_PRESET,
                t("Permissions"),
                self.means(_AI_PRESET, typed[_AI_PRESET]),
                _STEPS,
            ),
        ]

    def choices(self, held: str) -> Sequence[str]:
        """What each stepped row is picked from.

        Args:
          held: The row.

        Returns:
          Its values.
        """
        if held == _AI_SCOPE:
            return _AI_SCOPES if self._epic else _AI_SCOPES[:2]
        if held == _AI_NOUS:
            return self._nouses
        return _AI_PRESETS

    def means(self, held: str, value: str) -> str:
        """What a scope reaches, and what a preset lets her change.

        Args:
          held: The row.
          value: The value.

        Returns:
          A few words, or "" for a value that says itself.
        """
        if held == _AI_SCOPE:
            return {
                "daemon": t("Every workspace and epic here"),
                "workspace": t("In the folder {name}", name=_homed(self._workspace)),
                "epic": t(
                    "the epic {epic} of the folder {folder}",
                    epic=self._epic,
                    folder=_homed(self._workspace),
                ),
            }.get(value, "")
        if held == _AI_PRESET:
            return {
                "read-only": t("Reads, and changes nothing"),
                "danger-full-access": t("Changes what her scope reaches"),
            }.get(value, "")
        return ""

    def done_about(self) -> str:
        """What answering it does."""
        return t("nothing is made yet; the first line you say starts the conversation")

    def _ask(self) -> None:
        """Says what this is."""
        self.query_one("#asked", Label).update(t("New conversation"))
        self.query_one("#about", Label).update(t("Set when the conversation was made"))
        self._fill()

    def action_done(self) -> None:
        """Answers with the conversation set up, once it has a nous."""
        typed = {key: value.strip() for key, value in self._typed_in.items()}
        if not typed[_AI_NOUS]:
            self._wrong = t("Pick a nous for Ai-chan.")
            self._fill()
            return
        scope = typed[_AI_SCOPE]
        self.dismiss(
            AiAsked(
                scope=scope,
                workspace="" if scope == "daemon" else self._workspace,
                epic=self._epic if scope == "epic" else "",
                nous=typed[_AI_NOUS],
                preset=typed[_AI_PRESET],
            )
        )
