"""What Humanize's own harness drivers share, and no driver of anybody else's may import.

One driver imports no other: what two of them need is here, or in the engine. A CLI that is
another's fork is driven by what is here of the one it was forked from (:mod:`.opencode`,
:mod:`.pi`), and what two CLIs read or keep alike is said here once (:mod:`.grokbuild`,
:mod:`.hooks`, :mod:`.yamlcore`). What a driver whose owner starts its CLI asks of where that
runs is :mod:`.placed`, and how accounts are made :mod:`.ways`. :mod:`.host` is what the drivers
still take from Humanize's own insides.
"""
