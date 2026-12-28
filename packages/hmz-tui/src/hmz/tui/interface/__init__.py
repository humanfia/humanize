"""The interface (:class:`hmz.tui.app.Humanize`), as the chain of classes it is made of.

`Humanize` is one app, built here a layer at a time, each layer a class of its own module and the
base of the next: what it holds (:mod:`.state`), what it asks in turn (:mod:`.requests`) among it,
the prompt with its commands and btw mode
(:mod:`.prompt`), the hosts it is attached to and what they say (:mod:`.hosts`), the chat and
Ai-chan (:mod:`.chats`), and flows set up, started and stopped (:mod:`.flows`). `Humanize` itself,
in :mod:`hmz.tui.app`, is the last, and the app as Textual runs it: it composes the screen, starts
and leaves, sends each key, command, line and request where it goes, and opens the monitor, the
settings and what a first start asks over the rest. A layer calls only what it holds and what the
layers under it hold, which the type checker holds it to; only `Humanize` is ever made.
"""
