//! `secrets.json`: the named secrets other machines come in under, one to a device.
//!
//! A file that cannot be read whole admits nobody, and whoever lists or changes it is told so. An
//! entry that is no secret as `secrets.schema.json` has it admits nobody and is not listed. What
//! changes the file changes one entry of it as it is.

use std::fmt;
use std::fs;
use std::io::ErrorKind;
use std::path::PathBuf;
use std::sync::{LazyLock, Mutex};
use std::time::Duration;

use hmac::{Hmac, KeyInit, Mac};
use rand::RngExt;
use regex::Regex;
use serde::de::{Deserialize, Deserializer, MapAccess, SeqAccess, Visitor};
use serde_json::{Map, Value, json};
use sha2::Sha256;
use time::format_description::BorrowedFormatItem;
use time::macros::format_description;
use time::{OffsetDateTime, PrimitiveDateTime};

use crate::api::{DaemonApp, Part};
use crate::epic::whole;
use crate::places::atomic_write;
use crate::rpc::RpcError;
use crate::session::lock;

const ALPHABET: &[u8; 32] = b"abcdefghijklmnopqrstuvwxyz234567";

/// How a moment is written, in UTC and to the second.
const STAMP: &[BorrowedFormatItem<'_>] =
    format_description!("[year]-[month]-[day]T[hour]:[minute]:[second]Z");

/// How often `used` is written of one secret, at most.
const USED_EVERY: Duration = Duration::from_secs(60);

pub fn stamp(at: OffsetDateTime) -> String {
    at.format(STAMP).expect("a year of four digits")
}

pub fn utc_stamp() -> String {
    stamp(OffsetDateTime::now_utc())
}

fn moment(said: &str) -> Option<OffsetDateTime> {
    // The format takes a sign before the year, which a moment written has none of.
    let said = said
        .starts_with(|one: char| one.is_ascii_digit())
        .then_some(said)?;
    let said = PrimitiveDateTime::parse(said, STAMP).ok()?;
    Some(said.assume_utc())
}

/// Whether a text may name a secret, which `local` may not.
pub fn is_name(said: &str) -> bool {
    static NAME: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[a-z0-9][a-z0-9-]{0,31}$").expect("a regex"));
    said != "local" && NAME.is_match(said)
}

/// The 20 bytes of a secret.
#[derive(Clone, Copy, PartialEq, Eq)]
struct Secret([u8; 20]);

impl Secret {
    fn new() -> Self {
        let mut bytes = [0; 20];
        rand::rng().fill(&mut bytes);
        Self(bytes)
    }

    /// One as somebody may have typed it: its capitals, spaces and `-` as they like.
    fn read(said: &str) -> Option<Self> {
        let (mut held, mut bits, mut raw) = (0_u32, 0, Vec::with_capacity(20));
        let digits = said
            .chars()
            .filter(|one| *one != '-' && !one.is_whitespace());
        for one in digits {
            let one = u8::try_from(one.to_ascii_lowercase()).ok()?;
            let digit = ALPHABET.iter().position(|digit| *digit == one)?;
            held = (held << 5 | digit as u32) & 0xfff;
            bits += 5;
            if bits >= 8 {
                bits -= 8;
                raw.push((held >> bits) as u8);
            }
        }
        // Exactly: a digit more would leave bits over.
        (bits == 0).then_some(())?;
        Some(Self(raw.try_into().ok()?))
    }

    /// As it is shown, typed and kept: eight groups of four.
    fn text(self) -> String {
        let mut text = String::with_capacity(39);
        for (at, five) in self.0.chunks(5).enumerate() {
            let held = five
                .iter()
                .fold(0_u64, |held, one| held << 8 | u64::from(*one));
            for digit in 0..8 {
                if digit % 4 == 0 && at + digit > 0 {
                    text.push('-');
                }
                text.push(ALPHABET[(held >> (35 - 5 * digit)) as usize & 31] as char);
            }
        }
        text
    }

    /// The PSK identity a client offers: hex of `HMAC-SHA256(s, "hmz id")[:16]`.
    fn identity(self) -> String {
        let mut mac = Hmac::<Sha256>::new_from_slice(&self.0).expect("any length is a key");
        mac.update(b"hmz id");
        hex::encode(&mac.finalize().into_bytes()[..16])
    }
}

/// The secret an entry holds, however it is written and whatever else the entry is.
fn held_by(entry: &Value) -> Option<Secret> {
    Secret::read(entry["secret"].as_str()?)
}

/// Whether an entry is one as the schema has it.
fn is_entry(entry: &Value) -> bool {
    let Some(entry) = entry.as_object().filter(|one| one.len() == 3) else {
        return false;
    };
    let said = |name: &str| entry.get(name).and_then(Value::as_str);
    let written =
        said("secret").is_some_and(|text| Secret::read(text).is_some_and(|one| one.text() == text));
    let created = said("created").is_some_and(|one| moment(one).is_some());
    let used = entry.get("used");
    let used = used
        .is_some_and(|one| one.is_null() || one.as_str().is_some_and(|one| moment(one).is_some()));
    written && created && used
}

/// The entries that admit somebody. None of a secret two entries hold does: which of the two a
/// device came in under could not be told.
fn valid(held: &Map<String, Value>) -> Vec<(&str, Secret, &Value)> {
    let all: Vec<_> = held.values().filter_map(held_by).collect();
    let entries = held.iter().filter_map(|(name, entry)| {
        let secret = held_by(entry).filter(|_| is_name(name) && is_entry(entry))?;
        let alone = all.iter().filter(|one| **one == secret).count() == 1;
        alone.then_some((name.as_str(), secret, entry))
    });
    entries.collect()
}

/// JSON of which no object names a member twice.
struct Once(Value);

impl<'de> Deserialize<'de> for Once {
    fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
        struct Reads;
        impl<'de> Visitor<'de> for Reads {
            type Value = Once;

            fn expecting(&self, to: &mut fmt::Formatter<'_>) -> fmt::Result {
                to.write_str("JSON")
            }
            fn visit_bool<E>(self, said: bool) -> Result<Once, E> {
                Ok(Once(said.into()))
            }
            fn visit_i64<E>(self, said: i64) -> Result<Once, E> {
                Ok(Once(said.into()))
            }
            fn visit_u64<E>(self, said: u64) -> Result<Once, E> {
                Ok(Once(said.into()))
            }
            fn visit_f64<E>(self, said: f64) -> Result<Once, E> {
                Ok(Once(said.into()))
            }
            fn visit_str<E>(self, said: &str) -> Result<Once, E> {
                Ok(Once(said.into()))
            }
            fn visit_unit<E>(self) -> Result<Once, E> {
                Ok(Once(Value::Null))
            }
            fn visit_seq<A: SeqAccess<'de>>(self, mut from: A) -> Result<Once, A::Error> {
                let mut held = Vec::new();
                while let Some(Once(one)) = from.next_element()? {
                    held.push(one);
                }
                Ok(Once(held.into()))
            }
            fn visit_map<A: MapAccess<'de>>(self, mut from: A) -> Result<Once, A::Error> {
                let mut held = Map::new();
                while let Some((name, Once(one))) = from.next_entry::<String, _>()? {
                    if held.insert(name, one).is_some() {
                        return Err(serde::de::Error::custom("a member is named twice"));
                    }
                }
                Ok(Once(held.into()))
            }
        }
        from.deserialize_any(Reads)
    }
}

/// A secret made or taken away: the text of the new one, and the identity of the one it was.
pub struct Changed {
    pub text: String,
    pub gone: Option<String>,
}

/// The secrets of this machine.
pub struct Secrets {
    at: PathBuf,
    /// Held from reading the file to writing it.
    writing: Mutex<()>,
}

impl Part for Secrets {
    fn new(app: &DaemonApp) -> Self {
        Self::of(app.places.secrets_json())
    }
}

impl Secrets {
    fn of(at: PathBuf) -> Self {
        Self {
            at,
            writing: Mutex::default(),
        }
    }

    /// The file whole, empty where there is none, or why it cannot be read.
    fn held(&self) -> Result<Map<String, Value>, String> {
        let text = match fs::read_to_string(&self.at) {
            Ok(text) => text,
            Err(why) if why.kind() == ErrorKind::NotFound => return Ok(Map::new()),
            Err(why) if why.raw_os_error().is_some() => return Err(whole(&why, &self.at)),
            Err(why) => return Err(format!("{}: {why}", self.at.display())),
        };
        match serde_json::from_str(&text) {
            Ok(Once(Value::Object(held))) => Ok(held),
            Ok(_) => Err(format!(
                "{} is not a JSON object of secrets",
                self.at.display()
            )),
            Err(why) => Err(format!("{}: {why}", self.at.display())),
        }
    }

    fn write(&self, held: &Map<String, Value>) -> Result<(), String> {
        let text = serde_json::to_string_pretty(held).expect("JSON of JSON") + "\n";
        if let Some(above) = self.at.parent() {
            crate::places::make_private_dir(above).map_err(|why| why.to_string())?;
        }
        atomic_write(&self.at, text.as_bytes(), 0o600).map_err(|why| format!("{why:#}"))
    }

    /// Every secret by name, when it was made and when it was last used.
    pub fn listed(&self) -> Result<Value, RpcError> {
        let unread = |why| RpcError::internal(format!("The secrets could not be read: {why}"));
        let held = self.held().map_err(unread)?;
        let mut held = valid(&held);
        held.sort_by_key(|one| one.0);
        let row = |(name, _, entry): &(&str, Secret, &Value)| json!({"name": name, "created": entry["created"], "used": entry["used"]});
        Ok(held.iter().map(row).collect())
    }

    /// The PSK identity of the secret a name is held under, where it admits anybody.
    pub fn identity(&self, name: &str) -> Option<String> {
        let held = self.held().ok()?;
        let held = valid(&held).into_iter().find(|one| one.0 == name)?;
        Some(held.1.identity())
    }

    /// Makes a secret under a name none is held under.
    pub fn generate(&self, name: &str) -> Result<Changed, RpcError> {
        self.changes(name, |held| {
            if held.contains_key(name) {
                let why = format!("There is already a secret {name}; rotate it instead.");
                return Err(RpcError::conflict(why));
            }
            Ok(())
        })
    }

    /// Makes another in the place of the one held under a name.
    pub fn rotate(&self, name: &str) -> Result<Changed, RpcError> {
        self.changes(name, |held| {
            held.contains_key(name)
                .then_some(())
                .ok_or_else(|| unknown(name))
        })
    }

    fn changes(
        &self,
        name: &str,
        may: impl FnOnce(&Map<String, Value>) -> Result<(), RpcError>,
    ) -> Result<Changed, RpcError> {
        named(name)?;
        let _writing = lock(&self.writing);
        let mut held = self.held().map_err(unwritten)?;
        may(&held)?;
        let text = Secret::new().text();
        let entry = json!({"secret": text, "created": utc_stamp(), "used": null});
        let was = held.insert(name.to_owned(), entry);
        self.write(&held).map_err(unwritten)?;
        let gone = was.as_ref().and_then(held_by).map(Secret::identity);
        Ok(Changed { text, gone })
    }

    /// Takes the secret of a name away, and says the identity it had.
    pub fn revoke(&self, name: &str) -> Result<Option<String>, RpcError> {
        named(name)?;
        let _writing = lock(&self.writing);
        let mut held = self.held().map_err(unwritten)?;
        let was = held.shift_remove(name).ok_or_else(|| unknown(name))?;
        self.write(&held).map_err(unwritten)?;
        Ok(held_by(&was).map(Secret::identity))
    }

    /// Writes down that a device was admitted at a moment under the secret of an identity, where
    /// that can be: it is no reason to turn the device away.
    pub fn used(&self, identity: &str, now: OffsetDateTime) {
        let _writing = lock(&self.writing);
        let Ok(mut held) = self.held() else {
            return;
        };
        let name = valid(&held).into_iter().find_map(|(name, secret, entry)| {
            let last = entry["used"].as_str().and_then(moment);
            let due = last.is_none_or(|last| now - last >= USED_EVERY);
            (due && secret.identity() == identity).then(|| name.to_owned())
        });
        if let Some(name) = name {
            held[&name]["used"] = json!(stamp(now));
            let _ = self.write(&held);
        }
    }

    /// Lets nobody write the file for as long as something takes.
    #[cfg(test)]
    pub fn stalled(&self, by: impl FnOnce()) {
        let _writing = lock(&self.writing);
        by();
    }
}

fn named(name: &str) -> Result<(), RpcError> {
    if is_name(name) {
        return Ok(());
    }
    let why = format!("{name} is not a secret name.");
    Err(RpcError::bad_request(why))
}

fn unknown(name: &str) -> RpcError {
    RpcError::not_found(format!("There is no secret {name}."))
}

fn unwritten(why: String) -> RpcError {
    RpcError::internal(format!("The secrets could not be written: {why}"))
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;

    use super::*;

    /// The text and the identity were worked out apart from this.
    #[test]
    fn a_secret_is_read_however_it_is_typed() {
        let bytes: Vec<u8> = (0..20).collect();
        let secret = Secret(bytes.try_into().unwrap());
        let text = "aaaq-eaye-auda-ocaj-bifq-ydio-b4ib-ceqt";
        assert_eq!(secret.text(), text);
        assert_eq!(secret.identity(), "7f48aab3910967b7f6a31796802e7bfc");
        let typed = secret.text().to_uppercase().replace('-', " ");
        assert!(Secret::read(&typed) == Some(secret));
        for bad in ["", "abcd", &secret.text()[1..], &(secret.text() + "a"), "é"] {
            assert!(Secret::read(bad).is_none(), "{bad}");
        }
    }

    #[test]
    fn a_use_is_written_once_a_minute_and_on_its_own_secret() {
        let root = tempfile::tempdir().unwrap();
        let secrets = Secrets::of(root.path().join("secrets.json"));
        secrets.generate("phone").unwrap();
        let identity = secrets.identity("phone").unwrap();
        let used = || secrets.listed().unwrap()[0]["used"].clone();
        let at = moment("2026-01-02T03:04:05Z").unwrap();
        secrets.used(&identity, at);
        assert_eq!(used(), "2026-01-02T03:04:05Z");
        secrets.used(&identity, at + Duration::from_secs(59));
        assert_eq!(used(), "2026-01-02T03:04:05Z");
        secrets.used(&identity, at + Duration::from_secs(60));
        assert_eq!(used(), "2026-01-02T03:05:05Z");
        let changed = secrets.rotate("phone").unwrap();
        assert_eq!(changed.gone.as_ref(), Some(&identity));
        secrets.used(&identity, at + Duration::from_secs(600));
        assert_eq!(used(), Value::Null);
    }

    proptest! {
        #![proptest_config(ProptestConfig { failure_persistence: None, ..Default::default() })]

        #[test]
        fn a_secret_reads_back_as_it_was_written(bytes: [u8; 20]) {
            let text = Secret(bytes).text();
            prop_assert_eq!(text.len(), 39);
            prop_assert!(Secret::read(&text) == Some(Secret(bytes)));
        }
    }
}
