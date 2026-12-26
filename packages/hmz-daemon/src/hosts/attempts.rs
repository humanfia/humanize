//! The starts of epics reserved at this daemon, by the name each is called.

use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::Path;
use std::sync::{Arc, OnceLock};

use regex::Regex;
use serde_json::Value;

use super::{Hosted, Hosts, Key, Subscription, stand, starting};
use crate::api::workspace::resolved;
use crate::epic::under;
use crate::rpc::RpcError;
use crate::session::lock;

/// The record of an epic, in its directory.
const JOURNAL: &str = "epic.jsonl";

/// Refuses what no start is called, 400; any start on a host that runs no `flows`; and one named
/// for another daemon, which alone can say what became of it.
pub fn checked(
    attempt: &str,
    flows: bool,
    daemon: impl FnOnce() -> anyhow::Result<String>,
) -> Result<(), RpcError> {
    static NAMED: OnceLock<Regex> = OnceLock::new();
    let named = NAMED.get_or_init(|| {
        let said = r"\A(?:([0-9a-f]{12})_)?[A-Za-z0-9_-]+\z";
        Regex::new(said).expect("a pattern")
    });
    let found = named
        .captures(attempt)
        .filter(|_| (8..=128).contains(&attempt.len()));
    let found = found
        .ok_or_else(|| RpcError::bad_request("attempt is 8 to 128 letters, digits, '-' or '_'."))?;
    if !flows {
        return Err(RpcError::conflict("a start is reserved on a host of flows"));
    }
    let Some(other) = found.get(1).map(|one| one.as_str()) else {
        return Ok(());
    };
    let own = daemon().map_err(|why| RpcError::internal(format!("{why:#}")))?;
    if other == own {
        return Ok(());
    }
    let why = format!("{attempt} names another daemon ({other}).");
    Err(RpcError::conflict(why))
}

impl Hosts {
    /// Reserves a start of an epic for the subscription that is to ask it: from now until the
    /// host answered that start, or the subscription ended before asking it.
    pub async fn reserves(
        self: &Arc<Self>,
        attempt: &str,
        sub: &Arc<Subscription>,
    ) -> Result<(), RpcError> {
        let hosted = &sub.hosted;
        if !self.stores_here(hosted) {
            return Err(RpcError::conflict(
                "This host's runner keeps its epics in another store, or says not where: stop \
                 the host, and start the epic again.",
            ));
        }
        self.reserve(&hosted.workspace, attempt, sub)?;
        // Looked for once reserved: a start of that name handed over meanwhile is among its
        // host's starting by then, or its epic in place.
        if self.taken(&hosted.workspace, attempt).await {
            let why = format!("{attempt} was started already.");
            return Err(RpcError::conflict(why));
        }
        attempt.clone_into(&mut lock(&sub.attempt));
        Ok(())
    }

    fn reserve(
        self: &Arc<Self>,
        workspace: &str,
        attempt: &str,
        sub: &Arc<Subscription>,
    ) -> Result<(), RpcError> {
        let key = (workspace.to_owned(), attempt.to_owned());
        let (hosts, held, mine) = (self.clone(), key.clone(), Arc::downgrade(sub));
        sub.holding(
            || {
                let mut state = lock(&self.state);
                if state.attempts.contains_key(&key) {
                    let why = format!("{attempt} is starting already.");
                    return Err(RpcError::conflict(why));
                }
                state.attempts.insert(key.clone(), (sub.clone(), false));
                Ok(())
            },
            Box::new(move || {
                let mut state = lock(&hosts.state);
                // Another's by now, where a start of this one's was refused and it was reserved again.
                let mine = |of: &Arc<Subscription>| std::ptr::eq(Arc::as_ptr(of), mine.as_ptr());
                if state
                    .attempts
                    .get(&held)
                    .is_some_and(|one| mine(&one.0) && !one.1)
                {
                    state.attempts.remove(&held);
                }
            }),
        )
    }

    /// Whether a start of that name is reserved here.
    pub fn attempted(&self, workspace: &str, attempt: &str) -> bool {
        let key = (workspace.to_owned(), attempt.to_owned());
        lock(&self.state).attempts.contains_key(&key)
    }

    /// Holds a reserved start while its subscription hands it to the host.
    pub fn handing(
        self: &Arc<Self>,
        workspace: &str,
        attempt: &str,
        sub: &Subscription,
    ) -> Result<Handing, RpcError> {
        let key = (workspace.to_owned(), attempt.to_owned());
        let mut state = lock(&self.state);
        match state.attempts.get_mut(&key) {
            Some(held) if held.0.is(sub) => held.1 = true,
            _ => {
                let why = format!("{attempt} is no start this frontend reserved.");
                return Err(RpcError::conflict(why));
            }
        }
        Ok(Handing(self.clone(), key))
    }

    /// Whether the runner of a host says it writes its epics where this daemon keeps its own.
    fn stores_here(&self, hosted: &Hosted) -> bool {
        let said = starting::recorded(&hosted.record);
        let theirs = said["data"].as_str().map(Path::new);
        theirs.is_some_and(|one| one.is_absolute() && resolved(one) == resolved(&self.places.data))
    }

    /// Whether a start of that name is under way at a host of the workspace that answers, or
    /// made an epic of it.
    async fn taken(&self, workspace: &str, attempt: &str) -> bool {
        let mut held = self.listed();
        held.retain(|one| one.workspace == workspace);
        let named = |one: &Value| one == attempt;
        let starting = |said: &Value| {
            let starting = said["starting"].as_array();
            starting.is_some_and(|one| one.iter().any(named))
        };
        if stand(&held).await.iter().any(starting) {
            return true;
        }
        let (epics, workspace) = (self.places.epics_dir(), workspace.to_owned());
        let attempt = attempt.to_owned();
        let made = move || made(&epics, &workspace, &attempt);
        tokio::task::spawn_blocking(made).await.unwrap_or(false)
    }
}

/// Whether an epic in place of a workspace says it was made by a start of that name.
fn made(epics: &Path, workspace: &str, attempt: &str) -> bool {
    let kept = under(epics, Path::new(workspace));
    let there = std::fs::read_dir(kept).into_iter().flatten().flatten();
    // One whose name starts with a dot is being made.
    there
        .filter(|one| !one.file_name().as_encoded_bytes().starts_with(b"."))
        .filter_map(|one| began(&one.path()))
        .any(|began| began["attempt"] == attempt && began["workspace"] == workspace)
}

/// The first line of an epic's record, where it reads as one.
fn began(epic: &Path) -> Option<Value> {
    let record = BufReader::new(File::open(epic.join(JOURNAL)).ok()?);
    let mut lines = record.split(b'\n');
    let first = lines.find(|one| one.as_ref().map_or(true, |line| !line.is_empty()))?;
    let said: Value = serde_json::from_slice(&first.ok()?).ok()?;
    (said["event"] == "began").then_some(said)
}

/// A reserved start being handed to its host, let go of as this is dropped.
pub struct Handing(Arc<Hosts>, Key);

impl Drop for Handing {
    fn drop(&mut self) {
        lock(&self.0.state).attempts.remove(&self.1);
    }
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;

    use super::*;

    fn said(attempt: &str) -> Result<(), (i64, String)> {
        let own = || Ok("0123456789ab".to_owned());
        checked(attempt, true, own).map_err(|why| (why.code, why.message))
    }

    #[test]
    fn a_name_for_another_daemon_is_refused() {
        assert_eq!(said("0123456789ab_x"), Ok(()));
        assert_eq!(said("ffffffffffff-x"), Ok(()));
        assert_eq!(said("FFFFFFFFFFFF_x"), Ok(()));
        let why = "ffffffffffff_x names another daemon (ffffffffffff).";
        assert_eq!(said("ffffffffffff_x"), Err((409, why.to_owned())));
        // Nothing follows what would name a daemon, so nothing does.
        assert_eq!(said("ffffffffffff_"), Ok(()));
        assert_eq!(said("attempt-1\n").unwrap_err().0, 400);
    }

    proptest! {
        #[test]
        fn a_name_is_letters_digits_dashes_and_underscores(name in "[a-zA-Z0-9_ .:-]{0,140}") {
            let plain = name.bytes().all(|one| one.is_ascii_alphanumeric() || b"-_".contains(&one));
            let good = plain && (8..=128).contains(&name.len());
            let refused = said(&name).is_err_and(|why| why.0 == 400);
            prop_assert_eq!(good, !refused);
        }
    }
}
