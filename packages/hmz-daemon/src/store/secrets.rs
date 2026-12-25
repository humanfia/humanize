//! Named device secrets store (`secrets.json`), conforming to `protocol/daemon/schemas/secrets.schema.json`.

use std::collections::BTreeMap;
use std::fs;
use std::path::Path;

use rand::RngExt;
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use time::OffsetDateTime;
use time::format_description::well_known::Rfc3339;

use crate::places::atomic_write;
use crate::rpc::{RpcError, RpcResult};

const BASE32_ALPHABET: &[u8; 32] = b"abcdefghijklmnopqrstuvwxyz234567";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SecretRecord {
    pub secret: String,
    pub created: String,
    pub used: Option<String>,
}

pub type SecretsMap = BTreeMap<String, SecretRecord>;

pub fn valid_secret_name(name: &str) -> bool {
    if name == "local" || name.is_empty() || name.len() > 32 {
        return false;
    }
    let re = Regex::new(r"^[a-z0-9][a-z0-9-]{0,31}$").unwrap();
    re.is_match(name)
}

pub fn generate_secret_text() -> String {
    let mut rng = rand::rng();
    let mut bytes = [0u8; 20];
    rng.fill(&mut bytes);
    // Encode 20 bytes (160 bits) as 32 lowercase RFC 4648 base32 chars grouped 8x4 with '-'
    let mut chars = Vec::with_capacity(32);
    let mut acc: u32 = 0;
    let mut bits: u32 = 0;
    for b in bytes {
        acc = (acc << 8) | u32::from(b);
        bits += 8;
        while bits >= 5 {
            bits -= 5;
            let idx = ((acc >> bits) & 0x1f) as usize;
            chars.push(BASE32_ALPHABET[idx] as char);
        }
    }
    let mut out = String::with_capacity(39);
    for (i, ch) in chars.into_iter().enumerate() {
        if i > 0 && i % 4 == 0 {
            out.push('-');
        }
        out.push(ch);
    }
    out
}

pub fn utc_stamp() -> String {
    let now = OffsetDateTime::now_utc();
    // Format YYYY-MM-DDTHH:MM:SSZ (exact 20 chars required by secrets.schema.json)
    let trunc = now.replace_nanosecond(0).unwrap_or(now);
    trunc
        .format(&Rfc3339)
        .unwrap_or_else(|_| "2026-01-01T00:00:00Z".to_owned())
}

/// The secrets held: none where there is no file, an error where it cannot be read.
pub fn read_secrets(path: &Path) -> Result<SecretsMap, RpcError> {
    let unreadable = || {
        RpcError::internal(format!(
            "{} cannot be read: correct or remove it",
            path.display()
        ))
    };
    match fs::read_to_string(path) {
        Ok(raw) => serde_json::from_str(&raw).map_err(|_| unreadable()),
        Err(why) if why.kind() == std::io::ErrorKind::NotFound => Ok(BTreeMap::new()),
        Err(_) => Err(unreadable()),
    }
}

pub fn write_secrets(path: &Path, map: &SecretsMap) -> Result<(), RpcError> {
    let bytes = serde_json::to_vec_pretty(map).map_err(|e| RpcError::internal(e.to_string()))?;
    atomic_write(path, &bytes, 0o600).map_err(|e| RpcError::internal(e.to_string()))
}

pub fn is_valid_device_secret(path: &Path, device: &str) -> bool {
    if !valid_secret_name(device) {
        return false;
    }
    read_secrets(path).is_ok_and(|map| map.contains_key(device))
}

pub fn list(path: &Path) -> RpcResult {
    let map = read_secrets(path)?;
    let rows: Vec<Value> = map
        .into_iter()
        .map(|(name, rec)| {
            json!({
                "name": name,
                "created": rec.created,
                "used": rec.used,
            })
        })
        .collect();
    Ok(Value::Array(rows))
}

pub fn generate(path: &Path, name: &str) -> RpcResult {
    if !valid_secret_name(name) {
        return Err(RpcError::bad_request(format!(
            "Invalid secret name `{name}`."
        )));
    }
    let mut map = read_secrets(path)?;
    if map.contains_key(name) {
        return Err(RpcError::conflict(format!(
            "Secret `{name}` already exists."
        )));
    }
    let rec = SecretRecord {
        secret: generate_secret_text(),
        created: utc_stamp(),
        used: None,
    };
    let out = json!({
        "name": name,
        "secret": rec.secret,
        "created": rec.created,
    });
    map.insert(name.to_owned(), rec);
    write_secrets(path, &map)?;
    Ok(out)
}

pub fn rotate(path: &Path, name: &str) -> RpcResult {
    if !valid_secret_name(name) {
        return Err(RpcError::bad_request(format!(
            "Invalid secret name `{name}`."
        )));
    }
    let mut map = read_secrets(path)?;
    if !map.contains_key(name) {
        return Err(RpcError::not_found(format!("No such secret `{name}`.")));
    }
    let rec = SecretRecord {
        secret: generate_secret_text(),
        created: utc_stamp(),
        used: None,
    };
    let out = json!({
        "name": name,
        "secret": rec.secret,
        "created": rec.created,
    });
    map.insert(name.to_owned(), rec);
    write_secrets(path, &map)?;
    Ok(out)
}

pub fn revoke(path: &Path, name: &str) -> RpcResult {
    let mut map = read_secrets(path)?;
    if map.remove(name).is_none() {
        return Err(RpcError::not_found(format!("No such secret `{name}`.")));
    }
    write_secrets(path, &map)?;
    Ok(json!({ "name": name, "revoked": true }))
}
