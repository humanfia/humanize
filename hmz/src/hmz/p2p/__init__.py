"""p2p: a WebRTC data channel to a daemon, signalled by racing public media at once.

    from hmz import p2p

    pipe = p2p.dial(secret, ice_servers, timeout=30)          # a client
    serving = p2p.serve(secrets.all, ice_servers, accept)      # the daemon

Neither end needs an address of the other: both derive, from a secret they share, a room for
each hour and a key to seal signals under, and meet in that room on every medium of
:data:`hmz.p2p.media.MEDIA` at once -- public MQTT brokers, WebTorrent trackers and the rest. What
the media carry is sealed (:mod:`hmz.p2p.signals`); what the data channel carries is the caller's
to secure, with the same secret. aiortc and the media's clients are the extra `p2p`, imported
only once a channel is dialled or served, so that `hmz` without it still imports.
"""

from hmz.p2p.channel import CHUNK, EXTRA, LABEL, STUN, Pipe, available, settle
from hmz.p2p.racing import Keyed, Serving, dial, serve

__all__ = [
    "CHUNK",
    "EXTRA",
    "LABEL",
    "STUN",
    "Keyed",
    "Pipe",
    "Serving",
    "available",
    "dial",
    "serve",
    "settle",
]
