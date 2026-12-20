//! What the person told the app: `config.json` in its data directory.
//!
//! One key, `hmz`: the `hmz` to run in place of the one the app finds or installs -- on Windows
//! a path in WSL. An empty one, a file that is not there, and a file that is not such an object
//! are each nothing named; the last two are said in the log.

use std::path::{Path, PathBuf};

/// The `hmz` `config.json` names, where it names one.
pub fn hmz() -> Option<PathBuf> {
    named(&data()?.join("config.json"))
}

/// The desktop app's data directory, under its bundle identifier.
fn data() -> Option<PathBuf> {
    #[cfg(target_os = "macos")]
    let base = std::env::home_dir().map(|home| home.join("Library/Application Support"));
    #[cfg(windows)]
    let base = std::env::var_os("APPDATA").map(PathBuf::from);
    #[cfg(not(any(target_os = "macos", windows)))]
    let base: Option<PathBuf> = None;
    let conf: serde_json::Value = serde_json::from_str(include_str!("../tauri.conf.json")).ok()?;
    Some(base?.join(conf["identifier"].as_str()?))
}

/// The `hmz` the file at `at` names, where it names one.
fn named(at: &Path) -> Option<PathBuf> {
    let text = match std::fs::read_to_string(at) {
        Ok(text) => text,
        Err(why) if why.kind() == std::io::ErrorKind::NotFound => return None,
        Err(why) => {
            log::warn!("{} cannot be read: {why}", at.display());
            return None;
        }
    };
    let said: serde_json::Value = match serde_json::from_str(&text) {
        Ok(said) => said,
        Err(why) => {
            log::warn!("{} is not JSON: {why}", at.display());
            return None;
        }
    };
    said.get("hmz")
        .and_then(serde_json::Value::as_str)
        .filter(|named| !named.trim().is_empty())
        .map(PathBuf::from)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_hmz_named_is_read_and_nothing_else_names_one() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path().join("config.json");
        assert_eq!(named(&at), None);
        std::fs::write(&at, r#"{"hmz": "/opt/hmz"}"#).unwrap();
        assert_eq!(named(&at), Some(PathBuf::from("/opt/hmz")));
        for nothing in [r#"{"hmz": ""}"#, r#"{"hmz": 3}"#, "{}", "not json", "[]"] {
            std::fs::write(&at, nothing).unwrap();
            assert_eq!(named(&at), None, "{nothing}");
        }
    }
}
