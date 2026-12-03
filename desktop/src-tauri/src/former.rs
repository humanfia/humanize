//! What the app of release 0.3, `ai.humanfia.humanize`, kept, moved to where this one keeps it
//! (Section 4.8 of [DESKTOP]).
//!
//! Each of its directories -- its data, its logs, its web view's storage, its caches, and on
//! Windows the picture its notifications show -- is renamed to the same name under the same
//! parent with this app's identifier, before anything reads one: only where nothing is there
//! yet, never merged into one that is, and left where it is where it cannot be moved.

use std::path::{Path, PathBuf};

/// The identifier the app of release 0.3 had.
pub const WAS: &str = "ai.humanfia.humanize";

/// This app's identifier, as `tauri.conf.json` says it.
pub const NOW: &str = "ai.humanfia.hmz";

/// Moves each directory the app of 0.3 kept to this app's, where it can.
pub fn moved() {
    for base in bases() {
        settle(&base.join(WAS), &base.join(NOW));
    }
}

/// This app's data directory, where `config.json` is: `~/Library/Application Support/<id>` on
/// macOS, `%APPDATA%\<id>` on Windows.
pub fn data() -> Option<PathBuf> {
    bases().into_iter().next().map(|base| base.join(NOW))
}

/// The directories the app keeps one of its own in, named by its identifier, its data's first.
#[cfg(target_os = "macos")]
fn bases() -> Vec<PathBuf> {
    let Some(home) = std::env::home_dir() else {
        return Vec::new();
    };
    ["Application Support", "Logs", "WebKit", "Caches"]
        .iter()
        .map(|one| home.join("Library").join(one))
        .collect()
}

/// The directories the app keeps one of its own in, named by its identifier, its data's first.
#[cfg(windows)]
fn bases() -> Vec<PathBuf> {
    ["APPDATA", "LOCALAPPDATA", "ProgramData"]
        .iter()
        .filter_map(std::env::var_os)
        .map(PathBuf::from)
        .collect()
}

/// The directories the app keeps one of its own in: none where it is neither macOS nor Windows.
#[cfg(not(any(target_os = "macos", windows)))]
fn bases() -> Vec<PathBuf> {
    Vec::new()
}

/// Renames `was` to `now` where `was` is there and nothing is at `now`. Never fails: one that
/// cannot be moved is left where it is, and the app begins anew beside it.
pub fn settle(was: &Path, now: &Path) {
    if std::fs::symlink_metadata(now).is_ok() || std::fs::symlink_metadata(was).is_err() {
        return;
    }
    if let Err(why) = std::fs::rename(was, now) {
        eprintln!(
            "Humanize: {} could not be moved to {}: {why}",
            was.display(),
            now.display()
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_was_kept_is_moved_where_nothing_is_yet() {
        let dir = tempfile::tempdir().unwrap();
        let (was, now) = (dir.path().join(WAS), dir.path().join(NOW));
        std::fs::create_dir_all(was.join("identity")).unwrap();
        std::fs::write(was.join("identity/key.pem"), "k").unwrap();

        settle(&was, &now);

        assert_eq!(
            std::fs::read_to_string(now.join("identity/key.pem")).unwrap(),
            "k"
        );
        assert!(!was.exists());
    }

    #[test]
    fn nothing_is_merged_into_what_is_there() {
        let dir = tempfile::tempdir().unwrap();
        let (was, now) = (dir.path().join(WAS), dir.path().join(NOW));
        std::fs::create_dir_all(&was).unwrap();
        std::fs::write(was.join("a"), "old").unwrap();
        std::fs::create_dir_all(&now).unwrap();

        settle(&was, &now);

        assert!(!now.join("a").exists());
        assert_eq!(std::fs::read_to_string(was.join("a")).unwrap(), "old");
    }

    #[test]
    fn nothing_to_move_makes_nothing() {
        let dir = tempfile::tempdir().unwrap();
        settle(&dir.path().join(WAS), &dir.path().join(NOW));
        assert!(!dir.path().join(NOW).exists());
    }

    #[test]
    fn the_identifier_is_the_one_tauri_conf_json_says() {
        let conf: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        assert_eq!(conf["identifier"], NOW);
    }
}
