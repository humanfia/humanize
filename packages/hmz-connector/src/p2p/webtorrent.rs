//! Public WebTorrent WebSocket trackers signaling medium.

use std::time::Duration;

use anyhow::bail;
use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD as BASE64;
use futures_util::{SinkExt, StreamExt};
use serde_json::{Value, json};
use tokio::task::JoinSet;
use tokio_tungstenite::tungstenite::Message;

use crate::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};

pub const TRACKERS: &[&str] = &[
    "wss://tracker.openwebtorrent.com",
    "wss://tracker.webtorrent.dev",
    "wss://tracker.btorrent.xyz",
    "wss://tracker.files.fm:7073/announce",
];

const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);

pub struct WebTorrent {
    trackers: Vec<String>,
}

impl Default for WebTorrent {
    fn default() -> Self {
        Self {
            trackers: TRACKERS.iter().map(|s| (*s).to_owned()).collect(),
        }
    }
}

impl WebTorrent {
    pub fn new(trackers: Vec<String>) -> Self {
        Self { trackers }
    }
}

fn latin1_20(bytes: &[u8; 20]) -> String {
    bytes.iter().map(|&b| char::from(b)).collect()
}

async fn serve_tracker(url: String, room: [u8; 20], answer: AnswerFn) {
    let info_hash = latin1_20(&room);
    loop {
        let peer_id = latin1_20(&rand::random::<[u8; 20]>());
        let Ok(Ok((ws, _))) =
            tokio::time::timeout(CONNECT_TIMEOUT, tokio_tungstenite::connect_async(&url)).await
        else {
            tokio::time::sleep(Duration::from_secs(5)).await;
            continue;
        };
        let (mut tx, mut rx) = ws.split();
        let announce = json!({
            "action": "announce",
            "info_hash": info_hash,
            "peer_id": peer_id,
            "numwant": 10,
            "uploaded": 0,
            "downloaded": 0,
            "left": 0,
        });
        if tx
            .send(Message::Text(announce.to_string().into()))
            .await
            .is_err()
        {
            tokio::time::sleep(Duration::from_secs(5)).await;
            continue;
        }
        let mut interval = Duration::from_secs(120);
        let mut reannounce = tokio::time::interval(interval);
        reannounce.tick().await;
        loop {
            tokio::select! {
                _ = reannounce.tick() => {
                    if tx.send(Message::Text(announce.to_string().into())).await.is_err() {
                        break;
                    }
                }
                msg = rx.next() => {
                    let Some(Ok(frame)) = msg else { break; };
                    let text = match frame {
                        Message::Text(t) => t.to_string(),
                        Message::Binary(b) => match String::from_utf8(b.to_vec()) {
                            Ok(s) => s,
                            Err(_) => continue,
                        },
                        Message::Close(_) => break,
                        _ => continue,
                    };
                    let Ok(val) = serde_json::from_str::<Value>(&text) else { continue; };
                    if let Some(secs) = val.get("interval").and_then(|v| v.as_u64())
                        && secs > 0
                    {
                        let next = Duration::from_secs(secs.max(10));
                        if next != interval {
                            interval = next;
                            reannounce = tokio::time::interval(interval);
                            reannounce.tick().await;
                        }
                    }
                    let Some(sdp_b64) = val.pointer("/offer/sdp").and_then(|v| v.as_str()) else {
                        continue;
                    };
                    let Some(from_peer) = val.get("peer_id").and_then(|v| v.as_str()) else {
                        continue;
                    };
                    let Some(offer_id) = val.get("offer_id").and_then(|v| v.as_str()) else {
                        continue;
                    };
                    let Ok(blob) = BASE64.decode(sdp_b64) else { continue; };
                    let Some(reply_blob) = answer(blob).await else { continue; };
                    let reply = json!({
                        "action": "announce",
                        "info_hash": info_hash,
                        "peer_id": peer_id,
                        "to_peer_id": from_peer,
                        "offer_id": offer_id,
                        "answer": {
                            "type": "answer",
                            "sdp": BASE64.encode(&reply_blob),
                        },
                    });
                    if tx.send(Message::Text(reply.to_string().into())).await.is_err() {
                        break;
                    }
                }
            }
        }
        tokio::time::sleep(Duration::from_secs(5)).await;
    }
}

async fn ask_tracker(
    url: String,
    room: [u8; 20],
    offer: Vec<u8>,
    opens: OpensFn,
) -> anyhow::Result<Vec<u8>> {
    let info_hash = latin1_20(&room);
    let peer_id = latin1_20(&rand::random::<[u8; 20]>());
    let offer_id = hex::encode(rand::random::<[u8; 10]>());
    let (ws, _) = tokio::time::timeout(CONNECT_TIMEOUT, tokio_tungstenite::connect_async(&url))
        .await
        .map_err(|_| anyhow::anyhow!("{url}: timed out connecting"))??;
    let (mut tx, mut rx) = ws.split();
    let announce = json!({
        "action": "announce",
        "info_hash": info_hash,
        "peer_id": peer_id,
        "numwant": 10,
        "uploaded": 0,
        "downloaded": 0,
        "left": 1,
        "offers": [{
            "offer_id": offer_id,
            "offer": {
                "type": "offer",
                "sdp": BASE64.encode(&offer),
            },
        }],
    });
    tx.send(Message::Text(announce.to_string().into())).await?;

    while let Some(msg) = rx.next().await {
        let frame = msg?;
        let text = match frame {
            Message::Text(t) => t.to_string(),
            Message::Binary(b) => String::from_utf8(b.to_vec()).unwrap_or_default(),
            Message::Close(_) => break,
            _ => continue,
        };
        let Ok(val) = serde_json::from_str::<Value>(&text) else {
            continue;
        };
        if let Some(sdp_b64) = val.pointer("/answer/sdp").and_then(|v| v.as_str())
            && let Ok(blob) = BASE64.decode(sdp_b64)
            && opens(&blob)
        {
            return Ok(blob);
        }
    }
    bail!("{url}: closed without an answer")
}

#[async_trait]
impl Medium for WebTorrent {
    fn name(&self) -> &'static str {
        "webtorrent"
    }

    async fn serve(&self, room: [u8; 20], answer: AnswerFn, _seed: SeedFn) {
        let mut set = JoinSet::new();
        for url in self.trackers.clone() {
            let ans = answer.clone();
            set.spawn(async move {
                serve_tracker(url, room, ans).await;
            });
        }
        while set.join_next().await.is_some() {}
    }

    async fn ask(
        &self,
        room: [u8; 20],
        offer: Vec<u8>,
        _seed: SeedFn,
        opens: OpensFn,
    ) -> anyhow::Result<Vec<u8>> {
        let mut set = JoinSet::new();
        for url in self.trackers.clone() {
            let offer_c = offer.clone();
            let opens_c = opens.clone();
            set.spawn(async move { ask_tracker(url, room, offer_c, opens_c).await });
        }
        let mut errors = Vec::new();
        while let Some(res) = set.join_next().await {
            match res {
                Ok(Ok(blob)) => {
                    set.abort_all();
                    return Ok(blob);
                }
                Ok(Err(e)) => errors.push(e.to_string()),
                Err(e) => errors.push(e.to_string()),
            }
        }
        bail!("No WebTorrent tracker answered ({})", errors.join("; "))
    }
}
