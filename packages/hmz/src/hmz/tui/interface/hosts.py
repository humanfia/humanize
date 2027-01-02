"""The hosts the interface is attached to, and what they say: runs, turns, and questions.

Attaching to a host of the workspace and moving between them, then every message the runs send,
taken on the screen's own thread: a run started, stopped and ended, what each turn said, a chat
started on a host, the environments a run opens (`/env`), the questions a flow puts to whoever is
at the prompt -- shown, answered on their forms, withdrawn -- whether anybody is here to answer
them (`/afk`) and which are this interface's alone (`/claim`), and the last run here, which
`/resume` would carry on.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich.markdown import Markdown
from rich.markup import escape
from rich.padding import Padding
from textual import work

from hmz.sdk.frontend import NativeCommand
from hmz.sdk.frontend import runs_written as written
from hmz.tui.asking import Asks, blocks, fields, summary
from hmz.tui.envs.model import used
from hmz.tui.envs.pages import opens_env
from hmz.tui.followed import Followed
from hmz.tui.model.figures import short
from hmz.tui.monitoring.model import BoardSeen
from hmz.tui.pick.calls import _UNREACHED, LOCAL_DAEMON, _rpc, remotes
from hmz.tui.pick.runs import ran_of
from hmz.tui.selecting import Transcript
from hmz.tui.trusting import FOLDER_UNTRUSTED, untrusted
from hmz.tui.words import t

from .prompt import _PREFERS, _SAID, _YOU, _Prompt
from .requests import Asked
from .state import _DOT, _HOME, _OUTWORLDER, _escaped, _RunSeen

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from typing import Any

    from hmz.sdk.frontend import Link, Ran

    from .requests import Place

__all__ = ["_Hosts"]


def _first(because: str) -> str:
    """What a line left waiting when a run went was stopped by, as the host says why."""
    if because == "stopped":
        return t("the flow stopped")
    if because == "ended":
        return t("the flow ended")
    return because


_CAME_BACK = "⎿"
_WORKED = "✻"


class _Hosts(_Prompt):
    """The hosts the interface is attached to, and what they say."""

    @property
    def _generation(self) -> int:
        """Which run is the one in front of us, as the runs number them, or 0 before any.

        A record of a run that has since been replaced is one about a run nobody is watching.
        """
        return self._following.run

    def _hears(self, link: Link) -> Callable[[dict[str, Any]], None]:
        """What takes the messages of one link: each one, as long as it is the one heard."""
        return lambda message: self._told(message, link)

    def _relinks(self, slot: str) -> None:
        """Moves this interface onto another of the workspace's hosts, and reads it from the top.

        Which is what a conversation of its own is: every chat is a host of its own, so that a
        new one is a new host and going back to one is going back to its host. The one let go
        of goes on without this interface -- a flow for whoever else reads it, a chat until
        nobody has looked at it for a while, when it folds away -- and nothing it said is kept
        here: what is drawn is the host attached to now, told afresh, as it is to an interface
        just opened on it. Of the workspace followed on another daemon, while one is.

        Args:
          slot: Which host: "" for the workspace's own, `chat:<hex>` for one chat's.
        """
        self._moves(slot, self._afar)

    def _moves(
        self,
        slot: str,
        afar: tuple[str, str] | None,
        start: dict[str, Any] | None = None,
        ai: dict[str, Any] | None = None,
        lost: Callable[[str], None] | None = None,
    ) -> None:
        """Moves this interface onto a host of this workspace, or of one on another daemon.

        Forgotten at once, so that what is done next -- a line typed, a flow started -- is
        done against the host it goes to; reached on the one thread that asks the runs
        anything, so that it is reached before whatever is asked of it after.

        Args:
          slot: Which host: "" for the workspace's own, `chat:<hex>` for one chat's, `ai:<hex>`
            for an Ai-chan conversation's.
          afar: The daemon of another machine and its workspace, or None for this one's.
          start: What to start there once it is reached, as `epic.start` takes it, or None.
          ai: The Ai-chan conversation whose host it is, as `aichan.list` answers one, or None
            for a host that is no conversation's -- which is leaving the one followed.
          lost: What to do on the screen where it is not reached, given why and unless this has
            moved on again; or None to say why.
        """
        self._hearing = None
        self._forgets()
        self._slot, self._afar = slot, afar
        self._starting = self._opens_here()
        self._ai, self._ai_new = ai, None
        # Of the workspace of the conversation's host, which for the scope `daemon` is none of
        # this machine's projects. What starts there is asked as it is reached: a move made
        # meanwhile comes after it, and leaves it going there.
        self._requests.put(lambda: self._reattaches(slot, afar, start, ai, lost))

    def _opens_here(self) -> bool:
        """Whether the chat of the host attached to is asked to start and not answered yet."""
        return self._afar is None and self._slot in self._opening

    def _reattaches(
        self,
        slot: str,
        afar: tuple[str, str] | None,
        start: dict[str, Any] | None,
        ai: dict[str, Any] | None = None,
        lost: Callable[[str], None] | None = None,
    ) -> Asked | None:
        """Lets go of the host attached to for another, on the thread that asks the runs.

        Args:
          slot: Which host: "" for the workspace's own, `chat:<hex>` for one chat's.
          afar: The daemon of another machine and its workspace, or None for this one's.
          start: What to start there once it is reached, or None.
          ai: The Ai-chan conversation whose host it is, or None.
          lost: What to do on the screen where it is not reached, or None to say why.

        Returns:
          What to ask of it before anything else, which is what to start there, or None.
        """
        was = self._linked
        # Of the workspace of the conversation's host, which for the scope `daemon` is none of
        # this machine's projects.
        there = str(ai["workspace"]) if ai is not None else ""
        try:
            link = self._reaches(slot, afar, there)
        except Exception as why:  # noqa: BLE001 -- a host that will not come up is said
            self._hearing = was
            # Back on the host still attached to, unless it was moved on again meanwhile.
            if (self._slot, self._afar) == (slot, afar):
                self._slot, self._afar = self._linked_to
                self._ai = self._linked_ai
                if slot.startswith("chat:"):
                    # Whatever becomes of that, it is not starting on the one it is back on.
                    self._on_screen(self._not_started)
                if lost is not None:
                    self._on_screen(lost, str(why))
            if lost is None:
                self._on_screen(self.show, f"hmz: {why}", "red")
            return None
        (left, off), self._linked_to = self._linked_to, (slot, afar)
        self._linked_ai = ai
        self._linked = link
        self._me = link.client
        self._on_screen(self._listens, link, (afar, slot))
        link.heard(self._hears(link))
        if was is not None:
            # Not before a chat asked to start there has: with nobody on it, its host would be
            # gone by the time it is asked.
            self._requests.after((off, left), was.close)
        if self._quitting:
            # Gone while it was being reached, which nothing else is left to let go of.
            link.close()
        elif start is not None:
            self._on_screen(self._starts_there, (afar, slot))
            return Asked(
                {"do": "start", **start},
                refused=self._not_started,
                afar=afar,
                at=(afar, slot),
            )
        return None

    def _listens(self, link: Link, there: Place) -> None:
        """Hears the host just reached, unless the screen has gone on to another meanwhile.

        Args:
          link: The link to it.
          there: The host.
        """
        if (self._afar, self._slot) == there:
            self._hearing = link

    def _starts_there(self, there: Place) -> None:
        """Says an epic set up on another daemon is starting, where the screen is on it still.

        Args:
          there: The host just reached there, which is asked to start it whether or not.
        """
        if (self._afar, self._slot) == there:
            self._starting = True
            self._draw()

    def _reaches(
        self, slot: str, afar: tuple[str, str] | None = None, there: str = ""
    ) -> Link:
        """This interface's end of one of the workspace's hosts, through the daemon holding it.

        This machine's, which starts one where none is; or that of another machine, over the
        session it is reached by.

        Args:
          slot: Which host: "" for the workspace's own, `chat:<hex>` for one chat's.
          afar: The daemon of another machine and its workspace, or None for this one's.
          there: The workspace of this machine the host is of, or "" for this one.

        Returns:
          The link, attached as an interface.
        """
        if afar is not None:
            from hmz.sdk.frontend import remote

            return remote(remotes(), afar[0], afar[1], slot, figures=True)
        from hmz.sdk.frontend import attach

        return attach("tui", workspace=there or Path.cwd(), slot=slot, figures=True)

    def _forgets(self) -> None:
        """Forgets everything one host said, for another to say how its own runs stand.

        Everything that is about runs rather than about this interface: the run in front of
        us and the last one, their transcripts and the screen they were read on, the questions
        and the lines waiting, who else reads them. What is set up to run is this interface's
        own, and stays.
        """
        self._close_btw()
        self._following = Followed()
        self._me = self._named = ""
        self._frontends, self._claims = {}, {}
        self._pending, self._queued, self._given = [], [], []
        self._boarded = None
        self._opened_envs = []
        self._reach.moved()
        self._live = self._starting = self._afk = False
        self._typed, self._undrawn, self._said_ahead = [], [], []
        self._run = self._seen_last = self._stopping = None
        self._halted, self._forcing, self._answering = set(), set(), set()
        if (sheet := self._asking) is not None:
            self._asking = None
            self._closes_form(sheet)
        self._forms, self._drafts, self._web = {}, {}, ("", "")
        self._faces = {}
        self._working, self._monitor_opened = set(), set()
        self._placed, self._harnessed, self._began = {}, {}, {}
        self._called, self._outworlders = [], []
        self._epic_as, self._usage, self._afk_of = {}, {}, {}
        self._asked_in, self._shown_on = {}, {}
        self._last_answer = self._last_asked = self._last_answer_in = ""
        self._started_by = self._epic_now = self._chat_now = ""
        # Nor are the envs of a chat that was left opened over another's.
        self._continuing = self._env_wanted = None
        self._turn = ""
        with self._btw_lock:
            self._flow_task = ""
        self._presses = 0
        self._kept = {}
        self._attached = _HOME
        self.query_one("#transcript", Transcript).clear()
        self._welcome()

    def _prints(self, text: str) -> None:
        """Puts something printed where the runs are into the transcript, as a barred block.

        Output is barred rather than indented because that is what opencode does with it:
        a command and what it said are one block, set apart from the words around them.

        Only with details on. What a backend writes on its way past is the working rather
        than the answer -- the same thing its tool rows and its thinking are -- and a flow
        watched to see where it has got to is one where all of that is in the way. The raw
        line is still retained in the bounded `/btw` snapshot when details are off.

        Args:
          text: What was printed.
        """
        # Flow-owned progress (for example, a Ralph round counter) is useful to `/btw` even
        # when details keep it out of the visible transcript.
        self._following.printed(text)
        if text.strip() and self._details:
            for line in _escaped(text.rstrip("\n")):
                self.show(f"[dim]  {_CAME_BACK}  {line}[/]")

    def _switched(self, argv: Sequence[str], *, now: bool) -> bool | None:
        """What a switch becomes: what was asked for, or the other of what it is.

        A toggle is what you reach for at a prompt and the wrong thing to write down: a line
        that says `on` means on whichever way the switch was left, which is what anything
        replaying a session needs.

        Args:
          argv: What followed the command, which is nothing, `on`, or `off`.
          now: How the switch is set.

        Returns:
          How to set it, or None for a line that named something else -- which is said and
          left alone rather than guessed at.
        """
        said = argv[0].lower() if argv else ""
        if said in ("on", "off"):
            return said == "on"
        if said:
            self.show(
                f"hmz: {t('Expected `on` or `off`, not {said}.', said=repr(argv[0]))}",
                "red",
            )
            return None
        return not now

    def _typed_here(self) -> bool:
        """Whether a line this interface says is put on the screen as it is typed.

        In its own chat, every line of which goes through `_says_to_chat`. Not in an Ai-chan
        conversation, drawn as a chat though it is: past its task, a line said there is an
        answer or a word put into her turn like any flow's, drawn when her host says it.
        """
        return self.chatting() and self._ai is None

    def _typed_already(self, said: Mapping[str, Any]) -> bool:
        """Whether a line the chat's host tells of is on the screen as it was typed here.

        Only one typed since this interface reached the chat's host, and only once: a chat
        gone back to is drawn from what its host tells of it, the screen having been cleared,
        and a line another frontend said was never typed here. Told by what was typed, since
        a line of a chat names no frontend, said through the daemon as it is.

        Args:
          said: The line, as the host tells it: `said`, or `answered` to what the chat asked.

        Returns:
          Whether it is, which takes it off the lines waiting to be told. Not one typed before
          the transcript being read was turned to, which is drawn on it as it is told.
        """
        if not self._typed_here() or self._by(said):
            return False
        text = str(said.get("text") or "")
        asked = said.get("question")
        options: Sequence[str] = next(
            (
                one.get("options") or ()
                for one in self._pending
                if asked and one.get("question") == asked
            ),
            (),
        )
        for typed in self._typed:
            # A number typed at a question is told as the answer it numbers.
            try:
                at = int(typed)
            except ValueError:  # no number, or digits `int` does not read as one
                at = 0
            if typed == text or (0 < at <= len(options) and options[at - 1] == text):
                self._typed.remove(typed)
                if typed in self._undrawn:
                    self._undrawn.remove(typed)
                    return False
                return True
        return False

    def _types_again(self) -> None:
        """Puts what was typed before the transcript being read was turned to on it as well."""
        lines, self._undrawn = self._undrawn, []
        for text in lines:
            self._said_by_you(text)

    def action_env(self, named: str = "") -> None:
        """Opens the environments of the run in front of us, or one's panels where named.

        A chat to be carried on, which no host holds, is carried on with nothing said, and its
        environments open once its host lists them.

        Args:
          named: A role, a chain of roles or an environment's id, or "" for all of them.
        """
        if not self._opened_envs and self._continuing is not None:
            chat = self._continuing
            self._chat_starts("")
            if self._starting:
                self._env_wanted = named, chat
            else:
                # Not asked for: it is still the chat the next line carries on.
                self._continuing = chat
            return
        if why := opens_env(self, self._reach, named):
            self.show(f"hmz: {why}", "red")

    def action_afk(self, argv: Sequence[str] = ()) -> None:
        """Says whether anybody is here to be asked, and marks the status line with it.

        On an outworlder's own transcript it is that outworlder alone; anywhere else it is
        every one of them this interface may answer for, as one switch -- the ones set apart
        from it included, and the ones another frontend holds left as that one left them. It
        is the runs' to hold rather than this interface's, so it outlives this interface.

        Args:
          argv: What was written after the name, which is `on`, `off`, or nothing at all.
        """
        if self._view_kind() == "outworlder":
            role = self._attached.removeprefix(_OUTWORLDER)
            if (switched := self._switched(argv, now=self._away(role))) is None:
                return
            said = (
                t(
                    "You are away as {role}; agents that ask are told nobody is here.",
                    role=role,
                )
                if switched
                else t(
                    "You are here as {role}; agents may stop and ask you.", role=role
                )
            )
            self._asks("afk", then=lambda _: self._says(said), on=switched, role=role)
            return
        now = self._afk and all(self._afk_of.values())
        if (switched := self._switched(argv, now=now)) is None:
            return
        said = (
            t("You are away; agents that ask are told nobody is here.")
            if switched
            else t("You are here; an agent may stop and ask you.")
        )
        # Said once in the transcript and from then on in the status line: a line that has
        # scrolled away is not how somebody finds out that an agent may not reach them.
        self._asks("afk", then=lambda _: self._says(said), on=switched)

    def action_claim(self, argv: Sequence[str] = ()) -> None:
        """Holds the outworlder being read for this interface alone, or gives it back.

        A role claimed is answered here and nowhere else: what it asks is this interface's to
        answer, and another reading the same runs is refused it until this one gives it back
        or goes. Claiming is about answering and nothing else -- anybody may still say
        anything to the agents.

        Args:
          argv: What was written after the name, which is `on`, `off`, or nothing at all.
        """
        role = self._attached.removeprefix(_OUTWORLDER)
        mine = self._claims.get(role) == self._me
        if (switched := self._switched(argv, now=mine)) is None:
            return
        if switched:
            said = t("Only you can answer for {role}.", role=role)
            self._asks("claim", then=lambda _: self._says(said), role=role)
        else:
            said = t("Anyone can answer for {role}.", role=role)
            self._asks("release", then=lambda _: self._says(said), role=role)

    def _last_run(self) -> tuple[Path | None, Ran | None, str]:
        """The last run here that `/resume` would carry on, or why there is none.

        Past every run of a flow that neither was nor is one to pick up -- a conversation had
        since -- and no further: a run of one that was or is is the one this settles on, and
        says for itself what stands in its way.

        As the daemon lists this workspace's runs, newest first, a page at a time: never a
        chat, which is listed among the chats.

        Returns:
          The run, by the directory it is written in, what it was, and "" -- or None, None
          and why not, in the words `/resume` says it in.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If the daemon was not reached.
        """
        workspace = str(Path.cwd())
        resumes: dict[str, bool] = {}
        found: dict[str, Any] | None = None
        offset = 0
        while found is None:
            said = _rpc(
                LOCAL_DAEMON,
                "runs.list",
                {"workspace": workspace, "offset": offset, "limit": 200},
            )
            page = cast("list[dict[str, Any]]", said.get("runs") or [])
            if not page and not offset:
                return (
                    None,
                    None,
                    t("No flow has run here, so there is nothing to resume."),
                )
            for row in page:
                flow = str(row.get("flow") or "")
                if flow not in resumes:
                    resumes[flow] = self._picks_up(flow)
                if row.get("resumable") or resumes[flow]:
                    found = row
                    break
            offset += len(page)
            if found is None and (not page or offset >= int(said.get("total") or 0)):
                return (
                    None,
                    None,
                    t(
                        "No epic here was of a flow that can be resumed, so there is "
                        "nothing to resume."
                    ),
                )
        # Why a run cannot be carried on is settled in one place for both ways in, so that a
        # run walked into on `/epics` is turned down for the same reasons in the same words.
        ran, why = self._unresumable(Path(str(found["name"])))
        if ran is None or why:
            return None, None, why
        return ran.at, ran, ""

    @work(group="resume", exclusive=True)
    async def _looks_for_resume(self) -> None:
        """Looks for the run `/resume` would carry on, off the screen, for the list to offer it.

        Off the screen because finding it asks the daemon, which reads the flow it was of,
        and reading a flow is running it. Whatever it finds is what the list goes by until it
        is looked for again. Only the list: a line naming the command looks again for itself,
        since what this found may be from before a run somebody else started here.

        And only if nothing looked since it began: a look that took longer than a later one
        found out less.
        """
        self._resume_looks += 1
        looking = self._resume_looks
        try:
            *_, why = await asyncio.to_thread(self._last_run)
        except Exception as failed:  # noqa: BLE001 -- a daemon not reached is said on use
            self.log(f"failed to look for an epic to resume: {failed}")
            why = ""
        if looking == self._resume_looks:
            self._no_resume = why
            self._draw()

    @staticmethod
    def _picks_up(flow: str) -> bool:
        """Whether one flow says now that it can be picked up, as the daemon sets it up here.

        Asked of the flow rather than read off the run, as it is wherever it is said: a flow
        is a file on disk, and one marked resumable since that run is one whose older runs
        can be carried on now.

        Args:
          flow: The flow, as the run named it.

        Returns:
          Whether it is resumable, and False for one that will not load at all -- a flow that
          cannot be read cannot be run, which is what carrying on would come to -- or that the
          daemon could not be asked of.
        """
        try:
            declared = _rpc(
                LOCAL_DAEMON, "flows.get", {"workspace": str(Path.cwd()), "name": flow}
            )
        except _UNREACHED:
            return False
        return bool(declared.get("resumable"))

    @staticmethod
    def _unresumable(epic: Path) -> tuple[Ran | None, str]:
        """What one run was, and what stands in the way of carrying it on, if anything does.

        As the daemon says it: `runs.get` for the run, whether it left anything to pick up
        and whether it came from another machine, and `flows.get` for whether its flow can
        be picked up now -- where its flow is on offer here, as `flows.list` says; one given
        by its path or git ref goes by what the run recorded, and the daemon starting it
        says the rest. Asked on a thread of its own, never the screen's.

        Args:
          epic: The run, by the directory it is written in, whose name is the epic's.

        Returns:
          The run as it was written down, or None where it cannot be read, and why it cannot
          be carried on, or "" where it can.
        """
        try:
            whole = _rpc(LOCAL_DAEMON, "runs.get", {"name": epic.name})
        except _UNREACHED:
            return None, t(
                "{name} cannot be read, so there is nothing to resume.", name=epic.name
            )
        ran = ran_of(whole)
        workspace = str(Path.cwd())
        try:
            offered = {
                str(one.get("name") or "")
                for one in _rpc(
                    LOCAL_DAEMON, "flows.list", {"workspace": workspace}
                ).get("flows")
                or ()
            }
            # A flow given by its path or its git ref is on offer nowhere: taken at what the
            # run recorded of it, it is left to the daemon to load by that as it starts, and
            # to refuse in its own words where it will not.
            declared = (
                _rpc(
                    LOCAL_DAEMON,
                    "flows.get",
                    {"workspace": workspace, "name": ran.flow},
                )
                if ran.flow in offered
                else {"resumable": ran.resumable}
            )
        except _UNREACHED as why:
            # Said as the daemon says it rather than as a flow that cannot resume: one on
            # offer that will not load is not one that changed its mind.
            return ran, t("{name} cannot be resumed: {why}", name=ran.name, why=why)
        if not declared.get("resumable"):
            return ran, t(
                "{flow} does not support resuming, so {name} cannot be resumed.",
                flow=ran.flow,
                name=ran.name,
            )
        if why := str(whole.get("foreign") or ""):
            return ran, t(
                "{name} cannot be resumed here: {why}", name=ran.name, why=why
            )
        if not whole.get("picks_up"):
            # Going, not to be told going or not, picked up already: said as the daemon says
            # it, which is what starting it would be refused with.
            if barred := str(whole.get("barred") or ""):
                return ran, barred
            # A journal with nothing in it is a run killed before it wrote down where it had
            # got to, and carrying it on would be a run starting from the top wearing a line
            # that says which run it came from -- a record of something that did not happen.
            return ran, t(
                "{name} has no saved state to resume; enter a task to start the flow "
                "from the beginning.",
                name=ran.name,
            )
        return ran, ""

    def _not_started(self) -> None:
        """Takes a start that was refused as nothing starting, which the refusal has said."""
        self._starting = self._opens_here()
        if self._env_wanted is not None:
            # A chat `/env` could not bring up is still the one the next line carries on,
            # and its environments are not opened over whatever starts next.
            self._continuing, self._env_wanted = self._env_wanted[1], None
        self._draw()

    def _told(self, message: dict[str, Any], by: Link | None = None) -> None:
        """Takes one message about the runs, which is everything the interface draws them from.

        Called on the link's own thread, and taken on the screen's: what is drawn and what it
        is drawn from are then only ever touched in one place. Handed over without waiting on
        the screen, and taken there as many at a time as have arrived -- a frontend arriving
        late to a long run is told thousands at once, and a round trip and a redraw apiece
        would be it reading the run back for as long as the run took to say it.

        Args:
          message: What was told, as JSON: the `message` of an `epic.event`.
          by: The link it was told on, which it is taken from only while that is the one
            heard, or None for one told here.
        """
        # A terminal's output, which a shell being bridged takes on this thread: the screen
        # is handed over to it, and its loop is waiting on the shell rather than drawing.
        if (by is None or by is self._hearing) and self._reach.told(message):
            return
        with self._arriving:
            self._arrived.append((by, message))
            if self._draining:
                return
            self._draining = True
        try:
            asyncio.get_running_loop()
        except (
            RuntimeError
        ):  # the link's own thread, which is not to wait on the screen
            if not self.call_later(self._drains):
                with (
                    self._arriving
                ):  # the screen has gone, and nothing is left to take it
                    self._arrived.clear()
                    self._draining = False
            return
        self._drains()

    def _drains(self) -> None:
        """Takes every message that has arrived, in order, and redraws once for all of them."""
        while True:
            with self._arriving:
                taking = list(self._arrived)
                self._arrived.clear()
                if not taking or not self.is_running:
                    self._draining = False
                    break
            for by, message in taking:
                if by is not None and by is not self._hearing:
                    continue  # of a host let go of, since it was told
                try:
                    self._takes(message)
                except Exception as why:  # noqa: BLE001 -- one message is not all of them
                    self.log(
                        f"a {message.get('type')} message could not be drawn: {why}"
                    )
        self._draw()

    def _takes(self, message: dict[str, Any]) -> None:
        """Takes one message, on the screen's own thread.

        Args:
          message: What was told.
        """
        kind = message.get("type")
        if kind in ("answered", "said") and self._attached == _HOME and self.chatting():
            said = str(message.get("text") or "")
            self._said_ahead.append((said, self._by(message)))
        if kind == "event":
            said = str(message.get("text") or "")
            if message.get("kind") == "failed" and untrusted(said):
                # A turn that could not be taken, as the daemon said why: a folder not
                # trusted, which its message names, and which is asked about.
                self._trusting.asks(self._daemon_of(), said)
            self._heard(message)
        elif kind == "opened":
            self._opened(message)
        elif kind == "started":
            self._started(message)
        elif kind == "stopping":
            self._stopped(message)
        elif kind == "ended":
            self._ended(message)
        elif kind == "asked":
            self._show_question(message)
        elif kind == "shown":
            self._shows_context(message)
        elif kind == "withdrawn":
            self._withdrawn(message)
        elif kind in ("answered", "said") and self._typed_already(message):
            # A line of a chat this interface said is on the screen already, as it was typed.
            pass
        elif kind == "answered":
            self._answered(message)
        elif kind == "said":
            self._said_by_you(
                str(message.get("text") or ""),
                str(message.get("key") or ""),
                self._by(message),
            )
        elif kind == "unsaid":
            pass
        elif kind == "refused":
            self.show(f"hmz: {message['because']}", "red")
        elif kind == "unheld":
            self._unheld(message)
        elif kind == "dropped":
            self._never_sent(message)
        elif kind == "printed":
            self._prints(str(message.get("text") or ""))
        elif kind == "shell":
            self._shell(message)
        elif kind == "env_used":
            # Somebody's hand in one of the run's environments, said quietly: what a file
            # changed under an agent came from is worth seeing, and is not the agent's.
            self.show(used(message, self._opened_envs), "dim")
            self._reach.moved()
        elif kind == "notice":
            # Humanize's own word about the run, such as a cap nothing can price: said
            # whatever the details say, as `hmz run` says it on its stderr.
            self.show(f"hmz: {message.get('text') or ''}", "yellow")
        elif kind == "welcome":
            self._me, self._named = message["client"], message["name"]
            self._slot = str(message.get("slot") or "")
        elif kind == "live":
            self._live = True
            self._types_again()
        elif kind == "gone":
            self._gone(str(message.get("why") or ""))
        else:
            self._stands(message)

    def _stands(self, message: dict[str, Any]) -> None:
        """Takes how one thing stands now, as the runs say it whenever it changes.

        Args:
          message: The snapshot: which thing, and how it stands.
        """
        kind = message.get("type")
        if kind == "run":
            self._ran(message)
        elif kind == "usage":
            self._usage = dict(message)
        elif kind == "figures":
            # What the run has done and cost, as the daemon holding it works it out.
            self._following.took(message)
        elif kind == "sessions":
            # How things stand wins over what was read back of how they came to: a turn
            # that began before this interface arrived is working whether or not the record
            # of it beginning was kept.
            if message.get("run") == self._generation:
                working: set[str] = {str(one) for one in message.get("working") or ()}
                if self._working - working:
                    self._reach.moved()  # a turn ended, which may have changed files
                self._working = working
        elif kind == "calls":
            self._called = list(message.get("calls") or ())
        elif kind == "envs":
            self._opened_envs = [dict(one) for one in message.get("envs") or ()]
            self._reach.moved()
            if self._env_wanted is not None and self._opened_envs:
                # Asked for before its host was up: opened now that it lists them.
                (named, _), self._env_wanted = self._env_wanted, None
                self.action_env(named)
        elif kind == "clients":
            self._frontends = {
                one["client"]: one["name"] for one in message.get("clients") or ()
            }
        elif kind == "claims":
            self._claimed(dict(message.get("claims") or {}))
        elif kind == "away":
            self._afk = bool(message.get("all"))
            self._afk_of = dict(message.get("of") or {})
        elif kind == "waiting":
            self._queued = list(message.get("queued") or ())
            self._given = list(message.get("given") or ())
        elif kind == "pending":
            self._pending = list(message.get("pending") or ())
            for one in self._pending:
                self._knows_face(one)
            waiting = {str(one.get("question")) for one in self._pending}
            self._withdraws_form(waiting)
            # What is said of a question after it goes -- answered, withdrawn -- is said
            # before the snapshot it is gone from, so nothing of it is needed past here.
            self._forms = {q: one for q, one in self._forms.items() if q in waiting}
            self._drafts = {q: one for q, one in self._drafts.items() if q in waiting}
            self._asked_in = {
                asked: held
                for asked, held in self._asked_in.items()
                if asked in waiting
            }
            self._shown_on = {
                asked: on for asked, on in self._shown_on.items() if asked in waiting
            }
        elif kind == "board":
            items = message.get("items")
            self._boarded = (
                None
                if items is None
                else BoardSeen(
                    items, lambda key, value: self._asks("board", key=key, value=value)
                )
            )

    def _ran(self, message: dict[str, Any]) -> None:
        """Takes which run is going and which is stopping, as the runs say it now.

        Args:
          message: The `run` snapshot: the state, and what the run in front of us started as.
        """
        if (
            message.get("state") == "running"
            and message.get("run", 0) > self._generation
        ):
            # A run whose start was not kept for this interface to read back, which is one
            # older than the most that is kept: it starts here instead.
            self._started(message)
        self._run = (
            _RunSeen.of(message, self._slot)
            if message.get("state") == "running"
            else None
        )
        if message.get("run"):
            self._epic_as = dict(message)
        if "epic" in message:
            self._epic_now = str(message.get("epic") or "")
        if "chat" in message:
            self._chat_now = str(message.get("chat") or "")
        # Where a chat is in its turn, which a host that holds none does not say.
        turn, self._turn = self._turn, str(message.get("turn") or "")
        if self._turn and self._slot.startswith("chat:"):
            # The chat attached to is this interface's from now on, whichever way it was
            # reached on this machine -- one followed on another daemon stays that daemon's,
            # and is not carried on from here; what its harness takes is asked again as each
            # turn ends, a turn having perhaps given it a skill or a command it did not have.
            if self._afar is None:
                self._chat_slot = self._slot
                self._chat_id = self._chat_now or self._chat_id
            if self._natives_of != self._slot or (
                self._turn == "done" and turn != "done"
            ):
                self._asks_natives()
        elif self._run is not None and self._run.kind == "flow":
            self._flow_shown = True
        if self._run is not None:
            self._starting = False
            self._seen_last = self._run
        stopping = message.get("stopping")
        self._stopping = stopping if isinstance(stopping, int) else None

    def _claimed(self, claims: dict[str, str]) -> None:
        """Takes who holds which role now, saying so where one this interface held has gone.

        Args:
          claims: Each role held, and the client holding it.
        """
        was, self._claims = self._claims, claims
        if not self._live:
            return
        for role, owner in was.items():
            if owner == self._me and claims.get(role) != self._me:
                told = (
                    t(
                        "{role} is {who}'s to answer now.",
                        role=escape(role),
                        who=escape(other),
                    )
                    if (other := self._other(role))
                    else t("{role} is anybody's to answer now.", role=escape(role))
                )
                self.show(f"[dim]{told}[/dim]")

    def _gone(self, why: str) -> None:
        """Takes the runs letting go of this interface: the end of it, but for Ai-chan's host.

        Args:
          why: Why they let go of it.
        """
        if self._quitting:
            return  # asked for, on the way out
        if self._ai is not None:
            # Her host went, forgotten or folded away: the
            # interface goes on, following this directory's own host again.
            self._moves("", None)
            self._draw()
            return
        self._quitting = True
        self.exit(
            return_code=1, message=f"hmz: {why or t('Disconnected from the epics')}"
        )

    def _started(self, record: dict[str, Any]) -> None:
        """Takes a run that has just started as the one in front of us.

        Args:
          record: The run, as it started.
        """
        self._following.started(record)
        self._starting = False
        self._epic_as = dict(record)
        if _RunSeen.of(record, self._slot).kind == "chat":
            self._flow_shown = False
            # It takes what is said to it from now on, however long it goes on opening.
            self._requests.began((self._afar, self._slot))
            # Its first message, as this interface asked for it: started through a session of
            # its own, which the host names as another frontend, but said here.
            if self._mine and record.get("task") == self._mine:
                record = {**record, "client": ""}
            self._mine = ""
        elif self._live:
            self._flow_shown = True
        # A side conversation is about the run it was opened on, and that run has gone --
        # where it has: one read back on reaching a host again is the run it was opened on.
        if self._btw is not None and self._live:
            self._leave_btw(t("a new flow started"))
        with self._btw_lock:
            self._flow_task = record["task"]
        # Nothing is left of the flow before this one to press a key about, and what is
        # being read is one of its agents unless it was the interface's own. Which is where
        # a run stands until it opens its first conversation, and lands on that.
        self._now_reading(_HOME)
        # The conversations of the run before this one went with it, and so do their numbers
        # and their transcripts: this run's first conversation is its agent's first again.
        self._working, self._placed, self._asked_in = set(), {}, {}
        self._shown_on, self._last_answer_in = {}, ""
        self._faces = {}
        # And where their harnesses went, which this run settles for itself.
        self._harnessed = {}
        for gone in [key for key in self._kept if "/" in key]:
            del self._kept[gone]
        self._outworlders = list(record.get("outworlders") or ())
        # What it was started on, where somebody else started it: what they said is what
        # this run is doing, and it went down here as it was typed where it was typed here.
        if by := self._by(record):
            self._said_by_you(str(record.get("task") or ""), by=by)
        self._started_by = by

    def _stopped(self, record: dict[str, Any]) -> None:
        """Says a run is on its way out, and who asked for it to be.

        Args:
          record: The run, as it was told to stop.
        """
        self._halted.add(int(record["run"]))
        # Not a chat that ended here, which nothing here ends: it ends as its host
        # closes, and there is nobody left here then to say so to.
        client = str(record.get("client") or "")
        quiet = self.chatting() and client in ("", self._me)
        if record["run"] == self._generation and not quiet:
            told = (
                t("Stopping the flow")
                if client in ("", self._me)
                else t(
                    "{who} is stopping the flow",
                    who=escape(str(record.get("by") or client)),
                )
            )
            self.show(f"[dim]— {told} —[/dim]")

    def _daemon_of(self) -> str:
        """The daemon whose host this follows, by name."""
        return self._afar[0] if self._afar is not None else LOCAL_DAEMON

    def _ended(self, record: dict[str, Any]) -> None:
        """Says how a run went.

        Args:
          record: The run, as it ended.
        """
        why = record["why"]
        if record["how"] in ("refused", "failed", "crashed"):
            self.show(f"hmz: {why}", "red")
        if record.get("error") == FOLDER_UNTRUSTED:
            self._trusting.asks(self._daemon_of(), why)
        elif record["how"] == "budget":
            self.show(f"hmz: stopped -- {why}", "yellow")
        self._following.ended(record)
        # Only this run's own, and only one nobody stopped: a run stopped by hand has said
        # so already, and one still unwinding behind the next is no run anybody is watching.
        chat = (self._run or self._seen_last or _RunSeen(0)).kind == "chat"
        if record["run"] == self._generation and chat:
            self._turn = ""  # and so no chat is held here to say the next line to
        elif record["run"] == self._generation and record["run"] not in self._halted:
            self.show(f"[dim]— {t('Flow done')} —[/dim]")
        # The run in front of us is the last run here, and may be the one to carry on now.
        # Only that one: a frontend arriving late is told of every run before it as well.
        if record["run"] == self._generation:
            self._looks_for_resume()

    def _opened(self, record: dict[str, Any]) -> None:
        """Takes one session a run has just opened as one of the run's own.

        Told on the run's own thread, before the session's first turn: its transcript is its
        role's, and what its backend counts is said to the monitor. A person holds no
        conversation, and the board is all there is of them.

        Args:
          record: The session, as it opened.
        """
        if not self._following.opened(record):
            return
        if record["run"] == self._generation:
            if placed := record.get("env"):
                # With where its harness went, which is the environment's page to say.
                self._placed[record["key"]] = {
                    **placed,
                    "harness": str(record.get("harness") or ""),
                }
            self._harnessed_at(str(record.get("agent") or ""), record.get("harness"))
            if len(self._seen) == 1:
                self._lands(record)

    def _lands(self, record: dict[str, Any]) -> None:
        """Puts what a run was started on in its first conversation, and reads its agent.

        The agent rather than the conversation, so that a loop that opens one a turn is
        followed down the one transcript. Read only where nothing else has been since the run
        started -- somebody who stepped onto an outworlder in the meantime stays on it -- and
        the task, where there is one, said in it either way: it is what that conversation was
        opened on, and a chat that did not show what it was asked would read as one that
        lost it. So is what was said to a chat while it opened, here or elsewhere; but what was
        typed here and not told of yet only once all that its host held has been, since what
        that tells of it is drawn where it was said.

        Args:
          record: The session, as it opened.
        """
        if self._flow_task:
            self._said_by_you(self._flow_task, str(record["key"]), self._started_by)
        if self._attached == _HOME:
            self._now_reading(str(record["agent"]))
            ahead, self._said_ahead = self._said_ahead, []
            for text, by in ahead:
                self._said_by_you(text, by=by)
            self._undrawn = list(self._typed)
            if self._live:
                self._types_again()

    def _harnessed_at(self, agent: str, where: object) -> None:
        """Says where an agent's harness went, the first time it goes somewhere this run.

        Only for work on another machine, which is the only work whose harness had anywhere
        else to be: a session that works here says nothing. Another environment's machine
        the harness was carried to is said as the run spelled it, `<driver>[@<provider>]`,
        and so is whatever else a run of before wrote.

        Args:
          agent: The agent, by its name.
          where: Where its harness runs, as the run said it -- `local`, `env` or another
            environment's machine -- or nothing for work here.
        """
        if not agent or not isinstance(where, str) or not where:
            return
        # `self` is what a run of before a flow chose where a harness runs wrote for `env`.
        where = "env" if where == "self" else where
        if self._harnessed.get(agent) == where:
            return
        self._harnessed[agent] = where
        named = escape(short(agent))
        if where == "local":
            said = t("{agent}'s harness runs here, on this machine", agent=named)
        elif where == "env":
            said = t("{agent}'s harness runs on its environment's machine", agent=named)
        else:
            said = t(
                "{agent}'s harness runs on {where}",
                agent=named,
                where=escape(where),
            )
        self.show(f"[dim]{said}[/dim]")

    def _heard(self, record: dict[str, Any]) -> None:
        """Shows what a turn said, on the transcript of the agent that said it.

        And takes what it cost into what the monitor shows, which is per agent: an agent is
        what is read, and the bill is the agent's too.

        What is shown of a turn is what the turn was for unless details say otherwise:
        the agent starting, what it said, and the agent stopping. The tools it used and the
        thinking it did aloud are how it got there, and a screen of them is a screen where
        the answer went past between two file reads. Details are what ask for all of it.

        Called from whichever thread the turn is running on, which is why everything drawn
        from here goes through `_on_screen`.

        Args:
          record: What was said, by whose turn and in which of its conversations -- or in
            none, for something the agent said rather than one of them: a question put by a
            server that speaks for every conversation it holds. Either way it is shown
            against the agent, all of whose conversations are the one transcript.
        """
        agent, kind, text = record["agent"], record["kind"], record["text"]
        now: float = record["mono"]
        # First, whatever else happens: showing a line raises once the interface has gone, and
        # what a side question is told of the run would be lost after it. What comes back is
        # the node the monitor draws that conversation as -- only while the run it is of is the
        # one in front of us; what the run has cost is the daemon's figures to say.
        numbered = self._following.heard(record)
        ours = record["run"] == self._generation
        if kind == "result":
            # Kept to tell a flow saying an agent's answer back to the person -- a
            # conversation asking what next -- from a question it asks them.
            self._last_answer = text
            self._last_answer_in = numbered or ""
        elif kind == "asks":
            self._last_asked = text
        # The conversation's own transcript, which is its agent's too.
        whose: str = record["key"] if ours else agent
        if kind == "took":
            # The agent saying a word put into its turn is now in front of it, which the runs
            # say as the word being said, with who said it.
            return
        if kind == "begins":
            self._began[agent] = now
            if numbered is not None:
                # Which is what makes it a conversation a typed line may go into: one written
                # to a conversation between turns is answered on its own, outside the flow.
                self._working.add(numbered)
            # A turn takes minutes and says nothing for most of them, so the line that says
            # one has started is the whole of what a flow looks like while it thinks. Which
            # of that agent's conversations, where it has more than one: a loop that opens
            # one a turn runs them all down the one transcript, and this is where each of
            # them begins.
            self._on_screen(
                self._part,
                whose,
                f"[dim]{_SAID} {t('{agent} is working', agent=escape(short(agent)))}"
                f"{self._conversation(numbered or '')}[/]",
                packs=False,
            )
        elif kind == "ends":
            if numbered is not None:
                self._working.discard(numbered)
            took = now - self._began.pop(agent, now)
            # The line Claude Code closes a turn with, which says how long it worked.
            self._on_screen(
                self._part,
                whose,
                f"[dim]{_WORKED} {t('Worked for {seconds}s', seconds=f'{took:.0f}')}"
                f"{_DOT}{escape(short(agent))}[/]",
                packs=False,
            )
        elif kind in ("subagent", "subagent-ends"):
            # An agent this one started of its own, drawn where the details are shown: the
            # fleet under it was counted already, whatever is shown.
            named, _, about = text.partition(" ")
            if self._details:
                self._on_screen(
                    self._part,
                    whose,
                    f"[cyan]{_SAID}[/] {escape(named)}"
                    f"[dim]({escape(about)}) "
                    f"{'started' if kind == 'subagent' else 'done'}[/]",
                    packs=True,
                )
        elif kind == "notice":
            # Not the working, so details do not hide it: this is Humanize saying what it
            # is doing about a turn -- waiting out a rate limit, carrying on as another
            # account, cutting the turn off, taking it away from a backend that had stopped
            # saying anything. Hidden with the tool rows it reads as a hang, which is the one
            # thing the line exists to tell apart from a hang.
            self._on_screen(
                self._part,
                whose,
                f"[yellow]{_SAID}[/] [dim]{escape(text)}[/]",
                packs=False,
            )
        elif kind == "tool" and (self._details or self._ai is not None):
            # Every tool Ai-chan calls is shown, whatever the details say: what she did to
            # hmz is the conversation.
            # The tool on the bullet, what it came back with under it -- Claude Code's shape.
            named, _, about = text.partition(" ")
            self._on_screen(
                self._part,
                whose,
                f"[green]{_SAID}[/] {escape(named)}[dim]({escape(about)})[/]",
                packs=True,
            )
        elif kind == "reasoning" and self._details:
            self._on_screen(
                self._part,
                whose,
                "\n".join(f"[dim italic]{line}[/]" for line in _escaped(text)),
                packs=False,
            )
        elif kind == "asks":
            self._on_screen(
                self._part,
                whose,
                f"[yellow]{_SAID}[/] {escape(text)}",
                packs=False,
            )
        elif kind == "failed":
            self._on_screen(
                self._part,
                whose,
                f"[red]hmz: {escape(text)}[/]",
                packs=False,
            )
        elif kind == "text":
            # The bullet on the first line, two spaces under it for the rest, which is how
            # Claude Code sets a message it has just written.
            said = escape(text).splitlines() or [""]
            self._on_screen(
                self._part,
                whose,
                "\n".join(
                    [
                        f"[green]{_SAID}[/] {said[0]}",
                        *(f"  {line}" for line in said[1:]),
                    ]
                ),
                packs=False,
            )

    def _shell(self, record: Mapping[str, Any]) -> None:
        """Shows what a `!` command run for the chat printed, dim, as a shell shows it.

        Under the command, which is on the screen already as it was typed: what it wrote
        out and what it wrote as errors, and how it exited where that was not well.

        Args:
          record: The command, `out`, `err` and `status`, as the chat's host tells them.
        """
        out = str(record.get("out") or "").rstrip("\n")
        err = str(record.get("err") or "").rstrip("\n")
        lines = [*_escaped(out), *(f"[red]{one}[/]" for one in _escaped(err))]
        status = record.get("status")
        if isinstance(status, int) and status:
            lines.append(f"exit {status}")
        for at, line in enumerate(lines or [f"({t('No output')})"]):
            lead = f"{_CAME_BACK}  " if at == 0 else "   "
            self._into(None, f"[dim]  {lead}{line}[/]")
        self._draw()

    def _conversation(self, key: str) -> str:
        """Which of an agent's conversations a turn is being taken in, where it has several.

        Args:
          key: The conversation, or "" where the agent said it rather than one of them.

        Returns:
          Which one, counting from one, and nothing at all for an agent holding one -- there
          being nothing to tell it apart from.
        """
        agent, _, at = key.partition("/")
        if not at:
            return ""
        opened = len(self._of(agent))
        if opened < 2:  # noqa: PLR2004 -- one is none to tell apart
            return ""
        return _DOT + t("conversation {at} of {total}", at=at, total=opened)

    def _chat_starts(self, task: str) -> None:
        """Starts a chat on what was said, or carries on the one `/resume` or `/chat` chose.

        On a host of its own: the one attached to, where it is a chat's that has had no chat
        yet, and a new one otherwise -- reached first, so that everything the chat says from
        its first word is told here.

        Args:
          task: Its first message, or the message that carries it on, already on the screen.
        """
        from hmz.sdk.frontend import chat_slot

        resume, self._continuing = self._continuing, None
        if resume is None and self._chat_runs is None:
            self.show(f"hmz: {t('No coding agent is installed.')}", "red")
            return
        if self._afar is not None:
            # What is set up here is this machine's, and no chat is started there from here:
            # what its own list starts is an epic of a flow.
            daemon = escape(self._afar[0])
            self.show(
                "hmz: "
                + t(
                    "An epic is started on {daemon} with `n` on `/epics @{daemon}`, "
                    "and esc comes back here.",
                    daemon=daemon,
                ),
                "red",
            )
            return
        if not self._slot.startswith("chat:") or self._epic_as or self._opens_here():
            self._relinks(chat_slot())
        self._opens_chat(
            task,
            resume=resume,
            # The chat's own where one is carried on, which is the agent it was had with: ""
            # says so.
            agent=written(self._chat_runs)
            if resume is None and self._chat_runs is not None
            else "",
            prefer=self._prefer_own,
            # Remembered for the next chat here, as the agent a chat was last started with.
            remember=resume is None,
        )

    def _opens_chat(self, task: str, *, resume: str | None, **said: Any) -> None:
        """Asks the host attached to, which has had no chat yet, to start one.

        Args:
          task: Its first message, or the message that carries it on.
          resume: The id of the chat carried on, one of this workspace's, or None for a new one.
          said: What else `chat.start` takes.
        """
        slot = self._slot
        self._chat_slot, self._chat_id = slot, resume or ""
        self._opening[slot] = self._chat_id
        self._starting = True
        self._mine = task
        self._asks(
            "chat.start",
            lambda answer: self._chat_started(answer, slot),
            refused=lambda: self._chat_refused(slot),
            late=True,
            slot=slot,
            task=task,
            resume=resume,
            **said,
        )
        self._draw()

    def _chat_started(self, answer: dict[str, Any], slot: str) -> None:
        """Takes the host a chat was started on and its id, and asks what its harness takes.

        However late: it may have been left for a flow since, with `/chat` to come back to it,
        or for another chat, which this one is not to be taken for. Where a host held the chat
        already, that one is where it goes on: what was said to it here is said there, and the
        screen goes there with it.

        Args:
          answer: What `chat.start` answered: `slot` and `chat`.
          slot: Where it was asked to start.
        """
        self._opening.pop(slot, None)
        if (held := str(answer.get("slot") or slot)) != slot:
            self._requests.held((None, slot), held)
        if slot not in (self._slot, self._chat_slot):
            return
        self._chat_id = str(answer.get("chat") or self._chat_id)
        # One that ended before it had an id is none to come back to.
        self._chat_slot = held if self._chat_id else ""
        # Recorded in the chat now, where `chat.set` changes it: not said again on carrying on.
        self._prefer_own = None
        if slot != self._slot:
            return
        if held == slot:
            self._asks_natives()
            return
        # With what was typed here, which that host tells of or has told of already, and the
        # environments asked for of the chat, which it lists.
        typed = [*([self._mine] if self._mine else []), *self._typed]
        wanted = self._env_wanted
        self._moves(held, None)
        self._typed, self._undrawn = typed, list(typed)
        self._env_wanted = wanted

    def _chat_refused(self, slot: str) -> None:
        """Takes a chat that was refused as none of this interface's, however late.

        Args:
          slot: Where it was asked to start.
        """
        self._opening.pop(slot, None)
        if self._chat_slot == slot:
            self._chat_slot = ""
        if self._slot == slot:
            self._not_started()

    def _asks_natives(self) -> None:
        """Asks the chat on the host attached to what its harness takes at its own prompt.

        Quietly: a host that has nothing to say about it leaves every sigil a word, which
        is what a chat whose harness has no catalogue reads them as anyway.
        """
        if not self._slot.startswith("chat:"):
            return
        self._natives_of = self._slot
        self._asks("chat.commands", self._took_natives, quiet=True, slot=self._slot)

    def _took_natives(self, answer: dict[str, Any]) -> None:
        """Takes the catalogue and the preference of the chat, as `chat.commands` says them.

        Args:
          answer: `entries`, each `sigil`, `name`, `about`, `how` and `source`; `prefer`;
            `prefer_from`; and `listed`.
        """
        self._listed = answer.get("listed") is True
        self._natives = [
            NativeCommand(
                one.get("sigil", "/"),
                str(one.get("name") or ""),
                str(one.get("about") or ""),
                one.get("how", "pass"),
            )
            for one in cast("list[dict[str, Any]]", answer.get("entries") or [])
            if one.get("source", "native") == "native"
            and one.get("sigil") in ("/", "$", "!", "@")
            and one.get("how") in ("pass", "call", "emulate", "refuse")
        ]
        if (prefer := answer.get("prefer")) in _PREFERS:
            self._prefer = prefer
            self._prefer_from = str(answer.get("prefer_from") or "settings")
        self._draw()

    def _held_in(self, record: Mapping[str, Any], *, said_back: bool) -> str:
        """The conversation a question is part of, or "" for one asked of the run at large.

        Args:
          record: The question, as the runs said it.
          said_back: Whether it says the last answer back, to ask what next.

        Returns:
          The conversation of a turn stopped to ask it -- as the runs name it, else the one
          turn open, which is what they name -- or the one that gave the answer it says back.
        """
        if said_back:
            return self._last_answer_in
        if key := str(record.get("key") or ""):
            return key
        if record.get("mode") != "ask":
            return ""
        working = [key for key in self._conversations() if key in self._working]
        return working[0] if len(working) == 1 else ""

    def _knows_face(self, record: Mapping[str, Any]) -> None:
        """Keeps the face a question names, where it names one, for Details to list."""
        face = record.get("face")
        if isinstance(face, dict):
            named = cast("dict[str, Any]", face)
            if hashed := str(named.get("hash") or ""):
                self._faces[hashed] = str(named.get("title") or "")

    def _show_question(self, record: dict[str, Any]) -> None:
        """Shows a question the flow asks, and what it will take for an answer.

        On the transcript of the outworlder asking, and on whichever is being read, there
        being no transcript every agent is on to put it where it is seen. One that is part of
        a conversation -- what its agent stopped mid-turn to ask -- is shown in that
        conversation instead, unless its agent has just said the same thing there, which is not
        said twice; one saying a conversation's answer back to ask what next is the answer
        already there, and the next line typed reading that conversation answers it. The
        answers it offers are numbered, so that one is chosen by its number as well as by its
        words. What to say next, with nothing asked in words, is shown as nothing: the prompt
        is what asks it.

        Args:
          record: What the flow wants to know, and which outworlder wants it.
        """
        role = str(record.get("role") or "outworlder")
        if role not in self._outworlders:
            self._outworlders.append(role)
        self._knows_face(record)
        if self._form_of(record):
            self._shows_form(record, role)
            return
        asked = str(record.get("text") or "").strip()
        listening = record.get("mode") == "listen"
        repeated = bool(self._last_asked) and asked == self._last_asked.strip()
        # A conversation saying back what its agent answered, to ask what next: in that
        # conversation already.
        said_back = listening and asked == self._last_answer.strip()
        if held := self._held_in(record, said_back=said_back):
            self._asked_in[str(record.get("question"))] = held
        if listening and not asked:
            return
        key = f"{_OUTWORLDER}{role}"
        whose = self._whose(role)
        told = (
            t("Type an answer, or `/afk` to stop being asked")
            if not whose
            else t("Yours to answer · type an answer, or `/afk` to stop being asked")
            if whose == _YOU
            else t("It is {who}'s to answer", who=escape(whose))
        )
        hint = f"   [dim]{told}[/dim]"
        question = f"[yellow]{_SAID}[/] {escape(asked)}"
        # The outworlder's own transcript has all of it, and puts it on the one being read
        # where no conversation it is part of does.
        if not (held or said_back):
            self._shown_on[str(record.get("question"))] = self._attached
        self._part(key, question, packs=False, shared=not (held or said_back))
        shown = [(key, not held)]
        if held and not said_back:
            if not repeated:
                self._part(held, question, packs=False)
            shown.append((held, False))
        for into, shared in shown:
            for at, option in enumerate(record.get("options") or (), 1):
                self._into(
                    into, f"      [dim]{at}. {escape(option)}[/dim]", shared=shared
                )
            self._into(into, hint, shared=shared)

    def _answered(self, record: dict[str, Any]) -> None:
        """Shows a question answered, on its outworlder's transcript and the one being read.

        And in the conversation it is part of, where it is one: the answer is that
        conversation carried on.

        Args:
          record: What was answered, by whom, to which question.
        """
        asked = record.get("question")
        self._pending = [one for one in self._pending if one.get("question") != asked]
        held = self._asked_in.pop(str(asked), "")
        shown = self._shown_on.pop(str(asked), None)
        text, by = str(record.get("text") or ""), self._by(record)
        self._drafts.pop(str(asked), None)
        if (form := self._forms.pop(str(asked), None)) is not None:
            # A form's answer said back as what was picked and written, not as its JSON.
            text = summary(_answer_of(record), form.get("schema"))
        # Under the question where it is still on the screen, and not on one read since.
        self._said_by_you(
            text,
            f"{_OUTWORLDER}{record.get('role') or 'outworlder'}",
            by,
            shared=shown == self._attached,
        )
        if held:
            self._said_by_you(text, held, by)

    # -- Questions asked as a form ------------------------------------------------------------

    def _form_of(self, asked: Mapping[str, Any]) -> bool:
        """Whether a question is asked as a form: one with a schema for its answer.

        Args:
          asked: The question, as the runs said it -- asked, or pending.

        Returns:
          True for a schema question, and False for one answered in words.
        """
        question = str(asked.get("question"))
        schema = asked.get("schema") or self._forms.get(question, {}).get("schema")
        return isinstance(schema, dict)

    def _web_page(self) -> str:
        """Where the web page shows the epic or the chat going, or "" where that is not known.

        Only for this machine's own runs, and only where `hmz-web` has listened here: a page
        on another machine is reached from that machine.
        """
        named = self._chat_now or self._epic_now
        if self._afar is not None or not named:
            return ""
        if self._web[0] == named:
            return self._web[1]
        from urllib.parse import quote

        from hmz.sdk.frontend import directories

        # `<state>/web-port`, as the last `hmz-web` here wrote it.
        try:
            said = (
                (directories().state / "web-port").read_text(encoding="ascii").strip()
            )
        except (OSError, UnicodeDecodeError):
            said = ""
        port = int(said) if said.isdigit() and int(said) in range(1, 1 << 16) else 0
        at = "chats" if self._chat_now else "epics"
        self._web = (
            named,
            f"http://127.0.0.1:{port}/#/{at}/{quote(named)}" if port else "",
        )
        return self._web[1]

    def _shows_form(self, record: dict[str, Any], role: str) -> None:
        """Shows a question asked as a form: its prompt, its context, and how to answer it.

        Read before it is answered: the prompt is the headline, what it carries is under
        that, and the form comes last -- a line saying it is there, which enter opens. Never
        opened by itself, which would be a screen taken from under somebody typing.

        Args:
          record: The question, with its `schema`, `context` and `face`.
          role: The outworlder asking it.
        """
        question = str(record.get("question"))
        self._forms[question] = record
        key = f"{_OUTWORLDER}{role}"
        web = self._web_page()
        first, _, rest = str(record.get("text") or "").strip().partition("\n")
        drawn: list[object] = []
        if rest.strip():
            drawn.append(Padding(Markdown(rest.strip()), (0, 0, 0, 2)))
        drawn.extend(blocks(list(record.get("context") or ()), web=web))
        drawn.append("")
        count = len(fields(record.get("schema")))
        owner = self._claims.get(role)
        if owner is not None and owner != self._me:
            who = escape(self._frontends.get(owner, owner))
            drawn.append(f"  [dim]{t('Waiting for {who}', who=who)}[/dim]")
        else:
            drawn.append(
                f"  [dim]{t('Form of {n} fields · Enter opens it', n=count)}[/dim]"
            )
        if record.get("face"):
            told = (
                t(
                    "The custom view is in the web page at {url}; Enter answers here "
                    "with the plain form.",
                    url=escape(web),
                )
                if web
                else t(
                    "The custom view is in the web page (`hmz-web`); Enter answers "
                    "here with the plain form."
                )
            )
            drawn.append(f"  [dim]{told}[/dim]")
        # On the outworlder's own transcript, and on the one being read, which is where it
        # is answered from.
        self._shown_on[question] = self._attached
        self._part(
            key,
            f"[yellow]{_SAID}[/] [b]{escape(first or t('Question'))}[/b]",
            packs=False,
            shared=True,
        )
        for one in drawn:
            self._into(key, one, shared=True)

    def _shows_context(self, record: Mapping[str, Any]) -> None:
        """Shows what an outworlder was shown with nothing asked, on its own transcript.

        Args:
          record: The `shown` record: the `role`, and its `context`.
        """
        role = str(record.get("role") or "outworlder")
        if role not in self._outworlders:
            self._outworlders.append(role)
        key = f"{_OUTWORLDER}{role}"
        self._part(
            key,
            f"[cyan]{_SAID}[/] [dim]{t('{role} was shown something', role=escape(role))}[/dim]",
            packs=False,
        )
        for one in blocks(list(record.get("context") or ()), web=self._web_page()):
            self._into(key, one)

    def _opens_form(self, asked: Mapping[str, Any], typed: str = "") -> None:
        """Opens the form of a question, on what it held when it was last closed.

        Args:
          asked: The question, as the runs said it.
          typed: What was typed at the prompt for it, put in its first empty written field.
        """
        if self._asking is not None:
            return
        question = str(asked.get("question"))
        sheet = Asks(
            {**self._forms.get(question, {}), **asked},
            send=self._sends_form,
            keep=lambda draft: self._drafts.__setitem__(question, draft),
            draft=self._drafts.get(question),
            typed=typed,
        )
        self._asking = sheet
        self.push_screen(sheet, lambda _: self._closed_form(sheet))

    def _closed_form(self, sheet: Asks) -> None:
        """Lets go of a form that has closed."""
        if self._asking is sheet:
            self._asking = None

    def _types_into_form(self, asked: Mapping[str, Any], text: str) -> None:
        """Takes a line typed at a question asked as a form.

        A JSON object is the answer itself, as a caller would give it -- or any JSON, for a
        schema that is not an object. Anything else opens the form with what was typed in
        it, where it would have gone: words are how a question is answered at a prompt, and
        refusing them would be refusing the habit.

        Args:
          asked: The question.
          text: What was typed.
        """
        question = str(asked["question"])
        schema = asked.get("schema") or self._forms.get(question, {}).get("schema")
        whole = [one.name for one in fields(schema)] == [""]
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = None
        if not (isinstance(value, dict) or (whole and value is not None)):
            self._opens_form(asked, text)
            return
        self._answering.add(question)
        self._asks(
            "answer",
            refused=lambda: self._answering.discard(question),
            question=question,
            value=value,
        )

    def _sends_form(self, sheet: Asks, value: object) -> None:
        """Sends what a form was answered with, and closes it once the host takes it.

        What the host refuses is said on the form, beside the fields it is about.

        Args:
          sheet: The form.
          value: Its answer.
        """
        question = str(sheet.question.get("question"))
        self._answering.add(question)

        def took(_: dict[str, Any]) -> None:
            self._drafts.pop(question, None)
            self._closes_form(sheet)

        def failed(why: Exception) -> None:
            self._answering.discard(question)
            data = getattr(why, "data", None)
            errors = (
                cast("dict[str, Any]", data).get("errors")
                if isinstance(data, dict)
                else None
            )
            if self._asking is sheet:
                sheet.refused(
                    str(why),
                    [
                        cast("dict[str, Any]", one)
                        for one in cast("list[Any]", errors or [])
                        if isinstance(one, dict)
                    ],
                )
            else:
                self.show(f"hmz: {why}", "red")

        self._asks(
            "answer", took, failed=failed, quiet=True, question=question, value=value
        )

    def _closes_form(self, sheet: Asks) -> None:
        """Closes a form, and what was opened from it, once nothing else is over it."""
        if sheet in self.screen_stack:
            sheet.dismiss(None)

    def _withdrawn(self, record: Mapping[str, Any]) -> None:
        """Says why a question asked as a form went away unanswered, rather than letting it go.

        Under the question, where it is still on the screen; and the form comes down if it
        is up, saying so. A question in words is left as it always was.

        Args:
          record: The `withdrawn` record: the `question`, and `why`.
        """
        question = str(record.get("question"))
        form = self._forms.pop(question, None)
        if form is None:
            return
        self._drafts.pop(question, None)
        why = str(record.get("why") or t("it went away"))
        shown = self._shown_on.pop(question, None)
        self._into(
            f"{_OUTWORLDER}{form.get('role') or 'outworlder'}",
            f"  [dim]{t('Withdrawn: {why}', why=escape(why))}[/dim]",
            shared=shown == self._attached,
        )
        sheet = self._asking
        if sheet is not None and sheet.question.get("question") == question:
            self._asking = None
            self._closes_form(sheet)
            self.show(f"hmz: {t('The question was withdrawn: {why}', why=why)}", "dim")

    def _withdraws_form(self, waiting: set[str]) -> None:
        """Closes the form up where its question is no longer waiting, saying why.

        Args:
          waiting: The questions waiting now.
        """
        sheet = self._asking
        if sheet is None:
            return
        question = str(sheet.question.get("question"))
        if question in waiting:
            return
        self._asking = None
        self._closes_form(sheet)
        if question not in self._answering:
            self.show(
                "hmz: "
                + t(
                    "The question went away before it was answered (answered "
                    "elsewhere, or the run moved on)."
                ),
                "dim",
            )

    def _unheld(self, record: dict[str, Any]) -> None:
        """Says what became of the words an agent was holding when its turn ended.

        The turn is over and it never said it had them, so they are neither waiting nor
        taken: they were put to it while it was open, and whether they reached the model is
        between it and the backend -- which is more than this can tell from here, so it says
        what it knows. Who said each is read off what the runs last said was put to the agent,
        which the record does not repeat; a word of a chat typed here is on the screen
        already, as it was typed.

        Args:
          record: The agent whose turn ended, and what it was holding.
        """
        held = [str(one) for one in record.get("texts") or ()]
        if not held:
            return
        named = str(record.get("agent") or "")
        for text in held:
            given = next(
                (
                    one
                    for one in self._given
                    if one.get("text") == text and one.get("agent") == named
                ),
                {"text": text},
            )
            if not self._typed_already(given):
                self._said_by_you(text, by=self._by(given))
        agent = escape(short(str(record.get("agent"))))
        self.show(
            "[dim]   "
            + t(
                "Sent to {agent}, which ended its turn without acknowledging them",
                agent=agent,
                n=len(held),
            )
            + "[/dim]"
        )

    def _never_sent(self, record: dict[str, Any]) -> None:
        """Puts whatever was still waiting into the transcript, nothing being left to take it.

        A flow ends two ways -- stopped by hand, or of its own accord -- and both leave the
        pin holding lines that are not on their way anywhere. They come off it and into the
        transcript as what they turned out to be: a line typed at a flow that is gone has to
        be somewhere, or the next thing typed would quietly take its place.

        Args:
          record: What was waiting -- put to an agent, or queued -- and why it never went.
        """
        because = str(record.get("because") or "")
        because = _first(because)
        given: list[dict[str, Any]] = list(record.get("given") or ())
        queued: list[dict[str, Any]] = list(record.get("queued") or ())
        # Oldest first: what went to an agent went before what is queued.
        for one in given:
            self._said_by_you(str(one.get("text")), by=self._by(one))
        if given:
            # Put to an agent, which never said it had it: it may well have reached the
            # model, and saying it never went would be as wrong as saying it landed.
            self.show(
                "[dim]   "
                + t(
                    "Sent to the agent and not acknowledged: {why}", why=escape(because)
                )
                + "[/dim]"
            )
        for one in queued:
            self._said_by_you(str(one.get("text")), by=self._by(one))
        if queued:
            self.show(f"[dim]   {t('Never sent: {why}', why=escape(because))}[/dim]")


def _answer_of(record: Mapping[str, Any]) -> object:
    """The value a question asked as a form was answered with, as the runs said it.

    Args:
      record: The `answered` record: its `value`, or its `text` as the value's JSON.

    Returns:
      The value, or the text itself where it is not JSON.
    """
    if "value" in record:
        return record["value"]
    text = str(record.get("text") or "")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text
