//! Public Nostr relays signaling medium (NIP-01 ephemeral kind 29333, BIP-340 Schnorr).

use std::collections::{BTreeMap, VecDeque};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::Context as _;
use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD as BASE64;
use bytes::Bytes;
use futures_util::{SinkExt, StreamExt};
use k256::schnorr::{Signature, SigningKey, VerifyingKey};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::sync::broadcast;
use tokio::task::JoinSet;
use tokio::time::Instant;
use tokio_tungstenite::tungstenite::Message;

use crate::p2p::dialing::{dialed, dialed_at_last};
use crate::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};

pub const RELAYS: &[&str] = &[
    "wss://relay.damus.io",
    "wss://nos.lol",
    "wss://relay.primal.net",
    "wss://nostr.mom",
    "wss://relay.snort.social",
    "wss://offchain.pub",
    "wss://relay.nostr.net",
    "wss://relay.nos.social",
    "wss://relay.coinos.io",
];

pub const KIND: u64 = 29333;

/// How long until what may have been lost is said again, and until a relay that went is dialed.
const AGAIN_AFTER: Duration = Duration::from_secs(5);
/// How often a relay that is listened to is asked whether it is there, which it has as long to
/// answer: a connection that died without a word says nothing of it, here or ever.
const PINGS: Duration = Duration::from_secs(20);
/// How many answers stand.
const STANDING: usize = 16;

pub struct Nostr {
    relays: Vec<String>,
    /// What became of each relay last, by its URL.
    trouble: Arc<Mutex<BTreeMap<String, String>>>,
}

impl Default for Nostr {
    fn default() -> Self {
        Self::new(RELAYS.iter().map(|s| (*s).to_owned()).collect())
    }
}

impl Nostr {
    pub fn new(relays: Vec<String>) -> Self {
        Self {
            relays,
            trouble: Arc::default(),
        }
    }
}

fn signing_key(seed: &SeedFn) -> SigningKey {
    let raw = seed("nostr");
    SigningKey::from_slice(&raw).unwrap_or_else(|_| {
        let hashed = Sha256::digest(raw);
        SigningKey::from_slice(&hashed).expect("valid secp256k1 key")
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
    let vk = VerifyingKey::from_slice(&pk_bytes).ok()?;
    let sig_bytes = hex::decode(sig_hex).ok()?;
    let sig = Signature::try_from(sig_bytes.as_slice()).ok()?;
    vk.verify_raw(&digest, &sig).ok()?;

    let blob = BASE64.decode(content).ok()?;
    Some((id.to_owned(), blob))
}

/// The event a frame of a relay tells of, as one signed by this room's key.
fn told(frame: Message, pubkey: &str) -> Option<(String, Vec<u8>)> {
    let text = match frame {
        Message::Text(text) => text.to_string(),
        Message::Binary(bytes) => String::from_utf8(bytes.to_vec()).ok()?,
        _ => return None,
    };
    let Ok(Value::Array(said)) = serde_json::from_str::<Value>(&text) else {
        return None;
    };
    if said.len() < 3 || said[0] != "EVENT" {
        return None;
    }
    verify_event(&said[2], pubkey)
}

/// The latest answers of a room. No relay keeps one, and one that drops this end as it answers, or
/// the peer, would lose it: each is said to every relay, and again to each that is come back to.
struct Standing {
    latest: Mutex<VecDeque<String>>,
    says: broadcast::Sender<String>,
}

impl Standing {
    fn new() -> Self {
        Self {
            latest: Mutex::default(),
            says: broadcast::Sender::new(STANDING),
        }
    }

    fn say(&self, event: String) {
        let mut latest = self.latest.lock().unwrap();
        if latest.len() == STANDING {
            latest.pop_front();
        }
        latest.push_back(event.clone());
        // Nobody hears it where no relay is there: it stands until one is.
        let _ = self.says.send(event);
    }

    /// The latest, and what tells of each after them.
    fn heard(&self) -> (Vec<String>, broadcast::Receiver<String>) {
        let latest = self.latest.lock().unwrap();
        (latest.iter().cloned().collect(), self.says.subscribe())
    }
}

async fn serve_relay(
    url: String,
    room: [u8; 20],
    answer: AnswerFn,
    seed: SeedFn,
    standing: Arc<Standing>,
) {
    let key = signing_key(&seed);
    let pubkey = hex::encode(key.verifying_key().to_bytes());
    let tag = hex::encode(room);
    // Kept as the relay is lost: what is being answered is said by the others.
    let mut answering = JoinSet::new();
    loop {
        let mut socket = dialed_at_last(&url).await;
        let sub_id = hex::encode(rand::random::<[u8; 8]>());
        let req = json!(["REQ", sub_id, {"kinds": [KIND], "#t": [tag]}]);
        let (latest, mut says) = standing.heard();
        let mut sent = socket.send(Message::text(req.to_string())).await;
        for event in latest {
            if sent.is_ok() {
                sent = socket.send(Message::text(event)).await;
            }
        }
        let mut pings = tokio::time::interval_at(Instant::now() + PINGS, PINGS);
        let mut is_asked = false;
        while sent.is_ok() {
            tokio::select! {
                frame = socket.next() => {
                    let Some(Ok(frame)) = frame else { break };
                    // Whatever it says, it is there.
                    is_asked = false;
                    let Some((event_id, blob)) = told(frame, &pubkey) else {
                        continue;
                    };
                    while answering.try_join_next().is_some() {}
                    let (answer, standing) = (answer.clone(), Arc::clone(&standing));
                    let (key, tags) = (key.clone(), json!([["t", tag], ["e", event_id]]));
                    answering.spawn(async move {
                        if let Some(reply) = answer(blob).await {
                            let event = build_event(&key, tags, &BASE64.encode(&reply));
                            standing.say(json!(["EVENT", event]).to_string());
                        }
                    });
                }
                _ = pings.tick() => {
                    if is_asked {
                        break;
                    }
                    is_asked = true;
                    sent = socket.send(Message::Ping(Bytes::new())).await;
                }
                event = says.recv() => match event {
                    Ok(event) => sent = socket.send(Message::text(event)).await,
                    // Too far behind: it comes back to the latest.
                    Err(_) => break,
                },
            }
        }
        tokio::time::sleep(AGAIN_AFTER).await;
    }
}

/// Offers by one relay until it is answered: again and again, since the machine may not be
/// listening yet, or the relay go away meanwhile. What goes wrong is told beside.
async fn ask_relay(
    url: &str,
    room: [u8; 20],
    offer: Vec<u8>,
    seed: SeedFn,
    opens: OpensFn,
    wrong: impl Fn(String),
) -> Vec<u8> {
    let key = signing_key(&seed);
    let pubkey = hex::encode(key.verifying_key().to_bytes());
    let tag = hex::encode(room);
    // One event however often it is said, which a machine answers once.
    let offer = build_event(&key, json!([["t", tag]]), &BASE64.encode(&offer));
    let sub_id = hex::encode(rand::random::<[u8; 8]>());
    let req = json!(["REQ", sub_id, {"kinds": [KIND], "#t": [tag], "#e": [offer["id"]]}]);
    let (req, offer) = (req.to_string(), json!(["EVENT", offer]).to_string());
    loop {
        let asked = async {
            let mut socket = dialed(url).await?;
            socket.send(Message::text(req.as_str())).await?;
            let mut again = tokio::time::interval(AGAIN_AFTER);
            loop {
                tokio::select! {
                    _ = again.tick() => socket.send(Message::text(offer.as_str())).await?,
                    frame = socket.next() => {
                        let frame = frame.context("closed without an answer")??;
                        if let Some((_, blob)) = told(frame, &pubkey)
                            && opens(&blob)
                        {
                            return anyhow::Ok(blob);
                        }
                    }
                }
            }
        };
        match asked.await {
            Ok(blob) => return blob,
            Err(why) => wrong(format!("{url}: {why:#}")),
        }
        tokio::time::sleep(AGAIN_AFTER).await;
    }
}

#[async_trait]
impl Medium for Nostr {
    fn name(&self) -> &'static str {
        "nostr"
    }

    async fn serve(&self, room: [u8; 20], answer: AnswerFn, seed: SeedFn) {
        let mut set = JoinSet::new();
        let standing = Arc::new(Standing::new());
        for url in self.relays.clone() {
            let (answer, seed) = (answer.clone(), seed.clone());
            set.spawn(serve_relay(url, room, answer, seed, Arc::clone(&standing)));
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
            let (offer, seed, opens) = (offer.clone(), seed.clone(), opens.clone());
            let trouble = Arc::clone(&self.trouble);
            set.spawn(async move {
                let wrong = |why| drop(trouble.lock().unwrap().insert(url.clone(), why));
                ask_relay(&url, room, offer, seed, opens, wrong).await
            });
        }
        let first = set.join_next().await.context("no Nostr relay is named")?;
        Ok(first?)
    }

    fn trouble(&self) -> Vec<String> {
        self.trouble.lock().unwrap().values().cloned().collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Signed by the `k256` 0.13 of the releases before this, each by the key of a seed: the
    /// second is of a seed that is no key itself.
    const SIGNED: [([u8; 32], &str); 2] = [
        (
            [7; 32],
            r#"{"content":"aGVsbG8=","created_at":1798463990,"id":"5d782cdcc3f4c7514c5a7b57a6429254b933ef4b6f9611dd71c1ac1a1525aad9","kind":29333,"pubkey":"989c0b76cb563971fdc9bef31ec06c3560f3249d6ee9e5d83c57625596e05f6f","sig":"b5146caa6a025e8aa5e400ef05bf329fd2263f02b460dacb6e8b8147c274acf1e9135dafec69518153840d2aee8782477044493bbd0f0c07a94d42ee2773b5ba","tags":[["x","00ff"]]}"#,
        ),
        (
            [0xff; 32],
            r#"{"content":"aGVsbG8=","created_at":1798463990,"id":"6106c241d44044f5d08639f76a5e06266d7dd40b290b815b545f02507c63f26d","kind":29333,"pubkey":"d7546508bc40c907f4a0e2de2c086cf2160c5112ec2f19ae35925cfedf020446","sig":"a6fd285cd6a9c6938c664d801805b4eff72563ff99b0615fe1006f4da5f7a2c045adfa784751c991bdb598fde6495e99e99e9869c6b863caa7abe5bf80666bfd","tags":[["x","00ff"]]}"#,
        ),
    ];

    #[test]
    fn what_an_earlier_release_signed_is_of_the_same_key_and_holds() {
        for (seed, event) in SIGNED {
            let key = signing_key(&(Arc::new(move |_: &str| seed) as SeedFn));
            let pubkey = hex::encode(key.verifying_key().to_bytes());
            let event: Value = serde_json::from_str(event).unwrap();
            assert_eq!(event["pubkey"], pubkey.as_str());
            let (id, blob) = verify_event(&event, &pubkey).expect("signed by the room's key");
            assert_eq!(
                (id.as_str().into(), blob.as_slice()),
                (event["id"].clone(), &b"hello"[..])
            );
            let mut other = event.clone();
            let signed = event["sig"].as_str().unwrap();
            let first = if signed.starts_with('0') { "1" } else { "0" };
            other["sig"] = format!("{first}{}", &signed[1..]).into();
            assert_eq!(verify_event(&other, &pubkey), None);
        }
    }

    /// Whoever hears an event of the room can send one like it, its signature cut short.
    #[test]
    fn a_signature_of_any_other_length_is_of_nobody() {
        let (_, event) = SIGNED[0];
        let event: Value = serde_json::from_str(event).unwrap();
        let pubkey = event["pubkey"].as_str().unwrap();
        for length in (0..64).chain([65, 96, 128]) {
            let mut cut = event.clone();
            cut["sig"] = "00".repeat(length).into();
            assert_eq!(verify_event(&cut, pubkey), None, "{length} bytes");
        }
    }
}
