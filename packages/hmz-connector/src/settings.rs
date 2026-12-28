//! Read-only `settings.toml` reader for `ice_servers`.

use std::io::ErrorKind;
use std::ops::Range;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

use serde::Deserialize;

use crate::net::p2p::IceServer;
use crate::paths;
use crate::secrets::is_spent;

#[derive(Deserialize, Default)]
struct SettingsFile {
    #[serde(default)]
    ice_servers: Vec<toml::Value>,
}

/// Reads `ice_servers` from `settings.toml`, returning an empty list if absent or malformed.
pub fn read_ice_servers() -> Vec<IceServer> {
    read_ice_servers_from(&paths::settings_path())
}

/// The `ice_servers` of a settings file: none where there is no file or it cannot be read, and
/// without each that is none. What is wrong is said, but not what is there: it may be a credential.
fn read_ice_servers_from(path: &Path) -> Vec<IceServer> {
    let at = path.display();
    let said = match std::fs::read_to_string(path) {
        Ok(text) => parsed(text).map(|said| said.ice_servers),
        Err(why) if why.kind() == ErrorKind::NotFound => return Vec::new(),
        Err(_) => None,
    };
    let Some(said) = said else {
        tracing::warn!("{at} cannot be read: no server of its ice_servers is used");
        return Vec::new();
    };
    let mut servers = Vec::with_capacity(said.len());
    for (one, server) in said.into_iter().enumerate() {
        match server.try_into() {
            Ok(server) => servers.push(server),
            Err(_) => tracing::warn!(
                "{at}: number {} of its ice_servers is none, and is passed over",
                one + 1
            ),
        }
    }
    servers
}

/// Reads a settings file, each whole number `toml` has no room for as 0, and each float without
/// its exponent: others of this machine write those, and none is among what is read here.
fn parsed(mut text: String) -> Option<SettingsFile> {
    loop {
        let why = match toml::from_str(&text) {
            Ok(said) => return Some(said),
            Err(why) => why,
        };
        let (at, room) = wide(&text, why.span()?.start)?;
        text.replace_range(at, room);
    }
}

/// What to put where, for the number at a place of a text to be one there is room for: None where
/// none is there, or it is one already.
fn wide(text: &str, at: usize) -> Option<(Range<usize>, &'static str)> {
    let is_part = |one: char| one.is_ascii_alphanumeric() || "_+-.".contains(one);
    let (before, after) = (text.get(..at)?, text.get(at..)?);
    let from = before.trim_end_matches(is_part).len();
    let to = text.len() - after.trim_start_matches(is_part).len();
    let said = text[from..to].replace('_', "");
    if said.parse::<f64>().is_ok_and(f64::is_infinite) {
        let exponent = text[from..to].find(['e', 'E'])?;
        return Some((from + exponent..to, ""));
    }
    let digits = said.strip_prefix(['+', '-']).unwrap_or(&said);
    let (radix, digits) = match digits.get(..2) {
        Some("0x") => (16, &digits[2..]),
        Some("0o") => (8, &digits[2..]),
        Some("0b") => (2, &digits[2..]),
        _ => (10, digits),
    };
    let is_whole = !digits.is_empty() && digits.chars().all(|one| one.is_digit(radix));
    let sign = if said.starts_with('-') { "-" } else { "" };
    let fits = i64::from_str_radix(&format!("{sign}{digits}"), radix).is_ok();
    (is_whole && !fits).then_some((from..to, "0"))
}

/// The `ice_servers` of a settings file that others change.
pub struct Ice {
    path: PathBuf,
    stamp: (i64, u64),
    pub servers: Vec<IceServer>,
}

impl Ice {
    pub fn new(path: PathBuf) -> Self {
        Self {
            stamp: stamp(&path),
            servers: read_ice_servers_from(&path),
            path,
        }
    }

    /// Reads the file again where it has changed, and whether it names other servers now.
    pub fn is_changed(&mut self) -> bool {
        let now = stamp(&self.path);
        if now == self.stamp {
            return false;
        }
        // Looked at again once there is a descriptor to read it by.
        if std::fs::File::open(&self.path).is_err_and(|why| is_spent(&why)) {
            return false;
        }
        self.stamp = now;
        let servers = read_ice_servers_from(&self.path);
        let is_other = servers != self.servers;
        self.servers = servers;
        is_other
    }
}

/// `(mtime_ns, ino)` of a file, or `(0, 0)` when absent.
fn stamp(path: &Path) -> (i64, u64) {
    let Ok(meta) = std::fs::metadata(path) else {
        return (0, 0);
    };
    (meta.mtime() * 1_000_000_000 + meta.mtime_nsec(), meta.ino())
}

#[cfg(test)]
mod tests {
    use super::*;

    const TURN: &str = "[[ice_servers]]\nurls = [\"turn:turn.example.org\"]\n";

    /// settings.schema.json: "Shared by the daemon and the other hmz programs of the machine": what
    /// one of them keeps in it that this one has no room for hides nothing else.
    #[test]
    fn a_number_there_is_no_room_for_hides_no_server() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path().join("settings.toml");
        for seed in [
            "9223372036854775808",
            "+18_446_744_073_709_551_616",
            "-9223372036854775809",
            "[1, 9223372036854775808, 9223372036854775809]",
            "{ a = 9223372036854775808 } # 9223372036854775808",
            "0xffffffffffffffff",
            "1e999",
            "[-1.5E+999, 9223372036854775808, 1_0.0e9_99]",
        ] {
            let text = format!(
                "[workspaces.\"/w\".flows.\"./f.py\".params]\n\
                 said = \"= 9223372036854775808\"\nseed = {seed}\n\n{TURN}"
            );
            std::fs::write(&at, &text).unwrap();
            assert_eq!(read_ice_servers_from(&at).len(), 1, "{seed}");
        }
    }

    /// What is in use does not depend on when the program started: a file nobody can read names no
    /// server, as it changes too, so that one taken out of use does not go on being used.
    #[test]
    fn a_file_that_cannot_be_read_names_no_server() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path().join("settings.toml");
        for broken in [
            "[[ice_servers]\n",
            "a = 12345678901234567890x\n",
            "a = \n",
            "ice_servers = 1\n",
        ] {
            std::fs::write(&at, TURN).unwrap();
            let mut ice = Ice::new(at.clone());
            assert_eq!(ice.servers.len(), 1);
            assert!(!ice.is_changed());
            std::fs::write(at.with_extension("new"), broken).unwrap();
            std::fs::rename(at.with_extension("new"), &at).unwrap();
            assert!(ice.is_changed(), "{broken}");
            assert!(ice.servers.is_empty(), "{broken}");
            assert!(Ice::new(at.clone()).servers.is_empty(), "{broken}");
        }
    }

    #[test]
    fn a_server_that_is_none_hides_no_other() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path().join("settings.toml");
        let odd = "[[ice_servers]]\nurls = \"turn:odd.test\"\ncredentialType = \"password\"\n";
        std::fs::write(&at, format!("{odd}{TURN}{odd}")).unwrap();
        let read = read_ice_servers_from(&at);
        assert_eq!(read.len(), 1);
        assert_eq!(read[0].urls, ["turn:turn.example.org"]);
    }
}
