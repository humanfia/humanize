//! What a worker or a `git` on this machine started, told from all else in the process group it
//! shares with this process: settling a runner that died kills the group, and that with it.

use std::cmp::Reverse;
use std::collections::{HashMap, HashSet};
use std::time::{Duration, Instant};

/// A process, as it was looked at once.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Process {
    pid: i32,
    parent: i32,
    group: i32,
    /// When it started, which tells it from another given its number later.
    started: u64,
    state: State,
}

impl Process {
    fn id(&self) -> (i32, u64) {
        (self.pid, self.started)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum State {
    Goes,
    /// Where no signal reaches it but one that kills: at a disk, for a child that has not become
    /// its program yet, or in the midst of starting one, which it still does before it stops.
    Waits,
    Stopped,
}

/// The processes of this machine, as Linux says them.
#[cfg(target_os = "linux")]
mod listed {
    use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};

    use super::{Process, State};

    /// Every process that has not ended. None where one cannot be read and may be there still, as
    /// where this process has too many files open.
    pub fn processes() -> Option<Vec<Process>> {
        let mut all = Vec::new();
        for one in std::fs::read_dir("/proc").ok()? {
            let name = one.ok()?.file_name();
            let Some(pid) = name.to_str().and_then(|one| one.parse().ok()) else {
                continue;
            };
            match std::fs::read(format!("/proc/{pid}/stat")) {
                Ok(stat) => {
                    let Some((mut one, threads)) = said(pid, &stat) else {
                        continue;
                    };
                    if one.state == State::Stopped && threads > 1 {
                        one.state = of_all(pid)?;
                    }
                    all.push(one);
                }
                Err(why) if is_short(&why) => return None,
                // It has ended, or is another user's.
                Err(_) => {}
            }
        }
        Some(all)
    }

    /// Whether a file could not be read for what this process or its system is short of.
    fn is_short(why: &std::io::Error) -> bool {
        let short = [libc::EMFILE, libc::ENFILE, libc::ENOMEM, libc::EINTR];
        why.raw_os_error().is_some_and(|one| short.contains(&one))
    }

    /// What a process that is stopped by its first thread does by all of them: each stops by
    /// itself, and may be starting another process until then. None as for all processes.
    fn of_all(pid: i32) -> Option<State> {
        let mut state = State::Stopped;
        let threads = match std::fs::read_dir(format!("/proc/{pid}/task")) {
            Ok(threads) => threads,
            Err(why) if is_short(&why) => return None,
            // It has ended just now.
            Err(_) => return Some(state),
        };
        for one in threads.flatten() {
            match std::fs::read(one.path().join("stat")) {
                Ok(stat) => match said(pid, &stat).map(|(one, _)| one.state) {
                    Some(State::Goes) => return Some(State::Goes),
                    Some(State::Waits) => state = State::Waits,
                    Some(State::Stopped) | None => {}
                },
                Err(why) if is_short(&why) => return None,
                Err(_) => {}
            }
        }
        Some(state)
    }

    /// One that has not ended, as its first thread has it, and how many threads it has.
    fn said(pid: i32, stat: &[u8]) -> Option<(Process, u32)> {
        let stat = String::from_utf8_lossy(stat);
        // The name before these may hold anything, a bracket among it.
        let said: Vec<&str> = stat.rsplit_once(") ")?.1.split(' ').collect();
        let threads = said.get(17)?.parse().ok()?;
        let state = match *said.first()? {
            // Its first thread has ended, and others of it may go on.
            "Z" if threads > 1 => State::Stopped,
            "Z" | "X" | "x" => return None,
            "T" | "t" => State::Stopped,
            "D" => State::Waits,
            _ => State::Goes,
        };
        let one = Process {
            pid,
            parent: said.get(1)?.parse().ok()?,
            group: said.get(2)?.parse().ok()?,
            started: said.get(19)?.parse().ok()?,
            state,
        };
        Some((one, threads))
    }

    /// What a process was started with in its environment.
    pub fn environ(pid: i32) -> Vec<u8> {
        std::fs::read(format!("/proc/{pid}/environ")).unwrap_or_default()
    }

    /// Sends a process a signal, and none to another that was given its number. False where this
    /// one may not.
    pub fn sends(one: &Process, signal: i32) -> bool {
        // SAFETY: plain system calls; the descriptor is owned here from its making.
        unsafe {
            let held = libc::syscall(libc::SYS_pidfd_open, one.pid, 0);
            let held = i32::try_from(held).ok().filter(|fd| *fd >= 0);
            let held = held.map(|fd| OwnedFd::from_raw_fd(fd));
            // Held by now, its number is nobody else's.
            let is_it = match std::fs::read(format!("/proc/{}/stat", one.pid)) {
                Ok(now) => said(one.pid, &now).is_some_and(|(now, _)| now.started == one.started),
                // One that is killed was stopped, and has not ended since; one that is to be
                // stopped is left for when this can be told.
                Err(why) => is_short(&why) && signal == libc::SIGKILL,
            };
            if !is_it {
                return true;
            }
            let nothing = std::ptr::null::<libc::siginfo_t>();
            let send = libc::SYS_pidfd_send_signal;
            let sent = held
                .is_some_and(|held| libc::syscall(send, held.as_raw_fd(), signal, nothing, 0) == 0);
            // An older system, or what holds this process in, may know neither.
            sent || super::tells(one.pid, signal)
        }
    }
}

/// The same where there is no `/proc`: no program is run to ask.
#[cfg(any(not(target_os = "linux"), test))]
mod asked {
    use std::os::unix::ffi::OsStrExt;

    use sysinfo::{Pid, ProcessRefreshKind, ProcessStatus, ProcessesToUpdate, System, UpdateKind};

    use super::{Process, State};

    fn of(pid: Pid, one: &sysinfo::Process) -> Option<Process> {
        let pid = i32::try_from(pid.as_u32()).ok()?;
        let state = match one.status() {
            ProcessStatus::Zombie | ProcessStatus::Dead => return None,
            ProcessStatus::Stop | ProcessStatus::Tracing => of_all(pid),
            ProcessStatus::UninterruptibleDiskSleep => State::Waits,
            _ => State::Goes,
        };
        // SAFETY: a plain system call, which fails for a process that has gone.
        let group = unsafe { libc::getpgid(pid) };
        let parent = one.parent().map_or(0, Pid::as_u32);
        (group > 0).then_some(Process {
            pid,
            parent: i32::try_from(parent).ok()?,
            group,
            started: one.start_time(),
            state,
        })
    }

    pub fn processes() -> Option<Vec<Process>> {
        let mut system = System::new().ok()?;
        let nothing_more = ProcessRefreshKind::nothing();
        system.refresh_processes_specifics(ProcessesToUpdate::All, true, nothing_more);
        let all = system.processes().iter();
        let all: Vec<_> = all.filter_map(|(pid, one)| of(*pid, one)).collect();
        // This process is there at least.
        (!all.is_empty()).then_some(all)
    }

    pub fn environ(pid: i32) -> Vec<u8> {
        let Ok(pid) = u32::try_from(pid).map(Pid::from_u32) else {
            return Vec::new();
        };
        let Ok(mut system) = System::new() else {
            return Vec::new();
        };
        let its = ProcessRefreshKind::nothing().with_environ(UpdateKind::Always);
        system.refresh_processes_specifics(ProcessesToUpdate::Some(&[pid]), true, its);
        let all = system.process(pid).map(|one| one.environ());
        let all: Vec<&[u8]> = all
            .iter()
            .flat_map(|one| one.iter())
            .map(|one| one.as_bytes())
            .collect();
        all.join(&0)
    }

    /// Sends a process a signal, and none to another that was given its number before this. False
    /// where this one may not.
    pub fn sends(one: &Process, signal: i32) -> bool {
        // SAFETY: a plain system call.
        let group = unsafe { libc::getpgid(one.pid) };
        let is_it = group == one.group && started(one.pid).is_none_or(|now| now == one.started);
        !is_it || super::tells(one.pid, signal)
    }

    /// What a process that is stopped does by all its threads. A Mac says that it is as soon as it
    /// was told to, while a thread that is starting another goes on until that is there.
    /// Threads that cannot be asked about count for nothing, and one that never comes to rest is
    /// waited for no longer than `STOPPING`, as one is that waits for good on Linux.
    #[cfg(target_vendor = "apple")]
    pub fn of_all(pid: i32) -> State {
        // The threads of a process, each by a number that is asked for with the next.
        const THREADS: i32 = 6;
        let asks = |what: i32, which: u64, into: *mut libc::c_void, size: usize| {
            let size = i32::try_from(size).unwrap_or(i32::MAX);
            // SAFETY: a system call that fills no more than that size of what is lent to it here.
            let filled = unsafe { libc::proc_pidinfo(pid, what, which, into, size) };
            usize::try_from(filled).unwrap_or(0)
        };
        let mut all = vec![0_u64; 64];
        let many = loop {
            let size = size_of_val(all.as_slice());
            let filled = asks(THREADS, 0, all.as_mut_ptr().cast(), size);
            if filled < size {
                break filled / size_of::<u64>();
            }
            all.resize(all.len() * 2, 0);
        };
        let mut state = State::Stopped;
        for one in &all[..many] {
            // SAFETY: a structure of numbers.
            let mut said: libc::proc_threadinfo = unsafe { std::mem::zeroed() };
            let size = size_of_val(&said);
            // One that has ended says nothing, and leaves no state there.
            asks(libc::PROC_PIDTHREADINFO, *one, (&raw mut said).cast(), size);
            match said.pth_run_state {
                libc::TH_STATE_RUNNING => return State::Goes,
                libc::TH_STATE_UNINTERRUPTIBLE => state = State::Waits,
                _ => {}
            }
        }
        state
    }

    #[cfg(not(target_vendor = "apple"))]
    fn of_all(_: i32) -> State {
        State::Stopped
    }

    /// When a process started, asked of the system itself, as that alone takes no time.
    #[cfg(target_vendor = "apple")]
    fn started(pid: i32) -> Option<u64> {
        let size = i32::try_from(size_of::<libc::proc_bsdinfo>()).ok()?;
        // SAFETY: a structure of numbers, and a system call that fills no more than that.
        unsafe {
            let mut said: libc::proc_bsdinfo = std::mem::zeroed();
            let into = (&raw mut said).cast();
            let filled = libc::proc_pidinfo(pid, libc::PROC_PIDTBSDINFO, 0, into, size);
            (filled == size).then_some(said.pbi_start_tvsec)
        }
    }

    #[cfg(not(target_vendor = "apple"))]
    fn started(_: i32) -> Option<u64> {
        None
    }
}

/// Sends a process a signal. False where this one may not.
fn tells(pid: i32, signal: i32) -> bool {
    // SAFETY: a plain system call on a process seen a moment ago.
    let sent = unsafe { libc::kill(pid, signal) } == 0;
    sent || std::io::Error::last_os_error().raw_os_error() != Some(libc::EPERM)
}

/// What the processes there are is asked of, and what they are told by.
trait Machine {
    /// Every process that has not ended, or None where that is not known now.
    fn processes(&self) -> Option<Vec<Process>>;
    /// Whether a process was started with a text in its environment, as all a worker starts is,
    /// unless it was given another: what lost its parent is still told by it. A system that says
    /// nothing of the environment of one leaves it to outlive the worker.
    fn says(&self, pid: i32, text: &str) -> bool;
    /// Sends a process a signal. False where this one may not.
    fn sends(&self, one: &Process, signal: i32) -> bool;
    fn rests(&self, long: Duration);
    fn now(&self) -> Instant;
}

/// The machine this runs on, by one of the ways there are to ask it.
struct Here {
    processes: fn() -> Option<Vec<Process>>,
    environ: fn(i32) -> Vec<u8>,
    sends: fn(&Process, i32) -> bool,
}

#[cfg(target_os = "linux")]
const HERE: Here = Here {
    processes: listed::processes,
    environ: listed::environ,
    sends: listed::sends,
};
#[cfg(any(not(target_os = "linux"), test))]
const ASKED: Here = Here {
    processes: asked::processes,
    environ: asked::environ,
    sends: asked::sends,
};
#[cfg(not(target_os = "linux"))]
const HERE: Here = ASKED;

impl Machine for Here {
    fn processes(&self) -> Option<Vec<Process>> {
        (self.processes)()
    }

    fn says(&self, pid: i32, text: &str) -> bool {
        let environ = (self.environ)(pid);
        let mut all = environ.windows(text.len());
        all.any(|one| one == text.as_bytes())
    }

    fn sends(&self, one: &Process, signal: i32) -> bool {
        (self.sends)(one, signal)
    }

    fn rests(&self, long: Duration) {
        std::thread::sleep(long);
    }

    fn now(&self) -> Instant {
        Instant::now()
    }
}

/// Whether a process is there that has not ended.
#[cfg(test)]
pub fn is_running(pid: i32) -> bool {
    let all = HERE.processes().expect("they can be read");
    all.iter().any(|one| one.pid == pid)
}

/// How long they are waited for to stop, and for nobody new to come.
const STOPPING: Duration = Duration::from_secs(3);
/// How long they may take in all, the wait until those killed have ended among it: less than a
/// runner that goes waits for its backups, and for its workers, since nobody ends what it leaves
/// stopped.
const ENDING: Duration = Duration::from_secs(4);
/// How many looks in a row find nobody new before nobody is taken to come any more. The first
/// finds them all stopped and the second looked after that; one more is for a thread that the
/// first said nothing of.
const QUIET: usize = 3;
const BETWEEN: Duration = Duration::from_millis(2);

/// Kills a program that this process started and has not waited for, whichever process group it is
/// in, and all it started that is in the group of either, and waits a while until they have ended.
/// `token` is what the environment of a worker alone says; without one, what lost its parent
/// before it was seen is let be.
pub fn kills(worker: i32, token: Option<&str>) {
    // SAFETY: plain system calls.
    let (own, group) = unsafe { (libc::getpid(), libc::getpgid(0)) };
    Descent::new(&HERE, (own, group), worker, token).ends();
}

/// One program that is ended, and what is known of all it started.
struct Descent<'a, M> {
    on: &'a M,
    own: i32,
    root: i32,
    token: Option<&'a str>,
    /// The groups in which what it started is ended.
    groups: HashSet<i32>,
    /// All it started, in whichever group, by number and by when each started.
    its: HashMap<i32, u64>,
    stopped: HashMap<(i32, u64), Process>,
    killed: HashSet<(i32, u64)>,
    /// Those this process may send nothing.
    beyond: HashSet<(i32, u64)>,
}

impl<'a, M: Machine> Descent<'a, M> {
    fn new(on: &'a M, (own, group): (i32, i32), root: i32, token: Option<&'a str>) -> Self {
        Self {
            on,
            own,
            root,
            token,
            groups: HashSet::from([group]),
            its: HashMap::new(),
            stopped: HashMap::new(),
            killed: HashSet::new(),
            beyond: HashSet::new(),
        }
    }

    /// Kills all there is of it, each only once it can start no other.
    fn ends(&mut self) {
        let since = self.on.now();
        let until = since + STOPPING;
        loop {
            let there = self.stops(until);
            let is_over = there.as_ref().is_some_and(Vec::is_empty);
            // Where that is not known any more, those stopped by then: one that is let be stands
            // there for good.
            let there = there.unwrap_or_else(|| self.stopped.values().copied().collect());
            // One that waits may be starting another, which loses its parent as that is killed, and
            // is told by nothing then. So what it started goes first, and it stops once it waits
            // no longer; the program itself stays with it, on account of what follows here.
            let is_early = self.on.now() <= until;
            let waits = |one: &Process| {
                is_early && one.state == State::Waits && !self.killed.contains(&one.id())
            };
            let some_wait = there.iter().any(waits);
            let is_kept = |one: &Process| waits(one) || (some_wait && one.pid == self.root);
            let mut going = there;
            going.retain(|one| !is_kept(one));
            // The last first: as one ends whose parent is in another group, the system has the
            // stopped ones of its own go on.
            for one in going.iter().rev() {
                self.sends(one, libc::SIGKILL);
                self.killed.insert(one.id());
            }
            if is_over || self.on.now() > since + ENDING {
                return;
            }
            self.on.rests(BETWEEN);
        }
    }

    /// Stops all there is of it and looks again, until nobody new has come of them for a while;
    /// or `until` then at most, since one may not stop. Answers those there are, the program first,
    /// or None where that is not known.
    fn stops(&mut self, until: Instant) -> Option<Vec<Process>> {
        let mut quiet = 0;
        loop {
            let there = self.looks();
            let is_late = self.on.now() > until;
            let Some(there) = there else {
                if is_late {
                    return None;
                }
                quiet = 0;
                self.on.rests(BETWEEN);
                continue;
            };
            // One that was killed starts none, however long it takes to end.
            let its = |one: &&Process| !self.killed.contains(&one.id());
            let left: Vec<Process> = there.iter().filter(its).copied().collect();
            let is_new = |one: &Process| !self.stopped.contains_key(&one.id());
            // Each is told once at least, whatever it does at the moment: it may not stand still
            // for good.
            let is_going = |one: &&Process| is_new(one) || !stands(one, &left);
            let mut going: Vec<Process> = left.iter().filter(is_going).copied().collect();
            let has_new = left.iter().any(is_new);
            quiet = if going.is_empty() { quiet + 1 } else { 0 };
            if left.is_empty() || quiet == QUIET || is_late {
                return Some(there);
            }
            // The youngest first, as that is the one at which others are started from now on.
            going.sort_unstable_by_key(|one| Reverse((one.started, one.pid)));
            for one in &going {
                self.sends(one, libc::SIGSTOP);
                self.stopped.insert(one.id(), *one);
            }
            if !has_new {
                self.on.rests(BETWEEN);
            }
        }
    }

    fn sends(&mut self, one: &Process, signal: i32) {
        if !self.on.sends(one, signal) {
            self.beyond.insert(one.id());
        }
    }

    /// All there is of it now that is to end, the program first.
    fn looks(&mut self) -> Option<Vec<Process>> {
        let all = self.on.processes()?;
        let now: HashMap<i32, u64> = all.iter().map(Process::id).collect();
        let mut found = Vec::new();
        for one in &all {
            if one.pid == self.root && one.parent == self.own {
                // It may have put itself in a group of its own, as `timeout` and `setsid` do.
                self.groups.insert(one.group);
                found.insert(0, *one);
            } else if self.its.get(&one.pid) == Some(&one.started) {
                // Known already, it is its still, whatever became of its parent.
                found.push(*one);
            }
        }
        let mut known: HashSet<i32> = found.iter().map(|one| one.pid).collect();
        known.insert(self.own);
        if let Some(token) = self.token {
            let others = all.iter().filter(|one| {
                self.groups.contains(&one.group)
                    && !known.contains(&one.pid)
                    && self.on.says(one.pid, token)
            });
            found.extend(others);
            known.extend(found.iter().map(|one| one.pid));
        }
        // What one started that ended just now names it still.
        let ended = self.its.keys().filter(|pid| !now.contains_key(pid));
        let mut parents: Vec<i32> = ended.copied().collect();
        parents.extend(found.iter().map(|one| one.pid));
        let mut started: HashMap<i32, Vec<&Process>> = HashMap::new();
        for one in &all {
            started.entry(one.parent).or_default().push(one);
        }
        while let Some(parent) = parents.pop() {
            for one in started.remove(&parent).into_iter().flatten() {
                if known.insert(one.pid) {
                    parents.push(one.pid);
                    found.push(*one);
                }
            }
        }
        self.its.extend(found.iter().map(Process::id));
        found.retain(|one| {
            let is_ended = self.groups.contains(&one.group) || self.stopped.contains_key(&one.id());
            is_ended && !self.beyond.contains(&one.id())
        });
        Some(found)
    }
}

/// Whether a process goes no further as things are: it is stopped, or waits and may do so for what
/// it started to become a program, which that does not once it is stopped.
fn stands(one: &Process, there: &[Process]) -> bool {
    let is_held = |child: &Process| child.parent == one.pid && child.state == State::Stopped;
    match one.state {
        State::Goes => false,
        State::Waits => there.iter().any(is_held),
        State::Stopped => true,
    }
}

#[cfg(test)]
mod raced;
#[cfg(test)]
mod scripted;
#[cfg(test)]
mod tests;
