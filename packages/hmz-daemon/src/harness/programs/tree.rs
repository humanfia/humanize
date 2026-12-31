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

/// Whether an environment, as the system says one, holds a mark.
#[cfg(any(target_os = "linux", target_os = "macos"))]
fn holds(environ: &[u8], mark: &str) -> bool {
    let mark = format!("{}={mark}", super::MARK);
    let mut held = environ.split(|one| *one == 0);
    held.any(|one| one.starts_with(mark.as_bytes()))
}

/// Whether the environment a process was started with holds a mark, or None where that is not to be
/// told: one that is just becoming another program shows none.
#[cfg(target_os = "linux")]
fn marks(pid: i32, mark: &str) -> Option<bool> {
    let held = match std::fs::read(format!("/proc/{pid}/environ")) {
        Ok(held) if held.is_empty() => return None,
        Ok(held) => held,
        // Another user's, which it was started as, or became by a program that makes it so.
        Err(why) => return (why.kind() == std::io::ErrorKind::PermissionDenied).then_some(false),
    };
    Some(holds(&held, mark))
}

/// The same on a Mac, which shows none either of a program that comes with the system.
#[cfg(target_os = "macos")]
fn marks(pid: i32, mark: &str) -> Option<bool> {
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
    Some(holds(environ, mark))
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
fn marks(_: i32, _: &str) -> Option<bool> {
    Some(false)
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
        assert_eq!(swept(&other), 0);
        assert_eq!(swept(&mark), 1);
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
