//! IPNS over Delegated Routing V1 (`https://delegated-ipfs.dev/routing/v1`), V2 records.

use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::{anyhow, bail};
use async_trait::async_trait;
use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use reqwest::{Proxy, Url, redirect};

use crate::p2p::board::{self, Board};
use crate::p2p::dialing::{proxy_for, unproxied};
use crate::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};

pub const ROUTER: &str = "https://delegated-ipfs.dev/routing/v1";
pub const LONGEST: usize = 10_240;
/// The most times one request is sent on to another place.
const MOST_REDIRECTS: usize = 10;
const TTL_NS: u64 = 5_000_000_000;
const LIFETIME_SECS: u64 = 3600;
const RECORD_CONTENT_TYPE: &str = "application/vnd.ipfs.ipns-record";
const KEY_HEADER: [u8; 8] = [0x01, 0x72, 0x00, 0x24, 0x08, 0x01, 0x12, 0x20];
const VALUE_HEADER: [u8; 3] = [0x01, 0x55, 0x00];
const SIGNATURE_PREFIX: &[u8] = b"ipns-signature:";

pub struct Ipns {
    router: String,
    client: reqwest::Client,
}

impl Default for Ipns {
    fn default() -> Self {
        Self::new(ROUTER.to_owned())
    }
}

impl Ipns {
    pub fn new(router: String) -> Self {
        // The library's own reading of the environment asks a proxy of another kind as an http one.
        // One that cannot be used is refused before anything is sent.
        let proxy = Proxy::custom(|to| goes_by(to).ok().flatten());
        let redirects = redirect::Policy::custom(|attempt| match goes_by(attempt.url()) {
            Err(why) => attempt.error(why.to_string()),
            Ok(_) if attempt.previous().len() > MOST_REDIRECTS => {
                attempt.error("too many redirects")
            }
            Ok(_) => attempt.follow(),
        });
        let client = reqwest::Client::builder()
            .timeout(Duration::from_secs(10))
            .proxy(proxy)
            .redirect(redirects)
            .build()
            .expect("reqwest client");
        Self {
            router: router.trim_end_matches('/').to_owned(),
            client,
        }
    }

    /// Where a name is kept, once it is known that the proxy for it, if there is one, can be used.
    fn at(&self, name: &str) -> anyhow::Result<Url> {
        let at = Url::parse(&format!("{}/ipns/{name}", self.router))?;
        goes_by(&at)?;
        Ok(at)
    }
}

/// The proxy a URL is asked of, if any.
fn goes_by(to: &Url) -> anyhow::Result<Option<Url>> {
    proxy_for(to.scheme(), to.host_str().unwrap_or_default())
}

fn base32_encode_lower(data: &[u8]) -> String {
    const ALPHABET: &[u8; 32] = b"abcdefghijklmnopqrstuvwxyz234567";
    let mut out = String::with_capacity((data.len() * 8).div_ceil(5));
    let mut buf: u32 = 0;
    let mut bits: u8 = 0;
    for &b in data {
        buf = (buf << 8) | u32::from(b);
        bits += 8;
        while bits >= 5 {
            bits -= 5;
            out.push(ALPHABET[((buf >> bits) & 0x1f) as usize] as char);
        }
    }
    if bits > 0 {
        out.push(ALPHABET[((buf << (5 - bits)) & 0x1f) as usize] as char);
    }
    out
}

fn base32_decode_lower(s: &str) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(s.len() * 5 / 8);
    let mut buf: u32 = 0;
    let mut bits: u8 = 0;
    for b in s.bytes() {
        let val = match b {
            b'a'..=b'z' => b - b'a',
            b'A'..=b'Z' => b - b'A',
            b'2'..=b'7' => b - b'2' + 26,
            _ => return None,
        };
        buf = (buf << 5) | u32::from(val);
        bits += 5;
        if bits >= 8 {
            bits -= 8;
            out.push((buf >> bits) as u8);
        }
    }
    Some(out)
}

fn encode_varint(mut n: usize, out: &mut Vec<u8>) {
    while n >= 0x80 {
        out.push(((n & 0x7f) | 0x80) as u8);
        n >>= 7;
    }
    out.push(n as u8);
}

fn decode_varint(input: &[u8], pos: &mut usize) -> Option<usize> {
    let mut value = 0usize;
    let mut shift = 0u32;
    loop {
        let b = *input.get(*pos)?;
        *pos += 1;
        value |= ((b & 0x7f) as usize) << shift;
        if b & 0x80 == 0 {
            return Some(value);
        }
        shift += 7;
        if shift >= 64 {
            return None;
        }
    }
}

fn ipns_name(vk: &VerifyingKey) -> String {
    let mut raw = Vec::with_capacity(KEY_HEADER.len() + 32);
    raw.extend_from_slice(&KEY_HEADER);
    raw.extend_from_slice(vk.as_bytes());
    format!("b{}", base32_encode_lower(&raw))
}

fn rfc3339_utc(secs: u64) -> String {
    let days = (secs / 86_400) as i64;
    let sod = secs % 86_400;
    let h = sod / 3600;
    let m = (sod % 3600) / 60;
    let s = sod % 60;

    // Civil date from Unix days (Howard Hinnant algorithm).
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146_096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let mo = if mp < 10 { mp + 3 } else { mp - 9 };
    let yr = if mo <= 2 { y + 1 } else { y };
    format!("{yr:04}-{mo:02}-{d:02}T{h:02}:{m:02}:{s:02}.000000000Z")
}

fn encode_value(blob: &[u8]) -> Vec<u8> {
    let mut cid = Vec::with_capacity(VALUE_HEADER.len() + 10 + blob.len());
    cid.extend_from_slice(&VALUE_HEADER);
    encode_varint(blob.len(), &mut cid);
    cid.extend_from_slice(blob);
    format!("/ipfs/b{}", base32_encode_lower(&cid)).into_bytes()
}

fn decode_value(val: &[u8]) -> Option<Vec<u8>> {
    let s = std::str::from_utf8(val).ok()?;
    let b32 = s.strip_prefix("/ipfs/b")?;
    let cid = base32_decode_lower(b32)?;
    if !cid.starts_with(&VALUE_HEADER) {
        return None;
    }
    let mut pos = VALUE_HEADER.len();
    let len = decode_varint(&cid, &mut pos)?;
    if pos + len != cid.len() {
        return None;
    }
    Some(cid[pos..].to_vec())
}

fn build_record(key: &SigningKey, blob: &[u8]) -> anyhow::Result<Vec<u8>> {
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default();
    let sequence = now.as_millis() as u64;
    let validity = rfc3339_utc(now.as_secs() + LIFETIME_SECS).into_bytes();
    let value = encode_value(blob);

    // Canonical DAG-CBOR map order: shortest key first, then lexicographical.
    let map = ciborium::Value::Map(vec![
        (
            ciborium::Value::Text("TTL".into()),
            ciborium::Value::Integer(TTL_NS.into()),
        ),
        (
            ciborium::Value::Text("Value".into()),
            ciborium::Value::Bytes(value),
        ),
        (
            ciborium::Value::Text("Sequence".into()),
            ciborium::Value::Integer(sequence.into()),
        ),
        (
            ciborium::Value::Text("Validity".into()),
            ciborium::Value::Bytes(validity),
        ),
        (
            ciborium::Value::Text("ValidityType".into()),
            ciborium::Value::Integer(0u64.into()),
        ),
    ]);
    let mut data = Vec::new();
    ciborium::into_writer(&map, &mut data)?;

    let mut to_sign = Vec::with_capacity(SIGNATURE_PREFIX.len() + data.len());
    to_sign.extend_from_slice(SIGNATURE_PREFIX);
    to_sign.extend_from_slice(&data);
    let sig = key.sign(&to_sign).to_bytes();

    // Minimal protobuf message: field 8 (sig, tag 0x42) and field 9 (data, tag 0x4a).
    let mut record = Vec::with_capacity(2 + sig.len() + 10 + data.len());
    record.push(0x42);
    encode_varint(sig.len(), &mut record);
    record.extend_from_slice(&sig);
    record.push(0x4a);
    encode_varint(data.len(), &mut record);
    record.extend_from_slice(&data);

    if record.len() > LONGEST {
        bail!(
            "IPNS record of {} bytes exceeds {LONGEST}-byte limit",
            record.len()
        );
    }
    Ok(record)
}

fn open_record(vk: &VerifyingKey, raw: &[u8]) -> Option<Vec<u8>> {
    let mut pos = 0usize;
    let mut sig_bytes: Option<&[u8]> = None;
    let mut data_bytes: Option<&[u8]> = None;
    while pos < raw.len() {
        let tag = decode_varint(raw, &mut pos)?;
        let field = tag >> 3;
        let wire = tag & 7;
        match wire {
            0 => {
                let _ = decode_varint(raw, &mut pos)?;
            }
            2 => {
                let len = decode_varint(raw, &mut pos)?;
                if pos + len > raw.len() {
                    return None;
                }
                let slice = &raw[pos..pos + len];
                pos += len;
                if field == 8 {
                    sig_bytes = Some(slice);
                } else if field == 9 {
                    data_bytes = Some(slice);
                }
            }
            _ => return None,
        }
    }
    let sig_arr: [u8; 64] = sig_bytes?.try_into().ok()?;
    let data = data_bytes?;
    let mut signed = Vec::with_capacity(SIGNATURE_PREFIX.len() + data.len());
    signed.extend_from_slice(SIGNATURE_PREFIX);
    signed.extend_from_slice(data);
    vk.verify(&signed, &Signature::from_bytes(&sig_arr)).ok()?;

    let val: ciborium::Value = ciborium::from_reader(data).ok()?;
    let ciborium::Value::Map(entries) = val else {
        return None;
    };
    for (k, v) in entries {
        if k == ciborium::Value::Text("Value".into())
            && let ciborium::Value::Bytes(b) = v
        {
            return decode_value(&b);
        }
    }
    None
}

#[async_trait]
impl Board for Ipns {
    fn name(&self) -> &'static str {
        "ipfs"
    }

    async fn write(&self, seed: &SeedFn, slot: &[u8], blob: &[u8]) -> anyhow::Result<()> {
        let key = SigningKey::from_bytes(&seed(&format!("ipns {}", hex::encode(slot))));
        let name = ipns_name(&key.verifying_key());
        let record = build_record(&key, blob)?;
        let url = self.at(&name)?;
        let resp = self
            .client
            .put(url)
            .header(reqwest::header::CONTENT_TYPE, RECORD_CONTENT_TYPE)
            .body(record)
            .send()
            .await?;
        if !resp.status().is_success() {
            return Err(anyhow!("IPNS PUT failed: HTTP {}", resp.status()));
        }
        Ok(())
    }

    async fn read(&self, seed: &SeedFn, slot: &[u8]) -> anyhow::Result<Option<Vec<u8>>> {
        let key = SigningKey::from_bytes(&seed(&format!("ipns {}", hex::encode(slot))));
        let vk = key.verifying_key();
        let name = ipns_name(&vk);
        let url = self.at(&name)?;
        let resp = self
            .client
            .get(url)
            .header(reqwest::header::ACCEPT, RECORD_CONTENT_TYPE)
            .send()
            .await?;
        if resp.status().as_u16() == 404 {
            return Ok(None);
        }
        if !resp.status().is_success() {
            return Err(anyhow!("IPNS GET failed: HTTP {}", resp.status()));
        }
        let body = resp.bytes().await?;
        Ok(open_record(&vk, &body))
    }
}

#[async_trait]
impl Medium for Ipns {
    fn name(&self) -> &'static str {
        "ipfs"
    }

    async fn serve(&self, room: [u8; 20], answer: AnswerFn, seed: SeedFn) {
        if let Err(why) = self.at("") {
            unproxied(&self.router, &why);
        }
        let board = Arc::new(Ipns::new(self.router.clone()));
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

    /// A record signed by the `ed25519-dalek` 2 of the releases before this.
    const RECORD: &str = "4240f52b27ed7d6a50d3468de76c89e320b854a33e7fa5b7c186ff670f9c664fd5836263e7c6\
         97c279f9571229c02e0b27ae8d908e7f41c93609dc222f4c65efc4064a74a56354544c1b0000\
         00012a05f2006556616c7565562f697066732f6261666b7161626c696d767767793379685365\
         7175656e63651b000001a2bcceaabf6856616c6964697479581e323032362d31322d32385431\
         343a31393a35302e3030303030303030305a6c56616c69646974795479706500";

    #[test]
    fn what_an_earlier_release_published_is_found_by_its_name_and_opened() {
        let key = SigningKey::from_bytes(&[7; 32]).verifying_key();
        assert_eq!(
            ipns_name(&key),
            "bafzaajaiaejcb2sknrr6fhcsbk7pkud3cmxml6mvi53k5pv6pojeehxknekenurm"
        );
        let mut record = hex::decode(RECORD).unwrap();
        assert_eq!(open_record(&key, &record).as_deref(), Some(&b"hello"[..]));
        *record.last_mut().unwrap() ^= 1;
        assert_eq!(open_record(&key, &record), None);
    }
}
