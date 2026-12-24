//! Public Nostr relays signaling medium (NIP-01 ephemeral kind 29333, BIP-340 Schnorr).

use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::bail;
use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD as BASE64;
use futures_util::{SinkExt, StreamExt};
use k256::schnorr::{Signature, SigningKey, VerifyingKey};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::task::JoinSet;
use tokio_tungstenite::tungstenite::Message;

use crate::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};

pub const RELAYS: &[&str] = &[
    "wss://relay.damus.io",
    "wss://nos.lol",
    "wss://relay.primal.net",
    "wss://relay.nostr.band",
    "wss://nostr.mom",
    "wss://relay.snort.social",
    "wss://nostr.bitcoiner.social",
    "wss://purplepag.es",
    "wss://offchain.pub",
];

pub const KIND: u64 = 29333;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);

pub struct Nostr {
    relays: Vec<String>,
}

impl Default for Nostr {
    fn default() -> Self {
        Self {
            relays: RELAYS.iter().map(|s| (*s).to_owned()).collect(),
        }
    }
}

impl Nostr {
    pub fn new(relays: Vec<String>) -> Self {
        Self { relays }
    }
}

fn signing_key(seed: &SeedFn) -> SigningKey {
    let raw = seed("nostr");
    SigningKey::from_bytes(&raw).unwrap_or_else(|_| {
        let hashed = Sha256::digest(raw);
        SigningKey::from_bytes(&hashed).expect("valid secp256k1 key")
    })
}

fn build_event(key: &SigningKey, tags: Value, content: &str) -> Value {
    let pubkey = hex::encode(key.verifying_key().to_bytes());
    let created_at = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    let canonical = json!([0, pubkey, created_at, KIND, tags, content]);
    let digest = Sha256::digest(canonical.to_string().as_bytes());
    let id = hex::encode(digest);
    let aux: [u8; 32] = rand::random();
    let sig = key
        .sign_raw(&digest, &aux)
        .expect("BIP-340 Schnorr signing");
    json!({
        "id": id,
        "pubkey": pubkey,
        "created_at": created_at,
        "kind": KIND,
        "tags": tags,
        "content": content,
        "sig": hex::encode(sig.to_bytes()),
    })
}

fn verify_event(event: &Value, expected_pubkey: &str) -> Option<(String, Vec<u8>)> {
    let pubkey = event.get("pubkey")?.as_str()?;
    if pubkey != expected_pubkey {
        return None;
    }
    let kind = event.get("kind")?.as_u64()?;
    if kind != KIND {
        return None;
    }
    let id = event.get("id")?.as_str()?;
    let created_at = event.get("created_at")?.as_u64()?;
    let tags = event.get("tags")?;
    let content = event.get("content")?.as_str()?;
    let sig_hex = event.get("sig")?.as_str()?;

    let canonical = json!([0, pubkey, created_at, kind, tags, content]);
    let digest = Sha256::digest(canonical.to_string().as_bytes());
    if hex::encode(digest) != id {
        return None;
    }
    let pk_bytes = hex::decode(pubkey).ok()?;
    let vk = VerifyingKey::from_bytes(&pk_bytes).ok()?;
    let sig_bytes = hex::decode(sig_hex).ok()?;
    let sig = Signature::try_from(sig_bytes.as_slice()).ok()?;
    vk.verify_raw(&digest, &sig).ok()?;

    let blob = BASE64.decode(content).ok()?;
    Some((id.to_owned(), blob))
}

async fn serve_relay(url: String, room: [u8; 20], answer: AnswerFn, seed: SeedFn) {
    let key = signing_key(&seed);
    let pubkey = hex::encode(key.verifying_key().to_bytes());
    let tag = hex::encode(room);
    loop {
        let Ok(Ok((ws, _))) =
            tokio::time::timeout(CONNECT_TIMEOUT, tokio_tungstenite::connect_async(&url)).await
        else {
            tokio::time::sleep(Duration::from_secs(5)).await;
            continue;
        };
        let (mut tx, mut rx) = ws.split();
        let sub_id = hex::encode(rand::random::<[u8; 8]>());
        let req = json!(["REQ", sub_id, {"kinds": [KIND], "#t": [tag]}]);
        if tx
            .send(Message::Text(req.to_string().into()))
            .await
            .is_err()
        {
            tokio::time::sleep(Duration::from_secs(5)).await;
            continue;
        }
        while let Some(Ok(frame)) = rx.next().await {
            let text = match frame {
                Message::Text(t) => t.to_string(),
                Message::Binary(b) => String::from_utf8(b.to_vec()).unwrap_or_default(),
                Message::Close(_) => break,
                _ => continue,
            };
            let Ok(Value::Array(arr)) = serde_json::from_str::<Value>(&text) else {
                continue;
            };
            if arr.first().and_then(|v| v.as_str()) != Some("EVENT") || arr.len() < 3 {
                continue;
            }
            let Some((event_id, blob)) = verify_event(&arr[2], &pubkey) else {
                continue;
            };
            let Some(reply_blob) = answer(blob).await else {
                continue;
            };
            let reply_event = build_event(
                &key,
                json!([["t", tag], ["e", event_id]]),
                &BASE64.encode(&reply_blob),
            );
            let msg = json!(["EVENT", reply_event]);
            if tx
                .send(Message::Text(msg.to_string().into()))
                .await
                .is_err()
            {
                break;
            }
        }
        tokio::time::sleep(Duration::from_secs(5)).await;
    }
}

async fn ask_relay(
    url: String,
    room: [u8; 20],
    offer: Vec<u8>,
    seed: SeedFn,
    opens: OpensFn,
) -> anyhow::Result<Vec<u8>> {
    let key = signing_key(&seed);
    let pubkey = hex::encode(key.verifying_key().to_bytes());
    let tag = hex::encode(room);
    let (ws, _) = tokio::time::timeout(CONNECT_TIMEOUT, tokio_tungstenite::connect_async(&url))
        .await
        .map_err(|_| anyhow::anyhow!("{url}: timed out connecting"))??;
    let (mut tx, mut rx) = ws.split();
    let offer_event = build_event(&key, json!([["t", tag]]), &BASE64.encode(&offer));
    let offer_event_id = offer_event["id"].as_str().unwrap_or_default().to_owned();
    let sub_id = hex::encode(rand::random::<[u8; 8]>());
    let req = json!(["REQ", sub_id, {"kinds": [KIND], "#t": [tag], "#e": [offer_event_id]}]);
    tx.send(Message::Text(req.to_string().into())).await?;
    let publish = json!(["EVENT", offer_event]);
    tx.send(Message::Text(publish.to_string().into())).await?;

    while let Some(msg) = rx.next().await {
        let frame = msg?;
        let text = match frame {
            Message::Text(t) => t.to_string(),
            Message::Binary(b) => String::from_utf8(b.to_vec()).unwrap_or_default(),
            Message::Close(_) => break,
            _ => continue,
        };
        let Ok(Value::Array(arr)) = serde_json::from_str::<Value>(&text) else {
            continue;
        };
        if arr.first().and_then(|v| v.as_str()) != Some("EVENT") || arr.len() < 3 {
            continue;
        }
        if let Some((_, blob)) = verify_event(&arr[2], &pubkey)
            && opens(&blob)
        {
            return Ok(blob);
        }
    }
    bail!("{url}: closed without an answer")
}

#[async_trait]
impl Medium for Nostr {
    fn name(&self) -> &'static str {
        "nostr"
    }

    async fn serve(&self, room: [u8; 20], answer: AnswerFn, seed: SeedFn) {
        let mut set = JoinSet::new();
        for url in self.relays.clone() {
            let ans = answer.clone();
            let seed_c = seed.clone();
            set.spawn(async move {
                serve_relay(url, room, ans, seed_c).await;
            });
        }
        while set.join_next().await.is_some() {}
    }

    async fn ask(
        &self,
        room: [u8; 20],
        offer: Vec<u8>,
        seed: SeedFn,
        opens: OpensFn,
    ) -> anyhow::Result<Vec<u8>> {
        let mut set = JoinSet::new();
        for url in self.relays.clone() {
            let offer_c = offer.clone();
            let seed_c = seed.clone();
            let opens_c = opens.clone();
            set.spawn(async move { ask_relay(url, room, offer_c, seed_c, opens_c).await });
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
        bail!("No Nostr relay answered ({})", errors.join("; "))
    }
}
