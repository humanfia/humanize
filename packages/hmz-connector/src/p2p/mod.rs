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

use std::sync::Arc;
use std::time::Duration;

use tokio::signal::unix::{SignalKind, signal as unix_signal};

use crate::ingress::carry_to_ingress;
use crate::p2p::racing::{ChannelHandler, Serving, refresh_interval};
use crate::secrets::SecretsStore;
use crate::settings;

pub async fn run() -> i32 {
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

    let mut current_stamp = settings::settings_stamp();
    let mut ice = settings::read_ice_servers();

    let make_handler = || -> ChannelHandler {
        let store = secrets.clone();
        Arc::new(move |stream| {
            let s = store.clone();
            tokio::spawn(async move {
                carry_to_ingress(stream, s, "p2p").await;
            });
        })
    };

    let mut serving = Serving::new(ice.clone(), make_handler(), None);
    let mut tick = tokio::time::interval(Duration::from_millis(500));
    let mut last_sync = tokio::time::Instant::now() - refresh_interval();

    loop {
        tokio::select! {
            _ = sigterm.recv() => {
                serving.stop_all();
                return 0;
            }
            _ = sigint.recv() => {
                serving.stop_all();
                return 0;
            }
            _ = tick.tick() => {
                let new_stamp = settings::settings_stamp();
                if new_stamp != current_stamp {
                    current_stamp = new_stamp;
                    let next_ice = settings::read_ice_servers();
                    if next_ice != ice {
                        ice = next_ice;
                        serving.stop_all();
                        serving = Serving::new(ice.clone(), make_handler(), None);
                        last_sync = tokio::time::Instant::now() - refresh_interval();
                    }
                }
                if last_sync.elapsed() >= refresh_interval() {
                    last_sync = tokio::time::Instant::now();
                    let active: Vec<_> = secrets.all().into_values().collect();
                    serving.sync(&active);
                }
            }
        }
    }
}
