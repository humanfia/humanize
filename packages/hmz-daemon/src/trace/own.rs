//! Humanize's own processes, told from what a run starts: a flow's worker and the drivers, whose
//! children are the run's as this process's are.

use std::collections::BTreeSet;
use std::io;
use std::sync::Mutex;

use tokio::process::{Child, Command};

use super::noted;
use super::processes::{Machine, Running, Table as _};
use super::sampler::Roots;
use crate::lifecycle::apart;
use crate::session::lock;

static OWN: Mutex<BTreeSet<i32>> = Mutex::new(BTreeSet::new());
static TURNS: Mutex<Vec<Running>> = Mutex::new(Vec::new());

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

/// Counts a worker that the coganchor controller started for this process among Humanize's own, and
/// notes it for whoever settles what this process leaves.
pub fn counts_there(pid: i32) -> Own {
    if let Some(one) = Machine::default().one(pid) {
        noted::notes(&one);
    }
    counts(pid)
}

/// The process another program started for a turn's CLI: the run's, with all it starts, until this
/// is dropped.
pub struct Hosted(Running);

impl Hosted {
    pub fn pid(&self) -> i32 {
        self.0.pid
    }
}

impl Drop for Hosted {
    fn drop(&mut self) {
        let mut turns = lock(&TURNS);
        if let Some(at) = turns.iter().position(|one| *one == self.0) {
            turns.swap_remove(at);
        }
    }
}

/// Counts a process among the turns of the run, and notes it as [`counts_there`] does; None where
/// there is none of that number. Which one it is is settled now, as the number may be given to
/// another once it has ended.
pub fn hosts(pid: i32) -> Option<Hosted> {
    let one = Machine::default().one(pid)?;
    noted::notes(&one);
    lock(&TURNS).push(one);
    Some(Hosted(one))
}

/// What the programs of the run this process holds are started from.
pub fn roots() -> Roots {
    Roots {
        ours: vec![std::process::id() as i32],
        started: lock(&OWN).iter().copied().collect(),
        turns: lock(&TURNS).clone(),
    }
}
