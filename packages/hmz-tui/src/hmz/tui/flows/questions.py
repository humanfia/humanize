"""What is asked before a flow or a flowverse is acted on, on `/flow` and on the Flows page.

Whether to remove a flowverse with what was installed out of it, whether to uninstall a flow, and
where a flowverse to add is and what it is to be called here.
"""

from __future__ import annotations

from rich.markup import escape
from textual.widgets import Label

from hmz.tui._internal.words import t
from hmz.tui.pick.form import Form, Question
from hmz.tui.pick.sheet import Popup, _popup

__all__ = ["Fetches", "Removes", "Uninstalls"]


class Removes(Popup):
    """Whether to take a flowverse away, and everything installed out of it with it.

    A box over the flowverses rather than a sheet, as every question that arrives is: what goes
    with it said under the question, and the two answers its buttons.
    """

    CSS = _popup("Removes")

    def __init__(self, verse: str, flows: int) -> None:
        """Initializes the question.

        Args:
          verse: The flowverse.
          flows: How many flows are installed out of it, which go with it.
        """
        super().__init__()
        self.asked = t(
            "Remove {name} and every flow installed out of it?", name=escape(verse)
        )
        self.about = t("{n} installed flows go with it.", n=flows) if flows else ""

    def rows(self) -> list[tuple[str, str, str]]:
        """Taking it away, or keeping it."""
        return [
            ("yes", t("Remove"), t("removes the flowverse now")),
            ("no", t("Cancel"), t("keeps the flowverse")),
        ]


class Uninstalls(Popup):
    """Whether to take one installed flow away, asked by its name before it goes."""

    CSS = _popup("Uninstalls")

    def __init__(self, flow: str) -> None:
        """Initializes the question.

        Args:
          flow: The flow, as it is called.
        """
        super().__init__()
        self.asked = t("Uninstall {name}?", name=escape(flow))

    def rows(self) -> list[tuple[str, str, str]]:
        """Taking it away, or keeping it."""
        return [
            ("yes", t("Uninstall"), t("uninstalls the installed flow")),
            ("no", t("Cancel"), ""),
        ]


class Fetches(Form[tuple[str, str]]):
    """Where a flowverse is, and what it is to be called here.

    A form rather than a list: there is nothing to pick, both rows being written where they
    stand. The name is second because it is the one with an answer already: a flowverse is
    called what its repository is called.
    """

    def asked(self) -> list[Question]:
        """The repository, and what to call it here."""
        return [
            Question(
                "repository",
                t("URL"),
                t("git+URL, archive URL or path"),
                needed=not self._typed_in.get("repository", "").strip(),
            ),
            Question("name", t("Name"), t("Name (optional)")),
        ]

    def done_about(self) -> str:
        """What answering it does."""
        return t("fetches the flowverse; flows are installed from it next")

    def _ask(self) -> None:
        """Says what a flowverse is."""
        self.query_one("#asked", Label).update(t("Add flowverse"))
        self.query_one("#about", Label).update(
            escape(
                t(
                    "A directory or an archive whose hmz.toml lists flows: "
                    "git+<url>[@<ref>][#<dir>], an archive's https:// URL, or a path on the "
                    "daemon's machine. A ref to a flowverse naming it is written among your "
                    "flows. Flows installed from it are offered as @<name>/<id>."
                )
            )
        )
        self._fill()

    def action_done(self) -> None:
        """Answers with where it is and what to call it, once there is somewhere to fetch."""
        url = self._typed_in.get("repository", "").strip()
        name = self._typed_in.get("name", "").strip()
        if not url:
            self._wrong = t("This needs a URL.")
            self._fill()
            return
        if name:
            from hmz.tui._internal.model.verses import kept_at

            try:
                kept_at(name)
            except ValueError as why:
                self._wrong = str(why)
                self._fill()
                return
        self.dismiss((url, name))
