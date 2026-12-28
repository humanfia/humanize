//! Signaling medium trait and built-in 5-medium registry.

use std::future::Future;
use std::pin::Pin;
use std::sync::Arc;

use async_trait::async_trait;

use crate::p2p::ipns::Ipns;
use crate::p2p::mainline::Mainline;
use crate::p2p::mqtt::Mqtt;
use crate::p2p::nostr::Nostr;
use crate::p2p::webtorrent::WebTorrent;

pub type SeedFn = Arc<dyn Fn(&str) -> [u8; 32] + Send + Sync>;
pub type OpensFn = Arc<dyn Fn(&[u8]) -> bool + Send + Sync>;
pub type AnswerFn =
    Arc<dyn Fn(Vec<u8>) -> Pin<Box<dyn Future<Output = Option<Vec<u8>>> + Send>> + Send + Sync>;

#[async_trait]
pub trait Medium: Send + Sync {
    fn name(&self) -> &'static str;

    async fn serve(&self, room: [u8; 20], answer: AnswerFn, seed: SeedFn);

    async fn ask(
        &self,
        room: [u8; 20],
        offer: Vec<u8>,
        seed: SeedFn,
        opens: OpensFn,
    ) -> anyhow::Result<Vec<u8>>;

    /// What keeps an `ask` that goes on trying from being answered, for who waits no longer.
    fn trouble(&self) -> Vec<String> {
        Vec::new()
    }
}

pub fn default_media() -> Vec<Arc<dyn Medium>> {
    vec![
        Arc::new(Mqtt::default()),
        Arc::new(Mainline::default()),
        Arc::new(Ipns::default()),
        Arc::new(WebTorrent::default()),
        Arc::new(Nostr::default()),
    ]
}
