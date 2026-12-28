//! The sockets that the flows of a runner called back on, left there by one that was killed.

use std::fs;
use std::path::Path;

use super::{Hosts, running};
use crate::flow::sockets_left;

/// How much of what names a runner's record names its sockets too.
const SAID: usize = 8;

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
        let left = sockets_left(&self.places.machine, &whose);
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
