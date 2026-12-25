//! Read-only `secrets.json` reader matching `protocol/daemon/schemas/secrets.schema.json`.

use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};

use serde::Deserialize;

use crate::net::Secret;
use crate::net::secret::{find as find_secret, is_name};
use crate::paths;

#[derive(Deserialize)]
struct SecretEntry {
    secret: String,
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

    /// Reads all valid named secrets afresh (read-only). Invalid, duplicate, or missing files
    /// return empty.
    pub fn all(&self) -> BTreeMap<String, Secret> {
        let Ok(raw) = std::fs::read(&self.path) else {
            return BTreeMap::new();
        };
        let Ok(parsed) = serde_json::from_slice::<BTreeMap<String, SecretEntry>>(&raw) else {
            return BTreeMap::new();
        };
        let mut counts: HashMap<[u8; 20], usize> = HashMap::new();
        let mut decoded: Vec<(String, Secret)> = Vec::new();
        for (name, entry) in parsed {
            if !is_name(&name) {
                continue;
            }
            if let Ok(secret) = Secret::read(&entry.secret) {
                *counts.entry(*secret.raw()).or_insert(0) += 1;
                decoded.push((name, secret));
            }
        }
        let mut out = BTreeMap::new();
        for (name, secret) in decoded {
            if counts.get(secret.raw()) == Some(&1) {
                out.insert(name, secret);
            }
        }
        out
    }

    pub fn has_any(&self) -> bool {
        !self.all().is_empty()
    }

    /// Looks up a secret by its offered TLS-PSK identity in constant time.
    pub fn find(&self, identity: &str) -> Option<(String, Secret)> {
        let held = self.all();
        find_secret(held.iter().map(|(k, v)| (k.as_str(), v)), identity)
    }
}
