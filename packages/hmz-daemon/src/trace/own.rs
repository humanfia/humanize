//! Humanize's own processes, told from what a run starts: a flow's worker and the drivers, whose
//! children are the run's as this process's are.

use std::collections::BTreeSet;
use std::io;
use std::sync::Mutex;

use tokio::process::{Child, Command};

use super::sampler::Roots;
use crate::lifecycle::apart;
use crate::session::lock;

static OWN: Mutex<BTreeSet<i32>> = Mutex::new(BTreeSet::new());

/// One of Humanize's own processes, until it was waited for and this is dropped.
pub struct Own(i32);

#[cfg(test)]
impl Own {
    pub fn pid(&self) -> i32 {
        self.0
    }
}

impl Drop for Own {
    fn drop(&mut self) {
        lock(&OWN).remove(&self.0);
    }
}

/// Starts one of Humanize's own. Whoever asks for the roots meanwhile waits until it is among
/// them, so that it is never taken for a program of a run.
pub fn starts(command: &mut Command) -> io::Result<(Child, Option<Own>)> {
    let mut own = lock(&OWN);
    apart(command.as_std_mut());
    let child = command.spawn()?;
    let pid = child.id().and_then(|one| i32::try_from(one).ok());
    own.extend(pid);
    Ok((child, pid.map(Own)))
}

/// Counts a child of this process that it started another way among Humanize's own.
pub fn counts(pid: i32) -> Own {
    lock(&OWN).insert(pid);
    Own(pid)
}

/// What the programs of the run this process holds are started from.
pub fn roots() -> Roots {
    Roots {
        ours: vec![std::process::id() as i32],
        started: lock(&OWN).iter().copied().collect(),
        turns: Vec::new(),
    }
}
