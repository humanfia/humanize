"""Humanize's own harness drivers, each found and loaded as any other is.

One directory per harness, `builtin/<id>/` with the id's `-` written `_`, holding its
`hmz.toml` and its modules, found here as the last of the places a harness driver is searched
for (:mod:`hmz.runtime.harnessdriving.finding`) -- so a project's or the user's driver of the
same id hides Humanize's own. Being modules of this package, their `[driver] object` names
them by their whole dotted path, `hmz.harnessdrivers.builtin.<id>:<Attr>`, and what they
import of Humanize's is :mod:`hmz.harnessdrivers` and :mod:`hmz.harnessdrivers.engine` alone:
what any harness driver may.

Every file here ships in the wheel, `hmz.toml` and any `.cjs` beside the modules included.
"""
