"""Humanize's own harness drivers, each found and loaded as any other is.

One directory per harness, `builtin/<pkg>/` with `<pkg>` the id with its `-` written `_`,
holding its `hmz.toml`, an `__init__.py` and its modules, found here as the last of the
places a harness driver is searched for (:mod:`hmz.runtime.harnessdriving.finding`) -- so a
project's or the user's driver of the same id hides Humanize's own. The driver is a class
`<Name>Driver` in `<pkg>_driver.py`, and being a module of this package, its `[driver]
object` names it by its whole dotted path: Claude Code's is
`hmz.harnessdrivers.builtin.claude.claude_driver:ClaudeDriver`. What these import of
Humanize's is :mod:`hmz.harnessdrivers` and :mod:`hmz.harnessdrivers.engine` -- and
:mod:`hmz.model`, the types every layer names -- alone: what any harness driver may.

Every file here ships in the wheel, `hmz.toml` and any `.cjs` beside the modules included.
"""
