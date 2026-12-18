"""`/env`: what each environment of the epic or chat in front of you can do, from here.

Every environment a run uses -- a role's workspace, one derived from it, a chat's own -- is
listed by the host in its `envs` snapshot, with the capabilities its driver really has. Each
of those is a panel here: its files, browsed and edited in a code editor that saves itself;
its git changes, grouped as a source-control view groups them, staged and committed from the
list; its snapshots, rewound to; and a shell in it, which is this terminal handed over to a
terminal in the environment until `~.` or the shell ending hands it back.

The same three -- files, changes, terminal -- are panes too
(:class:`hmz.tui.envs.panes.FilesPane`, :class:`hmz.tui.envs.panes.ChangesPane`,
:class:`hmz.tui.envs.terminal.TerminalPane`): widgets that sit in a zone beside the log
(`hmz.tui.views.envpanes`), so that what an agent says and what it changed are read side by
side. A pane and its sheet ask the host the same things and read the answers with the same
functions here; what differs is where they are drawn. A pane's terminal is drawn by a
terminal emulator in the pane (:class:`hmz.tui.envs.terminal.Tty`) rather than handed the whole
screen.

What is said to the host is the `env.*` methods, made through the interface's own link with
the epic's subscription: the same session the rest of the epic is reached through, so that a
terminal's output -- which reaches only the frontend that opened it -- comes back here.

A module here holds one part of that: what the panels read (:mod:`.model`), the host as they reach
it (:mod:`.reach`), this terminal handed to a shell (:mod:`.bridge`), what the sheets and panes are
drawn from (:mod:`.sheets`), a file edited (:mod:`.editor`), `/env` and its pages (:mod:`.pages`),
the panes (:mod:`.panes`), and a terminal drawn in one (:mod:`.terminal`).
"""
