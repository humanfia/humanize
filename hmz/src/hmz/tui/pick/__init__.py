"""The sheets: which flow, how it is set up, what each of its agents runs, and how it goes.

Every one of them is drawn as `/settings` is (:mod:`hmz.tui.settings`), on a screen of its own:
the way here across the top -- each menu it was opened from, any of them a click back to --
then the question and a line about it, the list in a bordered box with the row under the
cursor filled, a bar of buttons under it, and the keys under that. A value that is one of a
few -- an effort, a switch, a driver -- is picked out of every value it can take, dropped under
its row (:mod:`hmz.tui.dropdown`), rather than stepped along with the arrows across: a value
nobody has seen listed is a value nobody knows is there.

Two things are said in one place for the whole package. The keys are said at the bottom and
nowhere else: :meth:`hmz.tui.pick.sheet.Sheet._footed` builds that row, so that `no key said
twice on one sheet` is a rule about the whole row rather than about any line of it -- a sheet
that wrote its own had no way of knowing it had said `esc` in the line about itself and `esc`
again at the bottom. And whatever is to be done about a list rather than picked out of it --
searching it, adding one more of what it is of, asking again what it is of, being rid of what
the sheet is about, answering a form, saving what the menu holds -- is a button under it
rather than one of its rows: each sheet says those as a list of
:class:`hmz.tui.pick.sheet.Action`, drawn in its order with the one that answers the menu last
and apart, so that each menu is laid out as the last one was and its way out never looks like
one more thing to pick.

A flow is set up by role: each agent role it declares is a CLI, an account, a model and an
effort (:class:`hmz.tui.pick.agents.Agent`); each environment role is a driver, a machine and a
directory there (:class:`hmz.tui.pick.placing.Placing`), which is what `-e` writes; and beside
them are the flow's own params and what a run of it may spend. The order of one agent's
rows is the order of what depends on what: an account belongs to a backend and a model belongs
to the CLI that runs it, so neither can be asked before the CLI has been. The backends are read
one at a time, a tab apiece: the ones installed here plus an optional one the sheet can teach
somebody to install. Every model of
every CLI in one list is a list that grows each time any of them ships a model. The effort is
picked from the ones the model takes, dropped under its row.

The run itself, drawn, is not a sheet: it is the monitor, a screen of its own in
:mod:`hmz.tui.monitoring`.

A module here holds the sheets of one thing. What every sheet is made of is :mod:`.sheet` and
:mod:`.form`, what its rows are said with :mod:`.marks`, and the daemons it asks :mod:`.calls`;
then a flow as it is set up (:mod:`.flowsetup`), what its agents run (:mod:`.agents`,
:mod:`.accounts`) and where its environments work (:mod:`.placing`); the pages of `/settings`
(:mod:`.pages`, and a module apiece: :mod:`.providers`, :mod:`.nous`, :mod:`.machines` with
:mod:`.runtimes` and :mod:`.envdrivers`, :mod:`.backups`, :mod:`.daemons`); the epics
(:mod:`.runs`, :mod:`.epics`, :mod:`.remote`); `/ai` (:mod:`.aichan`); and the questions the
interface asks of itself (:mod:`.questions`).
"""
