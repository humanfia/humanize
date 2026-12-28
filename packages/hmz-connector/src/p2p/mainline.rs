//! BitTorrent Mainline DHT BEP 44 mutable items over UDP KRPC (`ro=1`).

use std::collections::{BTreeMap, HashMap, HashSet};
use std::net::{Ipv4Addr, SocketAddr, SocketAddrV4};
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::bail;
use async_trait::async_trait;
use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use sha1::{Digest as _, Sha1};
use tokio::net::UdpSocket;

use crate::p2p::board::{self, Board};
use crate::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};

pub const BOOTSTRAP: &[(&str, u16)] = &[
    ("router.bittorrent.com", 6881),
    ("dht.transmissionbt.com", 6881),
    ("router.utorrent.com", 6881),
    ("dht.libtorrent.org", 25401),
];

pub const LONGEST: usize = 1000;
const K: usize = 8;
const ALPHA: usize = 8;
const ROUNDS: usize = 16;
const QUERY_TIMEOUT: Duration = Duration::from_secs(2);

pub struct Mainline {
    bootstrap: Vec<(String, u16)>,
    id: [u8; 20],
}

impl Default for Mainline {
    fn default() -> Self {
        Self {
            bootstrap: BOOTSTRAP
                .iter()
                .map(|(h, p)| ((*h).to_owned(), *p))
                .collect(),
            id: rand::random(),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum BVal {
    Int(i64),
    Bytes(Vec<u8>),
    List(Vec<BVal>),
    Dict(BTreeMap<Vec<u8>, BVal>),
}

fn bencode(val: &BVal, out: &mut Vec<u8>) {
    match val {
        BVal::Int(n) => {
            out.push(b'i');
            out.extend_from_slice(n.to_string().as_bytes());
            out.push(b'e');
        }
        BVal::Bytes(b) => {
            out.extend_from_slice(b.len().to_string().as_bytes());
            out.push(b':');
            out.extend_from_slice(b);
        }
        BVal::List(items) => {
            out.push(b'l');
            for item in items {
                bencode(item, out);
            }
            out.push(b'e');
        }
        BVal::Dict(map) => {
            out.push(b'd');
            for (k, v) in map {
                bencode(&BVal::Bytes(k.clone()), out);
                bencode(v, out);
            }
            out.push(b'e');
        }
    }
}

fn bencode_vec(val: &BVal) -> Vec<u8> {
    let mut out = Vec::new();
    bencode(val, &mut out);
    out
}

fn bdecode(input: &[u8]) -> Option<BVal> {
    fn parse(input: &[u8], pos: &mut usize) -> Option<BVal> {
        let b = *input.get(*pos)?;
        match b {
            b'i' => {
                *pos += 1;
                let start = *pos;
                while *input.get(*pos)? != b'e' {
                    *pos += 1;
                }
                let s = std::str::from_utf8(&input[start..*pos]).ok()?;
                *pos += 1;
                Some(BVal::Int(s.parse().ok()?))
            }
            b'l' => {
                *pos += 1;
                let mut list = Vec::new();
                while *input.get(*pos)? != b'e' {
                    list.push(parse(input, pos)?);
                }
                *pos += 1;
                Some(BVal::List(list))
            }
            b'd' => {
                *pos += 1;
                let mut map = BTreeMap::new();
                while *input.get(*pos)? != b'e' {
                    let BVal::Bytes(k) = parse(input, pos)? else {
                        return None;
                    };
                    let v = parse(input, pos)?;
                    map.insert(k, v);
                }
                *pos += 1;
                Some(BVal::Dict(map))
            }
            b'0'..=b'9' => {
                let start = *pos;
                while *input.get(*pos)? != b':' {
                    *pos += 1;
                }
                let len: usize = std::str::from_utf8(&input[start..*pos])
                    .ok()?
                    .parse()
                    .ok()?;
                *pos += 1;
                if *pos + len > input.len() {
                    return None;
                }
                let bytes = input[*pos..*pos + len].to_vec();
                *pos += len;
                Some(BVal::Bytes(bytes))
            }
            _ => None,
        }
    }
    let mut pos = 0;
    parse(input, &mut pos)
}

fn signed_payload(salt: &[u8], seq: i64, value: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    if !salt.is_empty() {
        out.extend_from_slice(b"4:salt");
        bencode(&BVal::Bytes(salt.to_vec()), &mut out);
    }
    out.extend_from_slice(format!("3:seqi{seq}e1:v").as_bytes());
    bencode(&BVal::Bytes(value.to_vec()), &mut out);
    out
}

fn target_hash(k: &[u8; 32], salt: &[u8]) -> [u8; 20] {
    let mut h = Sha1::new();
    h.update(k);
    h.update(salt);
    let digest = h.finalize();
    let mut out = [0u8; 20];
    out.copy_from_slice(&digest);
    out
}

fn xor_distance(a: &[u8; 20], b: &[u8; 20]) -> [u8; 20] {
    let mut out = [0u8; 20];
    for i in 0..20 {
        out[i] = a[i] ^ b[i];
    }
    out
}

async fn krpc_query(
    sock: &UdpSocket,
    addr: SocketAddr,
    method: &[u8],
    args: BTreeMap<Vec<u8>, BVal>,
) -> Option<BTreeMap<Vec<u8>, BVal>> {
    let tx: [u8; 4] = rand::random();
    let mut msg = BTreeMap::new();
    msg.insert(b"t".to_vec(), BVal::Bytes(tx.to_vec()));
    msg.insert(b"y".to_vec(), BVal::Bytes(b"q".to_vec()));
    msg.insert(b"q".to_vec(), BVal::Bytes(method.to_vec()));
    msg.insert(b"a".to_vec(), BVal::Dict(args));
    msg.insert(b"ro".to_vec(), BVal::Int(1));
    let wire = bencode_vec(&BVal::Dict(msg));
    sock.send_to(&wire, addr).await.ok()?;

    let mut buf = vec![0u8; 4096];
    let deadline = tokio::time::Instant::now() + QUERY_TIMEOUT;
    loop {
        let rem = deadline.saturating_duration_since(tokio::time::Instant::now());
        if rem.is_zero() {
            return None;
        }
        let (n, _) = tokio::time::timeout(rem, sock.recv_from(&mut buf))
            .await
            .ok()?
            .ok()?;
        let Some(BVal::Dict(resp)) = bdecode(&buf[..n]) else {
            continue;
        };
        if resp.get(b"t".as_slice()) != Some(&BVal::Bytes(tx.to_vec())) {
            continue;
        }
        if resp.get(b"y".as_slice()) != Some(&BVal::Bytes(b"r".to_vec())) {
            return None;
        }
        if let Some(BVal::Dict(r)) = resp.get(b"r".as_slice()) {
            return Some(r.clone());
        }
        return None;
    }
}

impl Mainline {
    async fn lookup(&self, target: [u8; 20]) -> Vec<(SocketAddr, BTreeMap<Vec<u8>, BVal>)> {
        let mut known: HashMap<SocketAddr, [u8; 20]> = HashMap::new();
        for (host, port) in &self.bootstrap {
            if let Ok(addrs) = tokio::net::lookup_host((host.as_str(), *port)).await {
                for a in addrs {
                    if a.is_ipv4() {
                        known.insert(a, [0xff; 20]);
                        break;
                    }
                }
            }
        }
        let mut asked: HashSet<SocketAddr> = HashSet::new();
        let mut answered: HashMap<SocketAddr, BTreeMap<Vec<u8>, BVal>> = HashMap::new();

        for _ in 0..ROUNDS {
            let mut candidates: Vec<([u8; 20], SocketAddr)> = known
                .iter()
                .filter(|(a, _)| !asked.contains(a) || answered.contains_key(a))
                .map(|(a, d)| (*d, *a))
                .collect();
            candidates.sort_by_key(|(d, _)| *d);
            let todo: Vec<SocketAddr> = candidates
                .into_iter()
                .take(K)
                .map(|(_, a)| a)
                .filter(|a| !asked.contains(a))
                .take(ALPHA)
                .collect();
            if todo.is_empty() {
                break;
            }
            for a in &todo {
                asked.insert(*a);
            }
            let mut handles = Vec::new();
            for addr in todo {
                let id = self.id;
                handles.push(tokio::spawn(async move {
                    let sock = UdpSocket::bind("0.0.0.0:0").await.ok()?;
                    let mut args = BTreeMap::new();
                    args.insert(b"id".to_vec(), BVal::Bytes(id.to_vec()));
                    args.insert(b"target".to_vec(), BVal::Bytes(target.to_vec()));
                    let r = krpc_query(&sock, addr, b"get", args).await?;
                    Some((addr, r))
                }));
            }
            for h in handles {
                if let Ok(Some((addr, r))) = h.await {
                    if let Some(BVal::Bytes(nodes)) = r.get(b"nodes".as_slice()) {
                        for chunk in nodes.as_chunks::<26>().0 {
                            let mut nid = [0u8; 20];
                            nid.copy_from_slice(&chunk[..20]);
                            let ip = Ipv4Addr::new(chunk[20], chunk[21], chunk[22], chunk[23]);
                            let port = u16::from_be_bytes([chunk[24], chunk[25]]);
                            if port > 0 {
                                known
                                    .entry(SocketAddr::V4(SocketAddrV4::new(ip, port)))
                                    .or_insert_with(|| xor_distance(&nid, &target));
                            }
                        }
                    }
                    if let Some(BVal::Bytes(rid)) = r.get(b"id".as_slice())
                        && rid.len() == 20
                    {
                        let mut nid = [0u8; 20];
                        nid.copy_from_slice(rid);
                        known.insert(addr, xor_distance(&nid, &target));
                    }
                    answered.insert(addr, r);
                }
            }
        }

        let mut nearest: Vec<(SocketAddr, BTreeMap<Vec<u8>, BVal>)> =
            answered.into_iter().collect();
        nearest.sort_by_key(|(a, _)| known.get(a).copied().unwrap_or([0xff; 20]));
        nearest.truncate(K);
        nearest
    }
}

#[async_trait]
impl Board for Mainline {
    fn name(&self) -> &'static str {
        "mainline"
    }

    async fn write(&self, seed: &SeedFn, slot: &[u8], blob: &[u8]) -> anyhow::Result<()> {
        if bencode_vec(&BVal::Bytes(blob.to_vec())).len() > LONGEST {
            bail!(
                "a blob of {} bytes does not fit in a BEP 44 mutable item",
                blob.len()
            );
        }
        let key = SigningKey::from_bytes(&seed("dht"));
        let k = key.verifying_key().to_bytes();
        let seq = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis() as i64;
        let sig = key.sign(&signed_payload(slot, seq, blob)).to_bytes();
        let found = self.lookup(target_hash(&k, slot)).await;

        let mut stored = 0usize;
        let mut handles = Vec::new();
        for (addr, r) in found {
            let Some(BVal::Bytes(token)) = r.get(b"token".as_slice()).cloned() else {
                continue;
            };
            let id = self.id;
            let salt = slot.to_vec();
            let val = blob.to_vec();
            handles.push(tokio::spawn(async move {
                let Ok(sock) = UdpSocket::bind("0.0.0.0:0").await else {
                    return false;
                };
                let mut args = BTreeMap::new();
                args.insert(b"id".to_vec(), BVal::Bytes(id.to_vec()));
                args.insert(b"token".to_vec(), BVal::Bytes(token));
                args.insert(b"k".to_vec(), BVal::Bytes(k.to_vec()));
                args.insert(b"salt".to_vec(), BVal::Bytes(salt));
                args.insert(b"seq".to_vec(), BVal::Int(seq));
                args.insert(b"sig".to_vec(), BVal::Bytes(sig.to_vec()));
                args.insert(b"v".to_vec(), BVal::Bytes(val));
                krpc_query(&sock, addr, b"put", args).await.is_some()
            }));
        }
        for h in handles {
            if matches!(h.await, Ok(true)) {
                stored += 1;
            }
        }
        if stored == 0 {
            bail!("no DHT node stored {}", hex::encode(slot));
        }
        Ok(())
    }

    async fn read(&self, seed: &SeedFn, slot: &[u8]) -> anyhow::Result<Option<Vec<u8>>> {
        let key = SigningKey::from_bytes(&seed("dht"));
        let vk = key.verifying_key();
        let k = vk.to_bytes();
        let found = self.lookup(target_hash(&k, slot)).await;
        let mut best: Option<(i64, Vec<u8>)> = None;
        for (_, r) in found {
            let (Some(BVal::Int(seq)), Some(BVal::Bytes(val)), Some(BVal::Bytes(sig_bytes))) = (
                r.get(b"seq".as_slice()),
                r.get(b"v".as_slice()),
                r.get(b"sig".as_slice()),
            ) else {
                continue;
            };
            if r.get(b"k".as_slice()) != Some(&BVal::Bytes(k.to_vec())) {
                continue;
            }
            let Ok(sig_arr) = <[u8; 64]>::try_from(sig_bytes.as_slice()) else {
                continue;
            };
            let sig = Signature::from_bytes(&sig_arr);
            if VerifyingKey::from_bytes(&k)
                .ok()
                .is_some_and(|v| v.verify(&signed_payload(slot, *seq, val), &sig).is_ok())
                && best.as_ref().is_none_or(|(bseq, _)| *seq > *bseq)
            {
                best = Some((*seq, val.clone()));
            }
        }
        Ok(best.map(|(_, v)| v))
    }
}

#[async_trait]
impl Medium for Mainline {
    fn name(&self) -> &'static str {
        "mainline"
    }

    async fn serve(&self, room: [u8; 20], answer: AnswerFn, seed: SeedFn) {
        let board = Arc::new(Mainline {
            bootstrap: self.bootstrap.clone(),
            id: self.id,
        });
        board::serve(board, room, answer, seed, board::WATCH).await;
    }

    async fn ask(
        &self,
        room: [u8; 20],
        offer: Vec<u8>,
        seed: SeedFn,
        opens: OpensFn,
    ) -> anyhow::Result<Vec<u8>> {
        board::ask(self, room, offer, seed, opens, board::POLL).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// As the `ed25519-dalek` 2 and the `sha1` 0.10 of the releases before this made them.
    #[test]
    fn an_item_is_stored_where_an_earlier_release_looks_and_signed_as_it_did() {
        let key = SigningKey::from_bytes(&[7; 32]);
        let k = key.verifying_key().to_bytes();
        assert_eq!(
            hex::encode(k),
            "ea4a6c63e29c520abef5507b132ec5f9954776aebebe7b92421eea691446d22c"
        );
        assert_eq!(
            hex::encode(target_hash(&k, b"slot")),
            "3c6d106515ccffb486336b1245258fa6e2256a50"
        );
        assert_eq!(
            hex::encode(key.sign(&signed_payload(b"slot", 5, b"hello")).to_bytes()),
            "8db94ec3ef5caf680a31f2156fbb5ccf0d3a499b46b3de7988f0366fd962247a\
             6102f88d138013884d58e3a5b33582b129e4a1c31c66d75034497acd566bd705"
        );
    }
}
