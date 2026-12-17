"""`/flow`: the flows there are to run, where more come from, and what each one runs on.

Drawn and worked as every menu is (:class:`hmz.tui.pick.sheet.Sheet`), `/settings` among them: a
screen of its own, the way here across the top with each step of it a way back, a list in a box
with a block cursor, and what is done about the list rather than to one row of it --
installing, updating, searching, saving -- a bar of buttons under it. What is here is what is
this menu's own: its pages, and what each does.

Two pages under the first screen. **Installed** is what there is to run: the flows installed
out of a flowverse with the version each is at and a mark where a newer one is listed, and the
flows of your own, with whatever looked like a flow and was skipped said under them. Enter on
one goes into what it runs on -- an agent or an environment per role it declares, what it
takes, what a run of it may spend and whether it is profiled -- which is held until the menu
is saved, as everything a menu holds is. **Flowverses** is where more come from: each one with
where it is -- a git repository, an archive, or a directory -- and why it lists nothing where
it does not, the flows it lists, and each flow's versions, the `v<semver>` ones newest first and
then any other tag, any one of which is installed, switched to or taken away there and then.
What runs git or downloads is done as it is asked for rather than held -- something already
fetched is not a draft -- and said under the list and, once the menu is left, in the
transcript.

What is listed and what is done are asked of this machine's daemon
(:class:`hmz.tui.flows.shelf.Shelf`), as `hmz flows`, `hmz flowverses` and the web page ask it, so
that the daemon whose flows they are can be another one's. Nothing reaches a network to draw a
page: a flowverse lists what the last fetch left of it, and fetching one is a button.

A module here holds one part of that: what a daemon has of flows and flowverses, and what is done
to them (:mod:`.shelf`); how a flow, a version and a flowverse are worded here and on the Flows
page (:mod:`hmz.tui.views.flowspage`) (:mod:`.wording`); what is asked before one is acted on
(:mod:`.questions`); and the menu itself (:mod:`.menu`).
"""
