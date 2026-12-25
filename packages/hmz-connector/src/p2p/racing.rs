//! Racing signaling across all 5 media for P2P client dialing and server answering.

use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::{anyhow, bail};
use futures_util::stream;
use tokio::sync::{Mutex, oneshot};
use tokio::task::{JoinHandle, JoinSet};

use crate::net::p2p::{
    IceServer, IceServers, P2pStream, Signal, answer as webrtc_answer, offer as webrtc_offer,
};
use crate::net::secret::Secret;
use crate::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn, default_media};
use crate::p2p::signals::{offer_id, seal, signal};

const MAX_SEEN: usize = 4096;
const CHANNEL_OPEN_TIMEOUT: Duration = Duration::from_secs(30);
const SERVE_REFRESH: Duration = Duration::from_secs(5);

fn current_hour() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
        / 3600
}

fn secret_seed(secret: Secret) -> SeedFn {
    Arc::new(move |purpose: &str| secret.seed(purpose))
}

/// Dials a P2P peer by racing all configured signaling media in the current-hour room.
pub async fn dial(
    secret: Secret,
    ice_servers: Vec<IceServer>,
    media: Option<Vec<Arc<dyn Medium>>>,
    timeout: Duration,
) -> anyhow::Result<P2pStream> {
    let media = media.unwrap_or_else(default_media);
    if media.is_empty() {
        bail!("no signaling media configured");
    }
    let key = secret.signal_key();
    let room = secret.room(current_hour());
    let servers = IceServers::with_setting(ice_servers);

    let (offer_tx, offer_rx) = oneshot::channel::<Signal>();
    let (answer_tx, answer_rx) = oneshot::channel::<Signal>();
    let mut offer_tx = Some(offer_tx);

    let pc_task = tokio::spawn(async move {
        let recv =
            stream::once(async move { answer_rx.await.ok() }).filter_map(|opt| async move { opt });
        webrtc_offer(
            &servers,
            move |sig| {
                if let Some(tx) = offer_tx.take() {
                    let _ = tx.send(sig);
                }
            },
            Box::pin(recv),
        )
        .await
    });

    let offer_sig = tokio::time::timeout(timeout, offer_rx)
        .await
        .map_err(|_| anyhow!("Timed out gathering local WebRTC offer"))?
        .map_err(|_| anyhow!("WebRTC offerer exited before producing an offer"))?;

    let blob = seal(&key, "offer", &offer_sig.sdp, &room);
    let id = offer_id(&blob);
    let seed = secret_seed(secret);
    let opens: OpensFn = Arc::new(move |reply: &[u8]| signal(&key, reply, "answer", &id).is_some());

    let answer_blob = tokio::time::timeout(timeout, async {
        let mut set = JoinSet::new();
        for medium in media {
            let blob_c = blob.clone();
            let seed_c = seed.clone();
            let opens_c = opens.clone();
            set.spawn(async move {
                let name = medium.name();
                let res = medium.ask(room, blob_c, seed_c, opens_c).await;
                (name, res)
            });
        }
        let mut errors = Vec::new();
        while let Some(joined) = set.join_next().await {
            match joined {
                Ok((_, Ok(reply))) => {
                    set.abort_all();
                    return Ok(reply);
                }
                Ok((name, Err(e))) => errors.push(format!("{name}: {e}")),
                Err(e) => errors.push(e.to_string()),
            }
        }
        Err(anyhow!(
            "No signaling medium answered ({})",
            errors.join("; ")
        ))
    })
    .await
    .map_err(|_| {
        anyhow!(
            "Timed out waiting for a P2P answer after {}s",
            timeout.as_secs()
        )
    })??;

    let answer_sdp = signal(&key, &answer_blob, "answer", &id)
        .ok_or_else(|| anyhow!("unsealed P2P answer was invalid"))?;
    let _ = answer_tx.send(Signal::answer(answer_sdp));

    let stream = tokio::time::timeout(timeout, pc_task)
        .await
        .map_err(|_| anyhow!("Timed out opening P2P data channel"))?
        .map_err(|e| anyhow!("WebRTC offerer task failed: {e}"))??;
    Ok(stream)
}

use futures_util::StreamExt as _;

struct SeenSet {
    set: HashSet<[u8; 16]>,
    order: VecDeque<[u8; 16]>,
}

impl SeenSet {
    fn new() -> Self {
        Self {
            set: HashSet::new(),
            order: VecDeque::new(),
        }
    }

    fn insert(&mut self, id: [u8; 16]) -> bool {
        if !self.set.insert(id) {
            return false;
        }
        self.order.push_back(id);
        if self.order.len() > MAX_SEEN
            && let Some(old) = self.order.pop_front()
        {
            self.set.remove(&old);
        }
        true
    }
}

pub type ChannelHandler = Arc<dyn Fn(P2pStream) + Send + Sync>;

/// Watches `hour-1`, `hour`, `hour+1` across all media for each active secret.
pub struct Serving {
    media: Vec<Arc<dyn Medium>>,
    ice_servers: Vec<IceServer>,
    on_channel: ChannelHandler,
    seen: Arc<Mutex<SeenSet>>,
    tasks: HashMap<([u8; 20], u64), Vec<JoinHandle<()>>>,
}

impl Serving {
    pub fn new(
        ice_servers: Vec<IceServer>,
        on_channel: ChannelHandler,
        media: Option<Vec<Arc<dyn Medium>>>,
    ) -> Self {
        Self {
            media: media.unwrap_or_else(default_media),
            ice_servers,
            on_channel,
            seen: Arc::new(Mutex::new(SeenSet::new())),
            tasks: HashMap::new(),
        }
    }

    pub fn sync(&mut self, secrets: &[Secret]) {
        let now_hour = current_hour();
        let hours = [now_hour.saturating_sub(1), now_hour, now_hour + 1];
        let mut desired: HashMap<([u8; 20], u64), Secret> = HashMap::new();
        for secret in secrets {
            for h in hours {
                desired.insert((*secret.raw(), h), secret.clone());
            }
        }

        // Cancel stale tasks.
        self.tasks.retain(|k, handles| {
            if desired.contains_key(k) {
                true
            } else {
                for h in handles.drain(..) {
                    h.abort();
                }
                false
            }
        });

        // Spawn missing tasks.
        for (key_pair, secret) in desired {
            if self.tasks.contains_key(&key_pair) {
                continue;
            }
            let room = secret.room(key_pair.1);
            let slot_k = secret.signal_key();
            let seed = secret_seed(secret);
            let ice = self.ice_servers.clone();
            let seen = Arc::clone(&self.seen);
            let on_channel = Arc::clone(&self.on_channel);

            let answer_fn: AnswerFn = Arc::new(move |blob: Vec<u8>| {
                let ice = ice.clone();
                let seen = Arc::clone(&seen);
                let on_channel = Arc::clone(&on_channel);
                Box::pin(async move {
                    let sdp = signal(&slot_k, &blob, "offer", &room)?;
                    let id = offer_id(&blob);
                    {
                        let mut guard = seen.lock().await;
                        if !guard.insert(id) {
                            return None;
                        }
                    }
                    let servers = IceServers::with_setting(ice);
                    let (ans_tx, ans_rx) = oneshot::channel::<Signal>();
                    let mut ans_tx = Some(ans_tx);
                    let on_ch = Arc::clone(&on_channel);
                    tokio::spawn(async move {
                        let recv = stream::iter([Signal::offer(sdp)]);
                        match tokio::time::timeout(
                            CHANNEL_OPEN_TIMEOUT,
                            webrtc_answer(
                                &servers,
                                move |sig| {
                                    if let Some(tx) = ans_tx.take() {
                                        let _ = tx.send(sig);
                                    }
                                },
                                recv,
                            ),
                        )
                        .await
                        {
                            Ok(Ok(stream)) => on_ch(stream),
                            Ok(Err(why)) => tracing::debug!("p2p: data channel failed: {why}"),
                            Err(_) => tracing::debug!("p2p: data channel timed out"),
                        }
                    });
                    let ans_sig = tokio::time::timeout(CHANNEL_OPEN_TIMEOUT, ans_rx)
                        .await
                        .ok()?
                        .ok()?;
                    Some(seal(&slot_k, "answer", &ans_sig.sdp, &id))
                })
            });

            let mut handles = Vec::with_capacity(self.media.len());
            for medium in &self.media {
                let m = Arc::clone(medium);
                let ans = Arc::clone(&answer_fn);
                let seed_c = Arc::clone(&seed);
                handles.push(tokio::spawn(async move {
                    m.serve(room, ans, seed_c).await;
                }));
            }
            self.tasks.insert(key_pair, handles);
        }
    }

    pub fn stop_all(&mut self) {
        for (_, handles) in self.tasks.drain() {
            for h in handles {
                h.abort();
            }
        }
    }
}

impl Drop for Serving {
    fn drop(&mut self) {
        self.stop_all();
    }
}

pub fn refresh_interval() -> Duration {
    SERVE_REFRESH
}
