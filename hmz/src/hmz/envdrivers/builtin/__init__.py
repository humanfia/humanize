"""Humanize's own env drivers, shipped in the package: one directory apiece, each a package.

Each holds an `hmz.toml` of `type = "env-driver"` and the module its `[driver] object` names,
and is found, hosted and called exactly as an env driver somebody else wrote is
(:mod:`hmz.runtime.envdriving.finding`): one installed or put in a workspace under the same id
answers it instead. Nothing here is imported by Humanize itself, only by a driver's host.
"""
