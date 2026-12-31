"""Humanize's own harness drivers, each found and loaded as any other is.

One directory per harness, `builtin/<pkg>/` with `<pkg>` the id with its `-` written `_`,
holding its `hmz.toml` and one package, `<pkg>_driver`, and nothing else: found here as the
last of the places a harness driver is searched for
(:mod:`hmz.drivers.harnessdriving.finding`) -- so a project's or the user's driver of the same
id hides Humanize's own. The driver is a class
`<Name>Driver` of that package, and being in this one, its `[driver]
object` names it by its whole dotted path: Claude Code's is
`hmz.harnessdrivers.builtin.claude.claude_driver:ClaudeDriver`; and its directory is not put
on the module path, as another driver's is, its modules being `hmz`'s already. The
`dependencies` one declares are installed into a site of its own in the cache, as another
driver's are, but where Humanize's extra of its id has them
(:func:`hmz.drivers.harnessdriving.site_of`); so its modules import them as they need them, and
say what it is without them.

Each is a standard package: its modules import one another relatively, and none imports another
driver, so a directory of these put where a driver is installed is a driver there too, once its
`object` is said without the name of this package. What these import of Humanize's is
:mod:`hmz.harnessdrivers`, :mod:`hmz.harnessdrivers.engine` and :mod:`hmz.coganchor.types`, what
any harness driver may, and what several of them share, :mod:`hmz.harnessdrivers._shared`, as
Oh My Pi's driver builds on pi's agent there.

Every file here ships in the wheel, `hmz.toml` and any `.yml` beside the modules included.
"""
