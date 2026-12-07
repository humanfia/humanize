"""Who is at the other end of a carrier that proves nothing by itself.

A Unix socket, `ssh` and WSL have already said the client is the daemon's user; a TCP port and
a p2p data channel have said nothing. On those, client and daemon prove they hold one of the
daemon's named secrets (:mod:`hmz.trust.secrets`), which the user made on the daemon and typed
into the client, in TLS 1.3 with that secret as an external PSK (:mod:`hmz.trust.psk`), over
whatever pipe the carrier is. Which machine this is, among those that mount one home, is
:mod:`hmz.trust.machine`.
"""
