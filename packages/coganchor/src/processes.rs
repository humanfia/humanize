//! Every process of a turn or of a flow's worker, told by what this machine says of its
//! processes: the program, its process group, what descends from it, and what holds the callback
//! variable it was started with, which a process whose parent is gone, in a session of its own,
//! is still told by.

use std::collections::{BTreeMap, BTreeSet};
use std::ffi::OsString;
use std::os::unix::ffi::OsStrExt as _;
use std::time::{Duration, Instant};

use crate::killing::kill_group;

/// How often processes that were killed are looked at again.
const LOOKING: Duration = Duration::from_millis(10);

/// How many times those of a program are looked for while they start others: each time, all found
/// before are stopped already, and start none.
const ROUNDS: usize = 64;

/// How many looks in a row that find no more of a program are enough, though in each some process
/// ended that may have been of it.
const NOTHING: usize = 3;

/// One process, as this machine lists it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Process {
    pid: i32,
    parent: i32,
    group: i32,
    /// `None` where it cannot be told.
    session: Option<i32>,
    /// When it started: with its pid, no other process's.
    start: u64,
    /// It has ended, and only waits for its parent to collect it.
    over: bool,
}

/// What tells the processes of one program.
#[derive(Clone, Debug, Default)]
pub(crate) struct Tree {
    /// The program, and whatever stands over it: each with its descendants.
    pub(crate) roots: Vec<i32>,
    /// Its process group.
    pub(crate) group: i32,
    /// The variable every process of it was started with, where it has one.
    pub(crate) marked: Option<(String, OsString)>,
    /// The session it is told in, where a process that left that session is no more its.
    pub(crate) session: Option<i32>,
}

/// The processes of one program, as they were at one time.
#[derive(Debug)]
pub(crate) struct Listed {
    /// Their process group, where all that are in it are the program's.
    group: i32,
    found: Vec<Process>,
}

/// Processes that were killed, each by its pid and when it started.
#[derive(Debug, Default)]
pub(crate) struct Killed(BTreeMap<i32, u64>);

impl Tree {
    /// Every process of it that runs now, which are looked for among all of this machine's.
    pub(crate) fn listed(&self) -> Listed {
        Listed {
            group: if self.session.is_none() {
                self.group
            } else {
                0
            },
            found: self.found(&BTreeMap::new(), &mut BTreeSet::new()).0,
        }
    }

    /// Kills every process of it, without waiting for any to end: each stopped first, so that
    /// none starts another that nobody saw, until no more are found.
    pub(crate) fn kill(&self) -> Killed {
        let killed = self.killed(&sent);
        // And whoever came to the group meanwhile, which is of one session.
        kill_group(self.group);
        killed
    }

    /// [`Tree::kill`], each signal sent by `send`.
    fn killed(&self, send: &dyn Fn(&Process, i32)) -> Killed {
        let mut held: BTreeMap<i32, u64> = BTreeMap::new();
        let (mut nothing, mut over) = (0, BTreeSet::new());
        for _ in 0..ROUNDS {
            let (more, all) = self.found(&held, &mut over);
            if more.is_empty() {
                // On a busy machine some other always ends meanwhile.
                nothing += 1;
                if all || nothing == NOTHING {
                    break;
                }
                continue;
            }
            nothing = 0;
            for one in &more {
                send(one, libc::SIGSTOP);
                held.insert(one.pid, one.start);
            }
        }
        for one in there(&held) {
            send(&one, libc::SIGKILL);
        }
        Killed(held)
    }

    /// The processes of it that run, but those already in `held`, whose descendants are found all
    /// the same though the ones between have ended. And whether those are all: one that ended as it
    /// was looked at may have started another just before, which was not listed yet. Those in `over`
    /// have ended, as those now have that are added to it, and are not looked at again: there may be
    /// thousands, where the first process of a machine collects none.
    fn found(&self, held: &BTreeMap<i32, u64>, over: &mut BTreeSet<i32>) -> (Vec<Process>, bool) {
        let (table, all) = table(over);
        over.extend(table.iter().filter(|one| one.over).map(|one| one.pid));
        let me = i32::try_from(std::process::id()).unwrap_or(0);
        let within = |one: &Process| {
            one.pid > 1
                && one.pid != me
                && (self.session.is_none() || one.session.is_none() || one.session == self.session)
        };
        let mut children: BTreeMap<i32, Vec<&Process>> = BTreeMap::new();
        for one in &table {
            children.entry(one.parent).or_default().push(one);
        }
        let marked = |one: &Process| {
            self.marked
                .as_ref()
                .filter(|_| !one.over)
                .is_some_and(|(name, value)| {
                    let entry = [name.as_bytes(), b"=", value.as_bytes()].concat();
                    crate::callbacks::environ_of(one.pid.unsigned_abs())
                        .is_some_and(|block| block.split(|byte| *byte == 0).any(|it| it == entry))
                })
        };
        let first = table.iter().filter(|one| {
            within(one)
                && (self.roots.contains(&one.pid)
                    || (self.group > 1 && one.group == self.group)
                    || is(held, one)
                    || marked(one))
        });
        let mut pending: Vec<&Process> = first.collect();
        let mut seen: BTreeSet<i32> = BTreeSet::new();
        let mut found = Vec::new();
        while let Some(one) = pending.pop() {
            if !seen.insert(one.pid) {
                continue;
            }
            // What it started goes with it though it left the session itself.
            pending.extend(children.get(&one.pid).into_iter().flatten().copied());
            if within(one) && !one.over && !is(held, one) {
                found.push(*one);
            }
        }
        (found, all)
    }
}

impl Listed {
    /// Sends `signal` to each of them once.
    pub(crate) fn signal(&self, signal: i32) {
        // The group at once, so that whoever is just joining it is told too.
        // SAFETY: killpg takes no pointers.
        let whole = self.group > 1 && unsafe { libc::killpg(self.group, signal) } == 0;
        for one in &self.found {
            if !(whole && one.group == self.group) {
                sent(one, signal);
            }
        }
    }
}

impl Killed {
    /// How many of them are still there.
    pub(crate) fn left(&self) -> usize {
        there(&self.0).iter().filter(|one| !one.over).count()
    }

    /// Waits until none is there any more, no longer than until `until`: how many still are.
    pub(crate) async fn gone(&self, until: Instant) -> usize {
        loop {
            let left = self.left();
            if left == 0 || Instant::now() >= until {
                return left;
            }
            tokio::time::sleep(LOOKING).await;
        }
    }
}

/// Whether there is a process `pid`, one that ended and was not waited for yet among them.
pub(crate) fn runs(pid: i32) -> bool {
    seen(pid).is_some()
}

/// Whether `one` is among `held`: the same process, and no later one of its pid.
fn is(held: &BTreeMap<i32, u64>, one: &Process) -> bool {
    held.get(&one.pid) == Some(&one.start)
}

/// Those of `held` that are there now, one that ended and was not waited for yet among them.
fn there(held: &BTreeMap<i32, u64>) -> Vec<Process> {
    let mut now: Vec<Process> = if cfg!(target_os = "linux") {
        held.keys().filter_map(|pid| seen(*pid)).collect()
    } else if held.is_empty() {
        Vec::new()
    } else {
        // Listed at once as cheaply as one is.
        table(&BTreeSet::new()).0
    };
    now.retain(|one| is(held, one));
    now
}

/// Sends one signal to one process, or to none where another has its pid by now.
fn sent(one: &Process, signal: i32) {
    if seen(one.pid).is_some_and(|now| now.start == one.start) {
        // SAFETY: kill takes no pointers.
        unsafe { libc::kill(one.pid, signal) };
    }
}

/// Every process of this machine this user can see but those in `but`, and whether none that was
/// listed ended before it was looked at.
#[cfg(target_os = "linux")]
fn table(but: &BTreeSet<i32>) -> (Vec<Process>, bool) {
    let Ok(all) = std::fs::read_dir("/proc") else {
        return (Vec::new(), true);
    };
    let pids = all
        .flatten()
        .filter_map(|entry| entry.file_name().to_str()?.parse().ok())
        .filter(|pid| !but.contains(pid));
    let looked: Vec<Option<Process>> = pids.map(seen).collect();
    let all = looked.iter().all(Option::is_some);
    (looked.into_iter().flatten().collect(), all)
}

/// The process `pid`, where there is one.
#[cfg(target_os = "linux")]
fn seen(pid: i32) -> Option<Process> {
    let stat = std::fs::read(format!("/proc/{pid}/stat")).ok()?;
    let stat = String::from_utf8_lossy(&stat);
    // `pid (comm) state ppid pgrp session ...`, where comm may hold anything but ends at the last
    // `)`; the start is the 22nd.
    let rest: Vec<&str> = stat[stat.rfind(')')? + 1..].split_whitespace().collect();
    let number = |at: usize| rest.get(at)?.parse::<i32>().ok();
    Some(Process {
        pid,
        parent: number(1)?,
        group: number(2)?,
        session: number(3),
        start: rest.get(19)?.parse().ok()?,
        over: matches!(*rest.first()?, "Z" | "X"),
    })
}

/// What `sysctl` answers `name` with.
#[cfg(target_os = "macos")]
fn asked(name: &mut [libc::c_int]) -> Option<Vec<u8>> {
    let words = libc::c_uint::try_from(name.len()).ok()?;
    let mut size: libc::size_t = 0;
    let none = std::ptr::null_mut();
    // SAFETY: asked for the size alone.
    let got = unsafe { libc::sysctl(name.as_mut_ptr(), words, none, &raw mut size, none, 0) };
    if got != 0 {
        return None;
    }
    // Some start meanwhile.
    size += size / 4 + 4096;
    let mut buffer = vec![0u8; size];
    let to = buffer.as_mut_ptr().cast();
    // SAFETY: into a buffer of the size said.
    let got = unsafe { libc::sysctl(name.as_mut_ptr(), words, to, &raw mut size, none, 0) };
    if got != 0 {
        return None;
    }
    buffer.truncate(size);
    Some(buffer)
}

/// The size of a `struct kinfo_proc` of <sys/sysctl.h>, which `libc` has not, and where in it
/// what is read here is.
#[cfg(target_os = "macos")]
mod kinfo {
    pub(super) const SIZE: usize = 648;
    pub(super) const START: usize = 0;
    pub(super) const STATE: usize = 36;
    pub(super) const PID: usize = 40;
    pub(super) const PARENT: usize = 560;
    pub(super) const GROUP: usize = 564;
    /// `SZOMB`: ended, and not yet waited for.
    pub(super) const ZOMBIE: u8 = 5;
}

#[cfg(target_os = "macos")]
fn read(entry: &[u8]) -> Option<Process> {
    let number = |at: usize| Some(i32::from_ne_bytes(entry.get(at..at + 4)?.try_into().ok()?));
    let seconds = i64::from_ne_bytes(entry.get(kinfo::START..kinfo::START + 8)?.try_into().ok()?);
    let micros = number(kinfo::START + 8)?;
    let pid = number(kinfo::PID)?;
    // SAFETY: getsid takes no pointers.
    let session = unsafe { libc::getsid(pid) };
    Some(Process {
        pid,
        parent: number(kinfo::PARENT)?,
        group: number(kinfo::GROUP)?,
        session: (session > 0).then_some(session),
        start: seconds.unsigned_abs() * 1_000_000 + u64::from(micros.unsigned_abs()),
        over: *entry.get(kinfo::STATE)? == kinfo::ZOMBIE,
    })
}

/// Every process of this machine this user can see: listed at one time, with what is said of each.
#[cfg(target_os = "macos")]
fn table(_: &BTreeSet<i32>) -> (Vec<Process>, bool) {
    let all = asked(&mut [libc::CTL_KERN, libc::KERN_PROC, libc::KERN_PROC_ALL]);
    let all = all.unwrap_or_default();
    let (entries, _) = all.as_chunks::<{ kinfo::SIZE }>();
    let entries = entries.iter().filter_map(|entry| read(entry));
    (entries.collect(), true)
}

/// The process `pid`, where there is one.
#[cfg(target_os = "macos")]
fn seen(pid: i32) -> Option<Process> {
    let (table, _) = table(&BTreeSet::new());
    table.into_iter().find(|one| one.pid == pid)
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
fn table(_: &BTreeSet<i32>) -> (Vec<Process>, bool) {
    (Vec::new(), true)
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
fn seen(_: i32) -> Option<Process> {
    None
}

#[cfg(test)]
mod tests {
    use std::os::unix::process::CommandExt as _;
    use std::process::{Child, Command};

    use super::*;

    fn slept(mark: Option<&str>) -> Child {
        let mut command = Command::new("sleep");
        command.arg("60").process_group(0);
        if let Some(mark) = mark {
            command.env("TEST_MARK", mark);
        }
        command.spawn().unwrap()
    }

    fn tree(child: &Child) -> Tree {
        let pid = i32::try_from(child.id()).unwrap();
        Tree {
            roots: vec![pid],
            group: pid,
            ..Tree::default()
        }
    }

    #[test]
    fn this_process_is_listed_as_it_is() {
        let me = i32::try_from(std::process::id()).unwrap();
        let (table, _) = table(&BTreeSet::new());
        let found = table.iter().find(|one| one.pid == me).unwrap();
        // SAFETY: none takes a pointer.
        let (parent, group, session) =
            unsafe { (libc::getppid(), libc::getpgrp(), libc::getsid(0)) };
        assert_eq!((found.parent, found.group), (parent, group));
        assert_eq!(found.session, Some(session));
        assert!(!found.over && found.start > 0);
        assert_eq!(seen(me), Some(*found));
    }

    #[test]
    fn one_killed_is_gone_and_one_that_was_not_is_still_there() {
        let mut child = slept(None);
        // No signal reaches it: as one the system does not let go of.
        let tree = Tree {
            // SAFETY: getsid takes no pointers.
            session: Some(unsafe { libc::getsid(0) }),
            ..tree(&child)
        };
        let killed = tree.killed(&|_, _| ());
        assert_eq!(killed.0.len(), 1);
        assert_eq!(killed.left(), 1);
        kill_group(i32::try_from(child.id()).unwrap());
        child.wait().unwrap();
        assert_eq!(killed.left(), 0);
    }

    #[test]
    fn one_is_told_by_the_variable_it_holds_and_by_no_other() {
        let mut others = [slept(Some("a")), slept(Some("ab")), slept(None)];
        let marked = Tree {
            marked: Some(("TEST_MARK".into(), "a".into())),
            ..Tree::default()
        };
        // Told once it is the program it was started as.
        let until = Instant::now() + Duration::from_secs(10);
        while marked
            .found(&BTreeMap::new(), &mut BTreeSet::new())
            .0
            .is_empty()
            && Instant::now() < until
        {
            std::thread::sleep(LOOKING);
        }
        assert_eq!(marked.kill().0.len(), 1);
        assert!(!others[0].wait().unwrap().success());
        for other in &mut others[1..] {
            assert!(other.try_wait().unwrap().is_none());
            other.kill().unwrap();
            other.wait().unwrap();
        }
    }

    #[test]
    fn a_process_that_has_a_pid_now_is_not_the_one_that_had_it() {
        let mut child = slept(None);
        let pid = i32::try_from(child.id()).unwrap();
        let now = seen(pid).unwrap();
        let before = Process {
            start: now.start + 1,
            ..now
        };
        sent(&before, libc::SIGKILL);
        std::thread::sleep(Duration::from_millis(100));
        assert!(child.try_wait().unwrap().is_none());
        sent(&now, libc::SIGKILL);
        child.wait().unwrap();
    }

    /// One that starts the next and ends, again and again, each in a group of its own, is told by
    /// its variable alone, and may start one that a look at all does not show.
    #[cfg(target_os = "linux")]
    #[test]
    fn none_is_left_of_those_that_start_the_next_and_end() {
        let script = "next() { [ $1 -gt 0 ] || exec sleep 60; set -m; next $(($1 - 1)) & }; \
                      for line in 1 2 3 4; do next 20 & done; exec sleep 60";
        for round in 0..8 {
            let mark = format!("breeding-{}-{round}", std::process::id());
            let mut command = Command::new("/bin/sh");
            command.args(["-c", script]).process_group(0);
            let mut child = command.env("TEST_MARK", &mark).spawn().unwrap();
            let mut tree = tree(&child);
            tree.marked = Some(("TEST_MARK".into(), mark.into()));
            std::thread::sleep(Duration::from_millis(round * 5));
            let killed = tree.kill();
            child.wait().unwrap();
            let until = Instant::now() + Duration::from_secs(10);
            while killed.left() > 0 && Instant::now() < until {
                std::thread::sleep(LOOKING);
            }
            let (left, _) = tree.found(&BTreeMap::new(), &mut BTreeSet::new());
            tree.kill();
            assert!(left.is_empty(), "round {round}: {left:?}");
        }
    }
}
