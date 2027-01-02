"""`/flow`: the flows the catalogue lists, one picked, and what a loaded one runs on.

Drawn and worked as every menu is (:class:`hmz.tui.pick.sheet.Sheet`), `/settings` among them: a
screen of its own, the way here across the top with each step of it a way back, a list in a box
with a block cursor, and what is done about the list rather than to one row of it -- typing a
path or an id, loading, searching, saving -- a bar of buttons under it.

A flow is named by a path or an id. One picked from the catalogue or typed is shown from what
its hmz.toml says, with no code of it fetched or run, and loaded only on the key
beside which what loading it does is said: the path, or the host, repository,
directory and version, the machine, and that its code runs there as you, outside the sandbox.
What was fetched to load it is said once it is. Loaded, it goes into what it
runs on -- an agent or an environment per role it declares, what it takes, what a run of it
may spend and whether it is profiled -- held until the menu is saved, as everything a menu
holds is.

A module here holds one part of that: what the catalogue lists and a set-up written down
(:mod:`.shelf`); a flow reference and what is said of one before and after it loads
(:mod:`.refs`); how a flow is worded here and on the Flows page (:mod:`.wording`); what is asked
before a flow is shown (:mod:`.questions`); and the menu itself (:mod:`.menu`).
"""
