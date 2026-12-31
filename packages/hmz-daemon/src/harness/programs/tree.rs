//! The processes of a program: it, and everything it started, wherever that went since.

use std::collections::HashSet;

use crate::trace::processes::{About, Machine, Running, Table};

/// One of them, which no other process ever is.
type Whom = (i32, u64);

/// What is known of the processes of one program. Whoever was once told to be of it is until it
/// ends, whatever becomes of its parent.
pub(super) struct Tree {
    /// The program's own process, or None where it had gone before it was looked at.
    root: Option<Whom>,
    /// What the environment of all it starts holds ([`marks`]).
    mark: String,
    known: HashSet<Whom>,
    /// Those whose environment does not hold it, which it never will.
    others: HashSet<Whom>,
    table: Machine,
}

impl Tree {
    pub fn new(pid: i32, mark: &str) -> Self {
        let mut table = Machine::default();
        let root = table.one(pid).map(whom);
        Self {
            root,
            mark: mark.to_owned(),
            known: root.into_iter().collect(),
            others: HashSet::new(),
            table,
        }
    }

    /// All that runs of it now, those that ended and are not waited for yet left out.
    pub fn looks(&mut self) -> Vec<(Running, About)> {
        let all = self.table.running();
        let there: HashSet<Whom> = all.iter().copied().map(whom).collect();
        self.known.retain(|one| there.contains(one));
        self.others.retain(|one| there.contains(one));
        for one in all.iter().copied() {
            let whom = whom(one);
            if self.known.contains(&whom) || self.others.contains(&whom) {
                continue;
            }
            let marked = marks(one.pid, &self.mark);
            if marked == Some(true) || self.is_in_its_group(one.pid) {
                self.known.insert(whom);
            } else if marked.is_some() {
                self.others.insert(whom);
            }
        }
        // A child is of whoever its parent is of, and may stand before it here.
        loop {
            let of: HashSet<i32> = self.known.iter().map(|one| one.0).collect();
            let children = all.iter().filter(|one| of.contains(&one.ppid));
            let more: Vec<Whom> = children.copied().map(whom).collect();
            let before = self.known.len();
            self.known.extend(more);
            if self.known.len() == before {
                break;
            }
        }
        let mut held = Vec::new();
        for one in all {
            if !self.known.contains(&whom(one)) {
                continue;
            }
            match self.table.about(&one) {
                Some(about) if !about.ended => held.push((one, about)),
                _ => {}
            }
        }
        held
    }

    /// Whether a process is in the group the program leads, asked while that runs: its number is
    /// nobody else's until then.
    fn is_in_its_group(&mut self, pid: i32) -> bool {
        let Some(root) = self.root.filter(|root| self.known.contains(root)) else {
            return false;
        };
        // SAFETY: a plain system call that reads the group of a process.
        unsafe { libc::getpgid(pid) == root.0 }
    }

    /// Whether one of them is the program itself.
    pub fn is_root(&self, one: &Running) -> bool {
        self.root == Some(whom(*one))
    }

    /// Sends one of them a signal, or does nothing where it has ended.
    pub fn sends(&mut self, one: &Running, signal: i32) {
        if self.table.one(one.pid).map(whom) == Some(whom(*one)) {
            // SAFETY: a plain system call, of a process just seen to be the one meant.
            unsafe { libc::kill(one.pid, signal) };
        }
    }
}

fn whom(one: Running) -> Whom {
    (one.pid, one.started)
}

/// Kills every process of this machine that a mark begun so marks, and answers how many there were.
pub(super) fn swept(mark: &str) -> usize {
    let mut table = Machine::default();
    let all = table
        .running()
        .into_iter()
        .filter(|one| marks(one.pid, mark) == Some(true));
    let all: Vec<_> = all.collect();
    let runs = |one: &Running| table.about(one).is_some_and(|about| !about.ended);
    let all: Vec<_> = all.into_iter().filter(runs).collect();
    let mut tree = Tree::new(0, mark);
    all.iter().for_each(|one| tree.sends(one, libc::SIGKILL));
    all.len()
}

/// Whether the environment a process was started with holds a mark, or None where that is not to be
/// told: one that is just becoming another program shows none. Only Linux says it.
#[cfg(target_os = "linux")]
fn marks(pid: i32, mark: &str) -> Option<bool> {
    let held = match std::fs::read(format!("/proc/{pid}/environ")) {
        Ok(held) if held.is_empty() => return None,
        Ok(held) => held,
        // Another user's, which it was started as, or became by a program that makes it so.
        Err(why) => return (why.kind() == std::io::ErrorKind::PermissionDenied).then_some(false),
    };
    let mark = format!("{}={mark}", super::MARK);
    let mut held = held.split(|one| *one == 0);
    Some(held.any(|one| one.starts_with(mark.as_bytes())))
}

#[cfg(not(target_os = "linux"))]
fn marks(_: i32, _: &str) -> Option<bool> {
    Some(false)
}
