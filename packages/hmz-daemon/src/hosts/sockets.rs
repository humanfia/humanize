//! The sockets that the flows of a runner or a daemon of an earlier release called back on, left
//! there by one that was killed. Those of this one are coganchor's.

use std::fs;
use std::os::unix::fs::{FileTypeExt, MetadataExt};
use std::path::{Path, PathBuf};

use super::{Hosts, running};

/// How much of what names a runner's record names its sockets too.
const SAID: usize = 8;
/// What those of a daemon are named by, which no runner's are.
pub const DAEMON: &str = "daemon";
/// How many hexadecimal digits each is named by, those that say whose it is included.
const NAMED: usize = 12;

/// The sockets under a directory that are named by `whose`: this user's own, and nothing else that
/// has such a name.
pub fn left(under: &Path, whose: &str) -> Vec<PathBuf> {
    let own = |name: &str| {
        let own = name.strip_prefix("flow-")?.strip_suffix(".sock")?;
        let own = own.strip_prefix(whose)?;
        let hex = |one: u8| matches!(one, b'0'..=b'9' | b'a'..=b'f');
        (whose.len() + own.len() == NAMED && own.bytes().all(hex)).then_some(())
    };
    let user = nix::unistd::getuid().as_raw();
    let there = fs::read_dir(under).into_iter().flatten().flatten();
    there
        .filter(|one| one.file_name().to_str().and_then(own).is_some())
        // Of a link, what it is itself.
        .filter(|one| {
            let of = one.metadata();
            of.is_ok_and(|of| of.file_type().is_socket() && of.uid() == user)
        })
        .map(|one| one.path())
        .collect()
}

/// What the sockets of the runner of a record are named by.
pub fn whose(record: &Path) -> String {
    let key = record.file_stem().unwrap_or_default().to_string_lossy();
    key.chars().take(SAID).collect()
}

impl Hosts {
    /// Removes the sockets of a runner that has ended, whose record is locked meanwhile.
    pub(super) fn unsockets(&self, record: &Path) {
        let whose = whose(record);
        if whose.len() < SAID {
            return;
        }
        let left = left(&self.places.machine, &whose);
        // Looked for after them: a runner has its record before it has any socket.
        let others = || {
            let records = fs::read_dir(self.places.machine.join("hosts"));
            let mut records = records
                .into_iter()
                .flatten()
                .flatten()
                .map(|one| one.path());
            records.any(|one| one != record && self::whose(&one) == whose && running(&one))
        };
        if !left.is_empty() && !others() {
            for one in left {
                let _ = fs::remove_file(one);
            }
        }
    }
}
