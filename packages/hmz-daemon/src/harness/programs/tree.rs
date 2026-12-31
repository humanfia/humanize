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
        if self.given.is_some() || cfg!(not(any(target_os = "linux", target_os = "macos"))) {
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

/// Whether an environment, as the system says one, holds a mark.
fn holds(environ: &[u8], mark: &str) -> bool {
    let mark = format!("{}={mark}", super::MARK);
    let mut held = environ.split(|one| *one == 0);
    held.any(|one| one.starts_with(mark.as_bytes()))
}

/// The environment a process was started with, empty for another user's, or None where that is not
/// to be told: one that is just becoming another program shows none.
#[cfg(target_os = "linux")]
fn environ(pid: i32) -> Option<Vec<u8>> {
    match std::fs::read(format!("/proc/{pid}/environ")) {
        Ok(held) => (!held.is_empty()).then_some(held),
        // Another user's, which it was started as, or became by a program that makes it so.
        Err(why) => (why.kind() == std::io::ErrorKind::PermissionDenied).then(Vec::new),
    }
}

/// The same on a Mac, which shows none either of a program that comes with the system.
#[cfg(target_os = "macos")]
fn environ(pid: i32) -> Option<Vec<u8>> {
    let mut name = [libc::CTL_KERN, libc::KERN_PROCARGS2, pid];
    let mut size: libc::size_t = 0;
    let mut asks = |into: *mut libc::c_void, size: &mut libc::size_t| {
        // SAFETY: at most `size` bytes are written to `into`, and none where that is null.
        let got = unsafe {
            let none = std::ptr::null_mut();
            libc::sysctl(name.as_mut_ptr(), 3, into, size, none, 0)
        };
        (got == 0).then_some(())
    };
    asks(std::ptr::null_mut(), &mut size)?;
    let mut held = vec![0_u8; size];
    asks(held.as_mut_ptr().cast(), &mut size)?;
    held.truncate(size);
    let environ = after_arguments(&held).filter(|one| !one.is_empty())?;
    Some(environ.to_vec())
}

/// The environment in what a Mac says a process was started with: how many arguments it has, the
/// path of its program, zeros up to the next multiple of 8, those arguments and the environment.
#[cfg(any(target_os = "macos", test))]
fn after_arguments(held: &[u8]) -> Option<&[u8]> {
    let (count, held) = held.split_first_chunk::<4>()?;
    let past = |held: &[u8]| Some(held.iter().position(|one| *one == 0)? + 1);
    let mut held = &held[past(held)?..];
    held = &held[held.iter().take_while(|one| **one == 0).count()..];
    for _ in 0..i32::from_ne_bytes(*count) {
        held = &held[past(held)?..];
    }
    Some(held)
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
fn environ(_: i32) -> Option<Vec<u8>> {
    Some(Vec::new())
}

/// What it has for a mark, "" for nothing, or None where that is not to be told.
fn said(pid: i32) -> Option<String> {
    let held = environ(pid)?;
    let name = format!("{}=", super::MARK);
    let mut held = held.split(|one| *one == 0);
    let value = held.find_map(|one| one.strip_prefix(name.as_bytes()));
    Some(String::from_utf8_lossy(value.unwrap_or_default()).into_owned())
}

/// Whether that is what the controller gives: `<token>:<socket>`.
fn is_given(mark: &str) -> bool {
    let parts = mark.split_once(":/");
    let hex = |token: &str| token.bytes().all(|one| one.is_ascii_hexdigit());
    parts.is_some_and(|(token, socket)| token.len() == 64 && hex(token) && !socket.is_empty())
}

/// Whether what it was started with holds a mark, or None where that is not to be told.
fn marks(pid: i32, mark: &str) -> Option<bool> {
    environ(pid).map(|held| holds(&held, mark))
}

#[cfg(all(test, target_os = "linux"))]
mod live {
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

#[cfg(test)]
mod tests {
    use super::*;

    /// A Mac tells the environment of a program that did not come with it: an orphan in a session of
    /// its own, whose only tie to its program is its mark, is found by that and ended. It is this
    /// very executable, run again.
    #[cfg(target_os = "macos")]
    #[test]
    fn a_mac_finds_an_orphan_by_its_mark() {
        use std::os::unix::process::CommandExt;
        use std::time::{Duration, Instant};

        const WAITS: &str = "HMZ_TEST_WAITS_AS_AN_ORPHAN";
        if std::env::var_os(WAITS).is_some() {
            std::thread::sleep(Duration::from_secs(60));
            return;
        }
        let path = concat!(module_path!(), "::a_mac_finds_an_orphan_by_its_mark");
        let (mark, other) = (super::super::name(), super::super::name());
        let mut starts = std::process::Command::new("/bin/sh");
        starts
            .args(["-c", "\"$@\" </dev/null >/dev/null 2>&1 & echo $!", "sh"])
            .arg(std::env::current_exe().unwrap())
            .args(["--exact", path.split_once("::").unwrap().1])
            .env(WAITS, "1")
            .env(super::super::MARK, format!("{mark}:/dev/null"));
        // SAFETY: one system call between fork and exec.
        unsafe {
            starts.pre_exec(|| match libc::setsid() {
                -1 => Err(std::io::Error::last_os_error()),
                _ => Ok(()),
            });
        }
        let said = starts.output().unwrap().stdout;
        let pid: i32 = String::from_utf8(said).unwrap().trim().parse().unwrap();
        let within = |what: &str, done: &mut dyn FnMut() -> bool| {
            let since = Instant::now();
            while !done() {
                assert!(since.elapsed() < Duration::from_secs(20), "{what}");
                std::thread::sleep(Duration::from_millis(20));
            }
        };
        // Until then it is the shell yet, which comes with the system.
        within("it shows its mark", &mut || marks(pid, &mark) == Some(true));
        assert_eq!(marks(pid, &other), Some(false));
        // Of a program that has gone: its pid is no process's, as 0 is on a Mac.
        let mut finds = Tree::new(i32::MAX, &mark);
        let found: Vec<i32> = finds.looks().iter().map(|one| one.0.pid).collect();
        assert_eq!(found, [pid]);
        assert!(Tree::new(i32::MAX, &other).looks().is_empty());
        assert_eq!(swept(&other, &[]), 0);
        assert_eq!(swept(&mark, &[]), 1);
        within("it ends", &mut || finds.looks().is_empty());
    }

    #[test]
    fn what_a_mac_says_of_a_process_holds_its_environment() {
        let said = |count: i32, rest: &[u8]| [&count.to_ne_bytes()[..], rest].concat();
        let whole = said(
            3,
            b"/bin/sh\0\0\0\0\0sh\0-c\0A=1\0HMZ_CALLBACK=ab:/dev/null\0B=2\0",
        );
        let environ = after_arguments(&whole).unwrap();
        assert_eq!(environ, b"HMZ_CALLBACK=ab:/dev/null\0B=2\0");
        // An argument that looks like one is none, and of a program of the system's none is said.
        assert_eq!(
            after_arguments(&said(1, b"/bin/sh\0\0sh\0")),
            Some(&b""[..])
        );
        for odd in [
            &b""[..],
            b"\0\0",
            &said(2, b"/bin/sh\0sh\0"),
            &said(1, b"sh"),
        ] {
            assert_eq!(after_arguments(odd), None, "{odd:?}");
        }
        for (mark, is) in [
            ("ab", true),
            ("a", true),
            ("b", false),
            ("ab:/dev/nullx", false),
        ] {
            assert_eq!(holds(environ, mark), is, "{mark}");
        }
    }
}
