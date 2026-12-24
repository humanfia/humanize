//! Shared slot-store signaling (`mainline` and `ipfs` media).

use std::collections::HashSet;
use std::sync::Arc;
use std::time::{Duration, Instant};

use async_trait::async_trait;

use crate::p2p::media::{AnswerFn, OpensFn, SeedFn};
use crate::p2p::signals::offer_id;

pub const WATCH: Duration = Duration::from_secs(10);
pub const POLL: Duration = Duration::from_secs(2);
const WRITE_TRIES: usize = 3;

#[async_trait]
pub trait Board: Send + Sync {
    fn name(&self) -> &'static str;
    async fn write(&self, seed: &SeedFn, slot: &[u8], blob: &[u8]) -> anyhow::Result<()>;
    async fn read(&self, seed: &SeedFn, slot: &[u8]) -> anyhow::Result<Option<Vec<u8>>>;
}

pub async fn serve<B: Board + 'static>(
    board: Arc<B>,
    room: [u8; 20],
    answer: AnswerFn,
    seed: SeedFn,
    interval: Duration,
) {
    let mut seen: HashSet<[u8; 16]> = HashSet::new();
    loop {
        match board.read(&seed, &room).await {
            Ok(Some(offer)) => {
                let id = offer_id(&offer);
                if seen.insert(id) {
                    let board_c = Arc::clone(&board);
                    let answer_c = Arc::clone(&answer);
                    let seed_c = Arc::clone(&seed);
                    tokio::spawn(async move {
                        let Some(blob) = answer_c(offer).await else {
                            return;
                        };
                        for _ in 0..WRITE_TRIES {
                            match board_c.write(&seed_c, &id, &blob).await {
                                Ok(()) => return,
                                Err(why) => {
                                    tracing::info!(
                                        "{}: writing answer failed: {why}",
                                        board_c.name()
                                    );
                                    tokio::time::sleep(interval).await;
                                }
                            }
                        }
                    });
                }
            }
            Ok(None) => {}
            Err(why) => {
                tracing::debug!("{}: reading room failed: {why}", board.name());
            }
        }
        tokio::time::sleep(interval).await;
    }
}

pub async fn ask<B: Board>(
    board: &B,
    room: [u8; 20],
    offer: Vec<u8>,
    seed: SeedFn,
    opens: OpensFn,
    interval: Duration,
) -> anyhow::Result<Vec<u8>> {
    board.write(&seed, &room, &offer).await?;
    let mut written = Instant::now();
    let slot = offer_id(&offer);
    loop {
        if written.elapsed() >= WATCH {
            written = Instant::now();
            if let Err(why) = board.write(&seed, &room, &offer).await {
                tracing::debug!("{}: rewriting offer failed: {why}", board.name());
            }
        }
        match board.read(&seed, &slot).await {
            Ok(Some(reply)) if opens(&reply) => return Ok(reply),
            Ok(_) => {}
            Err(why) => {
                tracing::debug!("{}: reading answer failed: {why}", board.name());
            }
        }
        tokio::time::sleep(interval).await;
    }
}
