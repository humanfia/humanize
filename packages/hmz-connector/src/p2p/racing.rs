//! Racing signaling across all 5 media for P2P client dialing and server answering.

use std::collections::{HashMap, HashSet, VecDeque};
use std::pin::Pin;
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::{anyhow, bail};
use futures_util::stream;
use tokio::sync::{Mutex, oneshot};
use tokio::task::{JoinHandle, JoinSet};

use crate::net::p2p::{
    IceServers, P2pStream, Signal, answer as webrtc_answer, offer as webrtc_offer,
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
    servers: IceServers,
    media: Option<Vec<Arc<dyn Medium>>>,
    timeout: Duration,
) -> anyhow::Result<P2pStream> {
    let media = media.unwrap_or_else(default_media);
    if media.is_empty() {
        bail!("no signaling media configured");
    }
    let key = secret.signal_key();
    let room = secret.room(current_hour());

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

    // Kept outside, since a medium that goes on asking hides what became of the others.
    let mut errors = Vec::new();
    let answered = tokio::time::timeout(timeout, async {
        let mut set = JoinSet::new();
        for medium in &media {
            let medium = Arc::clone(medium);
            let blob_c = blob.clone();
            let seed_c = seed.clone();
            let opens_c = opens.clone();
            set.spawn(async move {
                let name = medium.name();
                let res = medium.ask(room, blob_c, seed_c, opens_c).await;
                (name, res)
            });
        }
        while let Some(joined) = set.join_next().await {
            match joined {
                Ok((_, Ok(reply))) => {
                    set.abort_all();
                    return Some(reply);
                }
                Ok((name, Err(e))) => errors.push(format!("{name}: {e:#}")),
                Err(e) => errors.push(e.to_string()),
            }
        }
        None
    })
    .await;
    let answer_blob = match answered {
        Ok(Some(reply)) => reply,
        Ok(None) => bail!("No signaling medium answered ({})", errors.join("; ")),
        Err(_) => {
            let after = timeout.as_secs();
            for medium in &media {
                let trouble = medium.trouble().into_iter();
                errors.extend(trouble.map(|why| format!("{}: {why}", medium.name())));
            }
            let why = errors.join("; ");
            let why = if why.is_empty() {
                why
            } else {
                format!(" ({why})")
            };
            bail!("Timed out waiting for a P2P answer after {after}s{why}");
        }
    };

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

/// A peer that was answered: its carrier once it is open, or none if it did not open.
pub type Opening = Pin<Box<dyn Future<Output = Option<P2pStream>> + Send>>;

/// Takes each peer as it is answered. It has to be driven for the peer to be answered at all.
pub type ChannelHandler = Arc<dyn Fn(Opening) + Send + Sync>;

/// Watches `hour-1`, `hour`, `hour+1` across all media for each active secret.
pub struct Serving {
    media: Vec<Arc<dyn Medium>>,
    servers: IceServers,
    on_channel: ChannelHandler,
    seen: Arc<Mutex<SeenSet>>,
    tasks: HashMap<([u8; 20], u64), Vec<JoinHandle<()>>>,
}

impl Serving {
    pub fn new(
        servers: IceServers,
        on_channel: ChannelHandler,
        media: Vec<Arc<dyn Medium>>,
    ) -> Self {
        Self {
            media,
            servers,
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
            let servers = self.servers.clone();
            let seen = Arc::clone(&self.seen);
            let on_channel = Arc::clone(&self.on_channel);

            let answer_fn: AnswerFn = Arc::new(move |blob: Vec<u8>| {
                let servers = servers.clone();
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
                    let (ans_tx, ans_rx) = oneshot::channel::<Signal>();
                    let mut ans_tx = Some(ans_tx);
                    on_channel(Box::pin(async move {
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
                            Ok(Ok(stream)) => return Some(stream),
                            Ok(Err(why)) => tracing::debug!("p2p: data channel failed: {why}"),
                            Err(_) => tracing::debug!("p2p: data channel timed out"),
                        }
                        None
                    }));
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
