"""The questions the interface asks of itself, each in a box rather than on a sheet of its own.

What becomes of a running flow as the interface is closed (:class:`Leaves`), whether Humanize
reports its own failures (:class:`Reports`), and whether to install hmz on the machine of a daemon
that has none (:class:`Installs`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.tui._internal.model.reports import KEPT, SENT
from hmz.tui._internal.words import t

from .sheet import Popup, _popup

if TYPE_CHECKING:
    from typing import ClassVar

__all__ = ["DETACHES", "STAYS", "STOPS", "Leaves"]


#: What to do about a flow that is running when the interface is being closed: stop it, let
#: go of the terminal and leave it running, or stay here after all. Named out here because
#: what to do about each is the interface's rather than this sheet's: one of them closes it.
STOPS, DETACHES, STAYS = "stops", "detaches", "stays"


class Leaves(Popup):
    """What is to become of the flow that is running, asked as the interface is closed.

    Closing the interface is not on its own a thing to do to a run. A flow is a loop and a
    turn thinks for minutes, so a day's work is behind the same three letters that close a
    window -- and where the runs are held by a host this interface closing cannot reach, the
    two are genuinely different things and only the person at the prompt knows which is meant:
    leaving lets go of this interface alone, and stopping stops the run for everybody reading
    it.

    Drawn as a box in the middle of the screen rather than as a sheet, for the reason the
    question about a menu holding changes is: a sheet is a question somebody walked to, and
    this is one that arrived.
    """

    CSS = _popup("Leaves")

    asked = t("A flow is running.")

    ESC: ClassVar = t("Stay")

    def __init__(self, *, held: bool) -> None:
        """Initializes the question.

        Args:
          held: Whether the runs are held by a host that outlives this interface, which is
            what makes leaving it running an answer there is.
        """
        super().__init__()
        self._held = held
        # The one line worth a word: that the run outlives this interface is the whole of
        # what makes letting go of it an answer rather than a way of abandoning it.
        self.about = (
            t("Detached, the flow keeps running; run `hmz` in this folder to reattach.")
            if held
            else ""
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """The two answers, the second of which is whichever one is true here."""
        return [
            (STOPS, t("Stop the flow and quit"), t("stops for everyone reading it")),
            (DETACHES, t("Detach and quit"), t("run `hmz` in this folder to reattach"))
            if self._held
            else (STAYS, t("Cancel"), t("stay here")),
        ]


#: The two answers to the question Humanize asks about itself on a first start.
_REPORTS, _QUIET = "on", "off"


class Reports(Popup):
    """Whether Humanize reports its own failures, asked once, on a first start.

    Asked rather than assumed either way. Assumed on, it would be a tool that started sending
    things about somebody's machine before they had heard of it; assumed off, it would be a
    tool whose crashes nobody ever sees, which on something this young is how a bug survives
    a year. So it is a question, put once, with what it means written out beside it -- what
    goes, and what does not -- and answered for every project from then on.

    Drawn as a box in the middle of the screen, for the reason the save question is: it is
    not a sheet somebody walked to. Esc leaves it unanswered, and unanswered is asked again
    next time rather than taken as a no.
    """

    CSS = _popup("Reports")

    asked = t("Send error reports to Humanize?")

    ESC: ClassVar = t("Ask again next time")

    PRIMARY: ClassVar = _REPORTS

    def __init__(self) -> None:
        """Initializes the question on its default answer, which is yes."""
        super().__init__()
        sent, kept = "; ".join(SENT), "; ".join(KEPT)
        # What goes and what does not, where the question is asked rather than somewhere to
        # go and read: this is the whole of what anybody has to decide on, so it stays.
        self.about = t(
            "Error reports help fix bugs. Sent: {sent}. Never sent: {kept}. "
            "Change this anytime in /settings.",
            sent=sent,
            kept=kept,
        )

    def rows(self) -> list[tuple[str, str, str]]:
        """The two answers, the one that helps first.

        Two words: what is sent and what never is, is said in the question above them, and
        saying it again beside the answers would be the same list twice in a box that is read
        in a second.
        """
        return [
            (_REPORTS, t("Yes"), t("send error reports")),
            (_QUIET, t("No"), t("send nothing")),
        ]


class Installs(Popup):
    """Whether to install hmz on the machine of a daemon that has none."""

    CSS = _popup("Installs")

    ESC: ClassVar = t("Not now")

    PRIMARY: ClassVar = "yes"

    def __init__(self, daemon: str) -> None:
        """Initializes the question.

        Args:
          daemon: The daemon that asks.
        """
        super().__init__()
        self.daemon = daemon
        self.asked = t("hmz is not installed on {name}. Install it?", name=daemon)

    def rows(self) -> list[tuple[str, str, str]]:
        """Installing it, or leaving the daemon unreached."""
        return [
            ("yes", t("Install"), t("installs hmz there, and uv where there is none")),
            (
                "no",
                t("Not now"),
                t("leaves the daemon unreached until it is connected again"),
            ),
        ]
