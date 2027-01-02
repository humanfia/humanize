"""What is asked on `/flow` and on the Flows page before a flow is shown: its path or its id."""

from __future__ import annotations

from rich.markup import escape
from textual.widgets import Label

from hmz.tui.pick.form import Form, Question
from hmz.tui.words import t

from .refs import kind

__all__ = ["Names"]


class Names(Form[str]):
    """A flow typed rather than picked: its path or its id, with `:ENTRY` after it or not.

    Answered with the text as it was typed, once it is a path or an id; what is wrong inside
    one the daemon says as the flow is shown.
    """

    def asked(self) -> list[Question]:
        """The path or the id."""
        return [
            Question(
                "flow",
                t("Flow"),
                t("./DIR, github.com/OWNER/REPO[/DIR][@VERSION] or HOST/REPO[//DIR]"),
                needed=not self._typed_in.get("flow", "").strip(),
            )
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("shows what its hmz.toml says; nothing of it is fetched or run")

    def _ask(self) -> None:
        """Says what a flow is named by."""
        self.query_one("#asked", Label).update(t("A path or an id"))
        self.query_one("#about", Label).update(
            escape(
                t(
                    "A flow is named by a path on the machine it runs on (./DIR, ../DIR, "
                    "/DIR, ~/DIR) or by an id (github.com/OWNER/REPO[/DIR][@VERSION], "
                    "HOST/REPO[//DIR][@VERSION]), with :ENTRY after it for an entry other "
                    "than main."
                )
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with the flow, once it is a path or an id."""
        flow = self._typed_in.get("flow", "").strip()
        if not flow:
            self._wrong = t("This needs a path or an id.")
            self._fill()
            return
        if kind(flow) is None:
            self._wrong = t("{flow} is no path and no id.", flow=repr(flow))
            self._fill()
            return
        self.dismiss(flow)
