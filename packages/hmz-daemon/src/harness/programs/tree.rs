//! The processes of a program: it, and everything it started, wherever that went since.

use std::collections::{HashMap, HashSet};
use std::sync::{Arc, Mutex};

use crate::session::lock;
use crate::trace::processes::{About, Machine, Running, Table};

/// One of them, which no other process ever is.
type Whom = (i32, u64);

/// What the controller gave one program to call back by, which all it starts has as well: 256 bits
/// of chance that nobody else has unless one of these handed it on. So a process is of the program
/// only where it has all of it, started no earlier than the program, and has nobody else's for a
/// parent: whose own is gone goes to one that is above the program, or to the first of all. One
/// that a program of another turn or a user starts with a copy of it has that one for a parent.
pub(super) struct Given {
    value: String,
    since: u64,
    above: HashSet<Whom>,
}

/// Those of all programs with callbacks.
pub(super) type Marks = Arc<Mutex<Vec<Arc<Given>>>>;

impl Given {
    fn is_held(&self, one: &Running) -> bool {
        one.started >= self.since && said(one.pid).as_ref() == Some(&self.value)
    }

    /// Those of `holding`, which all hold it, that are the program's: `ours` are known to be.
    fn tells(&self, holding: &[Running], all: &[Running], ours: &HashSet<Whom>) -> HashSet<Whom> {
        let by_pid: HashMap<i32, Whom> = all.iter().map(|one| (one.pid, whom(*one))).collect();
        let mut told: HashSet<Whom> = HashSet::new();
        loop {
            let before = told.len();
            for one in holding {
                let parent = by_pid.get(&one.ppid);
                let left = one.ppid <= 1;
                let is = |of: &HashSet<Whom>| parent.is_some_and(|parent| of.contains(parent));
                // The parent may have gone as they were listed: the next look says whose it is.
                if left || is(&self.above) || is(ours) || is(&told) {
                    told.insert(whom(*one));
                }
            }
            if told.len() == before {
                return told;
            }
        }
    }
}

/// What is known of the processes of one program. Whoever was once told to be of it is until it
/// ends, whatever becomes of its parent.
pub(super) struct Tree {
    /// The program's own process, or None where it had gone before it was looked at.
    root: Option<Whom>,
    /// What the environment of all it starts begins its mark with, where it has no callbacks.
    mark: String,
    /// What it has where it has some, once that is known.
    given: Option<Arc<Given>>,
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
            given: None,
            known: root.into_iter().collect(),
            others: HashSet::new(),
            table,
        }
    }

    /// Reads what the controller gave the program to call back by, and says whether that is known
    /// or never will be. The program alone is asked, just as it was started and never again: what
    /// is in its environment is its own to write over later. One that says what another has, which
    /// that one had before this was started, is not believed.
    ///
    /// The controller says it to nobody else. So of a program that has ended before it could be
    /// asked, what it left in a group and with a parent of its own is not told.
    pub fn learns(&mut self, marks: &Marks) -> bool {
        if self.given.is_some() || cfg!(not(target_os = "linux")) {
            return true;
        }
        let all = self.table.running();
        let by_pid: HashMap<i32, Running> = all.iter().map(|one| (one.pid, *one)).collect();
        let root = self.root.and_then(|root| by_pid.get(&root.0));
        let Some(root) = root.filter(|root| Some(whom(**root)) == self.root) else {
            return true;
        };
        let Some(value) = said(root.pid).filter(|one| is_given(one)) else {
            return false;
        };
        let mut above = HashSet::new();
        let mut at = root.ppid;
        while let Some(one) = by_pid.get(&at).filter(|one| above.insert(whom(**one))) {
            at = one.ppid;
        }
        // Whoever made it among them, whose own is of far more than this.
        let mut older = all.iter().filter(|one| one.started < root.started);
        let mut marks = lock(marks);
        if marks.iter().any(|one| one.value == value)
            || older.any(|one| said(one.pid).as_ref() == Some(&value))
        {
            return true;
        }
        let given = Arc::new(Given {
            value,
            since: root.started,
            above,
        });
        marks.push(given.clone());
        self.given = Some(given);
        self.others.clear();
        true
    }

    /// All that runs of it now, those that ended and are not waited for yet left out.
    pub fn looks(&mut self) -> Vec<(Running, About)> {
        let all = self.table.running();
        let there: HashSet<Whom> = all.iter().copied().map(whom).collect();
        self.known.retain(|one| there.contains(one));
        self.others.retain(|one| there.contains(one));
        let given = self.given.clone();
        let mut holding = Vec::new();
        for one in all.iter().copied() {
            let whom = whom(one);
            if self.known.contains(&whom) || self.others.contains(&whom) {
                continue;
            }
            let marked = marks(one.pid, &self.mark);
            if marked == Some(true) || self.is_in_its_group(one.pid) {
                self.known.insert(whom);
            } else if given.as_ref().is_some_and(|given| given.is_held(&one)) {
                holding.push(one);
            } else if marked.is_some() {
                self.others.insert(whom);
            }
        }
        if let Some(given) = given {
            let told = given.tells(&holding, &all, &self.known);
            self.known.extend(told);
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

/// Kills every process of this machine whose mark begins with this one, or that has what one of
/// these programs was given, and answers how many there were.
pub(super) fn swept(mark: &str, given: &[Arc<Given>]) -> usize {
    let mut table = Machine::default();
    let all = table.running();
    let runs = |one: &&Running| table.about(one).is_some_and(|about| !about.ended);
    let live: Vec<Running> = all.iter().filter(runs).copied().collect();
    let mut found: HashSet<Whom> = HashSet::new();
    found.extend(
        live.iter()
            .filter(|one| marks(one.pid, mark) == Some(true))
            .map(|one| whom(*one)),
    );
    for given in given {
        let holding: Vec<_> = live
            .iter()
            .filter(|one| given.is_held(one))
            .copied()
            .collect();
        found.extend(given.tells(&holding, &all, &HashSet::new()));
    }
    for one in live.iter().filter(|one| found.contains(&whom(**one))) {
        sends(&mut table, one, libc::SIGKILL);
    }
    found.len()
}

/// What the environment a process was started with has for a mark, "" for nothing, or None where that
/// is not to be told: one that is just becoming another program shows none. Only Linux says it.
#[cfg(target_os = "linux")]
fn said(pid: i32) -> Option<String> {
    let held = match std::fs::read(format!("/proc/{pid}/environ")) {
        Ok(held) if held.is_empty() => return None,
        Ok(held) => held,
        // Another user's, which it was started as, or became by a program that makes it so.
        Err(why) => {
            let is_theirs = why.kind() == std::io::ErrorKind::PermissionDenied;
            return is_theirs.then(String::new);
        }
    };
    let name = format!("{}=", super::MARK);
    let mut held = held.split(|one| *one == 0);
    let value = held.find_map(|one| one.strip_prefix(name.as_bytes()));
    Some(String::from_utf8_lossy(value.unwrap_or_default()).into_owned())
}

#[cfg(not(target_os = "linux"))]
fn said(_: i32) -> Option<String> {
    Some(String::new())
}

/// Whether that is what the controller gives: `<token>:<socket>`.
fn is_given(mark: &str) -> bool {
    let parts = mark.split_once(":/");
    let hex = |token: &str| token.bytes().all(|one| one.is_ascii_hexdigit());
    parts.is_some_and(|(token, socket)| token.len() == 64 && hex(token) && !socket.is_empty())
}

/// Whether what it has begins so, or None where that is not to be told.
fn marks(pid: i32, mark: &str) -> Option<bool> {
    said(pid).map(|said| said.starts_with(mark))
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use std::process::{Child, Command, Stdio};
    use std::time::{Duration, Instant};

    use super::*;

    /// A program with this value that does this, once it has begun, and ends as this does.
    struct Ran(Child);

    impl Ran {
        fn new(mark: &str, does: &str) -> Self {
            let mut shell = Command::new("/bin/sh");
            shell.args(["-c", &format!("{does}; echo; exec sleep 60")]);
            shell.env(super::super::MARK, mark).stdout(Stdio::piped());
            let mut shell = shell.spawn().unwrap();
            let mut said = [0];
            std::io::Read::read_exact(shell.stdout.as_mut().unwrap(), &mut said).unwrap();
            Self(shell)
        }

        fn pid(&self) -> i32 {
            self.0.id() as i32
        }
    }

    impl Drop for Ran {
        fn drop(&mut self) {
            let mut tree = Tree::new(self.pid(), "none");
            for (one, _) in tree.looks() {
                tree.sends(&one, libc::SIGKILL);
            }
            let _ = self.0.wait();
        }
    }

    fn value() -> String {
        let half = || hex::encode(uuid::Uuid::new_v4().as_bytes());
        format!("{}{}:/run/s", half(), half())
    }

    fn learnt(ran: &Ran, marks: &Marks) -> Tree {
        let mut tree = Tree::new(ran.pid(), "none");
        assert!(tree.learns(marks));
        tree
    }

    fn holds(tree: &mut Tree, count: usize) {
        let since = Instant::now();
        while tree.looks().len() != count {
            assert!(
                since.elapsed() < Duration::from_secs(20),
                "not {count} of it"
            );
        }
    }

    /// REQ-HRNDRV-058: one with callbacks is told by the value the controller gave it, and so is
    /// each program it left behind.
    #[test]
    fn req_hrndrv_058_what_one_with_callbacks_left_behind_is_told_and_ended() {
        let marks = Marks::default();
        let mut ran = Ran::new(&value(), "(setsid sleep 60 &)");
        let mut tree = learnt(&ran, &marks);
        assert_eq!(lock(&marks).len(), 1);
        holds(&mut tree, 2);
        ran.0.kill().unwrap();
        ran.0.wait().unwrap();
        holds(&mut tree, 1);
        let given = lock(&marks).clone();
        while swept("none", &given) > 0 {}
        holds(&mut tree, 0);
    }

    /// REQ-DAEMON-104: a process that another program, or a user, starts with a copy of the value
    /// is that one's, and is neither told to be of the first nor ended with it.
    #[test]
    fn req_daemon_104_a_copy_of_the_value_does_not_make_a_process_of_another_its_own() {
        let marks = Marks::default();
        let own = value();
        let first = Ran::new(&own, ":");
        let mut tree = learnt(&first, &marks);
        let copies = format!("HMZ_CALLBACK={own} sleep 60 & :");
        // Of another turn, and of nobody's.
        let others = [Ran::new(&value(), &copies), Ran::new("", &copies)];
        std::thread::sleep(Duration::from_millis(50));
        assert_eq!(tree.looks().len(), 1);
        let given = lock(&marks).clone();
        // It alone is ended.
        assert_eq!(swept("none", &given), 1);
        for one in &others {
            let mut of = Tree::new(one.pid(), "none");
            holds(&mut of, 2);
        }
    }

    /// REQ-DAEMON-104: a program that says it has the value of another that runs is not believed.
    #[test]
    fn req_daemon_104_a_program_that_says_the_value_of_another_has_none() {
        let own = value();
        let first = Ran::new(&own, ":");
        std::thread::sleep(Duration::from_millis(50));
        let liar = Ran::new(&own, ":");
        for marks in [Marks::default(), Marks::default()] {
            let mut tree = learnt(&liar, &marks);
            assert_eq!(lock(&marks).len(), 0);
            assert_eq!(tree.looks().len(), 1);
        }
        drop(first);
    }

    /// A value that is no callback's, or empty, is of nobody: all that has one would be ended.
    #[test]
    fn what_the_controller_does_not_give_tells_nothing() {
        for odd in ["", ":/s", "abc:/run/s", "none"] {
            let marks = Marks::default();
            let ran = Ran::new(odd, ":");
            let mut tree = Tree::new(ran.pid(), "own");
            assert!(!tree.learns(&marks), "{odd}");
            assert_eq!(lock(&marks).len(), 0);
        }
    }
}
