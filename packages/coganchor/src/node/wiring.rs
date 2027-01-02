//! The libraries a node's edges are carried by: TLS-PSK from [`crate::net::psk`] and the p2p
//! data channel from [`crate::net::p2p`], behind the seams [`Psk`] and [`P2p`] of
//! [`crate::node::edges`].

use std::io;
use std::sync::Arc;

use serde_json::Value;

use crate::net::p2p::{self, IceServer, IceServers, Signal};
use crate::net::{Secret, psk};
use crate::node::edges::{BoxFuture, Carrier, Lookup, P2p, Psk, Signals, Wiring};

/// TLS-PSK under an edge secret.
pub fn psk() -> Arc<dyn Psk> {
    Arc::new(Tls)
}

/// The p2p carrier: one WebRTC data channel.
pub fn p2p() -> Arc<dyn P2p> {
    Arc::new(DataChannel)
}

/// What a node is wired with each of whose channels has its edges delivered to operations of its
/// own: to nothing, until a channel is made ([`crate::node::control::Many::wired`]).
pub fn of_channels() -> Wiring {
    Wiring {
        psk: psk(),
        p2p: Some(p2p()),
        deliver: Arc::new(|_| Box::pin(async {})),
    }
}

struct Tls;

fn secret(text: &str) -> io::Result<Secret> {
    Secret::read(text).map_err(|why| io::Error::new(io::ErrorKind::InvalidInput, why))
}

impl Psk for Tls {
    fn identity(&self, text: &str) -> io::Result<String> {
        secret(text).map(|secret| secret.identity())
    }

    fn offer(&self, carrier: Carrier, text: String) -> BoxFuture<io::Result<Carrier>> {
        Box::pin(async move {
            let secret = secret(&text)?;
            let secured = psk::dial(carrier, &secret).await?;
            Ok(Box::new(secured) as Carrier)
        })
    }

    fn answer(&self, carrier: Carrier, lookup: Lookup) -> BoxFuture<io::Result<(String, Carrier)>> {
        Box::pin(async move {
            let find = move |identity: &str| {
                let text = lookup(identity)?;
                let secret = Secret::read(&text).ok()?;
                secret.is(identity).then(|| (identity.to_owned(), secret))
            };
            let (secured, identity) = psk::answer(carrier, find).await?;
            Ok((identity, Box::new(secured) as Carrier))
        })
    }
}

struct DataChannel;

/// The STUN and TURN servers a node is given (`ice_servers`, each a URL or a server's JSON)
/// after the built-in ones; one that cannot be read is left out.
fn servers(ice: Vec<String>) -> IceServers {
    IceServers::with_setting(ice.into_iter().filter_map(|said| {
        if said.starts_with('{') {
            serde_json::from_str::<IceServer>(&said).ok()
        } else {
            Some(IceServer {
                urls: vec![said],
                username: None,
                credential: None,
            })
        }
    }))
}

/// The signals of an attempt as the p2p carrier takes them: what it sends goes out as JSON,
/// and what comes in is read as signals, anything else dropped.
fn plumbed(
    signals: Signals,
    first: Option<Value>,
) -> (
    impl FnMut(Signal) + Send + 'static,
    impl futures_util::Stream<Item = Signal> + Send + Unpin + 'static,
) {
    let Signals { send, recv } = signals;
    let sending = move |signal: Signal| {
        if let Ok(said) = serde_json::to_value(&signal) {
            let _ = send.send(said);
        }
    };
    let first = futures_util::stream::iter(first);
    let rest = tokio_stream::wrappers::UnboundedReceiverStream::new(recv);
    let receiving = Box::pin(futures_util::StreamExt::filter_map(
        futures_util::StreamExt::chain(first, rest),
        |said| async move { serde_json::from_value::<Signal>(said).ok() },
    ));
    (sending, receiving)
}

impl P2p for DataChannel {
    fn offer(&self, signals: Signals, ice: Vec<String>) -> BoxFuture<io::Result<Carrier>> {
        Box::pin(async move {
            let (send, recv) = plumbed(signals, None);
            let stream = p2p::offer(&servers(ice), send, recv)
                .await
                .map_err(io::Error::other)?;
            Ok(Box::new(stream) as Carrier)
        })
    }

    fn answer(
        &self,
        offer: Value,
        signals: Signals,
        ice: Vec<String>,
    ) -> BoxFuture<io::Result<Carrier>> {
        Box::pin(async move {
            let (send, recv) = plumbed(signals, Some(offer));
            let stream = p2p::answer(&servers(ice), send, recv)
                .await
                .map_err(io::Error::other)?;
            Ok(Box::new(stream) as Carrier)
        })
    }
}
