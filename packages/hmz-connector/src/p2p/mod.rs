//! Foreground P2P connector (`hmz-connector p2p`).

pub mod board;
pub mod dialing;
pub mod ipns;
pub mod mainline;
pub mod media;
pub mod mqtt;
pub mod nostr;
pub mod racing;
pub mod signals;
pub mod webtorrent;

use std::sync::{Arc, Mutex};
use std::time::Duration;

use tokio::signal::unix::{SignalKind, signal as unix_signal};
use tokio::sync::watch;
use tokio::task::JoinSet;

use crate::ingress::carry_to_ingress;
use crate::net::p2p::{IceServer, IceServers};
use crate::p2p::media::{Medium, default_media};
use crate::p2p::racing::{ChannelHandler, Opening, Serving, refresh_interval};
use crate::secrets::SecretsStore;
use crate::{paths, settings};

/// How long the carriers have to close as the program ends: a little more than one waits for a
/// peer that does not answer.
const CLOSE_TIMEOUT: Duration = Duration::from_secs(6);

pub async fn run() -> i32 {
    listen(default_media(), |set| {
        IceServers::with_setting(set.iter().cloned())
    })
    .await
}

/// Answers the peers that come by `media` until SIGTERM or SIGINT. `servers` is told those of the
/// settings, and asked again whenever they have changed.
pub async fn listen(
    media: Vec<Arc<dyn Medium>>,
    servers: impl Fn(&[IceServer]) -> IceServers,
) -> i32 {
    let secrets = SecretsStore::default_store();

    let mut sigterm = match unix_signal(SignalKind::terminate()) {
        Ok(s) => s,
        Err(why) => {
            tracing::error!("failed to register SIGTERM handler: {why}");
            return 1;
        }
    };
    let mut sigint = match unix_signal(SignalKind::interrupt()) {
        Ok(s) => s,
        Err(why) => {
            tracing::error!("failed to register SIGINT handler: {why}");
            return 1;
        }
    };
    // SIGHUP is ignored; secrets.json and settings.toml are reloaded on poll.
    let _sighup = unix_signal(SignalKind::hangup()).ok();

    let mut ice = settings::Ice::new(paths::settings_path());

    let carriers = Arc::new(Carriers::new(secrets.clone()));
    let handler: ChannelHandler = {
        let carriers = Arc::clone(&carriers);
        Arc::new(move |opening| carriers.carry(opening))
    };

    let mut serving = Serving::new(servers(&ice.servers), Arc::clone(&handler), media.clone());
    let mut tick = tokio::time::interval(Duration::from_millis(500));
    let mut last_sync = tokio::time::Instant::now() - refresh_interval();

    loop {
        tokio::select! {
            _ = sigterm.recv() => {
                break;
            }
            _ = sigint.recv() => {
                break;
            }
            _ = tick.tick() => {
                if ice.is_changed() {
                    serving.stop_all();
                    serving = Serving::new(servers(&ice.servers), Arc::clone(&handler), media.clone());
                    last_sync = tokio::time::Instant::now() - refresh_interval();
                }
                if last_sync.elapsed() >= refresh_interval()
                    && let Some(held) = secrets.known()
                {
                    last_sync = tokio::time::Instant::now();
                    let active: Vec<_> = held.into_values().collect();
                    serving.sync(&active);
                }
            }
        }
    }
    serving.stop_all();
    carriers.close().await;
    0
}

/// The carriers that are open or about to be, whichever settings they were opened under.
struct Carriers {
    secrets: SecretsStore,
    tasks: Mutex<JoinSet<()>>,
    closing: watch::Sender<bool>,
}

impl Carriers {
    fn new(secrets: SecretsStore) -> Self {
        Self {
            secrets,
            tasks: Mutex::default(),
            closing: watch::Sender::new(false),
        }
    }

    /// Carries a peer to the daemon until either ends or `close` is called.
    fn carry(&self, opening: Opening) {
        let secrets = self.secrets.clone();
        let mut closing = self.closing.subscribe();
        let mut tasks = self.tasks.lock().unwrap();
        while tasks.try_join_next().is_some() {}
        tasks.spawn(async move {
            // Waited for though it is to be closed at once: before it is open, there is no way
            // to tell the peer.
            let Some(stream) = opening.await else { return };
            let closed = stream.closed();
            tokio::select! {
                biased;
                _ = closing.wait_for(|closing| *closing) => {}
                () = carry_to_ingress(stream, secrets, "p2p") => {}
            }
            closed.await;
        });
    }

    /// Closes every carrier, and waits for the peers to have been told.
    async fn close(&self) {
        self.closing.send_replace(true);
        let all = async {
            loop {
                // Taken out, since a peer that was just answered may still come.
                let mut tasks = std::mem::take(&mut *self.tasks.lock().unwrap());
                if tasks.is_empty() {
                    return;
                }
                while tasks.join_next().await.is_some() {}
            }
        };
        if tokio::time::timeout(CLOSE_TIMEOUT, all).await.is_err() {
            tracing::warn!("p2p: a peer could not be told that its carrier ended");
        }
    }
}

/// What the releases before `chacha20poly1305` 0.11, `ed25519-dalek` 3 and `sha1` 0.11 made.
#[cfg(test)]
fn vectors() -> serde_json::Value {
    serde_json::from_str(include_str!("../../tests/fixtures/p2p_vectors.json")).unwrap()
}
