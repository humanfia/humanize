"""Humanize's own env drivers, shipped in the package: a directory apiece, each a standard one.

Each holds an `hmz.toml` of `type = "env-driver"` and one package, `<id>_driver` with the `-`
of the id written `_`, whose class its `[driver] object` names, and is found, loaded and called
exactly as an env driver somebody else wrote is (:mod:`hmz.drivers.envdriving.finding`): one
installed or put in a workspace under the same id answers it instead. Each names its class by
its whole dotted path, as a module of this package, so that none takes a top-level name in the
process it is imported into. Its modules import one another relatively, and none imports
another driver: what they share is :mod:`hmz.envdrivers.sharing` and
:mod:`hmz.envdrivers._shared`. Nothing here is imported by Humanize itself but as a driver is
(:mod:`hmz.drivers.envdriving.hosting`).
"""
