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
        let environ = match environ(root.pid) {
            Ok(environ) => environ,
            Err(Hidden::Yet) => return false,
            Err(Hidden::Always) => return true,
        };
        let value = value(&environ);
        if !is_given(&value) {
            // One that is not the program yet has what whoever starts it has.
            return self::environ(root.ppid).ok().as_ref() != Some(&environ);
        }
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

/// Why the environment of a process is not to be told.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Hidden {
    /// It shows none now, as one that is just becoming another program does. So does, on a Mac, a
    /// program that comes with the system, for as long as it is that one: a shell that becomes a
    /// CLI shows what that has from then on.
    Yet,
    /// It is another user's, which it was started as, or became by a program that makes it so.
    Always,
}

/// The environment a process was started with.
#[cfg(target_os = "linux")]
fn environ(pid: i32) -> Result<Vec<u8>, Hidden> {
    match std::fs::read(format!("/proc/{pid}/environ")) {
        Ok(held) if !held.is_empty() => Ok(held),
        Err(why) if why.kind() == std::io::ErrorKind::PermissionDenied => Err(Hidden::Always),
        _ => Err(Hidden::Yet),
    }
}

/// The same on a Mac, which shows none either of a program that comes with the system. Of another
/// user's process it says `EINVAL`, as of one that is gone or is just becoming another program
/// (`sysctl_procargsx` in bsd/kern/kern_sysctl.c of XNU): whose it is tells them apart.
#[cfg(target_os = "macos")]
fn environ(pid: i32) -> Result<Vec<u8>, Hidden> {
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
    let hidden = || match is_anothers(pid) {
        true => Hidden::Always,
        false => Hidden::Yet,
    };
    asks(std::ptr::null_mut(), &mut size).ok_or_else(hidden)?;
    let mut held = vec![0_u8; size];
    asks(held.as_mut_ptr().cast(), &mut size).ok_or_else(hidden)?;
    held.truncate(size);
    let environ = after_arguments(&held).filter(|one| !one.is_empty());
    environ.map(<[u8]>::to_vec).ok_or(Hidden::Yet)
}

/// Whether a process is there and another user's, which a Mac says of any.
#[cfg(target_os = "macos")]
fn is_anothers(pid: i32) -> bool {
    // SAFETY: plain numbers alone, and at most `size` bytes are written to them.
    unsafe {
        let mut said: libc::proc_bsdshortinfo = std::mem::zeroed();
        let size = size_of_val(&said) as i32;
        let into = (&raw mut said).cast();
        let filled = libc::proc_pidinfo(pid, libc::PROC_PIDT_SHORTBSDINFO, 0, into, size);
        filled == size && said.pbsi_uid != libc::geteuid()
    }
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
fn environ(_: i32) -> Result<Vec<u8>, Hidden> {
    Err(Hidden::Always)
}

/// What an environment has for a mark, "" for nothing.
fn value(environ: &[u8]) -> String {
    let name = format!("{}=", super::MARK);
    let mut held = environ.split(|one| *one == 0);
    let value = held.find_map(|one| one.strip_prefix(name.as_bytes()));
    String::from_utf8_lossy(value.unwrap_or_default()).into_owned()
}

/// What a process has for a mark, or None where that is not to be told.
fn said(pid: i32) -> Option<String> {
    environ(pid).ok().map(|environ| value(&environ))
}

/// Whether that is what the controller gives: `<token>:<socket>`.
fn is_given(mark: &str) -> bool {
    let parts = mark.split_once(":/");
    let hex = |token: &str| token.bytes().all(|one| one.is_ascii_hexdigit());
    parts.is_some_and(|(token, socket)| token.len() == 64 && hex(token) && !socket.is_empty())
}

/// Whether what it was started with holds a mark, or None where that is not to be told.
fn marks(pid: i32, mark: &str) -> Option<bool> {
    match environ(pid) {
        Ok(environ) => Some(holds(&environ, mark)),
        Err(Hidden::Yet) => None,
        // Nor will it ever be.
        Err(Hidden::Always) => Some(false),
    }
}

#[cfg(test)]
mod live;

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

        const WAITS: &str = "WAITS_AS_AN_ORPHAN";
        if let Some(runs) = std::env::var_os(WAITS) {
            std::fs::write(runs, "").unwrap();
            std::thread::sleep(Duration::from_secs(60));
            return;
        }
        let path = concat!(module_path!(), "::a_mac_finds_an_orphan_by_its_mark");
        let (mark, other) = (super::super::name(), super::super::name());
        let held = tempfile::tempdir().unwrap();
        let runs = held.path().join("runs");
        let mut starts = std::process::Command::new("/bin/sh");
        starts
            .args(["-c", "\"$@\" </dev/null >/dev/null 2>&1 & echo $!", "sh"])
            .arg(std::env::current_exe().unwrap())
            .args(["--exact", path.split_once("::").unwrap().1])
            .env(WAITS, &runs)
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
        // It says so itself: until then it is the shell yet, whose mark a Mac may show as well, and
        // which shows none as it becomes the other.
        within("it runs", &mut || runs.exists());
        assert_eq!(marks(pid, &mark), Some(true));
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

    /// Another user's process never shows its environment. One of this user's is never taken for
    /// one, whether this Mac shows what a program of the system has or not, and neither is one that
    /// is not there. What is shown is told by no failure here: it may hold a secret.
    #[cfg(target_os = "macos")]
    #[test]
    fn a_mac_never_shows_the_environment_of_another_users_process() {
        // SAFETY: a plain system call that reads who this is.
        if unsafe { libc::geteuid() } != 0 {
            assert_eq!(environ(1).err(), Some(Hidden::Always));
            assert_eq!(marks(1, "ab"), Some(false));
        }
        let mut sleeps = std::process::Command::new("/bin/sleep")
            .arg("60")
            .spawn()
            .unwrap();
        let hidden = environ(sleeps.id().cast_signed()).err();
        sleeps.kill().unwrap();
        sleeps.wait().unwrap();
        assert_ne!(hidden, Some(Hidden::Always));
        assert_eq!(environ(i32::MAX).err(), Some(Hidden::Yet));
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
