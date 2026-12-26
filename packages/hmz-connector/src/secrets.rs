//! Read-only `secrets.json` reader matching `protocol/daemon/schemas/secrets.schema.json`.

use std::collections::{BTreeMap, HashMap};
use std::fmt;
use std::path::{Path, PathBuf};

use serde::de::{MapAccess, SeqAccess, Visitor};
use serde::{Deserialize, Deserializer};
use serde_json::{Map, Value};
use time::PrimitiveDateTime;
use time::format_description::BorrowedFormatItem;
use time::macros::format_description;

use crate::net::Secret;
use crate::net::secret::{find as find_secret, is_name};
use crate::paths;

/// How a moment is written, in UTC and to the second.
const STAMP: &[BorrowedFormatItem<'_>] =
    format_description!("[year]-[month]-[day]T[hour]:[minute]:[second]Z");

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

/// The secret an entry holds, however it is written and whatever else the entry is.
fn held_by(entry: &Value) -> Option<Secret> {
    Secret::read(entry["secret"].as_str()?).ok()
}

/// Whether an entry is one as the schema has it.
fn is_entry(entry: &Value) -> bool {
    let Some(entry) = entry.as_object().filter(|one| one.len() == 3) else {
        return false;
    };
    let said = |name: &str| entry.get(name).and_then(Value::as_str);
    // Twenty bytes: a year may otherwise have a sign.
    let moment = |one: &str| one.len() == 20 && PrimitiveDateTime::parse(one, STAMP).is_ok();
    said("secret").is_some_and(|text| Secret::read(text).is_ok_and(|one| one.text() == text))
        && said("created").is_some_and(moment)
        && (entry.get("used") == Some(&Value::Null) || said("used").is_some_and(moment))
}

/// The secrets of a file that admit somebody, by name: all but the entries that are not as the
/// schema has them and those of a secret two entries hold, since which of the two a device came
/// in under could not be told.
fn admitting(raw: &[u8]) -> BTreeMap<String, Secret> {
    let Ok(Once(Value::Object(held))) = serde_json::from_slice(raw) else {
        return BTreeMap::new();
    };
    let mut holding: HashMap<[u8; 20], usize> = HashMap::new();
    for secret in held.values().filter_map(held_by) {
        *holding.entry(*secret.raw()).or_default() += 1;
    }
    let entries = held.into_iter().filter_map(|(name, entry)| {
        let secret = held_by(&entry).filter(|_| is_name(&name) && is_entry(&entry))?;
        (holding[secret.raw()] == 1).then_some((name, secret))
    });
    entries.collect()
}

/// Whether a file was not opened for want of a descriptor, which says nothing of the file.
pub(crate) fn is_spent(why: &std::io::Error) -> bool {
    use nix::libc::{EMFILE, ENFILE};
    matches!(why.raw_os_error(), Some(EMFILE | ENFILE))
}

#[derive(Clone, Debug)]
pub struct SecretsStore {
    path: PathBuf,
}

impl SecretsStore {
    pub fn default_store() -> Self {
        Self {
            path: paths::secrets_path(),
        }
    }

    pub fn new(path: impl Into<PathBuf>) -> Self {
        Self { path: path.into() }
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Reads the secrets that admit somebody afresh, by name: none where the file cannot be read.
    pub fn all(&self) -> BTreeMap<String, Secret> {
        self.known().unwrap_or_default()
    }

    /// The same as far as can be told: `None` with no descriptor left to read by, which any peer may
    /// bring about, so that no secret is taken for gone.
    pub fn known(&self) -> Option<BTreeMap<String, Secret>> {
        match std::fs::read(&self.path) {
            Ok(raw) => Some(admitting(&raw)),
            Err(why) if is_spent(&why) => None,
            Err(_) => Some(BTreeMap::new()),
        }
    }

    /// Whether there is a secret that admits somebody, or may be.
    pub fn has_any(&self) -> bool {
        self.known().is_none_or(|held| !held.is_empty())
    }

    /// Looks up a secret by its offered TLS-PSK identity in constant time.
    pub fn find(&self, identity: &str) -> Option<(String, Secret)> {
        let held = self.all();
        find_secret(held.iter().map(|(k, v)| (k.as_str(), v)), identity)
    }
}
