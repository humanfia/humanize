//! Sealed P2P SDP signals: 12-byte random nonce + ChaCha20-Poly1305 ciphertext/tag.

use chacha20poly1305::aead::{Aead, KeyInit, Payload};
use chacha20poly1305::{ChaCha20Poly1305, Nonce};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

pub const VERSION: u32 = 1;
const NONCE_LEN: usize = 12;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct WireSignal {
    v: u32,
    #[serde(rename = "type")]
    kind: String,
    sdp: String,
}

/// Seals `{"v":1,"type":kind,"sdp":sdp}` under `key` with associated data `aad`.
pub fn seal(key: &[u8; 32], kind: &str, sdp: &str, aad: &[u8]) -> Vec<u8> {
    let cipher = ChaCha20Poly1305::new(key.into());
    let nonce_bytes: [u8; NONCE_LEN] = rand::random();
    let nonce = Nonce::from_slice(&nonce_bytes);
    let plaintext = serde_json::to_vec(&WireSignal {
        v: VERSION,
        kind: kind.to_owned(),
        sdp: sdp.to_owned(),
    })
    .expect("JSON serialization of signal");
    let ciphertext = cipher
        .encrypt(
            nonce,
            Payload {
                msg: &plaintext,
                aad,
            },
        )
        .expect("ChaCha20-Poly1305 encryption");
    let mut out = Vec::with_capacity(NONCE_LEN + ciphertext.len());
    out.extend_from_slice(&nonce_bytes);
    out.extend_from_slice(&ciphertext);
    out
}

/// Unseals a blob and returns its `sdp` iff it matches `key`, `aad`, `v == 1`, and `type == kind`.
pub fn signal(key: &[u8; 32], blob: &[u8], kind: &str, aad: &[u8]) -> Option<String> {
    if blob.len() <= NONCE_LEN {
        return None;
    }
    let cipher = ChaCha20Poly1305::new(key.into());
    let nonce = Nonce::from_slice(&blob[..NONCE_LEN]);
    let plaintext = cipher
        .decrypt(
            nonce,
            Payload {
                msg: &blob[NONCE_LEN..],
                aad,
            },
        )
        .ok()?;
    let parsed: WireSignal = serde_json::from_slice(&plaintext).ok()?;
    if parsed.v == VERSION && parsed.kind == kind {
        Some(parsed.sdp)
    } else {
        None
    }
}

/// First 16 bytes of SHA-256 of the sealed offer blob.
pub fn offer_id(blob: &[u8]) -> [u8; 16] {
    let digest = Sha256::digest(blob);
    let mut id = [0u8; 16];
    id.copy_from_slice(&digest[..16]);
    id
}
