//! Read-only `settings.toml` reader for `ice_servers`.

use std::os::unix::fs::MetadataExt;
use std::path::Path;

use serde::Deserialize;

use crate::net::p2p::IceServer;
use crate::paths;

#[derive(Deserialize, Default)]
struct SettingsFile {
    #[serde(default)]
    ice_servers: Vec<IceServer>,
}

/// Reads `ice_servers` from `settings.toml`, returning an empty list if absent or malformed.
pub fn read_ice_servers() -> Vec<IceServer> {
    read_ice_servers_from(&paths::settings_path())
}

pub fn read_ice_servers_from(path: &Path) -> Vec<IceServer> {
    let Ok(text) = std::fs::read_to_string(path) else {
        return Vec::new();
    };
    let Ok(parsed) = toml::from_str::<SettingsFile>(&text) else {
        return Vec::new();
    };
    parsed.ice_servers
}

/// Returns `(mtime_ns, ino)` of `settings.toml`, or `(0, 0)` when absent.
pub fn settings_stamp() -> (i64, u64) {
    let path = paths::settings_path();
    let Ok(meta) = std::fs::metadata(&path) else {
        return (0, 0);
    };
    (meta.mtime() * 1_000_000_000 + meta.mtime_nsec(), meta.ino())
}
