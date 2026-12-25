"""Humanize's own harness driver of Codex, found and loaded as any other harness driver is.

Its `hmz.toml` names :class:`~hmz.harnessdrivers.builtin.codex.codex_driver.CodexDriver`; the
agent driving `codex app-server` is :mod:`~hmz.harnessdrivers.builtin.codex.agent`, what it is
configured with :mod:`~hmz.harnessdrivers.builtin.codex.config`, the server it drives
:mod:`~hmz.harnessdrivers.builtin.codex.server`, what each is started at
:mod:`~hmz.harnessdrivers.builtin.codex.settings`, what a server settled of its configuration
:mod:`~hmz.harnessdrivers.builtin.codex.settled`, its facts
:mod:`~hmz.harnessdrivers.builtin.codex.profile`, and the reader of its rollouts into a trace
:mod:`~hmz.harnessdrivers.builtin.codex.traces`.
"""
