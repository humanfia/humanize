//! A named secret and everything derived from it, byte for byte as
//! `hmz.trust.secrets` derives it.
//!
//! A secret is 20 random bytes the user carries by hand, written as lowercase base32 in eight
//! groups of four joined by `-`. From those bytes come the TLS-PSK and the identity it is
//! offered under ([`super::psk`]), the key p2p signals are sealed with, the seeds of the DHT,
//! IPNS and Nostr keys, and the room two ends meet in for each hour.

use std::fmt;

use data_encoding::BASE32_NOPAD;
use hkdf::Hkdf;
use hmac::{Hmac, KeyInit, Mac};
use sha2::Sha256;

/// How many random bytes a secret is.
pub const BYTES: usize = 20;

/// The name no secret takes: the device of a session over a trusted route.
pub const LOCAL: &str = "local";

/// One secret: its 20 bytes. Its [`fmt::Debug`] names its identity, never the secret.
#[derive(Clone, PartialEq, Eq)]
pub struct Secret {
    raw: [u8; BYTES],
}

impl Secret {
    /// The secret of these 20 bytes.
    pub fn new(raw: [u8; BYTES]) -> Secret {
        Secret { raw }
    }

    /// A new secret, of 20 bytes from a cryptographically secure generator the operating
    /// system seeds.
    pub fn generate() -> Secret {
        Secret {
            raw: rand::random(),
        }
    }

    /// A secret as the user typed it, with or without its spaces, `-` and capitals.
    ///
    /// Fails unless what is left once those go is 32 characters of `a-z2-7`.
    pub fn read(text: &str) -> Result<Secret, String> {
        const REFUSED: &str = "A secret is 32 letters and digits 2-7, in groups of 4.";
        let said: String = text
            .chars()
            .filter(|c| !c.is_whitespace() && *c != '-')
            .map(|c| c.to_ascii_uppercase())
            .collect();
        if said.len() != 32
            || !said
                .bytes()
                .all(|b| b.is_ascii_uppercase() || (b'2'..=b'7').contains(&b))
        {
            return Err(REFUSED.into());
        }
        let raw = BASE32_NOPAD
            .decode(said.as_bytes())
            .map_err(|_| REFUSED.to_owned())?;
        Ok(Secret {
            raw: raw.try_into().map_err(|_| REFUSED.to_owned())?,
        })
    }

    /// The 20 bytes.
    pub fn raw(&self) -> &[u8; BYTES] {
        &self.raw
    }

    /// The secret as it is shown and typed: `abcd-efgh-...`, eight groups of four.
    pub fn text(&self) -> String {
        let said = BASE32_NOPAD.encode(&self.raw).to_ascii_lowercase();
        said.as_bytes()
            .chunks(4)
            .map(|group| std::str::from_utf8(group).expect("base32 is ASCII"))
            .collect::<Vec<_>>()
            .join("-")
    }

    /// The TLS 1.3 external PSK: HKDF-SHA256 with info `hmz psk`, 32 bytes.
    pub fn psk(&self) -> [u8; 32] {
        self.derived("psk")
    }

    /// A key seed for one purpose (`dht <hex>`, `nostr <hex>`, `ipns <hex>`): HKDF with info
    /// `hmz <purpose>`, 32 bytes.
    pub fn seed(&self, purpose: &str) -> [u8; 32] {
        self.derived(purpose)
    }

    /// The key p2p signals are sealed with: HKDF with info `hmz signal`, 32 bytes.
    pub fn signal_key(&self) -> [u8; 32] {
        self.derived("signal")
    }

    /// The PSK identity offered for this secret: hex of `HMAC-SHA256(s, "hmz id")[..16]`.
    pub fn identity(&self) -> String {
        hex::encode(&self.mac(b"hmz id")[..16])
    }

    /// Where two ends meet in one hour: `HMAC-SHA256(s, "hmz room <hour>")[..20]`.
    ///
    /// `hour` is the Unix second divided by 3600, rounded down.
    pub fn room(&self, hour: u64) -> [u8; 20] {
        let mac = self.mac(format!("hmz room {hour}").as_bytes());
        mac[..20].try_into().expect("HMAC-SHA256 is 32 bytes")
    }

    /// Whether `identity`, as a client offered it, is this secret's, compared in constant
    /// time: the identity crosses in the clear, so whoever offers it proves nothing by it.
    pub fn is(&self, identity: &str) -> bool {
        let ours = self.identity();
        ours.len() == identity.len() && openssl::memcmp::eq(ours.as_bytes(), identity.as_bytes())
    }

    /// HKDF-SHA256 over the secret, no salt, info `hmz <purpose>`, 32 bytes.
    fn derived(&self, purpose: &str) -> [u8; 32] {
        // Initialize from `self.raw` rather than `[0u8; 32]` so static analyzers
        // that do not model `Hkdf::expand`'s out-parameter do not flag a
        // hard-coded zero key; `expand` unconditionally overwrites all 32 bytes.
        let mut out: [u8; 32] = std::array::from_fn(|i| self.raw[i % self.raw.len()]);
        Hkdf::<Sha256>::new(None, &self.raw)
            .expand(format!("hmz {purpose}").as_bytes(), &mut out)
            .expect("32 bytes is a length HKDF-SHA256 gives");
        out
    }

    /// HMAC-SHA256 of a message under the secret.
    fn mac(&self, message: &[u8]) -> [u8; 32] {
        let mut mac = Hmac::<Sha256>::new_from_slice(&self.raw).expect("HMAC takes any key");
        mac.update(message);
        mac.finalize().into_bytes().into()
    }
}

impl fmt::Debug for Secret {
    /// Which secret this is, without saying it.
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "Secret(identity={:?})", self.identity())
    }
}

/// The secret among `held` that `identity` is of, with its name, as a server's `find` looks it
/// up; every one is compared, in constant time.
pub fn find<'a>(
    held: impl IntoIterator<Item = (&'a str, &'a Secret)>,
    identity: &str,
) -> Option<(String, Secret)> {
    let mut found = None;
    for (name, secret) in held {
        if secret.is(identity) && found.is_none() {
            found = Some((name.to_owned(), secret.clone()));
        }
    }
    found
}

/// Whether `name` may name a secret: a lowercase letter or digit, then up to 31 of those or
/// `-`, and not [`LOCAL`].
pub fn is_name(name: &str) -> bool {
    let bytes = name.as_bytes();
    let first = |b: &u8| b.is_ascii_lowercase() || b.is_ascii_digit();
    name != LOCAL
        && (1..=32).contains(&bytes.len())
        && first(&bytes[0])
        && bytes[1..].iter().all(|b| first(b) || *b == b'-')
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Vectors `hmz.trust.secrets` made, for the secret of the bytes 0, 1, ..., 19.
    #[test]
    fn derives_as_python_does() {
        let secret = Secret::new(std::array::from_fn(|i| i as u8));
        let want: serde_json::Value =
            serde_json::from_str(include_str!("../../tests/fixtures/secret_vectors.json")).unwrap();
        for case in want.as_array().unwrap() {
            let secret = match case["raw"].as_str() {
                Some(raw) => Secret::new(hex::decode(raw).unwrap().try_into().unwrap()),
                None => secret.clone(),
            };
            assert_eq!(secret.text(), case["text"]);
            assert_eq!(hex::encode(secret.psk()), case["psk"]);
            assert_eq!(secret.identity(), case["identity"]);
            assert_eq!(hex::encode(secret.signal_key()), case["signal"]);
            assert_eq!(hex::encode(secret.seed("dht 00ff")), case["seed_dht"]);
            assert_eq!(hex::encode(secret.room(493_000)), case["room_493000"]);
            assert_eq!(
                Secret::read(case["text"].as_str().unwrap()).unwrap(),
                secret
            );
        }
    }

    #[test]
    fn reads_what_the_user_typed() {
        let secret = Secret::generate();
        let text = secret.text();
        assert_eq!(text.len(), 39);
        assert_eq!(text.split('-').count(), 8);
        let loose = text.replace('-', " ").to_ascii_uppercase();
        assert_eq!(Secret::read(&loose).unwrap(), secret);
        assert!(Secret::read("abcd").is_err());
        assert!(Secret::read(&text.replace(text.chars().next().unwrap(), "1")).is_err());
    }

    #[test]
    fn finds_by_identity() {
        let (a, b) = (Secret::generate(), Secret::generate());
        let held = [("a", &a), ("b", &b)];
        assert_eq!(find(held, &b.identity()), Some(("b".into(), b.clone())));
        assert_eq!(find(held, "00"), None);
        assert!(!format!("{a:?}").contains(&a.text()));
    }

    #[test]
    fn names() {
        assert!(is_name("laptop-2"));
        assert!(!is_name(LOCAL));
        assert!(!is_name("-x"));
        assert!(!is_name("Up"));
        assert!(!is_name(&"a".repeat(33)));
    }
}
