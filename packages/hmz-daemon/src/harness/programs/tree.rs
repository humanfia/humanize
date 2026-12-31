//! The processes of a program: it, and everything it started, wherever that went since.

use std::collections::HashSet;
use std::sync::{Arc, Mutex};

use crate::session::lock;
use crate::trace::processes::{About, Machine, Running, Table};

/// One of them, which no other process ever is.
type Whom = (i32, u64);

/// What is known of the processes of one program. Whoever was once told to be of it is until it
/// ends, whatever becomes of its parent.
pub(super) struct Tree {
    /// The program's own process, or None where it had gone before it was looked at.
    root: Option<Whom>,
    /// What the environment of all it starts holds, one of them ([`marks`]).
    marks: HashSet<String>,
    /// Where the marks of all programs with callbacks are kept, for one whose own is not known yet.
    learns: Option<Marks>,
    known: HashSet<Whom>,
    /// Those whose environment does not hold it, which it never will.
    others: HashSet<Whom>,
    table: Machine,
}

/// The marks of the programs that have callbacks: the controller gives each a value of its own.
pub(super) type Marks = Arc<Mutex<HashSet<String>>>;

impl Tree {
    /// Of a program that is told by this mark, or, where it has callbacks, by one it learns.
    pub fn new(pid: i32, mark: &str, learns: Option<Marks>) -> Self {
        let mut table = Machine::default();
        let root = table.one(pid).map(whom);
        Self {
            root,
            marks: HashSet::from([mark.to_owned()]),
            learns,
            known: root.into_iter().collect(),
            others: HashSet::new(),
            table,
        }
    }

    /// Reads what the controller gave the program to call back by, which all it starts has as well,
    /// and says whether that is known or never will be. The program alone is asked, and once: what
    /// it starts may say anything, and one that says another's is not taken for that.
    pub fn learns(&mut self) -> bool {
        let Some(all) = &self.learns else {
            return true;
        };
        let runs = self
            .root
            .filter(|root| self.table.one(root.0).map(whom) == Some(*root));
        let Some((pid, _)) = runs else {
            return true;
        };
        // Until it is the program it was made for, it is as its maker is, whose own mark, if this is
        // a program of another's itself, is of far more than this.
        let own = std::env::var(super::MARK).ok();
        let is_new = |one: &String| Some(one) != own.as_ref() && is_given(one);
        let Some(mark) = said(pid).filter(is_new) else {
            return false;
        };
        if lock(all).insert(mark.clone()) {
            self.marks.insert(mark);
            self.others.clear();
        }
        self.learns = None;
        true
    }

    /// All that runs of it now, those that ended and are not waited for yet left out.
    pub fn looks(&mut self) -> Vec<(Running, About)> {
        self.learns();
        let all = self.table.running();
        let there: HashSet<Whom> = all.iter().copied().map(whom).collect();
        self.known.retain(|one| there.contains(one));
        self.others.retain(|one| there.contains(one));
        for one in all.iter().copied() {
            let whom = whom(one);
            if self.known.contains(&whom) || self.others.contains(&whom) {
                continue;
            }
            let marked = marks(one.pid, &self.marks);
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
        sends(&mut self.table, one, signal);
    }
}

fn sends(table: &mut Machine, one: &Running, signal: i32) {
    if table.one(one.pid).map(whom) == Some(whom(*one)) {
        // SAFETY: a plain system call, of a process just seen to be the one meant.
        unsafe { libc::kill(one.pid, signal) };
    }
}

fn whom(one: Running) -> Whom {
    (one.pid, one.started)
}

/// Kills every process of this machine whose mark is begun as one of these, and answers how many
/// there were.
pub(super) fn swept(begun: &HashSet<String>) -> usize {
    let mut table = Machine::default();
    let all = table
        .running()
        .into_iter()
        .filter(|one| marks(one.pid, begun) == Some(true));
    let all: Vec<_> = all.collect();
    let runs = |one: &Running| table.about(one).is_some_and(|about| !about.ended);
    let all: Vec<_> = all.into_iter().filter(runs).collect();
    for one in &all {
        sends(&mut table, one, libc::SIGKILL);
    }
    all.len()
}

/// What the environment a process was started with has for a mark, "" for none, or None where that
/// is not to be told: one that is just becoming another program shows none. Only Linux says it.
fn said(pid: i32) -> Option<String> {
    if !cfg!(target_os = "linux") {
        return Some(String::new());
    }
    let held = match std::fs::read(format!("/proc/{pid}/environ")) {
        Ok(held) if held.is_empty() => return None,
        Ok(held) => held,
        // Another user's, which it was started as, or became by a program that makes it so.
        Err(why) => {
            let is_theirs = why.kind() == std::io::ErrorKind::PermissionDenied;
            return is_theirs.then(String::new);
        }
    };
    let mut held = held.split(|one| *one == 0);
    let named = |one: &[u8]| {
        one.strip_prefix(super::MARK.as_bytes())?
            .strip_prefix(b"=")
            .map(<[u8]>::to_vec)
    };
    let mark = held.find_map(named).unwrap_or_default();
    Some(String::from_utf8(mark).unwrap_or_default())
}

/// Whether that is what the controller gives: `<token>:<socket>`.
fn is_given(mark: &str) -> bool {
    let parts = mark.split_once(":/");
    let hex = |token: &str| token.bytes().all(|one| one.is_ascii_hexdigit());
    parts.is_some_and(|(token, socket)| token.len() >= 32 && hex(token) && !socket.is_empty())
}

/// Whether that is one begun as one of these.
fn marks(pid: i32, begun: &HashSet<String>) -> Option<bool> {
    said(pid).map(|said| begun.iter().any(|one| said.starts_with(one)))
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use std::process::{Child, Command, Stdio};

    use super::*;

    /// A program that does this first, and says so, all it starts having this value.
    fn starts(mark: &str, first: &str) -> Child {
        let mut shell = Command::new("/bin/sh");
        shell.args(["-c", &format!("{first}; echo; exec sleep 60")]);
        shell.env(super::super::MARK, mark).stdout(Stdio::piped());
        let mut shell = shell.spawn().unwrap();
        let mut said = [0];
        std::io::Read::read_exact(shell.stdout.as_mut().unwrap(), &mut said).unwrap();
        shell
    }

    /// REQ-DAEMON-104: one with callbacks is told by the value the controller gave it, which is
    /// read of the program alone, and every program it left behind by that.
    #[test]
    fn a_program_with_callbacks_is_told_by_what_the_controller_gave_it() {
        let token = hex::encode(uuid::Uuid::new_v4().as_bytes()).repeat(2);
        let marks = Marks::default();
        let mut shell = starts(&format!("{token}:/run/s"), "(setsid sleep 60 &)");
        let mut tree = Tree::new(shell.id() as i32, "none", Some(marks.clone()));
        assert!(tree.learns());
        assert_eq!(lock(&marks).len(), 1);
        let since = std::time::Instant::now();
        while tree.looks().len() < 2 {
            assert!(since.elapsed().as_secs() < 20, "the one left behind is not told");
        }
        shell.kill().unwrap();
        shell.wait().unwrap();
        assert_eq!(tree.looks().len(), 1);
        let marks = lock(&marks).clone();
        while swept(&marks) > 0 {}
        assert_eq!(tree.looks().len(), 0);
    }

    /// A value that is no callback's, or empty, is of nobody: all that has one would be ended.
    #[test]
    fn what_the_controller_does_not_give_tells_nothing() {
        for odd in ["", ":/s", "abc:/run/s", "none"] {
            let marks = Marks::default();
            let mut shell = starts(odd, ":");
            let mut tree = Tree::new(shell.id() as i32, "own", Some(marks.clone()));
            assert!(!tree.learns(), "{odd}");
            assert_eq!(lock(&marks).len(), 0);
            for (one, _) in tree.looks() {
                tree.sends(&one, libc::SIGKILL);
            }
            shell.wait().unwrap();
        }
    }
}
